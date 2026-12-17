"""Example 02: Instantiate SpecManager and inspect specification lifecycle helpers."""

from __future__ import annotations

import tempfile
from pathlib import Path

from product_value_system.spec_kit.manager import SpecManager


def main() -> None:
    """Create a temporary SpecManager workspace and verify initialization."""
    with tempfile.TemporaryDirectory() as tmp:
        manager = SpecManager(spec_dir=Path(tmp), project_root=Path(tmp))
        assert manager is not None
        print(f"SpecManager ready at: {Path(tmp).name}")


if __name__ == "__main__":
    main()
