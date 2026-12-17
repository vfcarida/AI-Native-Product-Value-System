"""Matplotlib chart generation and HTML complexity dashboard builder (W8-03)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from product_value_system.metrics.complexity_tracker import (
    CodebaseComplexitySummary,
    ComplexityTracker,
    FunctionComplexity,
    ModuleComplexity,
)
from product_value_system.metrics.reports.html_generator import render_complexity_html
from product_value_system.metrics.technical_debt import (
    TechnicalDebtCalculator,
    TechnicalDebtReport,
)


def _plot_distribution(ax: Any, modules: list[ModuleComplexity], threshold: int) -> None:
    """Plot cyclomatic complexity histogram with threshold marker."""
    complexities = [fn.cyclomatic_complexity for mod in modules for fn in mod.functions]
    bins = min(20, max(5, len(set(complexities))))
    ax.hist(complexities or [1], bins=bins, edgecolor="k")
    ax.axvline(x=threshold, color="red", linestyle="--", label=f"Threshold ({threshold})")
    ax.set_title("Cyclomatic Complexity Distribution")
    ax.set_xlabel("Cyclomatic Complexity")
    ax.set_ylabel("Functions")
    ax.legend()


def _plot_hotspots(ax: Any, hotspots: list[FunctionComplexity]) -> None:
    """Plot horizontal bar chart of top complexity hotspots."""
    labels = [f"{fn.name} ({fn.file.split('/')[-1]})" for fn in hotspots]
    values = [fn.cyclomatic_complexity for fn in hotspots]
    if labels:
        ax.barh(labels, values, color="#ed8936")
        ax.invert_yaxis()
    ax.set_title(f"Top {len(hotspots)} Complexity Hotspots")
    ax.set_xlabel("Cyclomatic Complexity")


def _plot_maintainability(ax: Any, modules: list[ModuleComplexity]) -> None:
    """Plot lowest maintainability-index modules against the 65 target."""
    lowest_mi = sorted(modules, key=lambda m: m.maintainability_index)[:10]
    labels = [m.file.split("/")[-1] for m in lowest_mi]
    values = [m.maintainability_index for m in lowest_mi]
    if labels:
        ax.bar(labels, values, color="#63b3ed", edgecolor="k")
        ax.tick_params(axis="x", rotation=40)
    ax.axhline(y=65, color="red", linestyle="--", label="Target MI (65)")
    ax.set_title("Lowest Maintainability Index Modules")
    ax.set_ylabel("MI Score (0-100)")
    ax.legend()


def _plot_grades(ax: Any, summary: CodebaseComplexitySummary) -> None:
    """Plot complexity grade pie chart across all analyzed functions."""
    non_zero = [(g, c) for g, c in summary.grade_distribution.items() if c > 0]
    if non_zero:
        ax.pie(
            [c for _, c in non_zero],
            labels=[g for g, _ in non_zero],
            autopct="%1.1f%%",
            startangle=90,
        )
    ax.set_title("Complexity Grade Distribution")


def _render_charts(
    modules: list[ModuleComplexity],
    summary: CodebaseComplexitySummary,
    hotspots: list[FunctionComplexity],
    chart_path: Path,
    threshold: int,
) -> None:
    """Render 4-panel complexity distribution, hotspots, MI, and grade chart PNG."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    _plot_distribution(axes[0, 0], modules, threshold)
    _plot_hotspots(axes[0, 1], hotspots)
    _plot_maintainability(axes[1, 0], modules)
    _plot_grades(axes[1, 1], summary)
    plt.tight_layout()
    chart_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(chart_path, dpi=140)
    plt.close(fig)


class ComplexityDashboardBuilder:
    """Build complete HTML + PNG complexity dashboards for any Python source tree."""

    def __init__(self, threshold: int = 15) -> None:
        self.threshold = threshold
        self._tracker = ComplexityTracker(threshold=threshold)
        self._debt = TechnicalDebtCalculator(cc_threshold=threshold)

    def build(
        self,
        source_root: Path,
        output_html: Path,
        *,
        top_n: int = 10,
    ) -> dict[str, Any]:
        """Analyze ``source_root`` and write HTML dashboard + chart PNG to ``output_html``."""
        modules = self._tracker.analyze_codebase(source_root)
        summary = self._tracker.summarize(modules)
        hotspots = self._tracker.get_hotspots(modules, top_n=top_n)
        debt_report: TechnicalDebtReport = self._debt.evaluate(modules)

        output_html.parent.mkdir(parents=True, exist_ok=True)
        chart_path = output_html.parent / "complexity_charts.png"
        _render_charts(modules, summary, hotspots, chart_path, self.threshold)

        html_doc = render_complexity_html(
            summary,
            hotspots,
            debt_report,
            chart_filename=chart_path.name,
        )
        output_html.write_text(html_doc, encoding="utf-8")

        return {
            "output_html": output_html.as_posix(),
            "chart_path": chart_path.as_posix(),
            "summary": summary.to_dict(),
            "debt": debt_report.to_dict(),
            "hotspots": [fn.to_dict() for fn in hotspots],
        }


__all__ = ["ComplexityDashboardBuilder"]
