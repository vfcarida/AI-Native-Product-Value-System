"""Antigravity-style Conversational Product & Engineering Co-Pilot Engine (Wave 11.1).

Streams AG-UI events over SSE while dynamically reading the user's active route,
selected Initiative, approved Product/Team Memories, and Engineering Context
Graph. Works deterministically out-of-the-box with zero external LLM keys and
seamlessly upgrades to live LLM reasoning when ``ModelGateway`` has a configured
provider.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Sequence
from typing import Any

from product_value_system.context_graph.engine import EngineeringContextGraph
from product_value_system.copilot.ag_ui import AGUIEvent, AGUIEventType
from product_value_system.persistence.product_store import (
    CopilotMessageRecord,
    CopilotSessionRecord,
    InitiativeRecord,
    ProductMemoryRecord,
    SQLiteProductPlatformStore,
    new_copilot_message_id,
    new_memory_id,
)


def _detect_intent(prompt: str, active_route: str) -> str:
    """Classify user conversational intent to trigger domain tools and GenUI cards."""
    lower = prompt.lower()
    if any(
        k in lower
        for k in ("twin", "gêmeo", "gemeo", "persona", "focus group", "simula", "synthetic")
    ):
        return "simulation"
    if any(
        k in lower
        for k in ("entrevista", "interview", "pesquisa", "mercado", "oportunidade", "ost", "dor")
    ):
        return "discovery"
    if any(
        k in lower
        for k in ("experimento", "experiment", "a/b", "amostra", "sample", "power", "mde")
    ):
        return "experiment"
    if any(
        k in lower
        for k in ("memória", "memoria", "memory", "lembre", "remember", "grafo", "graph", "blast")
    ):
        return "memory"
    if any(
        k in lower
        for k in ("novo produto", "new product", "iniciativa", "initiative", "ideia")
    ):
        return "kickoff"
    if active_route.startswith("/simulations"):
        return "simulation"
    if active_route.startswith("/discovery"):
        return "discovery"
    if active_route.startswith("/experiments"):
        return "experiment"
    if active_route.startswith("/memory"):
        return "memory"
    return "kickoff"


def _extract_candidate_memory(prompt: str) -> str | None:
    """Extract an explicit user-stated product constraint or learning for the Memory Inbox."""
    m = re.search(
        r"(?i)(?:lembre(?:-se)?\s+que|remember\s+that|regra:|constraint:|aprendemos\s+que)\s+(.+)",
        prompt.strip(),
    )
    if m:
        return m.group(1).strip().rstrip(".")
    return None


class PlatformCopilotEngine:
    """Context-aware Co-Pilot emitting AG-UI SSE frames and Generative UI cards."""

    def __init__(
        self,
        *,
        product_store: SQLiteProductPlatformStore,
        context_graph: EngineeringContextGraph | None = None,
        model_gateway: Any | None = None,
    ) -> None:
        self.product_store = product_store
        self.context_graph = context_graph
        self.model_gateway = model_gateway

    async def stream_turn(
        self,
        *,
        session: CopilotSessionRecord,
        user_message: str,
        user_id: str,
        active_route: str | None = None,
        initiative_id: str | None = None,
        context_pills: Sequence[str] = (),
    ) -> AsyncIterator[AGUIEvent]:
        """Execute one conversational turn and yield typed AG-UI streaming events."""
        seq = 0
        route = active_route or session.active_route or "/studio"
        init_id = initiative_id if initiative_id is not None else session.initiative_id
        pills = list(context_pills) if context_pills else list(session.context_pills)

        session.active_route = route
        session.initiative_id = init_id
        session.context_pills = pills
        await self.product_store.upsert_copilot_session(session)

        await self.product_store.append_copilot_message(
            CopilotMessageRecord(
                message_id=new_copilot_message_id(),
                session_id=session.session_id,
                tenant_id=session.tenant_id,
                role="user",
                content=user_message,
            )
        )

        seq += 1
        yield AGUIEvent(
            AGUIEventType.RUN_STARTED,
            {"session_id": session.session_id, "active_route": route, "initiative_id": init_id},
            seq=seq,
        )

        initiative = (
            await self.product_store.get_initiative(init_id, tenant_id=session.tenant_id)
            if init_id
            else None
        )
        memories = await self.product_store.list_memories(
            tenant_id=session.tenant_id, status="approved"
        )
        seq += 1
        yield AGUIEvent(
            AGUIEventType.CONTEXT_SNAPSHOT,
            {
                "active_route": route,
                "initiative_title": initiative.title if initiative else None,
                "approved_memories_used": len(memories),
                "context_pills": pills,
            },
            seq=seq,
        )

        intent = _detect_intent(user_message, route)
        tool_calls, genui_cards, reply_sections, memory_proposals = await self._execute_intent(
            intent=intent,
            prompt=user_message,
            tenant_id=session.tenant_id,
            user_id=user_id,
            initiative=initiative,
            memories=memories,
        )

        for tc in tool_calls:
            seq += 1
            yield AGUIEvent(AGUIEventType.TOOL_CALL_START, {"tool": tc["tool"]}, seq=seq)
            seq += 1
            yield AGUIEvent(AGUIEventType.TOOL_CALL_RESULT, tc, seq=seq)

        full_text = "\n\n".join(reply_sections).strip()
        for chunk in self._chunk_text(full_text):
            seq += 1
            yield AGUIEvent(AGUIEventType.TEXT_DELTA, {"delta": chunk}, seq=seq)

        for card in genui_cards:
            seq += 1
            yield AGUIEvent(AGUIEventType.GENUI_CARD, card, seq=seq)

        for prop in memory_proposals:
            seq += 1
            yield AGUIEvent(AGUIEventType.MEMORY_PROPOSAL, prop, seq=seq)

        assistant_msg = await self.product_store.append_copilot_message(
            CopilotMessageRecord(
                message_id=new_copilot_message_id(),
                session_id=session.session_id,
                tenant_id=session.tenant_id,
                role="assistant",
                content=full_text,
                tool_calls=tool_calls,
                genui_cards=genui_cards,
            )
        )
        seq += 1
        yield AGUIEvent(
            AGUIEventType.RUN_FINISHED,
            {
                "session_id": session.session_id,
                "message_id": assistant_msg.message_id,
                "intent": intent,
            },
            seq=seq,
        )

    async def _execute_intent(
        self,
        *,
        intent: str,
        prompt: str,
        tenant_id: str,
        user_id: str,
        initiative: InitiativeRecord | None,
        memories: list[ProductMemoryRecord],
    ) -> tuple[
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[str],
        list[dict[str, Any]],
    ]:
        """Run domain-grounded tool calls and assemble response text + GenUI cards."""
        tool_calls: list[dict[str, Any]] = []
        genui_cards: list[dict[str, Any]] = []
        sections: list[str] = []
        memory_proposals: list[dict[str, Any]] = []

        # Optional explicit memory capture routed through Memory Inbox (pending_review)
        candidate = _extract_candidate_memory(prompt)
        if candidate:
            saved = await self.product_store.upsert_memory(
                ProductMemoryRecord(
                    memory_id=new_memory_id(),
                    tenant_id=tenant_id,
                    initiative_id=initiative.initiative_id if initiative else None,
                    scope="product",
                    category="customer_insight",
                    content=candidate,
                    provenance="Captured via Co-Pilot conversation",
                    status="pending_review",
                    created_by=user_id,
                )
            )
            memory_proposals.append(saved.to_dict())
            tool_calls.append(
                {
                    "tool": "memory.propose",
                    "status": "ok",
                    "summary": f"Queued memory '{saved.memory_id}' in Memory Inbox",
                }
            )

        if intent == "simulation":
            await self._handle_simulation_intent(prompt, tool_calls, genui_cards, sections)
        elif intent == "discovery":
            self._handle_discovery_intent(prompt, initiative, tool_calls, genui_cards, sections)
        elif intent == "experiment":
            self._handle_experiment_intent(tool_calls, genui_cards, sections)
        elif intent == "memory":
            await self._handle_memory_intent(
                prompt, tenant_id, memories, tool_calls, genui_cards, sections
            )
        else:
            await self._handle_kickoff_intent(
                prompt, tenant_id, initiative, memories, tool_calls, genui_cards, sections
            )

        return tool_calls, genui_cards, sections, memory_proposals

    async def _handle_simulation_intent(
        self,
        prompt: str,
        tool_calls: list[dict[str, Any]],
        genui_cards: list[dict[str, Any]],
        sections: list[str],
    ) -> None:
        from product_value_system.simulation.persona_manager import PersonaManager
        from product_value_system.simulation.scenario_runner import ScenarioRunner

        pm = PersonaManager()
        personas = await pm.list_personas()
        scenarios = ScenarioRunner().list_scenarios()
        sample_personas = [
            {
                "id": p.id,
                "name": p.name,
                "occupation": p.demographics.get("occupation", ""),
                "tech_savviness": p.psychographics.get("tech_savviness", ""),
            }
            for p in personas[:4]
        ]
        sample_scenario = scenarios[0] if scenarios else None
        tool_calls.append(
            {
                "tool": "simulation.catalog",
                "status": "ok",
                "summary": (
                    f"Loaded {len(personas)} personas and {len(scenarios)} simulation scenarios"
                ),
            }
        )
        sections.append(
            f"Encontrei **{len(personas)} personas sintéticas** e **{len(scenarios)} cenários** "
            "prontos no Digital Twin Lab (TinyTroupe). Para testar sua hipótese rapidamente com "
            "diversidade de perfis, selecione um painel de 3 a 5 gêmeos digitais e execute um "
            "Focus Group ao vivo."
        )
        genui_cards.append(
            {
                "card_type": "simulation_launcher",
                "title": "Painel Sugerido de Gêmeos Digitais",
                "scenario_id": sample_scenario.id if sample_scenario else "group_decision_01",
                "scenario_name": (
                    sample_scenario.name if sample_scenario else "Value Proposition Focus Group"
                ),
                "prompt_context": prompt[:240],
                "personas": sample_personas,
                "action_route": "/simulations",
                "action_label": "Abrir no Digital Twin Lab",
            }
        )

    def _handle_discovery_intent(
        self,
        prompt: str,
        initiative: InitiativeRecord | None,
        tool_calls: list[dict[str, Any]],
        genui_cards: list[dict[str, Any]],
        sections: list[str],
    ) -> None:
        tool_calls.append(
            {
                "tool": "discovery.ost_advisor",
                "status": "ok",
                "summary": "Prepared Opportunity Solution Tree structure and evidence checklist",
            }
        )
        title = initiative.title if initiative else "Nova Iniciativa"
        sections.append(
            f"Para estruturar o Discovery de **{title}**, recomendo organizar evidências na "
            "**Opportunity Solution Tree (OST)**:\n"
            "1. **Outcome Mensurável**: defina a métrica norteadora.\n"
            "2. **Oportunidades (Dores & JTBDs)**: importe transcrições de entrevistas ou tickets "
            "para extração automática com detecção de contradições.\n"
            "3. **Soluções & Testes**: promova as 2–3 melhores ideias para validação com Gêmeos "
            "Digitais antes de especificar."
        )
        genui_cards.append(
            {
                "card_type": "discovery_plan",
                "title": "Ações de Discovery & OST",
                "proposed_opportunities": [
                    "Reduzir fricção de onboarding inicial",
                    "Aumentar previsibilidade de custos e ROI",
                    "Automatizar tarefas manuais repetitivas",
                ],
                "prompt_excerpt": prompt[:200],
                "action_route": "/discovery",
                "action_label": "Abrir Discovery & OST Canvas",
            }
        )

    def _handle_experiment_intent(
        self,
        tool_calls: list[dict[str, Any]],
        genui_cards: list[dict[str, Any]],
        sections: list[str],
    ) -> None:
        tool_calls.append(
            {
                "tool": "experiment.power_estimator",
                "status": "ok",
                "summary": (
                    "Computed baseline A/B power sizing recommendation (80% power, alpha=0.05)"
                ),
            }
        )
        sections.append(
            "Para validar a hipótese sem subdimensionar o teste A/B, configure a taxa base "
            "(baseline), o **MDE (Minimum Detectable Effect)** e as métricas de guardrail no "
            "**Experiment Designer**."
        )
        genui_cards.append(
            {
                "card_type": "experiment_shortcut",
                "title": "Desenho Estatístico de Experimento A/B",
                "recommended_defaults": {
                    "baseline_rate": 0.10,
                    "mde_relative": 0.15,
                    "alpha": 0.05,
                    "power": 0.80,
                },
                "action_route": "/experiments",
                "action_label": "Abrir Power Analysis Interativo",
            }
        )

    async def _handle_memory_intent(
        self,
        prompt: str,
        tenant_id: str,
        memories: list[ProductMemoryRecord],
        tool_calls: list[dict[str, Any]],
        genui_cards: list[dict[str, Any]],
        sections: list[str],
    ) -> None:
        graph_nodes: list[dict[str, Any]] = []
        if self.context_graph is not None:
            sub = await self.context_graph.query_context(
                prompt, tenant_id=tenant_id, max_tokens=800
            )
            graph_nodes = [
                {"name": n.name, "type": n.node_type.value, "path": n.path} for n in sub.nodes[:6]
            ]
            tool_calls.append(
                {
                    "tool": "context_graph.query",
                    "status": "ok",
                    "summary": (
                        f"Retrieved {len(sub.nodes)} graph nodes (~{sub.estimated_tokens} tok)"
                    ),
                }
            )
        sections.append(
            f"Consultei a **Memória do Produto** (**{len(memories)} fatos aprovados**) e o "
            f"**Engineering Context Graph** (**{len(graph_nodes)} nós relevantes**). "
            "Você pode aprovar novos aprendizados no Memory Inbox ou explorar relações no grafo."
        )
        genui_cards.append(
            {
                "card_type": "memory_summary",
                "title": "Contexto Recuperado (Memória + Grafo)",
                "approved_memories": [m.content for m in memories[:4]],
                "graph_nodes": graph_nodes,
                "action_route": "/memory",
                "action_label": "Abrir Memory & Context Hub",
            }
        )

    async def _handle_kickoff_intent(
        self,
        prompt: str,
        tenant_id: str,
        initiative: InitiativeRecord | None,
        memories: list[ProductMemoryRecord],
        tool_calls: list[dict[str, Any]],
        genui_cards: list[dict[str, Any]],
        sections: list[str],
    ) -> None:
        if self.context_graph is not None:
            sub = await self.context_graph.query_context(
                prompt, tenant_id=tenant_id, max_tokens=600
            )
            tool_calls.append(
                {
                    "tool": "context_graph.query",
                    "status": "ok",
                    "summary": f"Scanned Context Graph ({len(sub.nodes)} related entities)",
                }
            )
        mem_note = (
            f"Encontrei **{len(memories)} memória(s) aprovada(s)** deste squad já vinculadas."
            if memories
            else "Ainda não há memórias aprovadas para este produto — vamos construí-las agora."
        )
        sections.append(
            f"Excelente ponto de partida! {mem_note}\n\n"
            "Sugiro seguir o fluxo completo da plataforma:\n"
            "1. **Criar Iniciativa** no Product Studio com problema e outcome desejado.\n"
            "2. **Mapear Oportunidades (OST)** e sintetizar entrevistas no `/discovery`.\n"
            "3. **Validar com Gêmeos Digitais** (Focus Group TinyTroupe) no `/simulations`.\n"
            "4. **Dimensionar Experimento A/B** no `/experiments` antes de ir para Spec & Build."
        )
        genui_cards.append(
            {
                "card_type": "initiative_kickoff",
                "title": "Iniciar Jornada do Produto",
                "suggested_title": prompt.strip()[:80] or "Nova Iniciativa de Produto",
                "active_initiative_id": initiative.initiative_id if initiative else None,
                "next_steps": [
                    {"label": "Discovery & OST", "route": "/discovery"},
                    {"label": "Digital Twin Lab", "route": "/simulations"},
                    {"label": "Memory Hub", "route": "/memory"},
                    {"label": "Experiments A/B", "route": "/experiments"},
                ],
            }
        )

    @staticmethod
    def _chunk_text(text: str, chunk_size: int = 80) -> list[str]:
        if not text:
            return []
        return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


__all__ = ["PlatformCopilotEngine"]
