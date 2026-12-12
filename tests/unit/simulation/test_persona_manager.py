"""Unit tests for Persona, PersonaManager, 50-persona library diversity, and validation (W6-01)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from product_value_system.simulation.persona_manager import (
    DEFAULT_PERSONAS_DIR,
    MAX_PERSONA_FILE_BYTES,
    Persona,
    PersonaManager,
    PersonaNotFoundError,
    PersonaValidationError,
)


def _sample_persona(pid: str = "sample_user", **overrides: Any) -> Persona:
    data: dict[str, Any] = {
        "id": pid,
        "name": "Sample Persona",
        "demographics": {
            "age": 34,
            "gender": "female",
            "location": "Austin, US",
            "region": "US",
            "income": "middle",
            "education": "Bachelor's degree",
            "occupation": "Product Analyst",
        },
        "psychographics": {
            "values": ["clarity", "reliability"],
            "goals": ["save weekly reporting time"],
            "pain_points": ["slow exports"],
            "tech_savviness": "intermediate",
            "risk_tolerance": "moderate",
        },
        "behaviors": {
            "decision_style": "analytical",
            "communication_preference": "concise summaries",
            "usage_patterns": ["daily desktop dashboard"],
        },
        "background": (
            "Sample Persona is a 34-year-old product analyst in Austin who evaluates tools "
            "carefully based on clear value, reliable exports, and predictable pricing."
        ),
        "accessibility_needs": [],
    }
    data.update(overrides)
    return Persona.from_dict(data)


class TestPersonaValidationAndSerialization:
    def test_valid_persona_roundtrip(self) -> None:
        persona = _sample_persona()
        rebuilt = Persona.from_dict(persona.to_dict())
        assert rebuilt == persona

    @pytest.mark.parametrize(
        "field_name,bad_value",
        [
            ("id", "   "),
            ("name", ""),
            ("background", "Too short"),
        ],
    )
    def test_validate_rejects_empty_core_fields(self, field_name: str, bad_value: str) -> None:
        persona = _sample_persona()
        setattr(persona, field_name, bad_value)
        with pytest.raises(PersonaValidationError):
            persona.validate()

    @pytest.mark.parametrize("bad_age", [17, 111, True, "30"])
    def test_validate_rejects_invalid_age(self, bad_age: Any) -> None:
        persona = _sample_persona()
        persona.demographics["age"] = bad_age
        with pytest.raises(PersonaValidationError):
            persona.validate()

    def test_validate_rejects_missing_demographic_field(self) -> None:
        persona = _sample_persona()
        del persona.demographics["occupation"]
        with pytest.raises(PersonaValidationError, match="occupation"):
            persona.validate()

    def test_validate_rejects_missing_psychographic_field(self) -> None:
        persona = _sample_persona()
        persona.psychographics["values"] = []
        with pytest.raises(PersonaValidationError, match="values"):
            persona.validate()

    def test_validate_rejects_missing_behavior_field(self) -> None:
        persona = _sample_persona()
        persona.behaviors["decision_style"] = ""
        with pytest.raises(PersonaValidationError, match="decision_style"):
            persona.validate()

    @pytest.mark.parametrize(
        "tech,risk,expected_adoption,expected_openness",
        [
            ("expert", "aggressive", "early", "high"),
            ("intermediate", "moderate", "mainstream", "medium"),
            ("novice", "conservative", "late_majority", "low"),
        ],
    )
    def test_to_persona_definition_bridge(
        self,
        tech: str,
        risk: str,
        expected_adoption: str,
        expected_openness: str,
    ) -> None:
        persona = _sample_persona()
        persona.psychographics["tech_savviness"] = tech
        persona.psychographics["risk_tolerance"] = risk
        persona.accessibility_needs = ["Screen reader navigation"]
        pdef = persona.to_persona_definition()
        assert pdef.name == persona.name
        assert pdef.behaviors["technology_adoption"] == expected_adoption
        assert pdef.personality["openness"] == expected_openness
        assert pdef.accessibility_needs == ["Screen reader navigation"]


class TestPersonaManagerOperations:
    @pytest.mark.asyncio
    async def test_create_persona_from_template(self) -> None:
        manager = PersonaManager()
        persona = await manager.create_persona(template_name="tech_savvy_millennial")
        assert persona.id == "tech_savvy_millennial"
        assert persona.demographics["age"] == 29
        assert persona.psychographics["tech_savviness"] == "expert"
        assert len(persona.background) > 100

    @pytest.mark.asyncio
    async def test_create_persona_from_template_with_overrides(self) -> None:
        manager = PersonaManager()
        persona = await manager.create_persona(
            template_name="tech_savvy_millennial",
            age=35,
            location="Berlin, Germany",
            risk_tolerance="conservative",
            decision_style="collaborative",
            name="Updated Alex",
        )
        assert persona.name == "Updated Alex"
        assert persona.demographics["age"] == 35
        assert persona.demographics["region"] == "Europe"
        assert persona.psychographics["risk_tolerance"] == "conservative"
        assert persona.behaviors["decision_style"] == "collaborative"

    @pytest.mark.asyncio
    async def test_create_persona_from_description(self) -> None:
        manager = PersonaManager()
        persona = await manager.create_persona(
            description=(
                "45-year-old conservative investor woman with low tech savviness "
                "who is analytical and uses a screen reader with keyboard navigation"
            )
        )
        assert persona.demographics["age"] == 45
        assert persona.demographics["gender"] == "female"
        assert persona.demographics["income"] == "high"
        assert persona.demographics["occupation"] == "Investor"
        assert persona.psychographics["tech_savviness"] == "novice"
        assert persona.psychographics["risk_tolerance"] == "conservative"
        assert persona.behaviors["decision_style"] == "analytical"
        assert "Screen reader navigation" in persona.accessibility_needs
        assert "Full keyboard-only operation" in persona.accessibility_needs

    @pytest.mark.asyncio
    async def test_create_persona_from_description_student_early_adopter(self) -> None:
        manager = PersonaManager()
        persona = await manager.create_persona(
            description=(
                "21-year-old non-binary budget-conscious student developer, "
                "early adopter, spontaneous, needs low vision large font"
            )
        )
        assert persona.demographics["age"] == 21
        assert persona.demographics["gender"] == "non-binary"
        assert persona.demographics["income"] == "low"
        assert persona.psychographics["tech_savviness"] == "expert"
        assert persona.psychographics["risk_tolerance"] == "aggressive"
        assert "High-contrast and large typography" in persona.accessibility_needs

    @pytest.mark.asyncio
    async def test_create_persona_requires_template_or_description(self) -> None:
        manager = PersonaManager()
        with pytest.raises(PersonaValidationError):
            await manager.create_persona()

    @pytest.mark.asyncio
    async def test_save_and_load_roundtrip_and_overwrite_guard(self, tmp_path: Path) -> None:
        manager = PersonaManager(library_path=tmp_path)
        persona = _sample_persona("roundtrip_user")
        saved = await manager.save_persona(persona)
        assert saved.is_file()
        assert saved.stat().st_size < MAX_PERSONA_FILE_BYTES

        loaded = await manager.load_persona("roundtrip_user")
        assert loaded.id == "roundtrip_user"
        loaded_by_name = await manager.load_persona("Sample Persona")
        assert loaded_by_name.id == "roundtrip_user"

        with pytest.raises(FileExistsError):
            await manager.save_persona(persona, overwrite=False)

    @pytest.mark.asyncio
    async def test_save_persona_rejects_oversized_file(self, tmp_path: Path) -> None:
        manager = PersonaManager(library_path=tmp_path)
        persona = _sample_persona("huge_user", background="x" * (MAX_PERSONA_FILE_BYTES + 500))
        with pytest.raises(PersonaValidationError, match="50KB"):
            await manager.save_persona(persona)

    @pytest.mark.asyncio
    async def test_load_missing_persona_raises_not_found(self, tmp_path: Path) -> None:
        manager = PersonaManager(library_path=tmp_path)
        with pytest.raises(PersonaNotFoundError):
            await manager.load_persona("does_not_exist")

    @pytest.mark.asyncio
    async def test_list_personas_missing_dir_returns_empty(self, tmp_path: Path) -> None:
        manager = PersonaManager(library_path=tmp_path / "missing_dir")
        assert await manager.list_personas() == []

    @pytest.mark.asyncio
    async def test_list_personas_filters(self) -> None:
        manager = PersonaManager()
        seniors = await manager.list_personas({"age_range": (65, 90)})
        assert len(seniors) == 10
        assert all(p.demographics["age"] >= 65 for p in seniors)

        experts = await manager.list_personas({"tech_savviness": "expert"})
        assert len(experts) == 10

        eu_or_asia = await manager.list_personas({"region": ["Europe", "Asia"]})
        assert len(eu_or_asia) >= 20

        acc_personas = await manager.list_personas({"has_accessibility_needs": True})
        assert len(acc_personas) >= 8
        assert all(len(p.accessibility_needs) > 0 for p in acc_personas)

        unknown = await manager.list_personas({"nonexistent_field": "abc"})
        assert unknown == []

    def test_compute_diversity_metrics_empty(self) -> None:
        manager = PersonaManager()
        empty = manager.compute_diversity_metrics([])
        assert empty["count"] == 0
        assert empty["entropy"] == 0.0
        assert empty["max_pairwise_similarity"] == 0.0


class TestPersonaLibraryDiversityTargets:
    @pytest.mark.asyncio
    async def test_default_library_meets_all_w601_diversity_requirements(self) -> None:
        manager = PersonaManager(library_path=DEFAULT_PERSONAS_DIR)
        personas = await manager.list_personas()
        assert len(personas) >= 50

        metrics = manager.compute_diversity_metrics(personas)
        assert metrics["count"] == 50
        assert metrics["age_groups_covered"] == 5
        assert all(cnt >= 5 for cnt in metrics["age_distribution"].values())
        assert metrics["income_diversity"] == 3
        assert metrics["income_distribution"] == {"high": 0.3, "low": 0.2, "middle": 0.5}
        assert metrics["tech_diversity"] == 3
        assert metrics["tech_distribution"] == {
            "expert": 0.2,
            "intermediate": 0.5,
            "novice": 0.3,
        }
        assert metrics["region_diversity"] >= 4
        assert metrics["entropy"] > 3.5
        assert metrics["max_pairwise_similarity"] < 0.70

    def test_all_template_files_under_50kb_and_detailed_backgrounds(self) -> None:
        files = sorted(DEFAULT_PERSONAS_DIR.glob("*.json"))
        assert len(files) >= 50
        for path in files:
            assert path.stat().st_size < MAX_PERSONA_FILE_BYTES
            text = path.read_text(encoding="utf-8")
            assert len(text) > 200
