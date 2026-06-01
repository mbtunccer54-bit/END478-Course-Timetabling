# END 478E — Course Timetabling Optimization

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)
![Tests](https://img.shields.io/badge/tests-14%2F14%20passing-brightgreen.svg)
![Solver](https://img.shields.io/badge/solver-PuLP%20%2B%20CBC-orange.svg)

Mixed Integer Linear Programming (MILP) model for optimizing the **spring-term
course schedule** (classroom + time-slot assignment) of the Industrial
Engineering department at Istanbul Technical University, built with
[PuLP](https://coin-or.github.io/pulp/).

## Problem Definition

Given ~211 course offerings, 34 classrooms (3 of them computer labs) and 9
weekly time slots, assign every offering to a `(classroom, time slot)` pair such
that all hard scheduling rules are respected — room capacity, instructor
availability, lab requirements, and program/semester cohort conflicts — while
optimizing soft objectives such as instructor time-slot preferences, wasted seat
capacity, and the number of rooms used.

The problem is modeled with binary decision variables `x[c,r,t]` (course `c` in
room `r` at slot `t`), integer split variables `y[c,r,t]` (students of a large
course placed in room `r`), and solved with CBC (or Gurobi when available). Four
objective functions — **F1** preference satisfaction, **F2** capacity-waste
minimization, **F3** room-count minimization, **F4** soft graduate/elective
overlap penalty — can be optimized individually or as a weighted combination
`F_combined = αF1 + βF2 + γF3 + δF4`, enabling scenario analysis.

## Project Structure

```
END478_Project/
├── data/
│   ├── Classrooms.txt        # room id, capacity, special (cp/utf-8 ascii)
│   ├── Offerings.txt         # offerings + instructors + 3 prefs (cp1254!)
│   └── Curriculum.txt        # course metadata: program/type/enrollment (utf-8)
├── src/
│   ├── __init__.py
│   ├── config.py             # paths, slot map, weights, encodings, constants
│   ├── data_loader.py        # read + clean + join + validate
│   ├── model.py              # PuLP optimization model            (Step 4)
│   ├── solver.py             # solver run + parameters             (Step 5)
│   └── reporter.py           # Excel / chart output                (Step 6)
├── outputs/
│   ├── master_schedule.xlsx      # production timetable (per-slot grids)
│   ├── kpi_summary.xlsx          # executive KPI sheet
│   ├── instructor_schedules.xlsx # weekly grid per instructor
│   ├── scenarios_comparison.xlsx # 5-scenario comparison (colour-coded)
│   ├── solutions/                # per-scenario solutions (.parquet)
│   ├── solver_logs/              # CBC logs per scenario
│   └── plots/                    # all report figures (300 DPI PNG)
├── notebooks/
│   └── exploration.ipynb     # exploratory data analysis           (Step 3)
├── tests/
│   ├── conftest.py           # fixtures (auto-find production solution)
│   └── test_constraints.py   # 14 constraint-validation tests       (Step 7)
├── main.py                   # CLI entry point                      (Step 8)
├── requirements.txt
└── README.md
```

## Architecture

```
 data/*.txt                                       outputs/
    │                                                ▲
    ▼                                                │
 data_loader.py ──► model.py ──► solver.py ──► reporter.py
 (read/clean/      (PuLP MILP:   (CBC/Gurobi,   (Excel sheets +
  join/validate)    x,y,z,w,u,o)  scenarios)     8 PNG figures)
    │                  │             │              │
    └── config.py (paths, slot map, weights, encodings, scenarios) ──┘
                              │
                         main.py (CLI)  ·  tests/ (pytest validation)
```

## Installation

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # PowerShell (Windows)
# source .venv/bin/activate         # bash/zsh

# 2. Install dependencies
pip install -r requirements.txt
```

## Quick Start

```powershell
pip install -r requirements.txt
python main.py pipeline      # load -> solve all scenarios -> report -> test
```

> `pipeline` solves all five scenarios and can take ~40 min with CBC. To just
> reproduce the deliverables from the saved production solution, run
> `python main.py report` then `python main.py test`.

## Commands

| Command | Description |
|---------|-------------|
| `python main.py explore` | Execute the EDA notebook (`notebooks/exploration.ipynb`). |
| `python main.py solve --scenario combined_default` | Solve one scenario and save its solution. |
| `python main.py solve --all` | Solve all 5 scenarios → `scenarios_comparison.*`. |
| `python main.py report` | Build all Excel + PNG deliverables from the production solution. |
| `python main.py test` | Run the 14 pytest constraint checks. |
| `python main.py pipeline` | Full run: `solve --all` → `report` → `test`. |
| `python -m src.data_loader` | Print the data-quality summary only. |

Add `--verbose` for DEBUG logging.

## Outputs

| File | What it is |
|------|------------|
| `outputs/master_schedule.xlsx` | The production timetable: one sheet per time slot (rooms × assignments, split labels, slot-only section) plus a filterable **Overview** sheet. |
| `outputs/kpi_summary.xlsx` | One-page executive KPI summary + per-slot load. |
| `outputs/instructor_schedules.xlsx` | Weekly grid for each of the top-10 instructors + an `All_instructors` summary. |
| `outputs/scenarios_comparison.xlsx` | The 5 scenarios side by side, green=good / red=bad colour scales. |
| `outputs/plots/*.png` | Heatmaps, preference/utilization/cohort/Pareto figures (300 DPI). |
| `outputs/solutions/*.parquet` | Machine-readable solution per scenario. |

## Key Results

Production scenario `combined_default` (α=10, β=1, γ=5, δ=2):

| Metric | Value |
|--------|-------|
| Courses scheduled | 211/211 |
| Top-3 preference satisfaction | 98.6% |
| First-preference satisfaction | 81.5% |
| Rooms used | 30/34 |
| Constraints validated | 14/14 pytest |
| Critical cohorts (ISL sem4/sem6) | Resolved |

## Visualizations

**Compulsory cohorts and their assigned slots** (red boxes = the tight ISL sem4/sem6 cohorts, 8 courses each, resolved into 8 distinct slots):

![Cohort View](outputs/plots/cohort_view.png)

**Room × time-slot utilization** (white = unused):

![Room-Slot Heatmap](outputs/plots/slot_room_heatmap.png)

**Objective trade-off across scenarios** (red circle = chosen production scenario):

![Objective Pareto](outputs/plots/objective_pareto.png)

## Data Notes

- **Encodings differ per file.** `Offerings.txt` is Windows-1254 (Turkish);
  `Curriculum.txt` is UTF-8. The loader pins each encoding in
  `src/config.py` — using the wrong one silently corrupts instructor names.
- **Pool ("havuz") courses** (Program = `Havuz`, e.g. `HUK *`, `EKO 201E`) are
  taught outside the ISB/MSB buildings: they receive a time slot only, no room,
  but still occupy their instructor's time.
- A handful of large compulsory courses have enrollments exceeding the largest
  room — see the loader's data-quality report and the modeling notes.

## Known Limitations

- **`F3_rooms_only` scenario:** CBC could not produce a feasible *integer*
  solution within the 300s limit (room-count minimization is a pure bin-packing
  problem, a well-known hard case for CBC); it returned only the fractional LP
  relaxation, so this scenario is excluded from the comparison. Using **Gurobi**
  (auto-selected when `gurobipy` is installed) removes this issue.
- The other multi-objective scenarios hit the time limit with non-trivial MIP
  gaps (33–59%) under CBC, so their objective values are indicative rather than
  proven-optimal. The chosen production scenario is `combined_default`.

## License

MIT — see [LICENSE](LICENSE).

## Author

**mbtunccer54-bit** — [github.com/mbtunccer54-bit](https://github.com/mbtunccer54-bit)

Industrial Engineering, Istanbul Technical University · END 478E *Applied
Optimization Models* term project.
