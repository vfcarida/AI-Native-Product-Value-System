"""Synthetic customer persona schema, template library manager, and diversity metrics (W6-01)."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from product_value_system.simulation.tinytroupe_adapter import PersonaDefinition

DEFAULT_PERSONAS_DIR = Path(__file__).resolve().parent / "personas"
MAX_PERSONA_FILE_BYTES = 50 * 1024  # NFR-2.4: < 50 KB per persona template

_REQUIRED_DEMOGRAPHICS = ("age", "gender", "location", "income", "education", "occupation")
_REQUIRED_PSYCHOGRAPHICS = ("values", "goals", "pain_points", "tech_savviness", "risk_tolerance")
_REQUIRED_BEHAVIORS = ("decision_style", "communication_preference", "usage_patterns")

_AGE_RE = re.compile(r"\b(\d{2})\s*-?\s*year", re.IGNORECASE)


class PersonaNotFoundError(KeyError):
    """Raised when a requested persona ID or template does not exist in the library."""


class PersonaValidationError(ValueError):
    """Raised when a persona definition lacks required fields or exceeds storage limits."""


def _age_bucket(age: int) -> str:
    if age <= 25:
        return "18-25"
    if age <= 35:
        return "26-35"
    if age <= 50:
        return "36-50"
    if age <= 65:
        return "51-65"
    return "65+"


def _infer_region(location: str) -> str:
    lower = location.lower()
    if any(
        k in lower
        for k in (
            "us",
            "usa",
            "united states",
            "new york",
            "austin",
            "seattle",
            "chicago",
            "boston",
            "san francisco",
            "denver",
            "miami",
            "atlanta",
        )
    ):
        return "US"
    if any(
        k in lower
        for k in (
            "brazil",
            "sao paulo",
            "rio",
            "bogota",
            "buenos aires",
            "santiago",
            "lima",
            "medellin",
            "montevideo",
            "south america",
        )
    ):
        return "South America"
    if any(
        k in lower
        for k in (
            "uk",
            "london",
            "berlin",
            "paris",
            "madrid",
            "amsterdam",
            "dublin",
            "stockholm",
            "zurich",
            "milan",
            "lisbon",
            "warsaw",
            "europe",
        )
    ):
        return "Europe"
    if any(
        k in lower
        for k in (
            "tokyo",
            "singapore",
            "seoul",
            "bengaluru",
            "mumbai",
            "sydney",
            "taipei",
            "bangkok",
            "manila",
            "jakarta",
            "asia",
        )
    ):
        return "Asia"
    return "Global"


@dataclass
class Persona:
    """Rich synthetic customer persona used by TinyTroupe scenarios and realism validation."""

    id: str
    name: str
    demographics: dict[str, Any]
    psychographics: dict[str, Any]
    behaviors: dict[str, Any]
    background: str
    accessibility_needs: list[str] = field(default_factory=list)

    def validate(self) -> None:
        """Ensure required demographic, psychographic, behavioral, and narrative fields exist."""
        if not self.id or not self.id.strip():
            raise PersonaValidationError("Persona.id must be non-empty")
        if not self.name or not self.name.strip():
            raise PersonaValidationError("Persona.name must be non-empty")
        for key in _REQUIRED_DEMOGRAPHICS:
            if key not in self.demographics or self.demographics[key] in (None, ""):
                raise PersonaValidationError(
                    f"Persona '{self.id}' missing required demographics['{key}']"
                )
        age = self.demographics["age"]
        if not isinstance(age, int) or isinstance(age, bool) or age < 18 or age > 110:
            raise PersonaValidationError(f"Persona '{self.id}' age must be integer in [18, 110]")
        for key in _REQUIRED_PSYCHOGRAPHICS:
            if key not in self.psychographics or self.psychographics[key] in (None, "", []):
                raise PersonaValidationError(
                    f"Persona '{self.id}' missing required psychographics['{key}']"
                )
        for key in _REQUIRED_BEHAVIORS:
            if key not in self.behaviors or self.behaviors[key] in (None, "", []):
                raise PersonaValidationError(
                    f"Persona '{self.id}' missing required behaviors['{key}']"
                )
        if not self.background or len(self.background.strip()) < 40:
            raise PersonaValidationError(
                f"Persona '{self.id}' background narrative must be at least 40 characters"
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize persona to a JSON-compatible dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "demographics": dict(self.demographics),
            "psychographics": dict(self.psychographics),
            "behaviors": dict(self.behaviors),
            "background": self.background,
            "accessibility_needs": list(self.accessibility_needs),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Persona:
        """Construct and validate a :class:`Persona` from serialized JSON data."""
        persona = cls(
            id=str(data["id"]),
            name=str(data["name"]),
            demographics=dict(data.get("demographics") or {}),
            psychographics=dict(data.get("psychographics") or {}),
            behaviors=dict(data.get("behaviors") or {}),
            background=str(data.get("background", "")),
            accessibility_needs=[str(x) for x in (data.get("accessibility_needs") or ())],
        )
        persona.validate()
        return persona

    def to_persona_definition(self) -> PersonaDefinition:
        """Convert to EVO-009 :class:`PersonaDefinition` for ``TinyTroupeAdapter`` interop."""
        tech = str(self.psychographics.get("tech_savviness", "intermediate")).lower()
        risk = str(self.psychographics.get("risk_tolerance", "moderate")).lower()
        adoption = (
            "early" if tech == "expert" else "late_majority" if tech == "novice" else "mainstream"
        )
        openness = (
            "high" if risk == "aggressive" else ("low" if risk == "conservative" else "medium")
        )
        return PersonaDefinition(
            name=self.name,
            demographics=dict(self.demographics),
            personality={"openness": openness, "conscientiousness": "medium"},
            behaviors={
                "technology_adoption": adoption,
                "pain_points": list(self.psychographics.get("pain_points", [])),
                **dict(self.behaviors),
            },
            context_awareness={
                "background": self.background,
                "values": self.psychographics.get("values", []),
            },
            accessibility_needs=list(self.accessibility_needs) or None,
        )


def _extract_from_description(description: str) -> dict[str, Any]:
    lower = description.lower()
    age_match = _AGE_RE.search(description)
    age = int(age_match.group(1)) if age_match else 34
    age = max(18, min(95, age))

    if any(k in lower for k in ("low income", "student", "budget-conscious", "entry-level")):
        income = "low"
    elif any(
        k in lower
        for k in ("high income", "executive", "wealthy", "affluent", "investor", "director", "vp")
    ):
        income = "high"
    else:
        income = "middle"

    if any(
        k in lower
        for k in ("low tech", "novice", "non-technical", "beginner", "struggles with tech")
    ):
        tech = "novice"
    elif any(
        k in lower
        for k in ("expert", "engineer", "developer", "tech-savvy", "power user", "architect")
    ):
        tech = "expert"
    else:
        tech = "intermediate"

    if any(k in lower for k in ("conservative", "cautious", "risk-averse", "skeptical")):
        risk = "conservative"
    elif any(k in lower for k in ("aggressive", "early adopter", "adventurous", "experimental")):
        risk = "aggressive"
    else:
        risk = "moderate"

    if any(k in lower for k in ("analytical", "data-driven", "methodical")):
        style = "analytical"
    elif any(k in lower for k in ("collaborative", "team", "consensus")):
        style = "collaborative"
    elif any(k in lower for k in ("impulsive", "spontaneous", "fast")):
        style = "impulsive"
    else:
        style = "intuitive"

    if "non-binary" in lower or "nonbinary" in lower:
        gender = "non-binary"
    elif any(k in lower for k in ("woman", "female", "mother", "she ")):
        gender = "female"
    elif any(k in lower for k in ("man ", "male", "father", "he ")):
        gender = "male"
    else:
        gender = "non-binary"

    occupation = "Product Stakeholder"
    for candidate in (
        "investor",
        "engineer",
        "teacher",
        "nurse",
        "founder",
        "designer",
        "analyst",
        "manager",
        "student",
        "retiree",
    ):
        if candidate in lower:
            occupation = candidate.title()
            break

    accessibility: list[str] = []
    if "screen reader" in lower or "blind" in lower:
        accessibility.append("Screen reader navigation")
    if "low vision" in lower or "large font" in lower:
        accessibility.append("High-contrast and large typography")
    if "keyboard" in lower or "motor" in lower:
        accessibility.append("Full keyboard-only operation")

    return {
        "age": age,
        "gender": gender,
        "location": "Austin, US",
        "region": "US",
        "income": income,
        "education": "Bachelor's degree",
        "occupation": occupation,
        "tech_savviness": tech,
        "risk_tolerance": risk,
        "decision_style": style,
        "accessibility_needs": accessibility,
    }


def _persona_feature_set(persona: Persona) -> set[str]:
    demo = persona.demographics
    psy = persona.psychographics
    beh = persona.behaviors
    region = str(demo.get("region") or _infer_region(str(demo.get("location", ""))))
    feats = {
        f"age:{_age_bucket(int(demo['age']))}",
        f"gender:{str(demo['gender']).lower()}",
        f"region:{region.lower()}",
        f"income:{str(demo['income']).lower()}",
        f"edu:{str(demo['education']).lower()}",
        f"occ:{str(demo['occupation']).lower()}",
        f"tech:{str(psy['tech_savviness']).lower()}",
        f"risk:{str(psy['risk_tolerance']).lower()}",
        f"style:{str(beh['decision_style']).lower()}",
        f"comm:{str(beh['communication_preference']).lower()}",
    }
    for v in psy.get("values", ()):
        feats.add(f"val:{str(v).lower()}")
    for p in psy.get("pain_points", ()):
        feats.add(f"pain:{str(p).lower()}")
    return feats


class PersonaManager:
    """Manages synthetic customer persona creation, persistence, filtering, and diversity."""

    def __init__(self, library_path: Path | str | None = None) -> None:
        self.library_path = Path(library_path) if library_path is not None else DEFAULT_PERSONAS_DIR

    def _resolve_persona_file(self, identifier: str) -> Path | None:
        if not self.library_path.is_dir():
            return None
        direct = self.library_path / (
            identifier if identifier.endswith(".json") else f"{identifier}.json"
        )
        if direct.is_file():
            return direct
        norm = identifier.strip().lower()
        for path in sorted(self.library_path.glob("*.json")):
            if path.stem.lower() == norm:
                return path
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if (
                    str(raw.get("id", "")).lower() == norm
                    or str(raw.get("name", "")).lower() == norm
                ):
                    return path
            except (OSError, json.JSONDecodeError):
                continue
        return None

    async def load_persona(self, persona_id: str) -> Persona:
        """Load a validated :class:`Persona` by ID, file stem, or name."""
        path = self._resolve_persona_file(persona_id)
        if path is None:
            raise PersonaNotFoundError(f"Persona '{persona_id}' not found in {self.library_path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Persona.from_dict(raw)

    async def save_persona(self, persona: Persona, *, overwrite: bool = True) -> Path:
        """Validate and persist ``persona`` as compact JSON (< 50 KB per NFR-2.4)."""
        persona.validate()
        encoded = json.dumps(persona.to_dict(), indent=2, sort_keys=True)
        if len(encoded.encode("utf-8")) >= MAX_PERSONA_FILE_BYTES:
            raise PersonaValidationError(
                f"Persona '{persona.id}' exceeds 50KB storage budget ({len(encoded)} bytes)"
            )
        self.library_path.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "_", persona.id).strip("_") or "persona"
        target = self.library_path / f"{safe_id}.json"
        if target.exists() and not overwrite:
            raise FileExistsError(f"Persona file already exists: {target}")
        target.write_text(encoded + "\n", encoding="utf-8")
        return target

    async def create_persona(
        self,
        template_name: str | None = None,
        description: str | None = None,
        **demographics: Any,
    ) -> Persona:
        """Instantiate a persona from an existing library template or free-text description."""
        if template_name is not None:
            base = await self.load_persona(template_name)
            data = base.to_dict()
        elif description is not None and description.strip():
            inferred = _extract_from_description(description)
            pid = f"custom_{uuid4().hex[:8]}"
            data = {
                "id": pid,
                "name": str(demographics.pop("name", f"Synthetic {inferred['occupation']}")),
                "demographics": {
                    "age": inferred["age"],
                    "gender": inferred["gender"],
                    "location": inferred["location"],
                    "region": inferred["region"],
                    "income": inferred["income"],
                    "education": inferred["education"],
                    "occupation": inferred["occupation"],
                },
                "psychographics": {
                    "values": ["clarity", "reliability", "practical value"],
                    "goals": ["accomplish daily tasks efficiently without surprises"],
                    "pain_points": ["confusing interfaces", "unclear pricing"],
                    "tech_savviness": inferred["tech_savviness"],
                    "risk_tolerance": inferred["risk_tolerance"],
                },
                "behaviors": {
                    "decision_style": inferred["decision_style"],
                    "communication_preference": "concise and concrete",
                    "usage_patterns": ["regular weekday evaluation"],
                },
                "background": (
                    f"{description.strip()}. They evaluate new software products carefully "
                    f"through the lens of a {inferred['age']}-year-old "
                    f"{inferred['occupation'].lower()} with {inferred['tech_savviness']} "
                    f"technical fluency and {inferred['risk_tolerance']} risk tolerance."
                ),
                "accessibility_needs": inferred["accessibility_needs"],
            }
        else:
            raise PersonaValidationError("Provide either 'template_name' or 'description'")

        # Apply optional keyword overrides across demographics / psychographics / behaviors.
        for key, val in demographics.items():
            if key in {"id", "name", "background", "accessibility_needs"}:
                data[key] = val
            elif key in _REQUIRED_PSYCHOGRAPHICS:
                data["psychographics"][key] = val
            elif key in _REQUIRED_BEHAVIORS:
                data["behaviors"][key] = val
            else:
                data["demographics"][key] = val
                if key == "location" and "region" not in demographics:
                    data["demographics"]["region"] = _infer_region(str(val))

        return Persona.from_dict(data)

    async def list_personas(
        self,
        filters: Mapping[str, Any] | None = None,
    ) -> list[Persona]:
        """List all validated personas from ``library_path`` matching optional ``filters``."""
        if not self.library_path.is_dir():
            return []
        personas: list[Persona] = []
        for path in sorted(self.library_path.glob("*.json")):
            raw = json.loads(path.read_text(encoding="utf-8"))
            persona = Persona.from_dict(raw)
            if filters and not self._matches_filters(persona, filters):
                continue
            personas.append(persona)
        return personas

    def _matches_filters(self, persona: Persona, filters: Mapping[str, Any]) -> bool:
        demo = persona.demographics
        psy = persona.psychographics
        beh = persona.behaviors
        for key, expected in filters.items():
            if key == "age_range":
                lo, hi = expected
                if not (int(lo) <= int(demo["age"]) <= int(hi)):
                    return False
                continue
            if key == "has_accessibility_needs":
                if bool(persona.accessibility_needs) != bool(expected):
                    return False
                continue
            if key == "region":
                actual = str(
                    demo.get("region") or _infer_region(str(demo.get("location", "")))
                ).lower()
            elif key in demo:
                actual = str(demo[key]).lower()
            elif key in psy:
                actual = str(psy[key]).lower()
            elif key in beh:
                actual = str(beh[key]).lower()
            else:
                return False

            if isinstance(expected, Collection) and not isinstance(expected, (str, bytes)):
                allowed = {str(v).lower() for v in expected}
                if actual not in allowed:
                    return False
            elif actual != str(expected).lower():
                return False
        return True

    def compute_diversity_metrics(self, personas: Sequence[Persona]) -> dict[str, Any]:
        """Compute coverage counts, joint Shannon demographic entropy, and max similarity."""
        items = list(personas)
        if not items:
            return {
                "count": 0,
                "age_range": 0,
                "age_groups_covered": 0,
                "income_diversity": 0,
                "tech_diversity": 0,
                "gender_diversity": 0,
                "region_diversity": 0,
                "entropy": 0.0,
                "max_pairwise_similarity": 0.0,
                "income_distribution": {},
                "tech_distribution": {},
                "age_distribution": {},
                "region_distribution": {},
            }

        ages = [int(p.demographics["age"]) for p in items]
        age_buckets = Counter(_age_bucket(a) for a in ages)
        incomes = Counter(str(p.demographics["income"]).lower() for p in items)
        techs = Counter(str(p.psychographics["tech_savviness"]).lower() for p in items)
        genders = Counter(str(p.demographics["gender"]).lower() for p in items)
        regions = Counter(
            str(
                p.demographics.get("region")
                or _infer_region(str(p.demographics.get("location", "")))
            )
            for p in items
        )
        joint_cells = Counter(
            (
                _age_bucket(int(p.demographics["age"])),
                str(p.demographics["income"]).lower(),
                str(p.psychographics["tech_savviness"]).lower(),
                str(
                    p.demographics.get("region")
                    or _infer_region(str(p.demographics.get("location", "")))
                ),
            )
            for p in items
        )
        n = float(len(items))
        entropy = -sum((cnt / n) * math.log2(cnt / n) for cnt in joint_cells.values() if cnt > 0)

        feature_sets = [_persona_feature_set(p) for p in items]
        max_sim = 0.0
        for i in range(len(feature_sets)):
            fi = feature_sets[i]
            for j in range(i + 1, len(feature_sets)):
                fj = feature_sets[j]
                union = len(fi | fj)
                if union > 0:
                    sim = len(fi & fj) / union
                    if sim > max_sim:
                        max_sim = sim

        return {
            "count": len(items),
            "age_range": max(ages) - min(ages),
            "age_groups_covered": len(age_buckets),
            "income_diversity": len(incomes),
            "tech_diversity": len(techs),
            "gender_diversity": len(genders),
            "region_diversity": len(regions),
            "entropy": round(entropy, 4),
            "max_pairwise_similarity": round(max_sim, 4),
            "income_distribution": {k: round(v / n, 4) for k, v in sorted(incomes.items())},
            "tech_distribution": {k: round(v / n, 4) for k, v in sorted(techs.items())},
            "age_distribution": dict(sorted(age_buckets.items())),
            "region_distribution": dict(sorted(regions.items())),
        }


__all__ = [
    "DEFAULT_PERSONAS_DIR",
    "MAX_PERSONA_FILE_BYTES",
    "Persona",
    "PersonaManager",
    "PersonaNotFoundError",
    "PersonaValidationError",
]
