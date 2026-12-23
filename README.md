# Zippto Night Owl — Data Analysis & Executive Dashboard

End-to-end post-launch analytics project evaluating Zippto's **Night Owl** delivery service (00:00–03:59 IST, launched 28 September 2026) and its **free-delivery experiment** across Bengaluru, Mumbai, Gurugram, and Hyderabad.

## Executive Summary & CFO Decision

- **End the `free_delivery` promo immediately:** It lifted night orders/user by **+14.85%** on average, but decayed sharply from **+36.57%** (Week 9) to **−0.03%** (Week 16; OLS slope **−4.26 pp/week**, p = 0.0022), while slashing contribution margin (before store cost) by **−Rs 12.48 per assigned user** (p = 5.50e-48).
- **Pause night delivery in Hyderabad and Gurugram:** They generate **83.8%** of total night losses (**Rs −52.14/order** and **Rs −50.65/order**, ~Rs 5.29L combined over 8 weeks).
- **Keep Bengaluru and Mumbai, and re-test with fewer night stores:** Both are near breakeven (**Rs −1.77/order** and **Rs −9.41/order**) even with free delivery active and 4 night stores each. Removing the Rs 25 delivery subsidy lifts control margin pre-store-cost to **+Rs 61.99/order** (breakeven = **37.1 orders/store-night**).

## Repository Files

| File | Description |
| --- | --- |
| `clean.py` | Cleans raw `orders.csv` (UTC→IST, city aliases, `order_id` dedup, test removal, refund `-R` linking, delivered-only filter), builds store-night cost grid, and writes `out/cleaning_log.json` and cleaned CSVs. |
| `answers.py` | Computes all 12 business questions (with queries) and margin build-ups by day/night, city × band, and hour band into `out/answers.json`. |
| `experiment.py` | Evaluates `free_delivery` vs `control`: randomisation/SRM checks, treatment effects with 95% CIs and p-values, and weekly novelty decay regression into `out/experiment.json`. |
| `crosscheck.sql` | Standalone DuckDB SQL query re-deriving all headline metrics directly from the raw CSVs. |
| `crosscheck_duckdb.py` | Executes `crosscheck.sql` and verifies all 24 metrics match the pandas pipeline. |
| `prepare_dashboard_data.py` | Exports compact `dashboard_data.csv.gz` and `experiment_users.csv` alongside `app.py`. |
| `app.py` | Interactive Streamlit + Plotly dashboard with filters, KPIs, 4 charts (including novelty check), and drill-down table. |
| `generate_report.py` | Builds `Zippto_Night_Owl_Report.pdf` using ReportLab (Page 1 CFO memo + data quality + 12 answers + unit economics + experiment + AI judgment). |
| `dashboard_data.csv.gz` | Pre-computed cleaned delivered orders since launch (173,726 rows, gzipped). |
| `experiment_users.csv` | Assigned customer IDs and experiment groups (42,000 rows). |
| `Zippto_Night_Owl_Report.pdf` | Executive PDF report with 1-page CFO memo and vector charts. |
| `requirements.txt` | Minimal runtime dependencies for the Streamlit dashboard (`streamlit`, `pandas`, `plotly`). |

> **Note:** Raw data lives outside this repository in `F:\zippto-data`. Intermediate outputs under `out/` are excluded by `.gitignore`.

## How to Run

### 1. Environment Setup (Full Analysis Pipeline)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pandas numpy scipy streamlit plotly reportlab duckdb
```

### 2. Run the Full Pipeline

```powershell
.\.venv\Scripts\python.exe clean.py F:\zippto-data out
.\.venv\Scripts\python.exe answers.py
.\.venv\Scripts\python.exe experiment.py
.\.venv\Scripts\python.exe crosscheck_duckdb.py F:\zippto-data
.\.venv\Scripts\python.exe prepare_dashboard_data.py
.\.venv\Scripts\python.exe generate_report.py
```

### 3. Launch the Streamlit Dashboard

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

### 4. Test Dashboard Programmatically

```powershell
.\.venv\Scripts\python.exe -c "from streamlit.testing.v1 import AppTest; at = AppTest.from_file('app.py', default_timeout=60).run(); assert not at.exception, at.exception; print('AppTest OK')"
```
