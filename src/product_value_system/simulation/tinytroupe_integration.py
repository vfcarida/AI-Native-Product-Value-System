"""TinyTroupe integration wrapper with retries, timeouts, and offline fallback (W6-01)."""

from __future__ import annotations

import asyncio
import importlib.metadata
import inspect
import logging
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from product_value_system.adapters.model_adapter import Message, Role
from product_value_system.simulation.persona_manager import Persona
from product_value_system.simulation.tinytroupe_adapter import (
    TINYTROUPE_AVAILABLE,
    LocalTinyPerson,
)

logger = logging.getLogger(__name__)

_POSITIVE_TOKENS = (
    "valuable",
    "helpful",
    "love",
    "great",
    "clear",
    "useful",
    "adopt",
    "appreciate",
    "efficient",
    "intuitive",
    "confident",
    "recommend",
)
_NEGATIVE_TOKENS = (
    "concern",
    "worried",
    "expensive",
    "confusing",
    "risk",
    "difficult",
    "barrier",
    "slow",
    "friction",
    "privacy",
    "hesitant",
    "complex",
)
_SUGGESTION_RE = re.compile(
    r"([^.!?]*(?:suggest|would like|should include|need|recommend|add|improve)[^.!?]*[.!?]?)",
    re.IGNORECASE,
)


class TinyTroupeUnavailableError(RuntimeError):
    """Raised when external TinyTroupe is explicitly required but not installed (EH-1.1)."""


def get_tinytroupe_version() -> str:
    """Return installed ``tinytroupe`` package version, or ``'not-installed'``."""
    try:
        return importlib.metadata.version("tinytroupe")
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


@dataclass
class SimulatedPersonaAgent:
    """Runtime agent handle linking a :class:`Persona` with prompt memory and status."""

    persona: Persona
    system_prompt: str
    local_handle: LocalTinyPerson
    external_handle: Any | None = None
    memory: list[dict[str, str]] = field(default_factory=list)
    unavailable: bool = False
    simplified_init: bool = False

    def describe(self) -> str:
        """Render a summary of persona attributes suitable for inspection and prompt grounding."""
        return self.system_prompt


def _build_persona_prompt(persona: Persona, *, simplified: bool = False) -> str:
    demo = persona.demographics
    psy = persona.psychographics
    beh = persona.behaviors
    if simplified:
        return (
            f"You are {persona.name}, age {demo['age']}, occupation {demo['occupation']}, "
            f"tech level {psy['tech_savviness']}, risk tolerance {psy['risk_tolerance']}."
        )
    acc = (
        f" Accessibility needs: {', '.join(persona.accessibility_needs)}."
        if persona.accessibility_needs
        else ""
    )
    return (
        f"You are {persona.name} (id={persona.id}), a {demo['age']}-year-old {demo['gender']} "
        f"{demo['occupation']} living in {demo['location']} (income={demo['income']}, "
        f"education={demo['education']}). Technical fluency: {psy['tech_savviness']}; "
        f"risk tolerance: {psy['risk_tolerance']}; decision style: {beh['decision_style']}; "
        f"communication style: {beh['communication_preference']}. "
        f"Values: {', '.join(str(v) for v in psy['values'])}. "
        f"Goals: {', '.join(str(g) for g in psy['goals'])}. "
        f"Pain points: {', '.join(str(p) for p in psy['pain_points'])}.{acc} "
        f"Background: {persona.background}"
    )


def _deterministic_persona_reply(
    persona: Persona,
    task: str,
    turn_index: int,
    prior_turns: Sequence[Mapping[str, Any]],
) -> str:
    """Generate distinct, persona-grounded, coherent multi-turn responses without live LLM calls."""
    demo = persona.demographics
    psy = persona.psychographics
    beh = persona.behaviors
    age = int(demo["age"])
    occ = str(demo["occupation"])
    income = str(demo["income"]).lower()
    tech = str(psy["tech_savviness"]).lower()
    risk = str(psy["risk_tolerance"]).lower()
    style = str(beh["decision_style"]).lower()
    values = [str(v) for v in psy.get("values", ())]
    goals = [str(g) for g in psy.get("goals", ())]
    pains = [str(p) for p in psy.get("pain_points", ())]
    topic = " ".join(task.strip().split())[:110]

    stance_map = {
        "conservative": (
            "I prefer proven, transparent solutions and want clear security "
            "and reliability safeguards"
        ),
        "moderate": "I see practical potential if the onboarding and value are clear from day one",
        "aggressive": (
            "I am eager to adopt early and experiment with automation that accelerates my workflow"
        ),
    }
    tech_lens = {
        "novice": "plain language instructions and zero jargon are essential so I do not get stuck",
        "intermediate": (
            "guided defaults with optional customization work best for my daily routine"
        ),
        "expert": (
            "composable APIs, keyboard efficiency, and predictable performance matter most to me"
        ),
    }
    income_lens = {
        "low": "predictable entry-level pricing with a clear free tier is critical for my budget",
        "middle": "the subscription cost should clearly justify the time saved each week",
        "high": "I will pay for premium reliability and measurable productivity gains",
    }
    style_lens = {
        "analytical": (
            "I would verify concrete metrics and side-by-side benchmarks before committing"
        ),
        "collaborative": (
            "I would align with my team and gather peer feedback before rolling it out"
        ),
        "intuitive": (
            "my first impression of clarity and flow quickly determines whether I keep using it"
        ),
        "impulsive": (
            "if the first five minutes feel frictionless, I am likely to adopt it immediately"
        ),
    }

    primary_goal = goals[turn_index % len(goals)] if goals else "completing my core work reliably"
    primary_pain = pains[turn_index % len(pains)] if pains else "unnecessary workflow friction"
    primary_value = values[turn_index % len(values)] if values else "clarity"

    if turn_index == 0:
        acc_note = (
            f" Because I rely on {persona.accessibility_needs[0].lower()}, "
            "I need full support there."
            if persona.accessibility_needs
            else ""
        )
        return (
            f"As a {age}-year-old {occ}, thinking about '{topic}': "
            f"{stance_map.get(risk, stance_map['moderate'])}. "
            f"Since I prioritize {primary_value} and want to focus on {primary_goal}, "
            f"{tech_lens.get(tech, tech_lens['intermediate'])}.{acc_note}"
        )

    peer_ref = ""
    if prior_turns:
        last_peer = prior_turns[-1]
        if last_peer.get("persona_id") != persona.id:
            peer_ref = f"Building on {last_peer.get('speaker', 'the previous point')}, "

    if risk == "conservative":
        return (
            f"{peer_ref}my main concern around '{topic}' is {primary_pain}, and "
            f"{income_lens.get(income, income_lens['middle'])}. "
            f"{style_lens.get(style, style_lens['analytical'])}. "
            "I suggest adding transparent safeguards and explicit review controls "
            f"around {primary_value}."
        )
    if risk == "aggressive":
        return (
            f"{peer_ref}I see a valuable opportunity in '{topic}' if it eliminates "
            f"{primary_pain}, and "
            f"{income_lens.get(income, income_lens['middle'])}. "
            f"{style_lens.get(style, style_lens['analytical'])}. "
            f"I recommend shipping fast defaults and power-user shortcuts around {primary_value}."
        )
    return (
        f"{peer_ref}regarding '{topic}', addressing {primary_pain} would determine whether "
        f"{income_lens.get(income, income_lens['middle'])}. "
        f"{style_lens.get(style, style_lens['analytical'])}. "
        "I suggest providing practical onboarding walkthroughs and configurable options "
        f"for {primary_value}."
    )


async def _invoke_llm_adapter(
    llm_adapter: Any,
    system_prompt: str,
    user_prompt: str,
) -> str:
    """Call any PVS ``ModelAdapter``, ``ILLMAdapter`` (``chat``/``generate``), or callable."""
    messages_dicts = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    if hasattr(llm_adapter, "chat") and callable(llm_adapter.chat):
        raw = llm_adapter.chat(messages_dicts)
        res = await raw if inspect.isawaitable(raw) else raw
    elif hasattr(llm_adapter, "generate") and callable(llm_adapter.generate):
        sig = inspect.signature(llm_adapter.generate)
        if "messages" in sig.parameters:
            msg_objs = [
                Message(role=Role.SYSTEM, content=system_prompt),
                Message(role=Role.USER, content=user_prompt),
            ]
            raw = llm_adapter.generate(messages=msg_objs, temperature=0.7, max_tokens=220)
        else:
            raw = llm_adapter.generate(f"{system_prompt}\n\n{user_prompt}")
        res = await raw if inspect.isawaitable(raw) else raw
    elif callable(llm_adapter):
        raw = llm_adapter(messages_dicts)
        res = await raw if inspect.isawaitable(raw) else raw
    else:
        raise TypeError(f"Unsupported llm_adapter object: {type(llm_adapter).__name__}")

    if isinstance(res, str):
        return res
    if isinstance(res, Mapping):
        return str(res.get("content") or res.get("text") or res)
    content = getattr(res, "content", None) or getattr(res, "text", None)
    return str(content if content is not None else res)


class TinyTroupeIntegration:
    """Async multi-persona conversation orchestrator wrapping optional Microsoft TinyTroupe."""

    def __init__(
        self,
        llm_adapter: Any | None = None,
        *,
        max_retries: int = 3,
        retry_base_delay: float = 0.05,
        timeout_seconds: float = 300.0,
        require_external: bool = False,
        fallback_on_failure: bool = True,
    ) -> None:
        self.tinytroupe_version = get_tinytroupe_version()
        if require_external and not TINYTROUPE_AVAILABLE:
            raise TinyTroupeUnavailableError(
                f"External TinyTroupe package is required but unavailable "
                f"(tinytroupe_version={self.tinytroupe_version}). "
                "Install optional extra: pip install -e '.[simulation]'."
            )
        if max_retries < 1:
            raise ValueError("max_retries must be >= 1")
        if retry_base_delay < 0.0:
            raise ValueError("retry_base_delay must be >= 0")
        if timeout_seconds <= 0.0:
            raise ValueError("timeout_seconds must be > 0")
        self.llm_adapter = llm_adapter
        self.max_retries = int(max_retries)
        self.retry_base_delay = float(retry_base_delay)
        self.timeout_seconds = float(timeout_seconds)
        self.fallback_on_failure = bool(fallback_on_failure)
        self.last_timed_out = False

    async def create_agent(self, persona: Persona) -> SimulatedPersonaAgent:
        """Build a :class:`SimulatedPersonaAgent`, retrying with a simplified prompt on failure."""
        local_person = LocalTinyPerson(name=persona.name)
        for k, v in persona.demographics.items():
            local_person.define(k, v)
        for k, v in persona.psychographics.items():
            local_person.define(k, v)
        for k, v in persona.behaviors.items():
            local_person.define(k, v)
        if persona.accessibility_needs:
            local_person.define("accessibility_needs", list(persona.accessibility_needs))

        try:
            prompt = _build_persona_prompt(persona, simplified=False)
            simplified = False
        except Exception as exc:
            logger.warning(
                "simulation.persona.init_retry persona=%s tinytroupe_version=%s error=%s",
                persona.id,
                self.tinytroupe_version,
                exc,
            )
            prompt = _build_persona_prompt(persona, simplified=True)
            simplified = True

        return SimulatedPersonaAgent(
            persona=persona,
            system_prompt=prompt,
            local_handle=local_person,
            simplified_init=simplified,
        )

    async def _speak_with_retries(
        self,
        agent: SimulatedPersonaAgent,
        task: str,
        turn_index: int,
        prior_turns: Sequence[Mapping[str, Any]],
        remaining_timeout: float,
    ) -> str | None:
        if agent.unavailable:
            return None

        if self.llm_adapter is None:
            return _deterministic_persona_reply(agent.persona, task, turn_index, prior_turns)

        history_snippet = "\n".join(f"- {t['speaker']}: {t['content']}" for t in prior_turns[-4:])
        user_prompt = f"Scenario task: {task}\n"
        if history_snippet:
            user_prompt += f"Recent discussion:\n{history_snippet}\n"
        user_prompt += f"Turn {turn_index + 1}: Respond authentically in character."

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                coro = _invoke_llm_adapter(self.llm_adapter, agent.system_prompt, user_prompt)
                return await asyncio.wait_for(coro, timeout=max(0.001, remaining_timeout))
            except TimeoutError:
                raise
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "simulation.llm.retry persona=%s turn=%d attempt=%d/%d version=%s error=%s",
                    agent.persona.id,
                    turn_index + 1,
                    attempt,
                    self.max_retries,
                    self.tinytroupe_version,
                    exc,
                )
                if attempt < self.max_retries:
                    delay = self.retry_base_delay * (2.0 ** (attempt - 1))
                    if delay > 0.0:
                        await asyncio.sleep(min(delay, remaining_timeout))

        agent.unavailable = True
        logger.error(
            "simulation.persona.unavailable persona=%s turn=%d error=%s",
            agent.persona.id,
            turn_index + 1,
            last_exc,
        )
        if self.fallback_on_failure:
            return _deterministic_persona_reply(agent.persona, task, turn_index, prior_turns)
        return None

    async def run_conversation(
        self,
        agents: Sequence[SimulatedPersonaAgent],
        task: str,
        max_turns: int = 10,
        *,
        timeout_seconds: float | None = None,
        scenario_id: str = "",
    ) -> list[dict[str, Any]]:
        """Run a multi-turn discussion across ``agents``, returning partial results on timeout."""
        agent_list = list(agents)
        self.last_timed_out = False
        if not agent_list or max_turns < 1:
            return []

        deadline = time.perf_counter() + (
            self.timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        )
        transcript: list[dict[str, Any]] = []
        from product_value_system.orchestrator.trajectory_recorder import get_active_recorder

        recorder = get_active_recorder()

        for turn in range(max_turns):
            agent = agent_list[turn % len(agent_list)]
            remaining = deadline - time.perf_counter()
            if remaining <= 0.0:
                self.last_timed_out = True
                logger.warning(
                    "simulation.conversation.timeout scenario=%s completed_turns=%d/%d",
                    scenario_id,
                    len(transcript),
                    max_turns,
                )
                break

            turn_start = time.perf_counter()
            try:
                reply = await self._speak_with_retries(
                    agent=agent,
                    task=task,
                    turn_index=turn // len(agent_list),
                    prior_turns=transcript,
                    remaining_timeout=remaining,
                )
            except TimeoutError:
                self.last_timed_out = True
                logger.warning(
                    "simulation.conversation.turn_timeout scenario=%s persona=%s turn=%d",
                    scenario_id,
                    agent.persona.id,
                    turn + 1,
                )
                break

            if reply is None:
                continue

            reply_text = reply.strip()
            turn_ms = round((time.perf_counter() - turn_start) * 1000.0, 3)
            turn_num = len(transcript) + 1
            entry: dict[str, Any] = {
                "turn": turn_num,
                "persona_id": agent.persona.id,
                "speaker": agent.persona.name,
                "content": reply_text,
                "fallback_used": agent.unavailable,
                "duration_ms": turn_ms,
            }
            agent.memory.append({"role": "assistant", "content": reply_text})
            transcript.append(entry)

            if recorder is not None:
                obs = f"Simulation scenario '{scenario_id or 'ad_hoc'}' turn {turn_num}"
                recorder.record_step_sync(
                    observation=obs,
                    thought=f"Persona {agent.persona.name} responding to task",
                    action="simulation.persona_turn",
                    action_input={"persona_id": agent.persona.id, "scenario_id": scenario_id},
                    result=reply_text[:200],
                    duration_ms=turn_ms,
                )

        return transcript

    async def extract_feedback(self, conversation: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Extract structured sentiment, rating, concerns, preferences, and suggestions."""
        responses = [str(turn.get("content", "")) for turn in conversation if turn.get("content")]
        speakers = sorted({str(turn.get("speaker", "unknown")) for turn in conversation})
        unavailable = sorted(
            {str(turn.get("persona_id", "")) for turn in conversation if turn.get("fallback_used")}
        )
        pos = 0
        neg = 0
        neu = 0
        preferences: list[str] = []
        concerns: list[str] = []
        suggestions: list[str] = []

        for text in responses:
            low = text.lower()
            p_hits = sum(1 for tok in _POSITIVE_TOKENS if tok in low)
            n_hits = sum(1 for tok in _NEGATIVE_TOKENS if tok in low)
            if p_hits > n_hits:
                pos += 1
                preferences.append(text[:160])
            elif n_hits > p_hits:
                neg += 1
                concerns.append(text[:160])
            else:
                neu += 1
            for match in _SUGGESTION_RE.findall(text):
                cleaned = match.strip()
                if cleaned and cleaned not in suggestions:
                    suggestions.append(cleaned[:180])

        total = len(responses)
        # Map net sentiment ratio [-1, +1] onto [1.0, 5.0] customer rating scale.
        rating = round(3.0 + 2.0 * ((pos - neg) / total), 2) if total > 0 else 0.0
        return {
            "rating": max(1.0, min(5.0, rating)) if total > 0 else 0.0,
            "sentiment_counts": {"positive": pos, "neutral": neu, "negative": neg},
            "preferences": preferences[:10],
            "concerns": concerns[:10],
            "suggestions": suggestions[:10],
            "responses": responses,
            "speakers": speakers,
            "turn_count": total,
            "unavailable_personas": unavailable,
        }


__all__ = [
    "SimulatedPersonaAgent",
    "TinyTroupeIntegration",
    "TinyTroupeUnavailableError",
    "get_tinytroupe_version",
]
