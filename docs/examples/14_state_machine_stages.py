"""Example 14: Inspect stage progression using ValueStreamStateMachine."""

from __future__ import annotations

from product_value_system.orchestrator.state_machine import (
    ValueStreamRun,
    ValueStreamStateMachine,
)


def main() -> None:
    """Create a ValueStreamRun and inspect the first stage from the state machine."""
    run = ValueStreamRun(problem_id="prob-onboarding-14")
    sm = ValueStreamStateMachine(run)
    first_stage = sm.get_next_stage()
    assert first_stage is not None
    assert sm.is_complete() is False
    print(f"ValueStreamStateMachine run={run.id} next_stage={first_stage}")


if __name__ == "__main__":
    main()
