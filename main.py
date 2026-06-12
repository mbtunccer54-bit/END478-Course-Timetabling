"""
main.py — command-line entry point for the END 478E timetabling project.

A thin, user-friendly wrapper around the modules in ``src/``.

Examples
--------
    python main.py explore                       # run the EDA notebook
    python main.py solve --scenario combined_default
    python main.py solve --all                   # all 5 scenarios
    python main.py report                        # Excel + PNG deliverables
    python main.py test                          # pytest constraint checks
    python main.py pipeline                      # load -> solve --all -> report -> test
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from src import config
from src.data_loader import build_dataset, setup_logging

ROOT = Path(__file__).resolve().parent


def _banner(msg: str) -> None:
    print(f"\n{'=' * 64}\n  {msg}\n{'=' * 64}")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_explore(_: argparse.Namespace) -> int:
    """Execute the exploration notebook in place."""
    _banner("Running EDA notebook")
    nb = ROOT / "notebooks" / "exploration.ipynb"
    if not nb.exists():
        print(f"ERROR: notebook not found: {nb}")
        return 1
    rc = subprocess.call([
        sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook",
        "--execute", "--inplace", str(nb), "--ExecutePreprocessor.timeout=180",
    ])
    print("Notebook executed; figures in outputs/plots/." if rc == 0 else "Notebook failed.")
    return rc


def cmd_solve(args: argparse.Namespace) -> int:
    """Solve a single scenario or all of them."""
    from src.model import build_model
    from src.solver import run_all_scenarios, solve_model

    ds = build_dataset()

    if args.all:
        _banner("Solving all scenarios")
        cmp = run_all_scenarios(ds)
        print("\nScenario comparison:")
        print(cmp.to_string(index=False))
        print(f"\nSaved: {config.SCENARIOS_COMPARISON.name} (+ .xlsx)")
        return 0

    name = args.scenario
    spec = next((s for s in config.SCENARIOS if s["name"] == name), None)
    if spec is None:
        names = ", ".join(s["name"] for s in config.SCENARIOS)
        print(f"ERROR: unknown scenario '{name}'. Choose from: {names}")
        return 2

    _banner(f"Solving scenario: {name}")
    tm = build_model(ds, objective="F_combined", weights=spec["weights"])
    res = solve_model(
        tm, ds, scenario_name=name, time_limit=spec["time_limit"],
        log_dir=config.SOLVER_LOGS_DIR, solution_name=name,
    )
    print(f"\nStatus     : {res.status}")
    print(f"Runtime    : {res.solve_time:.1f}s")
    if res.feasible:
        for k, v in res.kpis.items():
            print(f"  {k:<24}: {v}")
        print(f"\nSolution saved: {res.solution_path}")
        return 0
    print("No feasible solution found (see diagnosis above).")
    return 1


def cmd_report(_: argparse.Namespace) -> int:
    """Generate Excel + PNG deliverables for the production solution."""
    from src.reporter import export_offerings_solution, generate_report

    _banner("Building report deliverables")
    sol_path = config.SOLUTIONS_DIR / "combined_default.parquet"
    if not sol_path.exists():
        print("ERROR: production solution not found. Run "
              "'python main.py solve --scenario combined_default' first.")
        return 1
    out = generate_report()
    exp = export_offerings_solution()
    print("\nGenerated:")
    for k, v in out.items():
        if isinstance(v, list):
            print(f"  {k}: {len(v)} files in outputs/plots/")
        else:
            print(f"  {k}: {Path(v).name}")
    print(f"  offerings_solution_txt: {Path(exp['txt']).name}")
    print(f"  offerings_solution_xlsx: {Path(exp['xlsx']).name}")
    return 0


def cmd_test(_: argparse.Namespace) -> int:
    """Run the pytest constraint-validation suite."""
    _banner("Running constraint validation tests")
    return subprocess.call([sys.executable, "-m", "pytest", "tests/", "-v", "-s"])


def cmd_pipeline(args: argparse.Namespace) -> int:
    """Run the full pipeline: solve all -> report -> test."""
    _banner("FULL PIPELINE")
    t0 = time.perf_counter()
    steps = [
        ("solve --all", lambda: cmd_solve(argparse.Namespace(all=True, scenario=None))),
        ("report", lambda: cmd_report(args)),
        ("test", lambda: cmd_test(args)),
    ]
    for label, fn in steps:
        rc = fn()
        if rc != 0:
            print(f"\nPipeline stopped: step '{label}' failed (rc={rc}).")
            return rc
    print(f"\nPipeline complete in {time.perf_counter() - t0:.0f}s.")
    return 0


# --------------------------------------------------------------------------- #
# Argument parsing
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="main.py",
        description="END 478E — Course Timetabling Optimization CLI.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--verbose", action="store_true", help="enable verbose (DEBUG) logging")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("explore", help="run the EDA notebook").set_defaults(func=cmd_explore)

    sp = sub.add_parser("solve", help="solve one or all scenarios")
    g = sp.add_mutually_exclusive_group()
    g.add_argument("--scenario", default="combined_default",
                   help="scenario name (default: combined_default)")
    g.add_argument("--all", action="store_true", help="solve all scenarios")
    sp.set_defaults(func=cmd_solve)

    sub.add_parser("report", help="build Excel + PNG deliverables").set_defaults(func=cmd_report)
    sub.add_parser("test", help="run pytest constraint checks").set_defaults(func=cmd_test)
    sub.add_parser("pipeline", help="solve --all -> report -> test").set_defaults(func=cmd_pipeline)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging("DEBUG" if args.verbose else "INFO")
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"\nERROR: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
