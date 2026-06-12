"""
reporter.py
===========

Turn a solved timetable (the *production* solution, ``combined_default``) into
human-readable deliverables:

1. ``outputs/master_schedule.xlsx``      — per-slot room grids + an Overview.
2. ``outputs/plots/*.png``               — eight 300-DPI report figures.
3. ``outputs/kpi_summary.xlsx``          — one-page executive KPI sheet.
4. ``outputs/instructor_schedules.xlsx`` — weekly grid per (top-10) instructor.

All text is in English. A single program -> colour palette is shared across all
figures for visual consistency.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")  # headless backend
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from . import config
from .data_loader import Dataset, build_dataset
from .model import _prog_clean, _sem_first

logger = logging.getLogger("reporter")

NO_ROOM = "(no room)"

# Slot -> (day, time) for weekly grids. Wed has only a morning slot.
SLOT_DAYTIME: Dict[int, Tuple[str, str]] = {
    1: ("Mon", "09:30"), 2: ("Mon", "14:30"), 3: ("Tue", "09:30"),
    4: ("Tue", "14:30"), 5: ("Wed", "09:30"), 6: ("Thu", "09:30"),
    7: ("Thu", "14:30"), 8: ("Fri", "09:30"), 9: ("Fri", "14:30"),
}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
TIMES = ["09:30", "14:30"]


# --------------------------------------------------------------------------- #
# Shared style helpers
# --------------------------------------------------------------------------- #
def _set_style() -> None:
    sns.set_theme(style="whitegrid")
    plt.rcParams.update({
        "figure.dpi": 110,
        "savefig.dpi": 300,
        "font.size": 11,
        "axes.titlesize": 13,
        "axes.titleweight": "bold",
        "axes.labelsize": 11,
    })


def _program_palette(programs: List[str]) -> Dict[str, tuple]:
    """Stable program -> RGBA colour mapping shared by every figure."""
    progs = sorted(programs)
    colors = sns.color_palette("tab20", n_colors=max(len(progs), 3))
    return {p: colors[i % len(colors)] for i, p in enumerate(progs)}


def _slot_sheet_name(t: int) -> str:
    day, tm = SLOT_DAYTIME[t]
    return f"Slot{t}_{day}{tm.replace(':', '')}"


def _savefig(fig, name: str) -> Path:
    config.PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.PLOTS_DIR / name
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    logger.info("Saved plot -> %s", path.name)
    return path


# --------------------------------------------------------------------------- #
# Production solution loading + enrichment
# --------------------------------------------------------------------------- #
def load_production_solution(name: str = "combined_default") -> pd.DataFrame:
    """Load a saved scenario solution parquet by basename."""
    path = config.SOLUTIONS_DIR / f"{name}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"Production solution not found: {path}")
    return pd.read_parquet(path)


def _enrich(sol: pd.DataFrame, dataset: Dataset) -> pd.DataFrame:
    """Attach program/semester and a per-row 'used seats' + utilization."""
    off = dataset.offerings
    prog = {r["offering_id"]: _prog_clean(r["program_primary"]) for _, r in off.iterrows()}
    sem = {r["offering_id"]: _sem_first(r["semesters"]) for _, r in off.iterrows()}
    comp = {r["offering_id"]: bool(r["is_compulsory"]) for _, r in off.iterrows()}

    reason = {r["offering_id"]: r.get("slot_only_reason", "") for _, r in off.iterrows()}
    df = sol.copy()
    df["program"] = df["course_id"].map(prog)
    df["semester"] = df["course_id"].map(sem)
    df["is_compulsory"] = df["course_id"].map(comp)
    df["slot_only_reason"] = df["course_id"].map(reason).fillna("")
    df["used_seats"] = np.where(df["is_split"], df["split_share"], df["enrollment"])
    df["utilization"] = np.where(
        df["room"] != NO_ROOM, 100 * df["used_seats"] / df["capacity"], np.nan
    )
    return df


# --------------------------------------------------------------------------- #
# 1. master_schedule.xlsx
# --------------------------------------------------------------------------- #
def build_master_schedule(df: pd.DataFrame, dataset: Dataset) -> Path:
    """Write the per-slot room grids + a filterable Overview sheet."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    rooms = dataset.classrooms.sort_values("capacity", ascending=False)
    room_cap = dict(zip(rooms["room_id"], rooms["capacity"].astype(int)))

    wb = Workbook()
    wb.remove(wb.active)

    bold = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="FF305496")
    header_font = Font(bold=True, color="FFFFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")
    util_rule = ColorScaleRule(
        start_type="num", start_value=0, start_color="FF63BE7B",
        mid_type="num", mid_value=70, mid_color="FFFFEB84",
        end_type="num", end_value=100, end_color="FFF8696B",
    )

    # ---- Overview sheet (one row per course) ----------------------------- #
    ws = wb.create_sheet("Overview")
    _REASON_LABEL = {
        "online": "online course",
        "capacity": "enrollment > max room capacity",
        "havuz": "pool (havuz) course",
        "override": "no enrollment data",
    }
    agg = (
        df.groupby("course_id")
        .agg(
            course_code=("course_code", "first"),
            instructor=("instructor", "first"),
            program=("program", "first"),
            slot=("slot", "first"),
            slot_label=("slot_label", "first"),
            rooms=("room", lambda s: " + ".join(s.astype(str))),
            capacity=("capacity", "sum"),
            enrollment=("enrollment", "first"),
            pref_rank=("pref_rank", "first"),
            is_split=("is_split", "first"),
            slot_only_reason=("slot_only_reason", "first"),
        )
        .reset_index()
    )
    agg["utilization_%"] = np.where(
        agg["rooms"] != NO_ROOM,
        (100 * agg["enrollment"] / agg["capacity"]).round(1),
        np.nan,
    )
    agg["no_room_reason"] = agg["slot_only_reason"].map(_REASON_LABEL).fillna("")
    overview_cols = [
        "course_code", "instructor", "program", "slot", "slot_label",
        "rooms", "no_room_reason", "capacity", "enrollment", "utilization_%", "pref_rank", "is_split",
    ]
    ws.append(overview_cols)
    for _, r in agg.sort_values(["slot", "course_code"]).iterrows():
        ws.append([r[c] for c in overview_cols])
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(overview_cols))}{len(agg) + 1}"
    util_col = overview_cols.index("utilization_%") + 1
    ws.conditional_formatting.add(
        f"{get_column_letter(util_col)}2:{get_column_letter(util_col)}{len(agg) + 1}",
        util_rule,
    )
    for j, c in enumerate(overview_cols, 1):
        ws.column_dimensions[get_column_letter(j)].width = max(11, len(c) + 2)
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["G"].width = 34  # no_room_reason column

    # ---- one sheet per slot --------------------------------------------- #
    cols = ["Room", "Capacity", "Course", "Instructor", "Enroll", "Util%", "Note"]
    for t in config.ALL_SLOTS:
        ws = wb.create_sheet(_slot_sheet_name(t))
        ws.append([f"{config.TIME_SLOTS[t]}  (Slot {t})"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(cols)
        for cell in ws[2]:
            cell.fill = header_fill
            cell.font = header_font

        slot_rows = df[(df["slot"] == t) & (df["room"] != NO_ROOM)]
        # split index map: course -> {room: (i, n)}
        split_idx = {}
        for cid, grp in slot_rows[slot_rows["is_split"]].groupby("course_id"):
            n = len(grp)
            for i, rm in enumerate(grp["room"], 1):
                split_idx[(cid, rm)] = (i, n)

        first_data_row = ws.max_row + 1
        for room_id in rooms["room_id"]:
            hit = slot_rows[slot_rows["room"] == room_id]
            if hit.empty:
                ws.append([room_id, room_cap[room_id], "", "", "", "", ""])
                continue
            r = hit.iloc[0]
            note = ""
            if r["is_split"]:
                i, n = split_idx.get((r["course_id"], room_id), (1, 1))
                note = f"split {i}/{n}"
            ws.append([
                room_id, room_cap[room_id], r["course_code"], r["instructor"],
                int(r["used_seats"]), round(float(r["utilization"]), 1), note,
            ])
        last_data_row = ws.max_row
        for row in ws.iter_rows(min_row=first_data_row, max_row=last_data_row):
            row[2].alignment = wrap
            row[3].alignment = wrap
        ws.conditional_formatting.add(
            f"F{first_data_row}:F{last_data_row}", util_rule
        )

        # slot-only section
        so = df[(df["slot"] == t) & (df["room"] == NO_ROOM)]
        if not so.empty:
            _REASON_LABEL = {
                "online": "online course",
                "capacity": "enrollment > max room capacity",
                "havuz": "pool (havuz) course",
                "override": "no enrollment data",
            }
            ws.append([])
            ws.append(["Slot-only courses (no room)"])
            ws.cell(ws.max_row, 1).font = bold
            ws.append(["Course", "Instructor", "Enroll", "Reason (no room)"])
            for cell in ws[ws.max_row]:
                cell.font = bold
            for _, r in so.iterrows():
                enr = int(r["enrollment"]) if pd.notna(r["enrollment"]) else ""
                reason_lbl = _REASON_LABEL.get(r.get("slot_only_reason", ""), "")
                ws.append([r["course_code"], r["instructor"], enr, reason_lbl])

        widths = [12, 9, 16, 26, 8, 7, 9, 32]
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w

    path = config.OUTPUT_DIR / "master_schedule.xlsx"
    wb.save(path)
    logger.info("Saved %s (%d sheets)", path.name, len(wb.sheetnames))
    return path


# --------------------------------------------------------------------------- #
# 3. kpi_summary.xlsx
# --------------------------------------------------------------------------- #
def build_kpi_summary(df: pd.DataFrame, dataset: Dataset) -> Path:
    """One-sheet executive KPI summary."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    per_course = df.drop_duplicates("course_id")
    n = len(per_course)
    room_rows = df[df["room"] != NO_ROOM]
    util = room_rows["utilization"].dropna()
    ranks = per_course["pref_rank"]

    # cohort success: compulsory program×semester groups placed in distinct slots
    cohorts = per_course[per_course["is_compulsory"]].groupby(["program", "semester"])
    n_cohorts = squeezed = 0
    for _, g in cohorts:
        if len(g) < 2:
            continue
        n_cohorts += 1
        if g["slot"].nunique() < len(g):
            squeezed += 1

    metrics = [
        ("Total offerings", len(dataset.offerings)),
        ("Scheduled", n),
        ("Unscheduled", len(dataset.offerings) - n),
        ("pref_1 satisfaction %", round(100 * (ranks == 1).mean(), 1)),
        ("pref_2 satisfaction %", round(100 * (ranks == 2).mean(), 1)),
        ("pref_3 satisfaction %", round(100 * (ranks == 3).mean(), 1)),
        ("Rooms used", room_rows["room"].nunique()),
        ("Avg room utilization %", round(util.mean(), 1)),
        ("Min room utilization %", round(util.min(), 1)),
        ("Max room utilization %", round(util.max(), 1)),
        ("Total capacity slack (seats)", int((room_rows["capacity"] - room_rows["used_seats"]).sum())),
        ("Multi-room (split) courses", int((df[df["is_split"]].groupby("course_id")["room"].nunique() > 1).sum())),
        ("Compulsory cohorts (>=2 courses)", n_cohorts),
        ("Cohorts with a slot clash", squeezed),
        ("Cohort success rate %", round(100 * (n_cohorts - squeezed) / n_cohorts, 1) if n_cohorts else 100.0),
    ]

    wb = Workbook()
    ws = wb.active
    ws.title = "KPI Summary"
    ws.append(["Metric", "Value"])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFFFF")
        cell.fill = PatternFill("solid", fgColor="FF305496")
    for k, v in metrics:
        ws.append([k, v])

    # mini per-slot load table
    ws.append([])
    ws.append(["Slot load (courses per slot)"])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    load = df.groupby("slot")["course_id"].nunique().reindex(config.ALL_SLOTS, fill_value=0)
    ws.append(["Slot"] + [config.TIME_SLOTS[t] for t in config.ALL_SLOTS])
    ws.append(["Courses"] + [int(load[t]) for t in config.ALL_SLOTS])
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 12

    path = config.OUTPUT_DIR / "kpi_summary.xlsx"
    wb.save(path)
    logger.info("Saved %s", path.name)
    return path


# --------------------------------------------------------------------------- #
# 4. instructor_schedules.xlsx
# --------------------------------------------------------------------------- #
def build_instructor_schedules(df: pd.DataFrame, top_n: int = 10) -> Path:
    """Weekly grid per top-N instructor + a summary sheet for the rest."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    # explode instructors (a course may have two)
    recs = []
    for _, r in df.iterrows():
        for name in str(r["instructor"]).split(" / "):
            name = name.strip()
            if name:
                recs.append({**r, "single_instructor": name})
    ex = pd.DataFrame(recs)
    counts = ex.drop_duplicates(["single_instructor", "course_id"])["single_instructor"].value_counts()
    top = counts.head(top_n).index.tolist()

    wb = Workbook()
    wb.remove(wb.active)
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="FF305496")
    head_font = Font(bold=True, color="FFFFFFFF")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def safe_sheet(name: str, used: set) -> str:
        s = "".join(c for c in name if c.isalnum() or c in " _-")[:28] or "instr"
        base, i = s, 1
        while s in used:
            s = f"{base[:25]}_{i}"; i += 1
        used.add(s)
        return s

    used_names: set = set()
    for name in top:
        ws = wb.create_sheet(safe_sheet(name, used_names))
        ws.append([name])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append(["Time"] + DAYS)
        for cell in ws[2]:
            cell.fill = head_fill; cell.font = head_font
        sub = ex[ex["single_instructor"] == name]
        for tm in TIMES:
            row = [tm]
            for day in DAYS:
                slot = next((s for s, (d, t) in SLOT_DAYTIME.items() if d == day and t == tm), None)
                cell_courses = sub[sub["slot"] == slot] if slot else sub.iloc[0:0]
                txt = "\n".join(
                    f"{c['course_code']} @ {c['room']}" for _, c in cell_courses.iterrows()
                )
                row.append(txt)
            ws.append(row)
        for r in ws.iter_rows(min_row=3, max_row=ws.max_row):
            for c in r:
                c.alignment = center
        ws.column_dimensions["A"].width = 9
        for j in range(2, 7):
            ws.column_dimensions[get_column_letter(j)].width = 22

    # summary sheet for everyone
    ws = wb.create_sheet("All_instructors", 0)
    ws.append(["Instructor", "Courses", "In top-10 sheet?"])
    for cell in ws[1]:
        cell.fill = head_fill; cell.font = head_font
    for name, cnt in counts.items():
        ws.append([name, int(cnt), "yes" if name in top else ""])
    ws.column_dimensions["A"].width = 28
    ws.freeze_panes = "A2"

    path = config.OUTPUT_DIR / "instructor_schedules.xlsx"
    wb.save(path)
    logger.info("Saved %s (%d instructor sheets)", path.name, len(top))
    return path


# --------------------------------------------------------------------------- #
# 2. Plots
# --------------------------------------------------------------------------- #
def build_plots(df: pd.DataFrame, dataset: Dataset, palette: Dict[str, tuple]) -> List[Path]:
    """Generate the eight report figures."""
    _set_style()
    paths: List[Path] = []
    rooms = dataset.classrooms.sort_values("capacity", ascending=False)
    slot_labels = [config.TIME_SLOTS[t] for t in config.ALL_SLOTS]

    # (a) slot × room utilization heatmap
    room_rows = df[df["room"] != NO_ROOM]
    mat = room_rows.pivot_table(index="room", columns="slot", values="utilization", aggfunc="max")
    mat = mat.reindex(index=rooms["room_id"], columns=config.ALL_SLOTS)
    fig, ax = plt.subplots(figsize=(11, 12))
    sns.heatmap(mat, annot=True, fmt=".0f", cmap="YlOrRd", vmin=0, vmax=100,
                linewidths=.4, linecolor="lightgrey", cbar_kws={"label": "Utilization %"},
                mask=mat.isna(), ax=ax)
    ax.set_xticklabels(slot_labels, rotation=30, ha="right")
    ax.set(title="Room × Slot Utilization (%) — combined_default",
           xlabel="Time slot", ylabel="Room (by capacity)")
    fig.text(0.5, -0.02, "White = room unused in that slot. Values are seats used / capacity.",
             ha="center", fontsize=9, style="italic")
    paths.append(_savefig(fig, "slot_room_heatmap.png"))

    # (b) preference satisfaction by program (stacked %)
    per_course = df.drop_duplicates("course_id")
    pp = (per_course.groupby("program")["pref_rank"]
          .value_counts(normalize=True).unstack(fill_value=0) * 100)
    for k in (1, 2, 3):
        if k not in pp.columns:
            pp[k] = 0.0
    pp = pp[[1, 2, 3]].sort_index()
    total = (per_course["pref_rank"].value_counts(normalize=True) * 100).reindex([1, 2, 3]).fillna(0)
    pp.loc["ALL"] = [total[1], total[2], total[3]]
    fig, ax = plt.subplots(figsize=(12, 5))
    colors = ["#2ca02c", "#ff7f0e", "#d62728"]
    bottom = np.zeros(len(pp))
    for i, k in enumerate([1, 2, 3]):
        ax.bar(pp.index, pp[k], bottom=bottom, color=colors[i], label=f"pref_{k}")
        bottom += pp[k].to_numpy()
    ax.set(title="Preference Satisfaction by Program", xlabel="Program", ylabel="% of courses",
           ylim=(0, 100))
    ax.axvline(len(pp) - 1.5, color="grey", ls="--", lw=1)
    ax.legend(title="Assigned to", ncol=3, loc="lower right")
    plt.xticks(rotation=45, ha="right")
    paths.append(_savefig(fig, "preference_satisfaction.png"))

    # (c) slot load: combined_default vs F1_only
    load_prod = df.groupby("slot")["course_id"].nunique().reindex(config.ALL_SLOTS, fill_value=0)
    fig, ax = plt.subplots(figsize=(11, 5))
    x = np.arange(len(config.ALL_SLOTS))
    try:
        f1 = _enrich(load_production_solution("F1_pref_only"), dataset)
        load_f1 = f1.groupby("slot")["course_id"].nunique().reindex(config.ALL_SLOTS, fill_value=0)
        ax.bar(x - 0.2, load_f1.to_numpy(), 0.4, label="F1_only", color="#9467bd")
        ax.bar(x + 0.2, load_prod.to_numpy(), 0.4, label="combined_default", color="#1f77b4")
    except FileNotFoundError:
        ax.bar(x, load_prod.to_numpy(), 0.6, label="combined_default", color="#1f77b4")
    ax.set_xticks(x); ax.set_xticklabels(slot_labels, rotation=30, ha="right")
    ax.set(title="Slot Load: combined_default vs F1_only", xlabel="Time slot",
           ylabel="# courses")
    ax.legend()
    paths.append(_savefig(fig, "slot_load_distribution.png"))

    # (d) capacity utilization distribution
    util = room_rows["utilization"].dropna()
    fig, ax = plt.subplots(figsize=(10, 5))
    sns.histplot(util, bins=20, color="#1f77b4", ax=ax)
    ax.axvline(util.mean(), color="red", ls="--", label=f"mean {util.mean():.1f}%")
    ax.axvline(util.median(), color="green", ls=":", label=f"median {util.median():.1f}%")
    ax.set(title="Room Utilization Distribution", xlabel="Utilization %", ylabel="# room-uses")
    ax.legend()
    paths.append(_savefig(fig, "capacity_utilization_dist.png"))

    # (e) cohort view: program × semester, annotate assigned slots
    comp = per_course[per_course["is_compulsory"] & per_course["semester"].notna()].copy()
    comp["semester"] = comp["semester"].astype(int)
    count = comp.pivot_table(index="program", columns="semester", values="course_id", aggfunc="count")
    annot = comp.groupby(["program", "semester"])["slot"].apply(
        lambda s: ",".join(map(str, sorted(s)))
    ).unstack()
    annot = annot.reindex(index=count.index, columns=count.columns).fillna("")
    fig, ax = plt.subplots(figsize=(11, 7))
    sns.heatmap(count, annot=annot.values, fmt="", cmap="Blues", linewidths=.5,
                cbar_kws={"label": "# compulsory courses"}, ax=ax)
    ax.set(title="Compulsory Cohorts: count (colour) & assigned slots (text)",
           xlabel="Semester", ylabel="Program")
    # highlight ISL sem4 & sem6
    if "ISL" in list(count.index):
        yi = list(count.index).index("ISL")
        for sem in (4, 6):
            if sem in list(count.columns):
                xi = list(count.columns).index(sem)
                ax.add_patch(plt.Rectangle((xi, yi), 1, 1, fill=False, edgecolor="red", lw=3))
    fig.text(0.5, -0.02, "Red boxes: ISL sem4 & sem6 (the tightest cohorts, 8 courses each).",
             ha="center", fontsize=9, style="italic")
    paths.append(_savefig(fig, "cohort_view.png"))

    # (f) top-10 instructor load
    recs = []
    for _, r in per_course.iterrows():
        for name in str(r["instructor"]).split(" / "):
            if name.strip():
                recs.append(name.strip())
    load = pd.Series(recs).value_counts().head(10)[::-1]
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.barh(load.index, load.to_numpy(), color="#4c72b0")
    for i, v in enumerate(load.to_numpy()):
        ax.text(v + 0.05, i, str(int(v)), va="center")
    ax.set(title="Top-10 Instructors by Course Load", xlabel="# courses", ylabel="")
    paths.append(_savefig(fig, "instructor_load_top10.png"))

    # (g) split analysis
    split_rooms = df[df["is_split"]].groupby("course_id")["room"].nunique()
    dist = split_rooms.value_counts().reindex([1, 2, 3], fill_value=0)
    fig, ax = plt.subplots(figsize=(7, 5))
    bars = ax.bar([f"{k} room(s)" for k in dist.index], dist.to_numpy(),
                  color=["#8c8c8c", "#55a868", "#c44e52"])
    for b, v in zip(bars, dist.to_numpy()):
        ax.text(b.get_x() + b.get_width() / 2, v + 0.2, str(int(v)), ha="center")
    ax.set(title=f"Split-eligible Courses: rooms actually used (n={int(dist.sum())})",
           ylabel="# courses")
    paths.append(_savefig(fig, "split_analysis.png"))

    # (h) objective Pareto (F1 vs F2) across scenarios
    try:
        comp_df = pd.read_parquet(config.SCENARIOS_COMPARISON)
        pdf = comp_df[comp_df["feasible"] & comp_df["F1_value"].notna()].copy()
        fig, ax = plt.subplots(figsize=(9, 6))
        ax.scatter(pdf["F1_value"], pdf["F2_value"], s=80, color="#1f77b4", zorder=3)
        for _, r in pdf.iterrows():
            is_prod = r["scenario"] == "combined_default"
            ax.scatter(r["F1_value"], r["F2_value"], s=320 if is_prod else 0,
                       facecolors="none", edgecolors="red", lw=2, zorder=4)
            ax.annotate(r["scenario"], (r["F1_value"], r["F2_value"]),
                        textcoords="offset points", xytext=(8, 5), fontsize=9,
                        fontweight="bold" if is_prod else "normal")
        ax.set(title="Objective Trade-off: F1 (pref penalty) vs F2 (capacity waste)",
               xlabel="F1 — preference dissatisfaction (lower better)",
               ylabel="F2 — capacity waste (lower better)")
        fig.text(0.5, -0.02, "Red circle = chosen production scenario (combined_default).",
                 ha="center", fontsize=9, style="italic")
        paths.append(_savefig(fig, "objective_pareto.png"))
    except (FileNotFoundError, KeyError) as exc:
        logger.warning("Skipped Pareto plot: %s", exc)

    return paths


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def generate_report(production: str = "combined_default", dataset: Optional[Dataset] = None) -> Dict[str, object]:
    """Build every deliverable for the chosen production solution."""
    dataset = dataset or build_dataset()
    sol = load_production_solution(production)
    df = _enrich(sol, dataset)
    palette = _program_palette(sorted(df["program"].dropna().unique()))

    outputs = {
        "master_schedule": build_master_schedule(df, dataset),
        "kpi_summary": build_kpi_summary(df, dataset),
        "instructor_schedules": build_instructor_schedules(df),
        "plots": build_plots(df, dataset, palette),
    }
    return outputs


def export_offerings_solution(
    production: str = "combined_default", dataset: Optional[Dataset] = None
) -> dict:
    """Append Slot + Room columns to the original Offerings file (submission format).

    Produces the exact deliverable requested for Ninova: the original
    ``Offerings.txt`` with two appended columns —

        ... pref_1  pref_2  pref_3  Slot  Room

    One row per offering. Split courses list every room (with the seat share in
    parentheses); pool / slot-only courses get ``-`` for the room.

    Outputs both a tab-separated ``.txt`` (same cp1254 encoding as the source,
    so Turkish names stay intact) and a convenience ``.xlsx``.
    """
    dataset = dataset or build_dataset()
    sol = load_production_solution(production)

    slot_of: Dict[str, int] = {}
    rooms_of: Dict[str, List[str]] = {}
    for _, r in sol.iterrows():
        cid = r["course_id"]
        slot_of[cid] = int(r["slot"])
        if r["room"] != NO_ROOM:
            share = int(r["split_share"]) if pd.notna(r["split_share"]) else None
            label = f"{r['room']}({share})" if (r["is_split"] and share is not None) else r["room"]
            rooms_of.setdefault(cid, []).append(label)

    def room_str(cid: str) -> str:
        rs = rooms_of.get(cid)
        return " + ".join(sorted(rs)) if rs else "-"

    # ---- faithful .txt (append to the raw source, same encoding) -------- #
    enc = config.FILE_ENCODINGS["offerings"]
    lines = config.OFFERINGS_FILE.read_text(encoding=enc).splitlines()
    out_lines = [lines[0].rstrip("\r\n") + "\tSlot\tRoom"]
    for line in lines[1:]:
        if not line.strip():
            continue
        cid = line.split("\t")[0].strip()
        out_lines.append(f"{line.rstrip()}\t{slot_of.get(cid, '')}\t{room_str(cid)}")
    txt_path = config.OUTPUT_DIR / "Offerings_solution.txt"
    txt_path.write_text("\n".join(out_lines) + "\n", encoding=enc)

    # ---- convenience .xlsx ---------------------------------------------- #
    off = dataset.offerings
    rows = []
    for _, r in off.iterrows():
        cid = r["offering_id"]
        rows.append({
            "ID": cid,
            "course_code": r["course_code"],
            "instructor_1": r["instructor_1"],
            "instructor_2": r["instructor_2"],
            "pref_1": int(r["pref_1"]) if pd.notna(r["pref_1"]) else "",
            "pref_2": int(r["pref_2"]) if pd.notna(r["pref_2"]) else "",
            "pref_3": int(r["pref_3"]) if pd.notna(r["pref_3"]) else "",
            "Slot": slot_of.get(cid, ""),
            "Room": room_str(cid),
        })
    xlsx_path = config.OUTPUT_DIR / "Offerings_solution.xlsx"
    pd.DataFrame(rows).to_excel(xlsx_path, index=False)

    logger.info("Saved %s and %s (%d offerings)", txt_path.name, xlsx_path.name, len(out_lines) - 1)
    return {"txt": txt_path, "xlsx": xlsx_path}


if __name__ == "__main__":
    from .data_loader import setup_logging

    setup_logging("INFO")
    out = generate_report()
    print("\nGenerated deliverables:")
    for k, v in out.items():
        if isinstance(v, list):
            print(f"  {k}:")
            for p in v:
                print(f"    - {p}")
        else:
            print(f"  {k}: {v}")
