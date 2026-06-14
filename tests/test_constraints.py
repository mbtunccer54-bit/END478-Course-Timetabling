"""
Constraint-validation tests for the production timetable (combined_default).

Every hard constraint of the MILP is re-checked directly on the extracted
solution. If any of these fail it indicates a modelling bug, not just a bad
schedule. Run with ``pytest -v`` (add ``-s`` to see the soft-constraint reports).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src import config

NO_ROOM = "(no room)"
TOTAL_OFFERINGS = 210


# --------------------------------------------------------------------------- #
# C1 — assignment completeness
# --------------------------------------------------------------------------- #
def test_C1_assignment_completeness(solution, dataset):
    n = solution["course_id"].nunique()
    assert n == len(dataset.offerings) == TOTAL_OFFERINGS, (
        f"Expected {TOTAL_OFFERINGS} scheduled courses, got {n}."
    )
    # each course in exactly one slot
    slots_per_course = solution.groupby("course_id")["slot"].nunique()
    bad = slots_per_course[slots_per_course != 1]
    assert bad.empty, f"Courses assigned to multiple slots: {list(bad.index)}"
    # split courses must have at least one room row
    split = solution[solution["needs_split"] & (solution["room"] != NO_ROOM)]
    rooms_each = split.groupby("course_id")["room"].nunique()
    assert (rooms_each >= 1).all(), "A split course has no room assignment."


# --------------------------------------------------------------------------- #
# C2 — room-slot uniqueness
# --------------------------------------------------------------------------- #
def test_C2_room_slot_uniqueness(solution):
    room_rows = solution[solution["room"] != NO_ROOM]
    clashes = (
        room_rows.groupby(["room", "slot"])["course_id"].nunique()
    )
    offenders = clashes[clashes > 1]
    assert offenders.empty, (
        f"{len(offenders)} (room, slot) cells host more than one distinct course: "
        f"{offenders.head().to_dict()}"
    )


# --------------------------------------------------------------------------- #
# C3 — capacity respected
# --------------------------------------------------------------------------- #
def test_C3_capacity_observed(solution):
    room_rows = solution[solution["room"] != NO_ROOM]

    # non-split: enrollment must fit the single room
    non_split = room_rows[~room_rows["is_split"]]
    over = non_split[non_split["enrollment"] > non_split["capacity"]]
    assert over.empty, (
        f"{len(over)} non-split course(s) exceed room capacity: "
        f"{over[['course_code', 'room', 'enrollment', 'capacity']].to_dict('records')}"
    )

    # split: each share within its room, and shares sum to enrollment
    split = room_rows[room_rows["is_split"]]
    over_share = split[split["split_share"] > split["capacity"]]
    assert over_share.empty, (
        f"split_share exceeds room capacity in: "
        f"{over_share[['course_code', 'room', 'split_share', 'capacity']].to_dict('records')}"
    )
    for cid, grp in split.groupby("course_id"):
        total = grp["split_share"].sum()
        enr = grp["enrollment"].iloc[0]
        assert np.isclose(total, enr), (
            f"{grp['course_code'].iloc[0]}: split shares sum to {total}, enrollment {enr}."
        )


# --------------------------------------------------------------------------- #
# C4 — preferences respected
# --------------------------------------------------------------------------- #
def test_C4_preference_respected(solution, prefs_of):
    per_course = solution.drop_duplicates("course_id")
    violations = [
        (r["course_code"], r["slot"], sorted(prefs_of[r["course_id"]]))
        for _, r in per_course.iterrows()
        if r["slot"] not in prefs_of[r["course_id"]]
    ]
    assert not violations, f"Courses in a non-preferred slot: {violations}"


# --------------------------------------------------------------------------- #
# C5 — instructor conflicts
# --------------------------------------------------------------------------- #
def test_C5_instructor_no_conflict(solution, instructors_of):
    per_course = solution.drop_duplicates("course_id")
    # (instructor, slot) -> set of distinct courses
    busy: dict = {}
    for _, r in per_course.iterrows():
        for name in instructors_of[r["course_id"]]:
            busy.setdefault((name, r["slot"]), set()).add(r["course_id"])
    clashes = {k: v for k, v in busy.items() if len(v) > 1}
    assert not clashes, (
        f"{len(clashes)} instructor/slot conflicts (distinct courses same slot): "
        f"{[(k[0], k[1], len(v)) for k, v in list(clashes.items())[:5]]}"
    )


# --------------------------------------------------------------------------- #
# C6 — compulsory cohort non-overlap (+ ISL sem4/sem6 spotlight)
# --------------------------------------------------------------------------- #
def test_C6_cohort_compulsory_no_overlap(solution):
    per_course = solution.drop_duplicates("course_id")
    comp = per_course[per_course["is_compulsory"] & per_course["semester"].notna()]
    bad = []
    for (prog, sem), grp in comp.groupby(["program", "semester"]):
        if grp["slot"].nunique() < len(grp):
            bad.append((prog, int(sem), sorted(grp["slot"].tolist())))
    assert not bad, f"Compulsory cohorts with a slot clash: {bad}"


def _cohort_slots(solution, program, semester):
    per_course = solution.drop_duplicates("course_id")
    grp = per_course[
        per_course["is_compulsory"]
        & (per_course["program"] == program)
        & (per_course["semester"] == semester)
    ]
    return grp["slot"].tolist()


def test_C6_ISL_sem4_distinct(solution):
    slots = _cohort_slots(solution, "ISL", 4)
    assert slots, "ISL sem4 cohort not found."
    assert len(slots) == len(set(slots)), f"ISL sem4 slot clash: {sorted(slots)}"


def test_C6_ISL_sem6_distinct(solution):
    slots = _cohort_slots(solution, "ISL", 6)
    assert slots, "ISL sem6 cohort not found."
    assert len(slots) == len(set(slots)), f"ISL sem6 slot clash: {sorted(slots)}"


# --------------------------------------------------------------------------- #
# C10 — lab courses only in computer-lab rooms
# --------------------------------------------------------------------------- #
def test_C10_lab_courses_in_lab_rooms(solution, dataset):
    lab_rooms = set(dataset.classrooms.loc[dataset.classrooms["is_lab"], "room_id"])
    lab_rows = solution[solution["needs_lab"] & (solution["room"] != NO_ROOM)]
    misplaced = lab_rows[~lab_rows["room"].isin(lab_rooms)]
    assert misplaced.empty, (
        f"Lab courses placed in non-lab rooms: "
        f"{misplaced[['course_code', 'room']].to_dict('records')}"
    )


# --------------------------------------------------------------------------- #
# C12 — a split course uses at most MAX_ROOMS_PER_SPLIT rooms per slot
# --------------------------------------------------------------------------- #
def test_C12_split_max_rooms(solution):
    split = solution[solution["needs_split"] & (solution["room"] != NO_ROOM)]
    rooms_per = split.groupby(["course_id", "slot"])["room"].nunique()
    over = rooms_per[rooms_per > config.MAX_ROOMS_PER_SPLIT]
    assert over.empty, (
        f"Split courses exceeding {config.MAX_ROOMS_PER_SPLIT} rooms/slot: {over.to_dict()}"
    )


# --------------------------------------------------------------------------- #
# slot-only courses get no room
# --------------------------------------------------------------------------- #
def test_slot_only_no_room(solution):
    so = solution[solution["is_slot_only"]]
    assert not so.empty, "No slot-only courses found in solution."
    bad = so[so["room"] != NO_ROOM]
    assert bad.empty, (
        f"Slot-only courses assigned a room: {bad[['course_code', 'room']].to_dict('records')}"
    )


# --------------------------------------------------------------------------- #
# data integrity
# --------------------------------------------------------------------------- #
def test_data_integrity(solution, dataset):
    assert solution["slot"].between(1, 9).all(), "Invalid slot outside 1..9."
    valid_rooms = set(dataset.classrooms["room_id"]) | {NO_ROOM}
    bad_rooms = set(solution["room"]) - valid_rooms
    assert not bad_rooms, f"Unknown room IDs: {bad_rooms}"
    known = set(dataset.offerings["offering_id"])
    unknown = set(solution["course_id"]) - known
    assert not unknown, f"course_id not in offerings: {unknown}"


# --------------------------------------------------------------------------- #
# Soft-constraint reports (informational; run with `pytest -s`)
# --------------------------------------------------------------------------- #
def test_F4_overlap_report(solution):
    per_course = solution.drop_duplicates("course_id")

    grad = per_course[per_course["program"].isin(config.GRADUATE_PROGRAMS)]
    grad_overlap = int(
        grad.groupby(["program", "slot"])["course_id"].count().sub(1).clip(lower=0).sum()
    )

    elect = per_course[
        (~per_course["is_compulsory"])
        & per_course["program"].isin(config.UNDERGRAD_PROGRAMS)
        & per_course["semester"].notna()
    ]
    elect_overlap = int(
        elect.groupby(["program", "semester", "slot"])["course_id"].count()
        .sub(1).clip(lower=0).sum()
    )

    print(f"\n[F4 report] graduate overlap = {grad_overlap}, "
          f"elective(same-sem) overlap = {elect_overlap}, "
          f"approx F4 = {grad_overlap + elect_overlap}")
    # purely informational
    assert grad_overlap >= 0


def test_preference_satisfaction_report(solution):
    per_course = solution.drop_duplicates("course_id")
    ranks = per_course["pref_rank"]
    n = len(per_course)
    p1 = 100 * (ranks == 1).mean()
    p2 = 100 * (ranks == 2).mean()
    p3 = 100 * (ranks == 3).mean()
    print(f"\n[pref report] pref_1={p1:.1f}%  pref_2={p2:.1f}%  pref_3={p3:.1f}%  (n={n})")
    assert p1 + p2 >= 90.0, (
        f"pref_1+pref_2 = {p1 + p2:.1f}% < 90% — production schedule weaker than expected."
    )
