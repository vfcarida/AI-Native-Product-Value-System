"""HTML and Matplotlib reporting utilities for code quality metrics (W8-03)."""

from __future__ import annotations

from product_value_system.metrics.reports.dashboard import ComplexityDashboardBuilder
from product_value_system.metrics.reports.html_generator import (
    render_complexity_html,
    render_mutation_html,
)

__all__ = [
    "ComplexityDashboardBuilder",
    "render_complexity_html",
    "render_mutation_html",
]
