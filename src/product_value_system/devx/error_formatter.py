"""Enhanced Rich error formatting backed by the canonical ``PVS-*`` error catalog.

Wave 9.2 unified the previously duplicated 55-entry ``devx`` template table
with :data:`product_value_system.diagnostics.errors.ACTIONABLE_ERROR_CATALOG`.
``DEVX_ERROR_TEMPLATES`` is now derived directly from the single canonical
``PVS-*`` source of truth while preserving legacy underscore code lookups
(e.g. ``AUTH_001``, ``SEC_001``, ``CFG_001``) and Rich panel rendering.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from typing import Any

from rich.console import Console
from rich.panel import Panel

from product_value_system.diagnostics.errors import (
    ACTIONABLE_ERROR_CATALOG,
    ErrorCatalogEntry,
    lookup_error_guidance,
    resolve_canonical_error_code,
)
from product_value_system.diagnostics.rca_engine import RootCauseAnalyzer

_STEP_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")


class ActionableError(Exception):
    """Developer-friendly exception rendered with Rich panel remediation steps."""

    def __init__(
        self,
        message: str,
        error_code: str,
        remediation_steps: list[str],
        documentation_link: str | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        self.message = message
        self.error_code = error_code
        self.remediation_steps = list(remediation_steps)
        self.documentation_link = documentation_link
        self.context: dict[str, Any] = dict(context or {})
        super().__init__(self._format_error())

    def _format_error(self) -> str:
        """Render this error as a bordered Rich panel safe for logs and UTF-8 terminals."""
        lines = [f"[bold red]{self.error_code}:[/bold red] {self.message}", ""]
        if self.context:
            lines.append("[bold]Context:[/bold]")
            for key, value in self.context.items():
                lines.append(f"  - {key}: {value}")
            lines.append("")
        lines.append("[bold]How to Fix:[/bold]")
        for idx, step in enumerate(self.remediation_steps, start=1):
            lines.append(f"  {idx}. {step}")
        if self.documentation_link:
            lines.append("")
            lines.append(f"[bold]Documentation:[/bold] {self.documentation_link}")

        panel = Panel("\n".join(lines), title="[bold red]Actionable Error[/bold red]")
        buf = io.StringIO()
        console = Console(file=buf, force_terminal=False, width=140, color_system=None)
        console.print(panel)
        return buf.getvalue().rstrip()

    def to_dict(self) -> dict[str, Any]:
        """Serialize error details to a JSON-compatible dictionary."""
        return {
            "error_code": self.error_code,
            "message": self.message,
            "remediation_steps": list(self.remediation_steps),
            "documentation_link": self.documentation_link,
            "context": dict(self.context),
        }


class AdapterAuthenticationError(ActionableError):
    """Enhanced LLM provider authentication error with copy-paste remediation."""

    def __init__(self, provider: str, original_error: Exception | None = None) -> None:
        ctx: dict[str, Any] = {"provider": provider}
        if original_error is not None:
            ctx["original_error"] = str(original_error)
        env_var = f"{provider.upper()}_API_KEY"
        super().__init__(
            message=(
                f"{provider} authentication failed. API key may be missing, invalid, or expired."
            ),
            error_code="AUTH_001",
            remediation_steps=[
                (
                    f"Check API key is exported: "
                    f"python -c \"import os; print(bool(os.getenv('{env_var}')))\""
                ),
                f"Verify API key status and quota in the {provider} console",
                "Run diagnostics: pvs-diagnose --category=adapter --fix",
                "Rotate expired keys and update your local .env file",
            ],
            documentation_link="docs/troubleshooting/runbooks/adapter_authentication.md",
            context=ctx,
        )


@dataclass(frozen=True)
class DevXErrorTemplate:
    """Reusable specification for a developer-facing actionable error."""

    error_code: str
    message: str
    remediation_steps: tuple[str, ...]
    documentation_link: str
    canonical_code: str = ""


def _short_devx_code(canonical_code: str) -> str:
    """Convert canonical ``PVS-AUTH-001`` to short DevX key ``AUTH_001``."""
    stripped = canonical_code.removeprefix("PVS-")
    return stripped.replace("-", "_")


def _steps_from_hint(remediation_hint: str) -> tuple[str, ...]:
    """Parse numbered or newline-separated remediation hints into clean steps."""
    steps = [
        _STEP_PREFIX_RE.sub("", line).strip()
        for line in remediation_hint.splitlines()
        if line.strip()
    ]
    if len(steps) < 2:
        steps.append("Run `pvs-diagnose --category=all --verbose` for additional diagnostics.")
    return tuple(steps)


def _build_devx_templates(
    catalog: dict[str, ErrorCatalogEntry],
) -> dict[str, DevXErrorTemplate]:
    """Derive ``DEVX_ERROR_TEMPLATES`` directly from canonical ``ACTIONABLE_ERROR_CATALOG``."""
    templates: dict[str, DevXErrorTemplate] = {}
    for canonical_code, entry in catalog.items():
        short_code = _short_devx_code(canonical_code)
        templates[short_code] = DevXErrorTemplate(
            error_code=short_code,
            message=entry.message_template,
            remediation_steps=_steps_from_hint(entry.remediation_hint),
            documentation_link=entry.documentation_link,
            canonical_code=canonical_code,
        )
    return templates


DEVX_ERROR_TEMPLATES: dict[str, DevXErrorTemplate] = _build_devx_templates(
    ACTIONABLE_ERROR_CATALOG
)


def create_devx_error(
    error_code: str,
    detail: str = "",
    *,
    context: dict[str, Any] | None = None,
) -> ActionableError:
    """Instantiate an ``ActionableError`` from either ``PVS-*`` or legacy ``X_Y`` codes."""
    tpl = DEVX_ERROR_TEMPLATES.get(error_code)
    if tpl is None:
        canonical = resolve_canonical_error_code(error_code)
        tpl = DEVX_ERROR_TEMPLATES.get(_short_devx_code(canonical))
    if tpl is None:
        return ActionableError(
            message=detail or f"Unregistered DevX error code: {error_code}",
            error_code=error_code,
            remediation_steps=[
                "Run `pvs-diagnose --category=all --fix` for automated root cause analysis.",
                'Inspect error details via `pvs-diagnose explain "<error>"`.',
            ],
            documentation_link="docs/troubleshooting/index.md",
            context=context,
        )
    resolved_code = error_code if error_code.startswith("PVS-") else tpl.error_code
    msg = tpl.message if not detail else f"{tpl.message} ({detail})"
    return ActionableError(
        message=msg,
        error_code=resolved_code,
        remediation_steps=list(tpl.remediation_steps),
        documentation_link=tpl.documentation_link,
        context=context,
    )


def format_exception_rich(
    exc: Exception,
    *,
    console: Console | None = None,
) -> str:
    """Format any Python exception with W8-02 RCA remediation suggestions."""
    if isinstance(exc, ActionableError):
        rendered = str(exc)
    else:
        raw = f"{type(exc).__name__}: {exc}"
        matches = lookup_error_guidance(raw)
        causes = RootCauseAnalyzer().analyze_error_message(raw)
        steps: list[str] = []
        doc_link = "docs/troubleshooting/index.md"
        code = "PVS-ERR-000"
        if matches:
            top = matches[0]
            code = top.code
            doc_link = top.documentation_link
            steps.extend(_steps_from_hint(top.remediation_hint))
        elif causes:
            code = causes[0].pattern_id.upper()
            doc_link = causes[0].documentation_link
            steps.extend(causes[0].remediation)
        else:
            steps.append("Run `pvs-diagnose --category=all --verbose --fix`.")
            steps.append("Run `pvs-repl` and use `inspect` or `logs` to investigate.")
        wrapped = ActionableError(
            message=raw,
            error_code=code,
            remediation_steps=steps,
            documentation_link=doc_link,
        )
        rendered = str(wrapped)

    if console is not None:
        console.print(rendered)
    return rendered


__all__ = [
    "DEVX_ERROR_TEMPLATES",
    "ActionableError",
    "AdapterAuthenticationError",
    "DevXErrorTemplate",
    "create_devx_error",
    "format_exception_rich",
]
