"""HTML dashboard and mutation summary generators for code quality metrics (W8-03)."""

from __future__ import annotations

import html
from typing import Any

from product_value_system.metrics.complexity_tracker import (
    CodebaseComplexitySummary,
    FunctionComplexity,
)
from product_value_system.metrics.technical_debt import TechnicalDebtReport


def _hotspot_rows(hotspots: list[FunctionComplexity]) -> str:
    """Render HTML table rows for top complexity hotspot functions."""
    rows: list[str] = []
    for rank, fn in enumerate(hotspots, start=1):
        css = "complex" if fn.is_complex else ""
        short_file = html.escape(fn.file.split("/")[-1])
        qname = html.escape(fn.qualified_name)
        rows.append(
            "<tr>"
            f"<td>{rank}</td>"
            f"<td><code>{qname}</code></td>"
            f"<td>{short_file}</td>"
            f"<td>{fn.lineno}</td>"
            f'<td class="{css}">{fn.cyclomatic_complexity}</td>'
            f"<td>{fn.cognitive_complexity}</td>"
            f"<td>{fn.complexity_grade}</td>"
            "</tr>"
        )
    return "\n".join(rows)


def render_complexity_html(
    summary: CodebaseComplexitySummary,
    hotspots: list[FunctionComplexity],
    debt_report: TechnicalDebtReport,
    *,
    chart_filename: str = "complexity_charts.png",
) -> str:
    """Render a self-contained HTML complexity and technical debt dashboard."""
    complex_color = "#c53030" if summary.complex_functions > 0 else "#2f855a"
    rows_html = _hotspot_rows(hotspots)
    chart_escaped = html.escape(chart_filename)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>AI-Native Product Value System — Code Complexity Dashboard</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
           margin: 24px; color: #1a202c; background: #f7fafc; }}
    h1, h2 {{ color: #1a365d; }}
    .grid {{ display: flex; flex-wrap: wrap; gap: 16px; margin: 20px 0; }}
    .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 8px;
             padding: 16px 20px; min-width: 170px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }}
    .label {{ font-size: 12px; text-transform: uppercase; color: #718096; font-weight: 600; }}
    .value {{ font-size: 28px; font-weight: 700; color: #2b6cb0; margin-top: 4px; }}
    table {{ border-collapse: collapse; width: 100%; background: #fff; margin: 16px 0; }}
    th, td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }}
    th {{ background: #2b6cb0; color: #fff; }}
    .complex {{ color: #c53030; font-weight: 700; }}
    img {{ max-width: 100%; height: auto; border: 1px solid #e2e8f0; border-radius: 8px; }}
  </style>
</head>
<body>
  <h1>Code Complexity &amp; Technical Debt Dashboard</h1>
  <div class="grid">
    <div class="card">
      <div class="label">Modules Analyzed</div>
      <div class="value">{summary.total_modules}</div>
    </div>
    <div class="card">
      <div class="label">Total Functions</div>
      <div class="value">{summary.total_functions}</div>
    </div>
    <div class="card">
      <div class="label">Average Complexity</div>
      <div class="value">{summary.average_complexity:.2f}</div>
    </div>
    <div class="card">
      <div class="label">Complex (&gt;{summary.threshold})</div>
      <div class="value" style="color:{complex_color};">{summary.complex_functions}</div>
    </div>
    <div class="card">
      <div class="label">Average MI</div>
      <div class="value">{summary.average_maintainability_index:.1f}</div>
    </div>
    <div class="card">
      <div class="label">SQALE Debt (Days)</div>
      <div class="value">{debt_report.total_debt_person_days:.1f} ({debt_report.sqale_grade})</div>
    </div>
  </div>

  <h2>Complexity Visualizations</h2>
  <img src="{chart_escaped}" alt="Complexity Charts" />

  <h2>Top {len(hotspots)} Complexity Hotspots</h2>
  <table>
    <thead>
      <tr>
        <th>Rank</th>
        <th>Function / Method</th>
        <th>File</th>
        <th>Line</th>
        <th>Cyclomatic CC</th>
        <th>Cognitive</th>
        <th>Grade</th>
      </tr>
    </thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>

  <h2>Refactoring Recommendations</h2>
  <ul>
    <li>Refactor functions with complexity &gt; {summary.threshold} via Extract Method.</li>
    <li>Flatten nested conditionals with early guard clauses to reduce cognitive complexity.</li>
    <li>Maintain mutation score &gt;= 75% on critical modules before and after refactoring.</li>
  </ul>
</body>
</html>
"""


def render_mutation_html(summary: dict[str, Any]) -> str:
    """Render an HTML summary report for mutation testing outcomes."""
    score = float(summary.get("mutation_score", 0.0))
    color = "#2f855a" if score >= 75.0 else "#c53030"
    target = html.escape(str(summary.get("target", "unknown")))
    killed = int(summary.get("killed", 0))
    survived = int(summary.get("survived", 0))
    timeout = int(summary.get("timeout", 0))
    total = int(summary.get("total", killed + survived + timeout))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Mutation Testing Report</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; }}
    .score {{ font-size: 36px; font-weight: 700; color: {color}; }}
    table {{ border-collapse: collapse; margin-top: 16px; }}
    th, td {{ border: 1px solid #cbd5e0; padding: 8px 14px; text-align: left; }}
  </style>
</head>
<body>
  <h1>Mutation Testing Summary — <code>{target}</code></h1>
  <div class="score">{score:.1f}%</div>
  <table>
    <tr><th>Total Mutants</th><td>{total}</td></tr>
    <tr><th>Killed</th><td>{killed}</td></tr>
    <tr><th>Survived</th><td>{survived}</td></tr>
    <tr><th>Timeout</th><td>{timeout}</td></tr>
  </table>
</body>
</html>
"""


__all__ = [
    "render_complexity_html",
    "render_mutation_html",
]
