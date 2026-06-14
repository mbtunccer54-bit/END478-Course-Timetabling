"""
model.py
========

Builds the MILP course-timetabling model with PuLP. **It only constructs the
model — it does not solve it** (solving is solver.py / Step 5).

Decision variables
------------------
* ``x[c, r, t]`` (binary)  — room course ``c`` uses room ``r`` in slot ``t``.
  Defined only for valid combinations (``t`` in the course's preferences, lab
  courses only in lab rooms, capacity-feasible rooms for non-split courses).
  Covers both ordinary and ``needs_split`` courses; excludes slot-only courses.
* ``z[c, t]`` (binary)    — slot-only course ``c`` (havuz + overrides) in slot
  ``t``; no room dimension.
* ``y[c, r, t]`` (integer)— students of a ``needs_split`` course placed in room
  ``r`` at slot ``t``.
* ``w[c, t]``  (binary/continuous) — unified "course ``c`` is scheduled in slot
  ``t``" indicator. Instructor and cohort constraints are written over ``w`` so
  that a split course (many rooms, one slot) is counted exactly once.
* ``u[r]``     (binary)   — room ``r`` is used at all (for F3).

The public entry point is :func:`build_model`, which returns a
:class:`TimetableModel` bundling the ``LpProblem`` and the variable dicts.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import pandas as pd
import pulp

from . import config
from .data_loader import Dataset

logger = logging.getLogger("model")

# Type aliases for the variable dictionaries.
XKey = Tuple[str, str, int]  # (course, room, slot)
ZKey = Tuple[str, int]       # (course, slot)
WKey = Tuple[str, int]       # (course, slot)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def _prog_clean(program: Optional[str]) -> str:
    """Reduce a possibly compound program label to its primary code."""
    if not isinstance(program, str):
        return "N/A"
    return program.split(";")[0].split(",")[0].strip()


def _sem_first(semesters: object) -> Optional[int]:
    """First integer semester from a (possibly compound) semester list."""
    if not isinstance(semesters, (list, tuple)):
        return None
    for s in semesters:
        for tok in str(s).replace(";", " ").replace(",", " ").split():
            if tok.isdigit():
                return int(tok)
    return None


def _instructors(row: pd.Series) -> List[str]:
    """Non-empty instructor names attached to an offering."""
    return [i for i in (row["instructor_1"], row["instructor_2"]) if isinstance(i, str) and i]


def _course_prefs(row: pd.Series) -> Dict[int, int]:
    """Map slot -> preference rank (1..3) for an offering, keeping the best rank."""
    prefs: Dict[int, int] = {}
    for rank, col in enumerate(("pref_1", "pref_2", "pref_3"), start=1):
        slot = row[col]
        if pd.isna(slot):
            continue
        slot = int(slot)
        if slot not in prefs:  # keep the strongest (smallest) rank
            prefs[slot] = rank
    return prefs


# --------------------------------------------------------------------------- #
# Result container
# --------------------------------------------------------------------------- #
@dataclass
class TimetableModel:
    """Everything produced by :func:`build_model`."""

    problem: pulp.LpProblem
    objective: str
    x: Dict[XKey, pulp.LpVariable]
    z: Dict[ZKey, pulp.LpVariable]
    y: Dict[XKey, pulp.LpVariable]
    w: Dict[WKey, pulp.LpVariable]
    u: Dict[str, pulp.LpVariable]
    o: Dict[Tuple[str, int], pulp.LpVariable] = field(default_factory=dict)
    constraint_counts: Dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        """Human-readable size summary of the built model."""
        n_constr = sum(self.constraint_counts.values())
        nnz = _estimate_nonzeros(self.problem)
        lines = [
            "=" * 60,
            f" MODEL SUMMARY — objective = {self.objective}",
            "=" * 60,
            " Decision variables:",
            f"   x[c,r,t] (room assign, binary)   : {len(self.x):>6}",
            f"   z[c,t]   (slot-only, binary)     : {len(self.z):>6}",
            f"   y[c,r,t] (split seats, integer)  : {len(self.y):>6}",
            f"   w[c,t]   (scheduled indicator)   : {len(self.w):>6}",
            f"   u[r]     (room used, binary)     : {len(self.u):>6}",
            f"   o[g,t]   (soft overlap, >=0)     : {len(self.o):>6}",
            f"   TOTAL                            : "
            f"{len(self.x) + len(self.z) + len(self.y) + len(self.w) + len(self.u) + len(self.o):>6}",
            "-" * 60,
            " Constraints by group:",
        ]
        for name, cnt in self.constraint_counts.items():
            lines.append(f"   {name:<32}: {cnt:>6}")
        lines.append(f"   {'TOTAL':<32}: {n_constr:>6}")
        lines.append("-" * 60)
        lines.append(f" Constraint-matrix non-zeros (approx): {nnz}")
        lines.append("=" * 60)
        return "\n".join(lines)


def _estimate_nonzeros(problem: pulp.LpProblem) -> int:
    """Count non-zero coefficients across all constraints (matrix density)."""
    return sum(len(c) for c in problem.constraints.values())


# --------------------------------------------------------------------------- #
# Model construction
# --------------------------------------------------------------------------- #
def build_model(
    dataset: Dataset,
    objective: str = "F1",
    weights: Optional[Dict[str, float]] = None,
    relax: Optional[set] = None,
) -> TimetableModel:
    """Construct (but do not solve) the timetabling MILP.

    Args:
        dataset: Prepared data from :func:`data_loader.build_dataset`.
        objective: One of ``"F1"``, ``"F2"``, ``"F3"``, ``"F4"`` or
            ``"F_combined"``.
        weights: Override for the combined-objective weights
            (keys ``alpha``/``beta``/``gamma``/``delta``); defaults to
            ``config.OBJECTIVE_WEIGHTS``.
        relax: Optional set of constraint-group names to DROP (used by the
            infeasibility diagnostics, e.g. ``{"C6_cohort_compulsory"}``).

    Returns:
        A :class:`TimetableModel`.
    """
    relax = relax or set()
    objective = objective.upper().replace("FCOMBINED", "F_COMBINED")
    if objective not in {"F1", "F2", "F3", "F4", "F_COMBINED"}:
        raise ValueError(
            f"Unknown objective {objective!r}; expected F1, F2, F3, F4 or F_combined."
        )

    off = dataset.offerings
    rooms = dataset.classrooms
    slots = config.ALL_SLOTS

    # ---- room/index helpers --------------------------------------------- #
    all_rooms = rooms["room_id"].tolist()
    lab_rooms = rooms.loc[rooms["is_lab"], "room_id"].tolist()
    capacity: Dict[str, int] = dict(zip(rooms["room_id"], rooms["capacity"].astype(int)))

    # Per-course views.
    courses = off["offering_id"].tolist()
    by_id: Dict[str, pd.Series] = {r["offering_id"]: r for _, r in off.iterrows()}
    prefs: Dict[str, Dict[int, int]] = {c: _course_prefs(by_id[c]) for c in courses}

    room_courses = [c for c in courses if not by_id[c]["is_slot_only"]]
    slot_only_courses = [c for c in courses if by_id[c]["is_slot_only"]]
    split_courses = [c for c in courses if by_id[c]["needs_split"]]
    split_set = set(split_courses)

    prob = pulp.LpProblem("Course_Timetabling", pulp.LpMinimize)

    # ----------------------------------------------------------------- #
    # Variables
    # ----------------------------------------------------------------- #
    x: Dict[XKey, pulp.LpVariable] = {}
    y: Dict[XKey, pulp.LpVariable] = {}
    z: Dict[ZKey, pulp.LpVariable] = {}
    w: Dict[WKey, pulp.LpVariable] = {}
    u: Dict[str, pulp.LpVariable] = {}

    def eligible_rooms(c: str) -> List[str]:
        """Rooms a room-course may use (lab filter + capacity filter)."""
        row = by_id[c]
        base = lab_rooms if row["is_lab"] else all_rooms
        if c in split_set:
            return base  # split courses span several rooms; no per-room cap filter
        enr = int(row["enrollment"])
        return [r for r in base if capacity[r] >= enr]

    # x[c,r,t] and y[c,r,t]
    for c in room_courses:
        for t in prefs[c]:
            for r in eligible_rooms(c):
                x[(c, r, t)] = pulp.LpVariable(f"x_{c}_{r}_{t}".replace(" ", ""), cat="Binary")
                if c in split_set:
                    y[(c, r, t)] = pulp.LpVariable(
                        f"y_{c}_{r}_{t}".replace(" ", ""),
                        lowBound=0,
                        upBound=int(by_id[c]["enrollment"]),
                        cat="Integer",
                    )

    # z[c,t] for slot-only courses
    for c in slot_only_courses:
        for t in prefs[c]:
            z[(c, t)] = pulp.LpVariable(f"z_{c}_{t}".replace(" ", ""), cat="Binary")

    # w[c,t] unified "scheduled" indicator for every course.
    # Continuous [0,1] is enough except for split courses, where w is the slot
    # selector and must be binary.
    for c in courses:
        binary_w = c in split_set
        for t in prefs[c]:
            w[(c, t)] = pulp.LpVariable(
                f"w_{c}_{t}".replace(" ", ""),
                lowBound=0,
                upBound=1,
                cat="Binary" if binary_w else "Continuous",
            )

    # u[r]
    for r in all_rooms:
        u[r] = pulp.LpVariable(f"u_{r}".replace(" ", ""), cat="Binary")

    counts: Dict[str, int] = {}

    def add(name: str, constraint) -> None:
        if name in relax:  # dropped for infeasibility diagnostics
            return
        prob.addConstraint(constraint)
        counts[name] = counts.get(name, 0) + 1

    # ----------------------------------------------------------------- #
    # C1 — assignment integrity  +  w linking
    # ----------------------------------------------------------------- #
    for c in room_courses:
        if c in split_set:
            # split: exactly one slot (rooms handled by linking below)
            add("C1_assign_split", pulp.lpSum(w[(c, t)] for t in prefs[c]) == 1)
            for t in prefs[c]:
                room_sum = pulp.lpSum(x[(c, r, t)] for r in eligible_rooms(c))
                # w may be 1 only where rooms are used; rooms only where w=1.
                add("Cw_link_split", w[(c, t)] <= room_sum)
                for r in eligible_rooms(c):
                    add("Cw_link_split", x[(c, r, t)] <= w[(c, t)])
        else:
            add(
                "C1_assign_room",
                pulp.lpSum(x[(c, r, t)] for t in prefs[c] for r in eligible_rooms(c)) == 1,
            )
            for t in prefs[c]:
                add(
                    "Cw_link_room",
                    w[(c, t)] == pulp.lpSum(x[(c, r, t)] for r in eligible_rooms(c)),
                )

    for c in slot_only_courses:
        add("C1_assign_slotonly", pulp.lpSum(z[(c, t)] for t in prefs[c]) == 1)
        for t in prefs[c]:
            add("Cw_link_slotonly", w[(c, t)] == z[(c, t)])

    # ----------------------------------------------------------------- #
    # C2 — at most one course per (room, slot)
    # ----------------------------------------------------------------- #
    rooms_by_slot: Dict[Tuple[str, int], list] = {}
    for (c, r, t) in x:
        rooms_by_slot.setdefault((r, t), []).append(x[(c, r, t)])
    for (r, t), vars_ in rooms_by_slot.items():
        add("C2_room_slot_unique", pulp.lpSum(vars_) <= 1)

    # ----------------------------------------------------------------- #
    # C3 — capacity
    #   * non-split rooms: enforced structurally by `eligible_rooms` capacity
    #     filter (no redundant constraints added).
    #   * split courses: Σ_r y = enrollment on the chosen slot, y ≤ cap·x.
    # ----------------------------------------------------------------- #
    for c in split_courses:
        enr = int(by_id[c]["enrollment"])
        for t in prefs[c]:
            add(
                "C3_split_demand",
                pulp.lpSum(y[(c, r, t)] for r in eligible_rooms(c)) == enr * w[(c, t)],
            )
            for r in eligible_rooms(c):
                add("C3_split_cap", y[(c, r, t)] <= capacity[r] * x[(c, r, t)])
        # C12 — a split uses at most MAX_ROOMS_PER_SPLIT rooms per slot
        for t in prefs[c]:
            add(
                "C12_split_room_cap",
                pulp.lpSum(x[(c, r, t)] for r in eligible_rooms(c))
                <= config.MAX_ROOMS_PER_SPLIT,
            )

    # ----------------------------------------------------------------- #
    # C5 — instructor conflicts (written over w, so split counts once)
    # ----------------------------------------------------------------- #
    instr_courses: Dict[str, list] = {}
    for c in courses:
        for name in _instructors(by_id[c]):
            instr_courses.setdefault(name, []).append(c)
    for name, clist in instr_courses.items():
        if len(clist) < 2:
            continue  # a single course can never clash with itself
        for t in slots:
            terms = [w[(c, t)] for c in clist if (c, t) in w]
            if terms:
                add("C5_instructor", pulp.lpSum(terms) <= 1)

    # ----------------------------------------------------------------- #
    # C6 — same program × semester compulsory non-overlap
    # ----------------------------------------------------------------- #
    cohort: Dict[Tuple[str, Optional[int]], list] = {}
    for c in courses:
        row = by_id[c]
        if not row["is_compulsory"]:
            continue
        key = (_prog_clean(row["program_primary"]), _sem_first(row["semesters"]))
        cohort.setdefault(key, []).append(c)
    for key, clist in cohort.items():
        if len(clist) < 2:
            continue
        for t in slots:
            terms = [w[(c, t)] for c in clist if (c, t) in w]
            if len(terms) > 1:
                add("C6_cohort_compulsory", pulp.lpSum(terms) <= 1)

    # ----------------------------------------------------------------- #
    # C7/C8/C9 — within-program non-overlap (HARD where it fits the week).
    #   * C7 graduate: NEVER hard (large elective programs, e.g. ISS=15 > 9
    #     slots). Relaxed to the SOFT F4 penalty built below.
    #   * C8 minor / C9 UOLP: HARD only while course count <= NUM_SLOTS,
    #     otherwise relaxed to F4 too.
    # The (group_label, courses) pairs collected here feed the F4 objective.
    # ----------------------------------------------------------------- #
    n_slots = len(slots)
    f4_groups: List[Tuple[str, List[str]]] = []

    def program_members(progset) -> Dict[str, list]:
        members: Dict[str, list] = {}
        for c in courses:
            prog = _prog_clean(by_id[c]["program_primary"])
            if prog in progset:
                members.setdefault(prog, []).append(c)
        return members

    # C7 graduate -> always soft
    for prog, clist in program_members(config.GRADUATE_PROGRAMS).items():
        if len(clist) >= 2:
            f4_groups.append((f"grad|{prog}", clist))

    # C8 minor / C9 UOLP -> hard if it fits, else soft
    for kind, cname, progset in (
        ("minor", "C8_minor", config.MINOR_PROGRAMS),
        ("uolp", "C9_uolp", config.UOLP_PROGRAMS),
    ):
        for prog, clist in program_members(progset).items():
            if len(clist) < 2:
                continue
            if len(clist) <= n_slots:
                for t in slots:
                    terms = [w[(c, t)] for c in clist if (c, t) in w]
                    if len(terms) > 1:
                        add(cname, pulp.lpSum(terms) <= 1)
            else:
                f4_groups.append((f"{kind}|{prog}", clist))

    # Same-semester undergraduate ELECTIVE courses -> soft (spread them out)
    elective_groups: Dict[Tuple[str, Optional[int]], list] = {}
    for c in courses:
        row = by_id[c]
        if row["is_slot_only"] or row["is_compulsory"]:
            continue
        prog = _prog_clean(row["program_primary"])
        if prog in config.UNDERGRAD_PROGRAMS:
            key = (prog, _sem_first(row["semesters"]))
            elective_groups.setdefault(key, []).append(c)
    for (prog, sem), clist in elective_groups.items():
        if len(clist) >= 2:
            f4_groups.append((f"elect|{prog}|sem{sem}", clist))

    # ----------------------------------------------------------------- #
    # F4 soft-overlap variables: o[g,t] >= Σ_{c in g} w[c,t] - 1, o >= 0.
    # One course per (group, slot) is free; each extra adds to F4.
    # ----------------------------------------------------------------- #
    o: Dict[Tuple[str, int], pulp.LpVariable] = {}
    for label, clist in f4_groups:
        for t in slots:
            terms = [w[(c, t)] for c in clist if (c, t) in w]
            if len(terms) < 2:
                continue
            ov = pulp.LpVariable(f"o_{label}_{t}".replace(" ", ""), lowBound=0)
            o[(label, t)] = ov
            add("F4_overlap_link", ov >= pulp.lpSum(terms) - 1)

    # ----------------------------------------------------------------- #
    # C14 — ISS graduate: at most 2 courses per slot (guideline §14).
    # With 9 slots and ≤15 ISS courses, pigeonhole guarantees feasibility.
    # ----------------------------------------------------------------- #
    iss_courses = [
        c for c in courses
        if "ISS" in str(by_id[c].get("program_primary", ""))
    ]
    if iss_courses:
        for t in slots:
            terms = [w[(c, t)] for c in iss_courses if (c, t) in w]
            if len(terms) > 2:
                add("C14_iss_max2_per_slot", pulp.lpSum(terms) <= 2)

    # ----------------------------------------------------------------- #
    # C11 — u[r] linking.
    # Aggregated big-M form (one constraint per room) instead of one per
    # (c,r,t): Σ_{c,t} x[c,r,t] ≤ |slots|·u[r].  C2 guarantees at most one
    # course per (r,t), so |slots| is a valid and tight big-M. This is
    # equivalent to the per-variable u[r] ≥ x[c,r,t] but adds 34 constraints
    # instead of thousands.
    # ----------------------------------------------------------------- #
    big_m = len(slots)
    x_by_room: Dict[str, list] = {}
    for (c, r, t) in x:
        x_by_room.setdefault(r, []).append(x[(c, r, t)])
    for r in all_rooms:
        if r in x_by_room:
            add("C11_u_link", pulp.lpSum(x_by_room[r]) <= big_m * u[r])

    # ----------------------------------------------------------------- #
    # Objective
    # ----------------------------------------------------------------- #
    weights = weights or config.OBJECTIVE_WEIGHTS
    f1, f2, f3 = _build_objectives(off, by_id, prefs, split_set, x, y, w, u, capacity, eligible_rooms)
    f4 = pulp.lpSum(o.values())

    if objective == "F1":
        prob += f1, "F1_preference_dissatisfaction"
    elif objective == "F2":
        prob += f2, "F2_capacity_waste"
    elif objective == "F3":
        prob += f3, "F3_rooms_used"
    elif objective == "F4":
        prob += f4, "F4_overlap_penalty"
    else:  # F_COMBINED
        prob += (
            weights["alpha"] * f1
            + weights["beta"] * f2
            + weights["gamma"] * f3
            + weights["delta"] * f4,
            "F_combined",
        )

    model = TimetableModel(
        problem=prob, objective=objective, x=x, z=z, y=y, w=w, u=u, o=o,
        constraint_counts=counts,
    )
    logger.info(
        "Built model (%s): %d vars, %d constraints.",
        objective,
        len(x) + len(z) + len(y) + len(w) + len(u) + len(o),
        sum(counts.values()),
    )
    return model


def _build_objectives(off, by_id, prefs, split_set, x, y, w, u, capacity, eligible_rooms):
    """Return the three objective expressions (F1, F2, F3)."""
    # F1 — preference dissatisfaction.
    f1_terms = []
    for c, slot_rank in prefs.items():
        for t, rank in slot_rank.items():
            penalty = config.PREF_WEIGHTS[rank]
            if penalty and (c, t) in w:
                f1_terms.append(penalty * w[(c, t)])
    f1 = pulp.lpSum(f1_terms)

    # F2 — capacity waste (room-requiring courses only).
    f2_terms = []
    for (c, r, t), var in x.items():
        if c in split_set:
            # waste = seats provided minus seats used
            f2_terms.append(capacity[r] * var - y[(c, r, t)])
        else:
            enr = int(by_id[c]["enrollment"])
            f2_terms.append((capacity[r] - enr) * var)
    f2 = pulp.lpSum(f2_terms)

    # F3 — number of rooms used.
    f3 = pulp.lpSum(u.values())
    return f1, f2, f3


# --------------------------------------------------------------------------- #
# Infeasibility diagnostics
# --------------------------------------------------------------------------- #
def diagnose_infeasibility(dataset: Dataset) -> pd.DataFrame:
    """Flag cohort/program groups whose size may exceed available slots.

    For every group that must occupy *distinct* slots (compulsory program ×
    semester cohorts, and graduate/minor/UOLP programs), compare the number of
    courses with the number of distinct slots the group can collectively use
    (union of their preferences). ``slack < 0`` is a guaranteed bottleneck;
    ``slack`` small is a risk.

    Returns:
        DataFrame sorted by tightness (most binding first).
    """
    off = dataset.offerings
    by_id = {r["offering_id"]: r for _, r in off.iterrows()}
    prefs = {c: _course_prefs(by_id[c]) for c in off["offering_id"]}
    n_slots = len(config.ALL_SLOTS)

    groups: Dict[str, list] = {}

    # compulsory program × semester
    for c in off["offering_id"]:
        row = by_id[c]
        if row["is_compulsory"]:
            key = f"compulsory|{_prog_clean(row['program_primary'])}|sem{_sem_first(row['semesters'])}"
            groups.setdefault(key, []).append(c)
    # graduate / minor / uolp programs
    progmap = {
        "graduate": config.GRADUATE_PROGRAMS,
        "minor": config.MINOR_PROGRAMS,
        "uolp": config.UOLP_PROGRAMS,
    }
    for label, progset in progmap.items():
        for c in off["offering_id"]:
            prog = _prog_clean(by_id[c]["program_primary"])
            if prog in progset:
                groups.setdefault(f"{label}|{prog}", []).append(c)

    def _handling(key: str, n: int) -> str:
        """How the model actually treats this group after the soft-constraint policy."""
        if key.startswith("compulsory"):
            return "HARD (C6)"
        if key.startswith("graduate"):
            return "SOFT (F4)"  # graduate is never hard program-wide
        if key.startswith(("minor", "uolp")):
            return "HARD" if n <= n_slots else "SOFT (F4)"
        return ""

    rows = []
    for key, clist in groups.items():
        if len(clist) < 2:
            continue
        union_slots = set()
        for c in clist:
            union_slots |= set(prefs[c].keys())
        rows.append(
            {
                "group": key,
                "n_courses": len(clist),
                "pref_slots": len(union_slots),
                "total_slots": n_slots,
                "slack_vs_all": n_slots - len(clist),
                "handling": _handling(key, len(clist)),
            }
        )

    result = pd.DataFrame(rows).sort_values(
        ["slack_vs_all", "n_courses"]
    ).reset_index(drop=True)
    return result


if __name__ == "__main__":
    from .data_loader import build_dataset, setup_logging

    setup_logging("INFO")
    ds = build_dataset()
    tm = build_model(ds, objective="F_combined")
    print("\n" + tm.summary())

    print("\nTop infeasibility-risk groups (smallest slack first):")
    print("Note: graduate non-overlap relaxed to SOFT (F4 penalty); minor/UOLP")
    print("      groups exceeding 9 slots are soft too. C6 (compulsory) stays HARD.")
    diag = diagnose_infeasibility(ds)
    print(diag.head(12).to_string(index=False))
