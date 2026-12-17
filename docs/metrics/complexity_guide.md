# Complexity Metrics & Interpretation Guide

This guide explains how **AI-Native Product Value System** measures, grades, and interprets static code quality metrics via `src/product_value_system/metrics/` and **Radon**.

## 1. McCabe Cyclomatic Complexity (CC)

Cyclomatic complexity counts the number of linearly independent execution paths through a function or method (base `1`, plus `+1` for each branching construct such as `if`, `elif`, `for`, `while`, `except`, `and`/`or`, ternary `if/else`, or comprehension filter).

| Grade | CC Score | Risk Level | Policy |
| :---: | :---: | :--- | :--- |
| **A** | `1 – 5` | Low | Simple, ideal maintainability |
| **B** | `6 – 10` | Low | Clean, well-structured block |
| **C** | `11 – 15` | Moderate | Acceptable upper bound; monitor growth |
| **D** | `16 – 20` | High | Refactor recommended; blocked on new/modified PR files |
| **F** | `21+` | Critical | Refactor required (2.4x+ historical defect density) |

## 2. Cognitive Complexity (SonarSource Algorithm)

While cyclomatic complexity treats flat `elif` ladders identically to deeply nested `if`/`for`/`try` blocks, **Cognitive Complexity** penalizes nested control structures (`+1 + nesting_depth`), accurately reflecting how hard a function is for a human engineer to read and modify safely.

Implemented in `ComplexityTracker._calculate_cognitive_complexity` using recursive AST nesting analysis.

## 3. Maintainability Index (MI) & Halstead Metrics

The **Maintainability Index** combines Halstead Volume ($V$), Cyclomatic Complexity ($G$), Lines of Code ($\text{LOC}$), and comment density on a `0–100` scale:

| Grade | MI Score | Interpretation |
| :---: | :---: | :--- |
| **A** | `85 – 100` | High maintainability |
| **B** | `65 – 84` | Moderate maintainability |
| **C** | `0 – 64` | Advisory warning — consider splitting large multi-responsibility modules |

`MaintainabilityAnalyzer` (`src/product_value_system/metrics/maintainability.py`) also reports Halstead volume, difficulty, effort, and estimated delivered bugs (`bugs_estimate`).

## 4. SQALE Technical Debt Quantification

`TechnicalDebtCalculator` (`src/product_value_system/metrics/technical_debt.py`) translates complexity and maintainability findings into **remediation minutes** and **person-days** (`480 min = 1 person-day`), plus a standard **SQALE Rating**:

| SQALE Grade | Debt Ratio (`remediation / dev cost`) |
| :---: | :---: |
| **A** | `<= 5%` |
| **B** | `<= 10%` |
| **C** | `<= 20%` |
| **D** | `<= 50%` |
| **E** | `> 50%` |

## 5. Historical Trend Tracking

`TrendTracker` (`src/product_value_system/metrics/trends.py`) compares live snapshots against `config/quality_baseline.json` so CI immediately catches complexity creep even before individual functions cross `CC > 15`.

Back to [Metrics Hub](index.md) · [Refactoring Playbook](refactoring_playbook.md) · [Quality Gates](quality_gates.md).
