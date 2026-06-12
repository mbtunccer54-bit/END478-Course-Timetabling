"""
data_loader.py
==============

Read, clean, validate and join the three raw data files into a single tidy
"offerings" table that the optimization model can consume.

Pipeline
--------
1. Read each file with its *own* encoding (see ``config.FILE_ENCODINGS``).
2. Clean instructor names (hidden trailing/leading spaces -> ``strip``).
3. Aggregate the curriculum (some course codes appear under several programs)
   and join it onto the offerings on a *normalised* course code.
4. Derive analysis flags: ``is_lab``, ``is_havuz``, ``is_graduate``,
   ``is_compulsory`` plus program / semester membership.
5. Apply the manual corrections from the project brief.
6. Validate the result and print a human-readable summary report.

Run as a script (``python -m src.data_loader``) to load everything and print
the data summary without touching the optimizer.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import config

logger = logging.getLogger("data_loader")


# --------------------------------------------------------------------------- #
# Logging helper
# --------------------------------------------------------------------------- #
def setup_logging(level: Optional[str] = None) -> None:
    """Configure root logging once, using the project-wide format.

    Safe to call repeatedly; it will not add duplicate handlers.

    Args:
        level: Logging level name (e.g. ``"INFO"``). Defaults to
            ``config.LOG_LEVEL``.
    """
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=getattr(logging, (level or config.LOG_LEVEL).upper(), logging.INFO),
            format=config.LOG_FORMAT,
        )


# --------------------------------------------------------------------------- #
# Container for the fully prepared data set
# --------------------------------------------------------------------------- #
@dataclass
class Dataset:
    """Bundle of everything the model needs, plus diagnostics.

    Attributes:
        offerings: One row per offered section (the 211 ``C_xxx`` rows),
            enriched with curriculum info and analysis flags.
        classrooms: Room table with ``room_id``, ``capacity``, ``is_lab``.
        issues: Human-readable data-quality warnings collected during loading.
    """

    offerings: pd.DataFrame
    classrooms: pd.DataFrame
    issues: List[str] = field(default_factory=list)

    @property
    def lab_rooms(self) -> List[str]:
        """List of computer-lab room IDs."""
        return self.classrooms.loc[self.classrooms["is_lab"], "room_id"].tolist()


# --------------------------------------------------------------------------- #
# Small text helpers
# --------------------------------------------------------------------------- #
def _clean_text(value: object) -> Optional[str]:
    """Strip a cell and collapse internal whitespace runs to a single space.

    Returns ``None`` for missing / empty values so downstream code can treat
    "no second instructor" uniformly.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def _normalize_code(code: object) -> Optional[str]:
    """Normalise a course code for matching: upper-case, single spaces."""
    cleaned = _clean_text(code)
    return cleaned.upper() if cleaned else None


# --------------------------------------------------------------------------- #
# Individual file readers
# --------------------------------------------------------------------------- #
def load_classrooms() -> pd.DataFrame:
    """Read Classrooms.txt into a tidy room table.

    Returns:
        DataFrame with columns ``room_id`` (str), ``capacity`` (int),
        ``special`` (str|None) and ``is_lab`` (bool).
    """
    df = pd.read_csv(
        config.CLASSROOMS_FILE,
        sep="\t",
        encoding=config.FILE_ENCODINGS["classrooms"],
    )
    df = df.rename(columns={"ID": "room_id"})
    df["room_id"] = df["room_id"].map(_clean_text)
    df = df.dropna(subset=["room_id"]).copy()  # trailing blank line in source
    df["capacity"] = pd.to_numeric(df["capacity"], errors="coerce").astype("Int64")
    df["special"] = df["special"].map(_clean_text)
    df["is_lab"] = df["special"].fillna("").str.lower().eq("computer lab")
    logger.info("Loaded %d classrooms (%d computer labs).", len(df), df["is_lab"].sum())
    return df.reset_index(drop=True)


def load_offerings() -> pd.DataFrame:
    """Read Offerings.txt, cleaning instructor names and course codes.

    Returns:
        DataFrame with one row per offered section.
    """
    df = pd.read_csv(
        config.OFFERINGS_FILE,
        sep="\t",
        encoding=config.FILE_ENCODINGS["offerings"],
    )
    df = df.rename(columns={"ID": "offering_id"})
    df["offering_id"] = df["offering_id"].map(_clean_text)
    df["course_code"] = df["course_code"].map(_clean_text)
    # Hidden spaces in instructor names are the classic trap here.
    for col in ("instructor_1", "instructor_2"):
        df[col] = df[col].map(_clean_text)
    for col in ("pref_1", "pref_2", "pref_3"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
    logger.info("Loaded %d course offerings.", len(df))
    return df.reset_index(drop=True)


def load_curriculum() -> pd.DataFrame:
    """Read Curriculum.txt with cleaned codes and a normalised match key.

    Returns:
        Raw curriculum DataFrame (one row per program/semester listing) with an
        added ``_code_norm`` column.
    """
    df = pd.read_csv(
        config.CURRICULUM_FILE,
        sep="\t",
        encoding=config.FILE_ENCODINGS["curriculum"],
    )
    df = df.rename(columns={"Program": "program"})
    df["course_code"] = df["course_code"].map(_clean_text)
    df["_code_norm"] = df["course_code"].map(_normalize_code)
    df["program"] = df["program"].map(_clean_text)
    df["type"] = df["type"].map(_clean_text)
    df["level"] = df["level"].map(_clean_text)
    df["special"] = df["special"].map(_clean_text)
    df["enrollment"] = pd.to_numeric(df["enrollment"], errors="coerce")
    logger.info("Loaded %d curriculum rows.", len(df))
    return df.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Curriculum aggregation (a course code may appear under several programs)
# --------------------------------------------------------------------------- #
_COMPULSORY_TYPES = {"compulsory", "zorunlu"}


def _aggregate_curriculum(curr: pd.DataFrame) -> Dict[str, dict]:
    """Collapse the curriculum to one record per normalised course code.

    Because a code such as ``BIL 113E`` is listed for both ECN and ISL (with
    different enrollments), we keep *all* programs / semesters but pick a single
    representative enrollment (the maximum, the conservative choice for room
    capacity).

    Returns:
        Mapping ``code_norm -> record`` where each record carries aggregated
        program/semester/type membership and derived flags.
    """
    records: Dict[str, dict] = {}
    for code_norm, grp in curr.groupby("_code_norm"):
        programs = sorted({p for p in grp["program"].dropna()})
        semesters = sorted({str(s) for s in grp["semester"].dropna()})
        types = {t.lower() for t in grp["type"].dropna()}
        levels = sorted({lv for lv in grp["level"].dropna()})
        # A representative non-Havuz program is more useful for cohort
        # constraints than the pooled "Havuz" label.
        non_havuz = [p for p in programs if p != config.HAVUZ_PROGRAM_LABEL]
        records[code_norm] = {
            "course_name": _clean_text(grp["course_name"].iloc[0]),
            "programs": programs,
            "program_primary": (non_havuz or programs or [None])[0],
            "semesters": semesters,
            "enrollment": grp["enrollment"].max(),  # NaN if all missing
            "is_compulsory": bool(types & _COMPULSORY_TYPES),
            "is_lab": bool(grp["special"].fillna("").str.lower().eq("computer lab").any()),
            "is_online": bool(grp["special"].fillna("").str.lower().eq("online").any()),
            "is_havuz_curr": config.HAVUZ_PROGRAM_LABEL in programs,
            "is_graduate": ("Graduate" in levels)
            or bool({p for p in programs} & config.GRADUATE_PROGRAMS),
            "levels": levels,
        }
    return records


def _match_record(code_norm: Optional[str], lookup: Dict[str, dict]) -> Optional[dict]:
    """Find a curriculum record for a code, tolerating the ``E`` suffix.

    Offerings sometimes drop or add the trailing ``E`` (e.g. ``BUS 202`` vs the
    curriculum's ``BUS 202E``). We try the exact code first, then ``+E``, then
    the code with a trailing ``E`` removed.
    """
    if code_norm is None:
        return None
    if code_norm in lookup:
        return lookup[code_norm]
    if code_norm + "E" in lookup:
        return lookup[code_norm + "E"]
    if code_norm.endswith("E") and code_norm[:-1] in lookup:
        return lookup[code_norm[:-1]]
    return None


# --------------------------------------------------------------------------- #
# Main build
# --------------------------------------------------------------------------- #
def build_dataset() -> Dataset:
    """Load, clean, join, flag, correct and validate everything.

    Returns:
        A populated :class:`Dataset`.
    """
    setup_logging()
    classrooms = load_classrooms()
    offerings = load_offerings()
    curriculum = load_curriculum()

    lookup = _aggregate_curriculum(curriculum)

    # ---- attach curriculum info to each offering ------------------------- #
    enriched_rows: List[dict] = []
    for row in offerings.to_dict("records"):
        code_norm = _normalize_code(row["course_code"])
        rec = _match_record(code_norm, lookup)
        matched = rec is not None
        rec = rec or {}

        prefix = (row["course_code"] or "").split(" ")[0].upper()
        is_havuz = bool(rec.get("is_havuz_curr")) or prefix in config.HAVUZ_PREFIXES

        enriched_rows.append(
            {
                **row,
                "course_name": rec.get("course_name"),
                "program_primary": rec.get("program_primary"),
                "programs": rec.get("programs", []),
                "semesters": rec.get("semesters", []),
                "enrollment_total": rec.get("enrollment"),
                "is_compulsory": bool(rec.get("is_compulsory", False)),
                "is_lab": bool(rec.get("is_lab", False)),
                "is_online": bool(rec.get("is_online", False)),
                "is_havuz": is_havuz,
                "is_graduate": bool(rec.get("is_graduate", False)),
                "is_split_lab": (row["course_code"] in config.SPLIT_LAB_COURSES),
                "curriculum_matched": matched,
            }
        )

    df = pd.DataFrame(enriched_rows)

    # ---- slot-only flag (havuz + manual overrides) ----------------------- #
    # Slot-only offerings get a time slot + instructor-conflict only, no room.
    df["is_slot_only"] = df["is_havuz"] | df["course_code"].isin(
        config.SLOT_ONLY_OVERRIDES
    )
    forced = df["course_code"].isin(config.SLOT_ONLY_OVERRIDES).sum()
    if forced:
        logger.info("%d offering(s) forced to slot-only via override.", int(forced))

    # ---- reason a course is slot-only (shown in the Excel output) -------- #
    _max_room_cap = int(classrooms["capacity"].max())

    def _slot_only_reason(r: pd.Series) -> str:
        if not r["is_slot_only"]:
            return ""
        if r["is_havuz"]:
            return "havuz"
        if r["is_online"]:
            return "online"
        if pd.notna(r["enrollment_total"]) and r["enrollment_total"] > _max_room_cap:
            return "capacity"
        return "override"

    df["slot_only_reason"] = df.apply(_slot_only_reason, axis=1)

    # ---- per-section enrollment ------------------------------------------ #
    # The Curriculum lists ONE enrollment per course code; when a course is
    # offered in several sections (multiple offerings share a code), that figure
    # is the whole cohort.  We therefore divide it evenly across the offered
    # sections (rounding up) to obtain a realistic per-section size.  Single
    # section courses are unaffected (n_sections == 1).
    df["n_sections"] = df.groupby("course_code")["offering_id"].transform("size")
    df["enrollment"] = np.ceil(df["enrollment_total"] / df["n_sections"])
    multi = df.loc[df["n_sections"] > 1, "course_code"].nunique()
    logger.info(
        "Split cohort enrollment across sections for %d multi-section course(s).",
        multi,
    )

    # ---- manual enrollment corrections ----------------------------------- #
    for off_id, new_val in config.ENROLLMENT_OVERRIDES.items():
        mask = df["offering_id"] == off_id
        if mask.any():
            old = df.loc[mask, "enrollment"].iloc[0]
            df.loc[mask, "enrollment"] = new_val
            logger.info(
                "Override enrollment for %s (%s): %s -> %s",
                off_id,
                df.loc[mask, "course_code"].iloc[0],
                old,
                new_val,
            )

    # ---- flag split-ELIGIBLE courses ------------------------------------- #
    # Per Constraint 13: ONLY computer lab courses whose enrollment exceeds the
    # capacity of a single lab room may be split across multiple labs in the
    # same time slot.  Non-lab courses are never split regardless of enrollment.
    max_cap = int(classrooms["capacity"].max())
    max_lab_cap = int(classrooms.loc[classrooms["is_lab"], "capacity"].max())

    def _needs_split(r: pd.Series) -> bool:
        if r["is_slot_only"] or pd.isna(r["enrollment"]):
            return False
        if r["course_code"] in config.SPLIT_LAB_COURSES:
            return True
        # Only lab courses may be split (Constraint 13).
        return bool(r["is_lab"] and r["enrollment"] > max_lab_cap)

    df["needs_split"] = df.apply(_needs_split, axis=1)
    # Keep the original brief-specific flag for transparency.
    df["is_split_lab"] = df["is_split_lab"] & df["is_lab"]
    logger.info(
        "%d offering(s) flagged needs_split (multi-room).", int(df["needs_split"].sum())
    )

    issues = _validate(df, classrooms)
    dataset = Dataset(offerings=df, classrooms=classrooms, issues=issues)
    return dataset


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def _validate(offerings: pd.DataFrame, classrooms: pd.DataFrame) -> List[str]:
    """Run data-quality checks and return a list of warning strings."""
    issues: List[str] = []

    # 1) offerings that did not match the curriculum
    unmatched = offerings.loc[~offerings["curriculum_matched"], "course_code"].tolist()
    if unmatched:
        issues.append(
            f"{len(unmatched)} offering(s) without a curriculum match: "
            f"{sorted(set(unmatched))}"
        )

    # 2) missing enrollment for room-requiring (non slot-only) courses
    need_room = offerings[~offerings["is_slot_only"]]
    missing_enr = need_room[need_room["enrollment"].isna()]
    if not missing_enr.empty:
        issues.append(
            f"{len(missing_enr)} room-requiring offering(s) have NO enrollment "
            f"value (capacity constraint undefined): "
            f"{sorted(set(missing_enr['course_code']))}"
        )

    # 3) invalid preference values
    for col in ("pref_1", "pref_2", "pref_3"):
        bad = offerings[
            offerings[col].notna()
            & (~offerings[col].between(config.VALID_PREF_MIN, config.VALID_PREF_MAX))
        ]
        if not bad.empty:
            issues.append(f"{len(bad)} invalid value(s) in {col}.")

    # 4) capacity feasibility.
    #    * A non-split course must fit into SOME single room of the right kind.
    #    * A split course must fit into the combined capacity of its largest
    #      MAX_ROOMS_PER_SPLIT rooms (a split uses at most that many).
    k = config.MAX_ROOMS_PER_SPLIT
    topk = lambda caps: int(sum(sorted(caps, reverse=True)[:k]))
    total_cap = topk(classrooms["capacity"])
    total_lab_cap = topk(classrooms.loc[classrooms["is_lab"], "capacity"])
    max_cap = int(classrooms["capacity"].max())
    max_lab_cap = int(classrooms.loc[classrooms["is_lab"], "capacity"].max())
    n_split = 0
    for row in offerings.itertuples():
        if row.is_slot_only or pd.isna(row.enrollment):
            continue
        if row.needs_split:
            n_split += 1
            combined = total_lab_cap if row.is_lab else total_cap
            if row.enrollment > combined:
                issues.append(
                    f"{row.course_code} ({row.offering_id}) enrollment "
                    f"{int(row.enrollment)} exceeds even the COMBINED "
                    f"{'lab' if row.is_lab else 'room'} capacity ({combined}) - "
                    f"a multi-room split cannot accommodate it."
                )
            continue
        ceiling = max_lab_cap if row.is_lab else max_cap
        if row.enrollment > ceiling:
            issues.append(
                f"{row.course_code} ({row.offering_id}) enrollment "
                f"{int(row.enrollment)} exceeds the largest "
                f"{'lab' if row.is_lab else 'room'} capacity ({ceiling})."
            )
    if n_split:
        logger.info(
            "%d offering(s) will be assigned to multiple rooms (needs_split).",
            n_split,
        )

    if issues:
        for msg in issues:
            logger.warning("DATA ISSUE: %s", msg)
    else:
        logger.info("No data-quality issues detected.")
    return issues


# --------------------------------------------------------------------------- #
# Summary report
# --------------------------------------------------------------------------- #
def summary_report(dataset: Dataset) -> None:
    """Print a human-readable overview of the prepared data set."""
    off = dataset.offerings
    rooms = dataset.classrooms

    instructors = pd.unique(
        pd.concat([off["instructor_1"], off["instructor_2"]]).dropna()
    )

    print("\n" + "=" * 62)
    print(" DATA SUMMARY - END 478E Course Timetabling")
    print("=" * 62)
    print(f" Offerings (sections)     : {len(off)}")
    print(f" Distinct course codes    : {off['course_code'].nunique()}")
    print(f" Distinct instructors     : {len(instructors)}")
    print(f" Classrooms               : {len(rooms)}  (labs: {rooms['is_lab'].sum()})")
    print(f" Total room capacity      : {int(rooms['capacity'].sum())}")
    print("-" * 62)
    print(f" Compulsory offerings     : {int(off['is_compulsory'].sum())}")
    print(f" Lab-requiring offerings  : {int(off['is_lab'].sum())}")
    print(f" Pool (havuz) offerings   : {int(off['is_havuz'].sum())}")
    print(f" Slot-only (no room)      : {int(off['is_slot_only'].sum())}")
    print(f" Multi-room (split) offer.: {int(off['needs_split'].sum())}")
    print(f" Graduate offerings       : {int(off['is_graduate'].sum())}")
    print(f" Unmatched in curriculum  : {int((~off['curriculum_matched']).sum())}")
    print("-" * 62)

    # Demand per slot, counting each offering's pref_1 (first choice).
    print(" First-choice (pref_1) demand per slot:")
    demand = off["pref_1"].value_counts().sort_index()
    for slot in config.ALL_SLOTS:
        count = int(demand.get(slot, 0))
        bar = "#" * count
        print(f"   {slot} {config.TIME_SLOTS[slot]:<10}: {count:>3} {bar}")
    print("-" * 62)

    if dataset.issues:
        print(f" {len(dataset.issues)} data-quality issue(s):")
        for msg in dataset.issues:
            print(f"   - {msg}")
    else:
        print(" No data-quality issues detected.")
    print("=" * 62 + "\n")


if __name__ == "__main__":
    setup_logging()
    ds = build_dataset()
    summary_report(ds)
