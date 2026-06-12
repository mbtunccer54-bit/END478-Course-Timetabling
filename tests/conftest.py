"""
Pytest fixtures for the constraint-validation suite.

Loads the most recent ``combined_default`` production solution and enriches it
with the offering attributes (program, semester, lab/split/slot-only flags,
instructors) needed to check every constraint.
"""

from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

# Make the project root importable when pytest is run from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import config  # noqa: E402
from src.data_loader import build_dataset  # noqa: E402
from src.model import _prog_clean, _sem_first  # noqa: E402

NO_ROOM = "(no room)"


@pytest.fixture(scope="session")
def dataset():
    """The prepared data set (offerings + classrooms)."""
    return build_dataset()


@pytest.fixture(scope="session")
def production_path() -> Path:
    """Path to the most recent combined_default solution parquet."""
    files = glob.glob(str(config.SOLUTIONS_DIR / "combined_default*.parquet"))
    assert files, (
        "No combined_default*.parquet found in outputs/solutions/. "
        "Run the solver/scenarios first."
    )
    return Path(max(files, key=os.path.getmtime))


@pytest.fixture(scope="session")
def solution(dataset, production_path) -> pd.DataFrame:
    """Production solution enriched with offering attributes."""
    df = pd.read_parquet(production_path)
    attr = dataset.offerings.set_index("offering_id")

    df["program"] = df["course_id"].map(lambda c: _prog_clean(attr.loc[c, "program_primary"]))
    df["semester"] = df["course_id"].map(lambda c: _sem_first(attr.loc[c, "semesters"]))
    df["is_compulsory"] = df["course_id"].map(attr["is_compulsory"])
    df["needs_lab"] = df["course_id"].map(attr["is_lab"])
    df["is_slot_only"] = df["course_id"].map(attr["is_slot_only"])
    df["needs_split"] = df["course_id"].map(attr["needs_split"])
    return df


@pytest.fixture(scope="session")
def instructors_of(dataset):
    """Mapping course_id -> list of (cleaned) instructor names."""
    out = {}
    for _, r in dataset.offerings.iterrows():
        out[r["offering_id"]] = [
            n for n in (r["instructor_1"], r["instructor_2"]) if isinstance(n, str) and n
        ]
    return out


@pytest.fixture(scope="session")
def prefs_of(dataset):
    """Mapping course_id -> set of preferred slots."""
    out = {}
    for _, r in dataset.offerings.iterrows():
        out[r["offering_id"]] = {
            int(r[c]) for c in ("pref_1", "pref_2", "pref_3") if pd.notna(r[c])
        }
    return out
