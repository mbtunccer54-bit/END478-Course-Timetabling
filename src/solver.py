"""
solver.py
=========

Run the timetabling model: pick a backend (Gurobi if available, else CBC),
solve, extract a tidy solution, compute KPIs, and — when a model is infeasible —
run a manual IIS-style diagnosis.

Key entry points
----------------
* :func:`solve_model`        — solve one already-built model.
* :func:`extract_solution`   — turn variable values into a tidy DataFrame.
* :func:`diagnose`           — locate the binding constraint group.
* :func:`run_all_scenarios`  — solve the six comparison scenarios (Step 8).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pulp

from . import config
from .data_loader import Dataset
from .model import (
    TimetableModel,
    _course_prefs,
    _prog_clean,
    _sem_first,
    build_model,
    diagnose_infeasibility,
)

logger = logging.getLogger("solver")


# --------------------------------------------------------------------------- #
# Result container
# --------------------------------------------------------------------------- #
@dataclass
class SolveResult:
    """Outcome of a single solve."""

    scenario: str
    solver_name: str
    status: str
    solve_time: float
    objective_value: Optional[float]
    mip_gap: Optional[float]
    f_values: Dict[str, float] = field(default_factory=dict)
    kpis: Dict[str, float] = field(default_factory=dict)
    solution: Optional[pd.DataFrame] = None
    solution_path: Optional[Path] = None

    @property
    def feasible(self) -> bool:
        return self.solution is not None and not self.solution.empty


# --------------------------------------------------------------------------- #
# Solver selection
# --------------------------------------------------------------------------- #
def _make_solver(
    time_limit: int, mip_gap: float, threads: int, log_path: Path
) -> Tuple[pulp.LpSolver, str]:
    """Return a configured PuLP solver and its name, honoring SOLVER_PREFERENCE."""
    pref = (config.SOLVER_PREFERENCE or "auto").lower()

    if pref in ("auto", "gurobi"):
        try:
            import gurobipy  # noqa: F401

            solver = pulp.GUROBI(
                msg=True, timeLimit=time_limit, gapRel=mip_gap, threads=threads
            )
            if solver.available():
                logger.info("Solver backend: Gurobi.")
                return solver, "gurobi"
            raise RuntimeError("Gurobi import ok but solver not available")
        except Exception as exc:  # pragma: no cover - depends on environment
            msg = "Gurobi unavailable (%s); falling back to CBC." % exc
            (logger.warning if pref == "gurobi" else logger.info)(msg)

    kwargs = dict(msg=True, timeLimit=time_limit, gapRel=mip_gap, logPath=str(log_path))
    if threads and threads > 0:
        kwargs["threads"] = threads
    solver = pulp.PULP_CBC_CMD(**kwargs)
    logger.info("Solver backend: CBC.")
    return solver, "cbc"


def _extract_mip_gap(tm: TimetableModel, solver_name: str) -> Optional[float]:
    """Best-effort relative MIP gap (Gurobi exposes it; CBC does not via PuLP)."""
    if solver_name == "gurobi":
        try:
            return float(tm.problem.solverModel.MIPGap)
        except Exception:
            return None
    return None


def _parse_cbc_log(log_path: Path) -> Tuple[bool, Optional[float]]:
    """Parse a CBC log for (proven_optimal, relative_gap).

    CBC prints lines like ``... NN best solution, best possible MM`` and a final
    ``Result - Optimal solution found`` / ``... Stopped on time limit``. We use
    the last best/possible pair to estimate the gap when the run is not proven
    optimal.
    """
    import re

    if not log_path.exists():
        return False, None
    try:
        text = log_path.read_text(errors="ignore")
    except Exception:
        return False, None

    proven = "Optimal solution found" in text or "Result - Optimal" in text
    if proven:
        return True, 0.0

    matches = re.findall(r"([-\d.eE+]+)\s+best solution, best possible\s+([-\d.eE+]+)", text)
    if matches:
        try:
            best, possible = float(matches[-1][0]), float(matches[-1][1])
            denom = abs(best) if abs(best) > 1e-9 else 1.0
            return False, abs(best - possible) / denom
        except Exception:
            return False, None
    return False, None


# --------------------------------------------------------------------------- #
# Solve
# --------------------------------------------------------------------------- #
def solve_model(
    tm: TimetableModel,
    dataset: Dataset,
    scenario_name: Optional[str] = None,
    time_limit: Optional[int] = None,
    mip_gap: Optional[float] = None,
    save: bool = True,
    log_dir: Optional[Path] = None,
    solution_name: Optional[str] = None,
) -> SolveResult:
    """Solve a built model and return a :class:`SolveResult`.

    Args:
        tm: Built model from :func:`model.build_model` (carries the LpProblem
            and all variable dicts).
        dataset: The prepared data set.
        scenario_name: Label for logs/outputs; defaults to ``tm.objective``.
        time_limit: Override solver time limit (s).
        mip_gap: Override relative MIP gap.
        save: Write the extracted solution to parquet.
        log_dir: Directory for the solver log (defaults to ``config.LOG_DIR``).
        solution_name: Fixed basename for the saved solution (no timestamp).
    """
    scenario_name = scenario_name or tm.objective
    time_limit = time_limit or config.SOLVER_TIME_LIMIT
    mip_gap = config.MIP_GAP if mip_gap is None else mip_gap

    log_dir = log_dir or config.LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = log_dir / f"solver_{scenario_name}_{ts}.log"

    solver, solver_name = _make_solver(time_limit, mip_gap, config.THREADS, log_path)
    logger.info(
        "Solving scenario '%s' (limit=%ss, gap=%.0f%%)...",
        scenario_name,
        time_limit,
        mip_gap * 100,
    )

    t0 = time.perf_counter()
    tm.problem.solve(solver)
    elapsed = time.perf_counter() - t0

    status = pulp.LpStatus[tm.problem.status]
    obj = pulp.value(tm.problem.objective)
    n_assigned = sum(1 for v in tm.x.values() if (v.value() or 0) > 0.5)
    # "Not Solved" means CBC stopped before finding an INTEGER incumbent — the
    # variable values are the (fractional) LP relaxation, not a usable schedule.
    feasible = status not in ("Infeasible", "Unbounded", "Not Solved") and obj is not None and (
        n_assigned > 0 or any((v.value() or 0) > 0.5 for v in tm.z.values())
    )
    # MIP gap: Gurobi exposes it directly; for CBC parse it from the log.
    gap = _extract_mip_gap(tm, solver_name)
    proven_optimal, parsed_gap = _parse_cbc_log(log_path)
    if gap is None:
        gap = parsed_gap
    # Refine the status text: CBC may stop on the time limit with a feasible sol.
    status_text = status
    if feasible and status == "Optimal" and not proven_optimal and gap:
        status_text = f"Feasible (gap {gap*100:.1f}%)"

    logger.info(
        "Scenario '%s': status=%s, time=%.1fs, objective=%s, gap=%s",
        scenario_name,
        status_text if feasible else status + " (no solution)",
        elapsed,
        f"{obj:.2f}" if obj is not None else "n/a",
        f"{gap*100:.1f}%" if gap is not None else "n/a",
    )

    result = SolveResult(
        scenario=scenario_name,
        solver_name=solver_name,
        status=status_text,
        solve_time=elapsed,
        objective_value=obj,
        mip_gap=gap,
    )

    if not feasible:
        logger.warning("No feasible solution for '%s'; running diagnosis.", scenario_name)
        return result

    sol = extract_solution(tm, dataset, scenario_name, save=save, solution_name=solution_name)
    result.solution = sol
    if save:
        result.solution_path = _last_solution_path
    result.f_values = compute_objective_values(tm, dataset, sol)
    result.kpis = compute_kpis(sol, dataset, result.f_values)
    return result


# --------------------------------------------------------------------------- #
# Solution extraction
# --------------------------------------------------------------------------- #
_last_solution_path: Optional[Path] = None


def extract_solution(
    tm: TimetableModel,
    dataset: Dataset,
    scenario_name: str = "solution",
    save: bool = True,
    solution_name: Optional[str] = None,
) -> pd.DataFrame:
    """Turn solved variable values into a tidy schedule DataFrame.

    One row per (course, room) assignment. Split courses yield several rows
    (``split_share`` = students in that room); slot-only courses get
    ``room = "(no room)"`` and ``capacity = NaN``.
    """
    global _last_solution_path
    off = dataset.offerings
    rooms = dataset.classrooms
    by_id = {r["offering_id"]: r for _, r in off.iterrows()}
    cap = dict(zip(rooms["room_id"], rooms["capacity"].astype(int)))

    def instr(row: pd.Series) -> str:
        names = [n for n in (row["instructor_1"], row["instructor_2"]) if isinstance(n, str) and n]
        return " / ".join(names)

    rows: List[dict] = []

    # Room courses (x), with split shares (y).
    chosen: Dict[str, List[Tuple[str, int]]] = {}
    for (c, r, t), var in tm.x.items():
        if (var.value() or 0) > 0.5:
            chosen.setdefault(c, []).append((r, t))
    for c, rts in chosen.items():
        row = by_id[c]
        prefs = _course_prefs(row)
        for (r, t) in rts:
            share = np.nan
            if (c, r, t) in tm.y:
                yv = tm.y[(c, r, t)].value()
                share = int(round(yv)) if yv is not None else np.nan
            rows.append(
                {
                    "course_id": c,
                    "course_code": row["course_code"],
                    "instructor": instr(row),
                    "slot": t,
                    "slot_label": config.TIME_SLOTS[t],
                    "room": r,
                    "capacity": cap[r],
                    "enrollment": int(row["enrollment"]) if pd.notna(row["enrollment"]) else np.nan,
                    "is_split": bool(row["needs_split"]),
                    "split_share": share,
                    "pref_rank": prefs.get(t),
                }
            )

    # Slot-only courses (z).
    for (c, t), var in tm.z.items():
        if (var.value() or 0) > 0.5:
            row = by_id[c]
            prefs = _course_prefs(row)
            rows.append(
                {
                    "course_id": c,
                    "course_code": row["course_code"],
                    "instructor": instr(row),
                    "slot": t,
                    "slot_label": config.TIME_SLOTS[t],
                    "room": "(no room)",
                    "capacity": np.nan,
                    "enrollment": int(row["enrollment"]) if pd.notna(row["enrollment"]) else np.nan,
                    "is_split": False,
                    "split_share": np.nan,
                    "pref_rank": prefs.get(t),
                }
            )

    df = pd.DataFrame(rows).sort_values(["slot", "room"]).reset_index(drop=True)

    if save:
        config.SOLUTIONS_DIR.mkdir(parents=True, exist_ok=True)
        if solution_name:
            path = config.SOLUTIONS_DIR / f"{solution_name}.parquet"
        else:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = config.SOLUTIONS_DIR / f"{scenario_name}_{ts}.parquet"
        df.to_parquet(path, index=False)
        _last_solution_path = path
        logger.info("Saved solution -> %s (%d rows)", path.name, len(df))
    return df


# --------------------------------------------------------------------------- #
# KPIs / objective values from a solution
# --------------------------------------------------------------------------- #
def compute_objective_values(
    tm: TimetableModel, dataset: Dataset, sol: pd.DataFrame
) -> Dict[str, float]:
    """Recompute F1..F4 from the realized solution (independent of the chosen objective)."""
    # F1 — preference penalty (one count per course).
    per_course = sol.drop_duplicates("course_id")
    f1 = float(
        sum(config.PREF_WEIGHTS.get(int(r), 0.0) for r in per_course["pref_rank"].dropna())
    )

    # F2 — capacity waste over room rows.
    room_rows = sol[sol["room"] != "(no room)"]
    used = np.where(
        room_rows["is_split"], room_rows["split_share"], room_rows["enrollment"]
    )
    f2 = float((room_rows["capacity"].to_numpy() - used).sum())

    # F3 — distinct rooms used.
    f3 = float(room_rows["room"].nunique())

    # F4 — soft overlap penalty (sum of o variables).
    f4 = float(sum((v.value() or 0) for v in tm.o.values()))

    return {"F1": f1, "F2": f2, "F3": f3, "F4": f4}


def compute_kpis(
    sol: pd.DataFrame, dataset: Dataset, f_values: Dict[str, float]
) -> Dict[str, float]:
    """Full KPI/metric set for one scenario (used by the comparison table)."""
    off = dataset.offerings
    prog_of = {
        r["offering_id"]: _prog_clean(r["program_primary"]) for _, r in off.iterrows()
    }

    per_course = sol.drop_duplicates("course_id")
    n = len(per_course)
    ranks = per_course["pref_rank"]
    p1, p2, p3 = (int((ranks == k).sum()) for k in (1, 2, 3))

    # Room utilization (per room-use occupancy).
    room_rows = sol[sol["room"] != "(no room)"]
    caps = room_rows["capacity"].to_numpy(dtype=float)
    used = np.where(
        room_rows["is_split"], room_rows["split_share"], room_rows["enrollment"]
    ).astype(float)
    occ = (used / caps) if len(room_rows) else np.array([0.0])

    # Per-slot load (distinct courses) -> congestion + balance.
    per_slot = sol.groupby("slot")["course_id"].nunique()
    per_slot = per_slot.reindex(config.ALL_SLOTS, fill_value=0)

    # Split courses that actually used more than one room.
    split_rooms = (
        sol[sol["is_split"]].groupby("course_id")["room"].nunique()
    )
    split_used = int((split_rooms > 1).sum())

    # Graduate overlap: extra graduate courses sharing a slot within a program.
    grad = per_course[per_course["course_id"].map(prog_of).isin(config.GRADUATE_PROGRAMS)].copy()
    grad["prog"] = grad["course_id"].map(prog_of)
    grad_overlap = int(
        grad.groupby(["prog", "slot"])["course_id"].count().sub(1).clip(lower=0).sum()
    )

    return {
        "courses_scheduled": n,
        "pref_1_pct": round(100 * p1 / n, 1) if n else 0.0,
        "pref_2_pct": round(100 * p2 / n, 1) if n else 0.0,
        "pref_3_pct": round(100 * p3 / n, 1) if n else 0.0,
        "rooms_used": int(f_values["F3"]),
        "avg_utilization_pct": round(100 * float(occ.mean()), 1),
        "min_utilization_pct": round(100 * float(occ.min()), 1),
        "total_capacity_slack": int(f_values["F2"]),
        "max_courses_per_slot": int(per_slot.max()),
        "split_courses_used": split_used,
        "graduate_overlap_count": grad_overlap,
        "balance_score": round(float(per_slot.std(ddof=0)), 2),
        "F1_value": round(f_values["F1"], 1),
        "F2_value": round(f_values["F2"], 1),
        "F3_value": round(f_values["F3"], 1),
        "F4_value": round(f_values["F4"], 1),
    }


# --------------------------------------------------------------------------- #
# Infeasibility diagnosis (manual IIS-style)
# --------------------------------------------------------------------------- #
def diagnose(dataset: Dataset, objective: str = "F1", time_limit: int = 60) -> Dict:
    """Locate the binding constraint group by progressively relaxing them.

    Relaxation order: C6 (cohort) -> +C5 (instructor) -> +C3 (capacity).
    Also prints the ISL-sem4 assignment matrix and, if Gurobi is present, an IIS.

    Returns:
        Dict mapping each relaxation step to its resulting status.
    """
    logger.info("Running infeasibility diagnosis (objective=%s)...", objective)

    # Capacity pigeonhole check first — it is the most common structural cause
    # and the relaxation ladder below cannot reveal it.
    _capacity_bottleneck(dataset)

    relax_steps = [
        ("none", set()),
        ("relax C6", {"C6_cohort_compulsory"}),
        ("relax C6+C5", {"C6_cohort_compulsory", "C5_instructor"}),
        ("relax C6+C5+C3", {"C6_cohort_compulsory", "C5_instructor", "C3_split_demand", "C3_split_cap"}),
        # C2 (room-slot uniqueness) and C11 (room-use cap) together encode the
        # room-capacity packing; relax both to test if rooms are the bottleneck.
        ("relax +room packing (C2,C11)",
         {"C6_cohort_compulsory", "C5_instructor", "C3_split_demand",
          "C3_split_cap", "C2_room_slot_unique", "C11_u_link"}),
    ]
    results: Dict[str, str] = {}
    for label, relax in relax_steps:
        tm = build_model(dataset, objective=objective, relax=relax)
        solver, _ = _make_solver(time_limit, config.MIP_GAP, config.THREADS,
                                 config.LOG_DIR / "diagnose.log")
        tm.problem.solve(solver)
        status = pulp.LpStatus[tm.problem.status]
        results[label] = status
        logger.info("  [%s] -> %s", label, status)
        if status == "Optimal":
            logger.info("  Feasible after '%s' => that group is binding.", label)
            break

    print("\nInfeasibility relaxation ladder:")
    for label, status in results.items():
        print(f"   {label:<16}: {status}")

    _print_cohort_matrix(dataset, program="ISL", semester=4)

    # Gurobi IIS, if available.
    try:
        import gurobipy  # noqa: F401

        print("\n(Gurobi detected — computeIIS() can be run for an exact IIS.)")
    except Exception:
        pass

    return results


def _capacity_bottleneck(dataset: Dataset) -> List[dict]:
    """Detect room-capacity pigeonholes: courses needing big rooms vs supply.

    Eligible rooms are nested by capacity, so for each prefix of the largest
    ``R`` rooms we compare the number of (non-split, non-slot-only) courses that
    *must* use one of them — i.e. enrollment greater than the next room's
    capacity — against the supply ``R × n_slots``. A positive deficit is a
    guaranteed infeasibility independent of preferences.
    """
    off = dataset.offerings
    rooms = dataset.classrooms
    n_slots = len(config.ALL_SLOTS)
    caps = sorted(rooms["capacity"].astype(int).tolist(), reverse=True)

    enrollments = [
        int(r["enrollment"])
        for _, r in off.iterrows()
        if not r["is_slot_only"] and not r["needs_split"] and pd.notna(r["enrollment"])
    ]

    deficits: List[dict] = []
    for R in range(1, len(caps)):
        threshold = caps[R]  # capacity of the largest room NOT in the top R
        demand = sum(1 for e in enrollments if e > threshold)
        supply = R * n_slots
        if demand > supply:
            deficits.append(
                {
                    "top_rooms": R,
                    "min_capacity": caps[R - 1],
                    "need_room_gt": threshold,
                    "demand": demand,
                    "supply": supply,
                    "deficit": demand - supply,
                }
            )

    print("\nRoom-capacity bottleneck check:")
    if not deficits:
        print("   no capacity pigeonhole found.")
    else:
        for d in deficits:
            print(
                f"   {d['demand']} courses need a room > {d['need_room_gt']} seats "
                f"(top {d['top_rooms']} rooms), but supply = {d['top_rooms']}×{n_slots} "
                f"= {d['supply']}  ->  DEFICIT {d['deficit']}"
            )
    return deficits


def _print_cohort_matrix(dataset: Dataset, program: str, semester: int) -> None:
    """Print the course × preferred-slot incidence for one compulsory cohort."""
    off = dataset.offerings
    rows = []
    for _, row in off.iterrows():
        if not row["is_compulsory"]:
            continue
        if _prog_clean(row["program_primary"]) != program:
            continue
        if _sem_first(row["semesters"]) != semester:
            continue
        prefs = _course_prefs(row)
        rows.append((row["course_code"], sorted(prefs.keys())))
    if not rows:
        return
    print(f"\n{program} sem{semester} compulsory cohort — course -> preferred slots:")
    union = sorted({t for _, ts in rows for t in ts})
    for code, ts in rows:
        marks = " ".join(str(t) if t in ts else "." for t in union)
        print(f"   {code:<10} [{marks}]")
    print(f"   {len(rows)} courses competing for slots {union} "
          f"(need {len(rows)} distinct).")


# --------------------------------------------------------------------------- #
# Scenario runner (Step 8)
# --------------------------------------------------------------------------- #
# Columns where a LOWER value is better (for xlsx colour scales). The rest of
# the numeric columns are "higher is better".
_LOWER_BETTER = {
    "runtime_seconds", "mip_gap", "F1_value", "F2_value", "F3_value", "F4_value",
    "rooms_used", "total_capacity_slack", "max_courses_per_slot",
    "graduate_overlap_count", "balance_score", "pref_3_pct",
}
_HIGHER_BETTER = {
    "pref_1_pct", "pref_2_pct", "avg_utilization_pct", "min_utilization_pct",
    "split_courses_used",
}


def run_all_scenarios(dataset: Dataset) -> pd.DataFrame:
    """Solve every scenario in ``config.SCENARIOS`` independently and compare.

    Each scenario rebuilds a fresh model (no warm start), runs with its own time
    limit, saves its own parquet/log, and the per-scenario metrics are gathered
    into a comparison DataFrame written to parquet + a colour-formatted xlsx.
    """
    import gc

    config.SOLVER_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    for spec in config.SCENARIOS:
        name, weights, tlim = spec["name"], spec["weights"], spec["time_limit"]
        logger.info("=== Scenario: %s  weights=%s  limit=%ss ===", name, weights, tlim)

        tm = build_model(dataset, objective="F_combined", weights=weights)
        res = solve_model(
            tm,
            dataset,
            scenario_name=name,
            time_limit=tlim,
            log_dir=config.SOLVER_LOGS_DIR,
            solution_name=name,
        )
        row = {
            "scenario": name,
            "solver_status": res.status,
            "runtime_seconds": round(res.solve_time, 1),
            "mip_gap": round(res.mip_gap, 4) if res.mip_gap is not None else None,
            "feasible": res.feasible,
        }
        if res.feasible:
            row.update(res.kpis)
        records.append(row)

        # Release the (large) model before building the next one.
        del tm, res
        gc.collect()

    comparison = pd.DataFrame(records)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    comparison.to_parquet(config.SCENARIOS_COMPARISON, index=False)
    _write_comparison_xlsx(comparison, config.SCENARIOS_COMPARISON_XLSX)
    logger.info(
        "Saved scenario comparison -> %s (+ xlsx)", config.SCENARIOS_COMPARISON.name
    )
    return comparison


def _write_comparison_xlsx(df: pd.DataFrame, path: Path) -> None:
    """Write the comparison table to xlsx with green=good / red=bad colour scales."""
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    df.to_excel(path, index=False, sheet_name="scenarios")

    import openpyxl

    wb = openpyxl.load_workbook(path)
    ws = wb["scenarios"]
    ws.freeze_panes = "B2"
    for cell in ws[1]:
        cell.font = Font(bold=True)

    n_rows = len(df)
    green, red = "FF63BE7B", "FFF8696B"
    for j, col in enumerate(df.columns, start=1):
        if col not in _LOWER_BETTER and col not in _HIGHER_BETTER:
            continue
        letter = get_column_letter(j)
        rng = f"{letter}2:{letter}{n_rows + 1}"
        if col in _LOWER_BETTER:
            lo, hi = green, red  # low value -> green
        else:
            lo, hi = red, green  # low value -> red
        ws.conditional_formatting.add(
            rng,
            ColorScaleRule(start_type="min", start_color=lo,
                           end_type="max", end_color=hi),
        )
    for j, col in enumerate(df.columns, start=1):
        ws.column_dimensions[get_column_letter(j)].width = max(12, len(str(col)) + 2)
    wb.save(path)


# --------------------------------------------------------------------------- #
# CLI: solve ONLY F1 (feasibility sanity check) — Step 5 deliverable.
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from .data_loader import build_dataset, setup_logging

    setup_logging("INFO")
    ds = build_dataset()
    tm = build_model(ds, objective="F1")
    res = solve_model(tm, ds, scenario_name="F1")

    print("\n" + "=" * 60)
    print(f" F1 SOLVE RESULT — status: {res.status} ({res.solver_name})")
    print("=" * 60)
    print(f" Solve time      : {res.solve_time:.1f}s")
    print(f" Objective (F1)  : {res.objective_value}")
    if res.feasible:
        for k, v in res.kpis.items():
            print(f" {k:<18}: {v}")
        print(f"\n Solution saved  : {res.solution_path}")
    else:
        diagnose(ds, objective="F1")
    print("=" * 60)
