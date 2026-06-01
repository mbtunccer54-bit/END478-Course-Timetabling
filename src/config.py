"""
config.py
=========

Central configuration for the END 478E course-timetabling optimization project.

Holds:
    * File paths (data, outputs, logs)
    * Time-slot encoding / mapping
    * Per-file text encodings (the three source files do NOT share one encoding!)
    * Program groupings used by the conflict constraints
    * Objective-function weights for the combined model
    * Manual data corrections requested in the project brief

Every other module imports its constants from here so that there is a single
source of truth.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Set

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
# Project root = parent of the `src/` directory that contains this file.
ROOT_DIR: Path = Path(__file__).resolve().parents[1]

DATA_DIR: Path = ROOT_DIR / "data"
OUTPUT_DIR: Path = ROOT_DIR / "outputs"
PLOTS_DIR: Path = OUTPUT_DIR / "plots"
LOG_DIR: Path = ROOT_DIR / "logs"

CLASSROOMS_FILE: Path = DATA_DIR / "Classrooms.txt"
OFFERINGS_FILE: Path = DATA_DIR / "Offerings.txt"
CURRICULUM_FILE: Path = DATA_DIR / "Curriculum.txt"

SCHEDULE_XLSX: Path = OUTPUT_DIR / "schedule.xlsx"

# --------------------------------------------------------------------------- #
# File encodings
# --------------------------------------------------------------------------- #
# IMPORTANT: the three raw files were exported with different encodings.
#   * Offerings.txt  -> Windows-1254 (Turkish). It FAILS to decode as UTF-8.
#   * Curriculum.txt -> UTF-8 (contains characters that are invalid in cp1254).
#   * Classrooms.txt -> pure ASCII (any of the above works).
# Using the wrong encoding silently corrupts Turkish instructor names, which in
# turn breaks the instructor-conflict constraint, so we pin them explicitly.
FILE_ENCODINGS: Dict[str, str] = {
    "classrooms": "utf-8",
    "offerings": "cp1254",
    "curriculum": "utf-8",
}

# --------------------------------------------------------------------------- #
# Time-slot encoding
# --------------------------------------------------------------------------- #
# pref_1/pref_2/pref_3 in Offerings.txt reference these nine slots.
TIME_SLOTS: Dict[int, str] = {
    1: "Mon 9:30",
    2: "Mon 14:30",
    3: "Tue 9:30",
    4: "Tue 14:30",
    5: "Wed 9:30",
    6: "Thu 9:30",
    7: "Thu 14:30",
    8: "Fri 9:30",
    9: "Fri 14:30",
}
ALL_SLOTS: List[int] = list(TIME_SLOTS.keys())
VALID_PREF_MIN: int = 1
VALID_PREF_MAX: int = 9

# --------------------------------------------------------------------------- #
# Computer-lab rooms (also detectable via `special == "computer lab"`)
# --------------------------------------------------------------------------- #
COMPUTER_LAB_ROOMS: Set[str] = {"ISB 101", "ISB 110", "MSB B20"}

# --------------------------------------------------------------------------- #
# Program groupings (used by the cohort / level conflict constraints)
# --------------------------------------------------------------------------- #
# Graduate programs: their courses may not collide *within the program*.
GRADUATE_PROGRAMS: Set[str] = {"ISS", "MHY", "BVA", "IKE", "IKY"}
# Minor programs.
MINOR_PROGRAMS: Set[str] = {"BHB", "SUS"}
# UOLP (dual-degree) programs.
UOLP_PROGRAMS: Set[str] = {"SED", "SIS"}
# Main undergraduate programs.
UNDERGRAD_PROGRAMS: Set[str] = {"END", "ECN", "ISL", "VBA", "IND", "EFN", "MMD"}

# Course-code prefixes that mark a "pool" (havuz) course.  Pool courses are
# taught outside the ISB/MSB buildings, so they need only a TIME slot, no room.
# NOTE: the Curriculum file additionally marks these with Program == "Havuz"
# (which also captures EKO 201E); the data loader uses both signals.
HAVUZ_PREFIXES: Set[str] = {"HUK"}
HAVUZ_PROGRAM_LABEL: str = "Havuz"

# --------------------------------------------------------------------------- #
# Manual data corrections (from the project brief)
# --------------------------------------------------------------------------- #
# Map offering ID -> corrected enrollment.
ENROLLMENT_OVERRIDES: Dict[str, int] = {
    "C_148": 55,  # END 472E (Murat Durucu): 60 -> 55 to fit a computer lab.
}

# Manual "slot-only" overrides: courses that should be scheduled like pool
# (havuz) courses — a TIME slot + instructor-conflict only, NO room assignment —
# even though they are not flagged "Havuz" in the data.
#   * ISS 500 (C_023): graduate course with NO enrollment in the Curriculum, so a
#     room/capacity assignment is undefined. Decision: treat it as slot-only.
SLOT_ONLY_OVERRIDES: Set[str] = {"ISS 500"}

# Courses that must always be allowed to occupy several rooms in the SAME slot
# because a single room cannot hold them.  In addition to this explicit set, the
# data loader flags ANY offering whose enrollment exceeds the largest applicable
# room (regular vs lab) as ``needs_split`` — the multi-room split is generalised
# to large lecture courses, not only the labs called out in the brief.
# The instructor-conflict constraint is relaxed for split courses (they are
# spatially divided across rooms, not genuinely double-booked).
SPLIT_LAB_COURSES: Set[str] = {"ISL 360E"}

# A course with enrollment above SPLIT_THRESHOLD is *split-eligible*: the model
# MAY place it across several rooms in one slot (via y[c,r,t]) OR in a single
# big enough room — whichever the objective prefers. Lowered from "largest room"
# to 80 to relieve the large-room shortage (only 3 rooms hold > 96 students).
# A split uses at most MAX_ROOMS_PER_SPLIT rooms to avoid pathological spreading.
SPLIT_THRESHOLD: int = 80
MAX_ROOMS_PER_SPLIT: int = 3

# --------------------------------------------------------------------------- #
# Objective-function weights for F_combined = a*F1 + b*F2 + c*F3
# --------------------------------------------------------------------------- #
# F1: instructor-preference dissatisfaction (lower = better)
# F2: wasted capacity
# F3: number of distinct rooms used
PREF_WEIGHTS: Dict[int, float] = {1: 0.0, 2: 1.0, 3: 3.0}  # pref rank -> penalty

# Weights for F_combined = alpha*F1 + beta*F2 + gamma*F3 + delta*F4.
# Scale note: F2 (capacity waste) produces large numbers, F1 is small
# (total ~hundreds), F3 is small (<=34), F4 is small. Defaults partly compensate.
OBJECTIVE_WEIGHTS: Dict[str, float] = {
    "alpha": 10.0,  # F1 — instructor preference dissatisfaction
    "beta": 1.0,    # F2 — capacity waste
    "gamma": 5.0,   # F3 — rooms used
    "delta": 2.0,   # F4 — elective / graduate overlap penalty (soft)
}

# --------------------------------------------------------------------------- #
# Soft-constraint policy (DESIGN DECISION — see docs / README)
# --------------------------------------------------------------------------- #
# A program-wide "all courses in distinct slots" rule is INFEASIBLE for large
# elective programs (e.g. graduate ISS has 15 electives vs only 9 slots). So:
#   * C6 (compulsory, same program × semester) stays a HARD constraint.
#   * Graduate programs are NEVER hard-constrained program-wide — their overlaps
#     are penalised softly by F4.
#   * Minor / UOLP programs stay HARD only while their course count <= NUM_SLOTS;
#     otherwise they are relaxed to the F4 soft penalty too.
#   * Same-semester undergraduate ELECTIVE courses are spread via F4 as well.
# F4 gives "1 course per (group, slot) free, every extra is penalised", which
# nudges electives apart without making the model infeasible.
NUM_SLOTS: int = len(ALL_SLOTS)

# --------------------------------------------------------------------------- #
# Solver defaults
# --------------------------------------------------------------------------- #
SOLVER_TIME_LIMIT: int = 300  # seconds
SOLVER_NAME: str = "CBC"

# Solver selection: "auto" tries Gurobi (via gurobipy) first, then falls back to
# CBC; "gurobi" / "cbc" force a specific backend.
SOLVER_PREFERENCE: str = "auto"
MIP_GAP: float = 0.05   # accept solutions within 5% of the proven optimum
THREADS: int = 0        # 0 = solver default / auto

# Where solved timetables and the scenario comparison are written.
SOLUTIONS_DIR: Path = OUTPUT_DIR / "solutions"
SOLVER_LOGS_DIR: Path = OUTPUT_DIR / "solver_logs"
SCENARIOS_COMPARISON: Path = OUTPUT_DIR / "scenarios_comparison.parquet"
SCENARIOS_COMPARISON_XLSX: Path = OUTPUT_DIR / "scenarios_comparison.xlsx"

# Scenario definitions for run_all_scenarios (Step 8). Every scenario uses the
# F_combined objective with different weights; singles just zero the others.
# Single-objective scenarios get 300s, heavier combined ones 600s.
SCENARIOS: List[dict] = [
    {"name": "F1_pref_only", "weights": {"alpha": 1, "beta": 0, "gamma": 0, "delta": 0}, "time_limit": 300},
    {"name": "F2_capacity_only", "weights": {"alpha": 0, "beta": 1, "gamma": 0, "delta": 0}, "time_limit": 300},
    {"name": "F3_rooms_only", "weights": {"alpha": 0, "beta": 0, "gamma": 1, "delta": 0}, "time_limit": 300},
    {"name": "combined_default", "weights": {"alpha": 10, "beta": 1, "gamma": 5, "delta": 2}, "time_limit": 600},
    {"name": "combined_capacity_focus", "weights": {"alpha": 1, "beta": 10, "gamma": 1, "delta": 1}, "time_limit": 600},
    {"name": "combined_balanced_pref", "weights": {"alpha": 20, "beta": 1, "gamma": 2, "delta": 5}, "time_limit": 600},
]

# Accept a feasible (not necessarily proven-optimal) solution if its MIP gap is
# below this when the time limit is hit.
ACCEPT_GAP: float = 0.10

# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
LOG_LEVEL: str = "INFO"
LOG_FORMAT: str = "%(asctime)s | %(name)-14s | %(levelname)-7s | %(message)s"
