"""Loop 1 — Inner Loop Validator (``pvs validate --fix``, W10-04 / Uber Slide 16).

Runs fast repository-configured validation checks (lint, typecheck, targeted
tests, coverage/rules) inside an agent or developer session **before pushing**,
with deterministic auto-fix retries capped at ``max_fix_attempts <= 3``.
"""

from __future__ import annotations

import asyncio
import shlex
import subprocess
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from product_value_system.fabric.config_as_code import (
    FactoryConfigLoader,
    ValidationCheckConfig,
)

CommandRunnerFn = Callable[[str, Path, int], Awaitable[tuple[int, str, str]]]
AgentFixerFn = Callable[[ValidationCheckConfig, str], Awaitable[bool]]


@dataclass(frozen=True)
class ValidationCheckResult:
    """Outcome of a single Inner Loop validation check."""

    name: str
    command: str
    passed: bool
    exit_code: int
    duration_ms: float
    attempts: int = 1
    auto_fixed: bool = False
    stdout_excerpt: str = ""
    stderr_excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize check outcome to a JSON-safe dictionary."""
        return {
            "name": self.name,
            "command": self.command,
            "passed": self.passed,
            "exit_code": self.exit_code,
            "duration_ms": round(self.duration_ms, 2),
            "attempts": self.attempts,
            "auto_fixed": self.auto_fixed,
            "stdout_excerpt": self.stdout_excerpt,
            "stderr_excerpt": self.stderr_excerpt,
        }


@dataclass(frozen=True)
class InnerLoopReport:
    """Aggregate report emitted by :class:`InnerLoopValidator`."""

    repo_root: str
    passed: bool
    auto_fix_enabled: bool
    max_fix_attempts: int
    total_duration_ms: float
    checks: tuple[ValidationCheckResult, ...] = ()
    changed_files: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def failed_checks(self) -> list[ValidationCheckResult]:
        """Return checks that still failed after all allowed auto-fix attempts."""
        return [c for c in self.checks if not c.passed]

    def to_dict(self) -> dict[str, Any]:
        """Serialize report to a JSON-safe dictionary."""
        return {
            "repo_root": self.repo_root,
            "passed": self.passed,
            "auto_fix_enabled": self.auto_fix_enabled,
            "max_fix_attempts": self.max_fix_attempts,
            "total_duration_ms": round(self.total_duration_ms, 2),
            "total_checks": len(self.checks),
            "passed_checks": sum(1 for c in self.checks if c.passed),
            "failed_checks": [c.name for c in self.failed_checks],
            "auto_fixed_checks": [c.name for c in self.checks if c.auto_fixed],
            "changed_files": list(self.changed_files),
            "checks": [c.to_dict() for c in self.checks],
            "metadata": dict(self.metadata),
        }


async def _default_command_runner(
    command: str, cwd: Path, timeout_seconds: int
) -> tuple[int, str, str]:
    """Execute a check command safely without invoking a shell (``shell=False``)."""
    argv = shlex.split(command, posix=True)
    if not argv:
        return 1, "", "Empty validation command"

    def _run_sync() -> tuple[int, str, str]:
        try:
            proc = subprocess.run(
                argv,
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=max(5, int(timeout_seconds)),
                check=False,
            )
            return int(proc.returncode), proc.stdout, proc.stderr
        except FileNotFoundError as exc:
            return 127, "", f"Executable not found: {exc}"
        except subprocess.TimeoutExpired:
            return 124, "", f"Check timed out after {timeout_seconds}s"

    return await asyncio.to_thread(_run_sync)


class InnerLoopValidator:
    """Executes Loop 1 fast local checks with bounded auto-fix retries (``<= 3``)."""

    HARD_MAX_FIX_ATTEMPTS = 3

    def __init__(
        self,
        *,
        config_loader: FactoryConfigLoader | None = None,
        command_runner: CommandRunnerFn | None = None,
        agent_fixer: AgentFixerFn | None = None,
    ) -> None:
        self.config_loader = config_loader or FactoryConfigLoader()
        self.command_runner: CommandRunnerFn = command_runner or _default_command_runner
        self.agent_fixer = agent_fixer

    async def validate(
        self,
        repo_root: Path | str,
        *,
        changed_files: Sequence[str] = (),
        checks_override: Sequence[ValidationCheckConfig] | None = None,
        auto_fix: bool = False,
        max_fix_attempts: int | None = None,
    ) -> InnerLoopReport:
        """Run applicable validation checks and optional bounded auto-fixes."""
        root = Path(repo_root).resolve()
        started = time.perf_counter()
        repo_cfg = self.config_loader.load(root)
        resolved = repo_cfg.resolve_for_paths(changed_files)
        checks = (
            tuple(checks_override) if checks_override is not None else resolved.validation_checks
        )
        raw_cap = max_fix_attempts if max_fix_attempts is not None else repo_cfg.max_auto_fixes
        cap = min(self.HARD_MAX_FIX_ATTEMPTS, max(0, int(raw_cap)))

        results: list[ValidationCheckResult] = []
        for chk in checks:
            res = await self._run_single_check(
                chk,
                root=root,
                auto_fix=auto_fix,
                max_fix_attempts=cap,
            )
            results.append(res)

        all_required_ok = all(
            res.passed for res, cfg in zip(results, checks, strict=True) if cfg.required
        )
        total_ms = (time.perf_counter() - started) * 1000.0
        return InnerLoopReport(
            repo_root=str(root),
            passed=all_required_ok,
            auto_fix_enabled=auto_fix,
            max_fix_attempts=cap,
            total_duration_ms=total_ms,
            checks=tuple(results),
            changed_files=tuple(resolved.changed_paths),
            metadata={"sources_loaded": list(repo_cfg.sources_loaded)},
        )

    async def _run_single_check(
        self,
        chk: ValidationCheckConfig,
        *,
        root: Path,
        auto_fix: bool,
        max_fix_attempts: int,
    ) -> ValidationCheckResult:
        """Execute one check and run bounded fix-then-recheck iterations when failing."""
        t0 = time.perf_counter()
        rc, out, err = await self.command_runner(chk.command, root, chk.timeout_seconds)
        attempts = 1
        auto_fixed = False

        while rc != 0 and auto_fix and attempts <= max_fix_attempts:
            fixed = await self._attempt_fix(chk, root=root, failure_output=f"{out}\n{err}".strip())
            if not fixed:
                break
            rc, out, err = await self.command_runner(chk.command, root, chk.timeout_seconds)
            attempts += 1
            if rc == 0:
                auto_fixed = True

        duration_ms = (time.perf_counter() - t0) * 1000.0
        return ValidationCheckResult(
            name=chk.name,
            command=chk.command,
            passed=rc == 0,
            exit_code=rc,
            duration_ms=duration_ms,
            attempts=attempts,
            auto_fixed=auto_fixed,
            stdout_excerpt=out.strip()[:600],
            stderr_excerpt=err.strip()[:600],
        )

    async def _attempt_fix(
        self, chk: ValidationCheckConfig, *, root: Path, failure_output: str
    ) -> bool:
        """Apply deterministic ``fix_command`` or optional ``agent_fixer`` callback."""
        if chk.fix_command:
            fix_rc, _, _ = await self.command_runner(chk.fix_command, root, chk.timeout_seconds)
            return fix_rc == 0
        if self.agent_fixer is not None:
            return bool(await self.agent_fixer(chk, failure_output))
        return False


__all__ = [
    "AgentFixerFn",
    "CommandRunnerFn",
    "InnerLoopReport",
    "InnerLoopValidator",
    "ValidationCheckResult",
]
