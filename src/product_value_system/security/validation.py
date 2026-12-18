"""
Input validation utilities.

.. deprecated:: 4.35.0
    Prefer :class:`product_value_system.security.input_validator.InputValidator`
    (exported as ``PromptInputValidator``) for prompt-injection validation.
    This legacy schema-coupled facade now delegates injection detection to the
    canonical validator while preserving backward compatibility.
"""

from __future__ import annotations

import re
import warnings
from typing import Any

from product_value_system.contracts.validation import SchemaValidator
from product_value_system.security.hybrid_detector import HybridSecretDetector
from product_value_system.security.input_validator import InputValidator as _CanonicalInputValidator


class ValidationError(Exception):
    """Input validation error."""


class InputValidator:
    """
    Validates user inputs against security rules.
    """

    def __init__(self, schema_validator: SchemaValidator) -> None:
        warnings.warn(
            "product_value_system.security.validation.InputValidator is deprecated; "
            "use product_value_system.security.input_validator.InputValidator instead.",
            PendingDeprecationWarning,
            stacklevel=2,
        )
        self.schema_validator = schema_validator
        self._canonical_validator = _CanonicalInputValidator()

    def validate_problem_statement(self, problem: dict[str, Any]) -> None:
        """
        Validate problem statement.

        Raises:
            ValidationError: If validation fails
        """
        statement = str(problem.get("statement", ""))
        if len(statement) > 10000:
            raise ValidationError("Problem statement too long (max 10KB)")

        if self._detect_prompt_injection(statement):
            raise ValidationError("Potential prompt injection detected")

        try:
            self.schema_validator.validate(problem, "problem.schema.json")
        except Exception as e:
            raise ValidationError(f"Schema validation failed: {e}") from e

    def validate_agent_output(
        self,
        output: dict[str, Any],
        expected_schema: str,
    ) -> None:
        """
        Validate agent output.

        Raises:
            ValidationError: If validation fails
        """
        if self._detect_output_anomalies(output):
            raise ValidationError("Output anomalies detected")

        try:
            self.schema_validator.validate(output, expected_schema)
        except Exception as e:
            raise ValidationError(f"Output schema validation failed: {e}") from e

    def _detect_prompt_injection(self, text: str) -> bool:
        """
        Detect potential prompt injection patterns via the canonical InputValidator
        plus strict inline role-marker guards.

        Returns:
            True if injection detected
        """
        result = self._canonical_validator.validate(text)
        if not result.is_valid:
            return True
        if self._canonical_validator.detect_prompt_injection(text).detected:
            return True
        return bool(re.search(r"(?i)\bsystem\s*:\s*|<\|im_(?:start|end)\|>", text))

    def _detect_output_anomalies(self, output: dict[str, Any]) -> bool:
        """
        Detect anomalies in agent output.

        Returns:
            True if anomalies detected
        """
        output_str = str(output)
        if len(output_str) > 100_000:
            return True

        secret_detector = HybridSecretDetector(use_ml=False)
        if secret_detector.contains_secrets(output_str):
            return True

        return False
