"""Example 41: Enforce per-squad FinOps soft alerts and hard spend caps."""

from __future__ import annotations

import asyncio
import gc
import tempfile
from pathlib import Path

from product_value_system.finops.distributed_budget import (
    DistributedFinOpsBudget,
    SQLiteFinOpsLedgerStore,
)


async def main() -> None:
    """Charge a squad budget and verify remaining balance."""
    tmp = tempfile.mkdtemp(prefix="pvs_finops_")
    store = SQLiteFinOpsLedgerStore(Path(tmp) / "finops.db")
    budget = DistributedFinOpsBudget(
        ledger_store=store,
        default_monthly_budget_usd=100.0,
        default_daily_budget_usd=50.0,
    )
    await budget.initialize()
    res = await budget.record_spend(
        squad_id="squad-growth",
        run_id="run-41",
        cost_usd=12.50,
    )
    assert res.hard_cap_exceeded is False
    print(
        f"Spend recorded | hard_cap_exceeded={res.hard_cap_exceeded} "
        f"| monthly_spent=${res.status.monthly_spent_usd:.2f}"
    )
    await budget.close()
    del budget, store
    gc.collect()


if __name__ == "__main__":
    asyncio.run(main())
