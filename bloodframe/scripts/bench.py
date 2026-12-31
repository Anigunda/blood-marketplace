#!/usr/bin/env python3
"""BloodFrame benchmark: one pipeline, four engines, same input, same answer.

Pipeline under test (BloodFrame spelling):

    bloodframe run bench.csv "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"

Equivalent work in each engine:
  1. read the CSV
  2. clean city (strip whitespace)          -- BloodFrame `clean`
  3. keep rows with amount > 100            -- `filter amount>100`
  4. sum amount per city                    -- `groupby city sum amount`
  5. sort by the sum, descending            -- `sort amount_sum desc`

Usage:
    python3 scripts/bench.py                 # 100k rows, 3 repeats each
    python3 scripts/bench.py --rows 1000000 --repeats 5
    BLOODFRAME=/path/to/bloodframe python3 scripts/bench.py
    python3 scripts/bench.py --keep          # keep the generated CSV

Notes / fairness:
  * The generated CSV is deterministic (seeded) and identical for every engine.
  * BloodFrame is timed as a subprocess, so its number includes process
    startup + CSV parse + pipeline + printing. The Python engines are timed
    in-process and include CSV parse. That asymmetry is the point of a CLI
    benchmark -- it is what a shell user actually waits for -- but read the
    table with it in mind.
  * pandas / polars are optional: if they are not importable the row is
    reported as "unavailable" instead of failing the run. Same for the
    bloodframe binary if it cannot be found or exits non-zero.
  * Every engine's result is checked against the stdlib-csv result
    (same cities, sums within 0.01) so a fast-but-wrong run cannot win.
"""

from __future__ import annotations

import argparse
import csv
import os
import random
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CITIES = [
    "Hyderabad", "Mumbai", "Bengaluru", "Delhi", "Chennai", "Pune",
    "Kolkata", "Ahmedabad", "Jaipur", "Kochi", "Lucknow", "Patna", "Surat",
]
PRODUCTS = [
    "Wireless Earbuds", "Mechanical Keyboard", "Yoga Mat", "Running Shoes",
    "Desk Lamp", "Smart Watch", "Backpack", "Office Chair", "Perfume 100ml",
    "Electric Kettle",
]
PAYMENTS = ["UPI", "Credit Card", "Debit Card", "Net Banking", "Cash on Delivery"]
PIPELINE = "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"


# --------------------------------------------------------------------------
# Data generation
# --------------------------------------------------------------------------

def generate_csv(path: Path, rows: int, seed: int = 42) -> None:
    """Write a deterministic sales CSV. Amount is a plain number here so the
    benchmark measures the pipeline, not currency parsing (demo/messy.csv is
    the file for that). City occasionally carries stray spaces so `clean`
    has real work to do."""
    rng = random.Random(seed)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["order_id", "customer_name", "city", "order_date",
             "product", "quantity", "amount", "payment_method"]
        )
        for i in range(1, rows + 1):
            city = rng.choice(CITIES)
            if rng.random() < 0.05:          # 5% messy whitespace for `clean`
                city = f" {city} "
            writer.writerow([
                f"ORD-{100000 + i}",
                f"Customer {rng.randint(1, 20000)}",
                city,
                f"2026-12-{rng.randint(1, 28):02d}",
                rng.choice(PRODUCTS),
                rng.randint(1, 4),
                f"{rng.uniform(49, 25000):.2f}",
                rng.choice(PAYMENTS),
            ])


# --------------------------------------------------------------------------
# Engines. Each returns [(city, amount_sum), ...] sorted desc by amount_sum.
# --------------------------------------------------------------------------

def run_python_csv(path: Path) -> list[tuple[str, float]]:
    totals: dict[str, float] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            amount = float(row["amount"])
            if amount > 100:
                city = row["city"].strip()          # `clean`
                totals[city] = totals.get(city, 0.0) + amount
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)


def run_pandas(path: Path) -> list[tuple[str, float]]:
    import pandas as pd  # ImportError -> reported as unavailable by caller

    df = pd.read_csv(path, usecols=["city", "amount"])
    df["city"] = df["city"].str.strip()             # `clean`
    out = (
        df[df["amount"] > 100]
        .groupby("city", as_index=False)["amount"].sum()
        .rename(columns={"amount": "amount_sum"})
        .sort_values("amount_sum", ascending=False)
    )
    return [(str(c), float(s)) for c, s in zip(out["city"], out["amount_sum"])]


def run_polars(path: Path) -> list[tuple[str, float]]:
    import polars as pl  # ImportError -> reported as unavailable by caller

    out = (
        pl.scan_csv(path)
        .select(
            pl.col("city").str.strip_chars(),       # `clean`
            pl.col("amount"),
        )
        .filter(pl.col("amount") > 100)
        .group_by("city")
        .agg(pl.col("amount").sum().alias("amount_sum"))
        .sort("amount_sum", descending=True)
        .collect()
    )
    return [(str(c), float(s)) for c, s in zip(out["city"], out["amount_sum"])]


def find_bloodframe() -> str | None:
    """Locate the CLI: $BLOODFRAME, then PATH, then next to this repo."""
    env = os.environ.get("BLOODFRAME")
    if env:
        return env
    on_path = shutil.which("bloodframe")
    if on_path:
        return on_path
    here = Path(__file__).resolve()
    for candidate in (
        here.parent.parent / "bloodframe",          # bloodframe/bloodframe
        here.parent.parent / "bin" / "bloodframe",  # bloodframe/bin/bloodframe
        Path.cwd() / "bloodframe",
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def run_bloodframe(binary: str, path: Path) -> list[tuple[str, float]]:
    proc = subprocess.run(
        [binary, "run", str(path), PIPELINE],
        capture_output=True, text=True, timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"exit {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:200]}"
        )
    # Expected stdout: CSV with a header row naming city + amount_sum.
    rows = [r for r in csv.reader(proc.stdout.splitlines()) if r]
    if not rows:
        raise RuntimeError("bloodframe produced no output")
    header = [h.strip().lower() for h in rows[0]]
    try:
        city_i = header.index("city")
        sum_i = next(i for i, h in enumerate(header) if "amount" in h)
    except (ValueError, StopIteration):
        # No recognisable header: assume "city,amount_sum" with no header.
        city_i, sum_i, rows = 0, 1, rows
        return [(r[city_i].strip(), float(r[sum_i].replace("₹", "").replace(",", "")))
                for r in rows]
    return [
        (r[city_i].strip(), float(r[sum_i].replace("₹", "").replace(",", "")))
        for r in rows[1:]
    ]


# --------------------------------------------------------------------------
# Harness
# --------------------------------------------------------------------------

def check_result(name: str, got, expected) -> str:
    if got is None:
        return "-"
    if len(got) != len(expected):
        return f"MISMATCH ({len(got)} groups vs {len(expected)})"
    for (city, total), (exp_city, exp_total) in zip(got, expected):
        if city != exp_city or abs(total - exp_total) > 0.01:
            return f"MISMATCH ({city}={total:.2f} vs {exp_city}={exp_total:.2f})"
    return "ok"


def time_engine(fn, repeats: int):
    """Return (median_seconds, last_result, error_or_None). One warm-up run
    first so import/JIT/page-cache costs don't land in the first repeat --
    except that warm-up is also where ImportError surfaces."""
    try:
        result = fn()                                # warm-up, untimed
    except ImportError as exc:
        return None, None, f"unavailable ({exc.name or exc} not installed)"
    except Exception as exc:                         # noqa: BLE001 - report, don't crash
        return None, None, f"failed: {exc}"
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - start)
    return statistics.median(times), result, None


def measure_bloodframe_rss(binary: str, path: Path) -> float:
    """Peak RSS of one bloodframe run, measured from a small wrapper
    process (RUSAGE_CHILDREN inherits the fork parent's high-water
    mark, so measuring from this pandas-loaded process overstates it)."""
    code = (
        "import subprocess,resource,sys;"
        "subprocess.run(sys.argv[1:],capture_output=True);"
        "print(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code, binary, "run", str(path), PIPELINE],
        capture_output=True, text=True, timeout=300,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--keep", action="store_true",
                        help="keep the generated CSV (path is printed)")
    parser.add_argument("--csv", type=Path, default=None,
                        help="benchmark this existing CSV instead of generating one")
    args = parser.parse_args(argv)

    tmpdir = None
    if args.csv:
        csv_path = args.csv
    else:
        tmpdir = tempfile.mkdtemp(prefix="bloodframe-bench-")
        csv_path = Path(tmpdir) / "bench.csv"
        generate_csv(csv_path, args.rows)

    size_mb = csv_path.stat().st_size / 1e6
    print(f"BloodFrame bench: {args.rows:,} rows, {size_mb:.1f} MB, "
          f"median of {args.repeats} runs (+1 warm-up)")
    print(f"Pipeline: bloodframe run {csv_path.name} \"{PIPELINE}\"")
    print()

    binary = find_bloodframe()
    engines = [
        ("bloodframe CLI", (lambda: run_bloodframe(binary, csv_path)) if binary else None),
        ("python csv (stdlib)", lambda: run_python_csv(csv_path)),
        ("pandas", lambda: run_pandas(csv_path)),
        ("polars", lambda: run_polars(csv_path)),
    ]

    results = {}
    for name, fn in engines:
        if fn is None:
            results[name] = (None, None, "unavailable (bloodframe binary not found; "
                                         "set $BLOODFRAME or put it on PATH)")
        else:
            results[name] = time_engine(fn, args.repeats)

    bf_rss_mb = measure_bloodframe_rss(binary, csv_path) if binary else 0.0
    expected = results["python csv (stdlib)"][1]
    baseline = results["python csv (stdlib)"][0]

    print(f"{'engine':<22} {'median':>10} {'vs stdlib':>10}  result")
    print("-" * 72)
    for name, (seconds, result, error) in results.items():
        if error:
            print(f"{name:<22} {'-':>10} {'-':>10}  {error}")
            continue
        speedup = f"{baseline / seconds:.2f}x" if baseline and seconds else "-"
        verdict = check_result(name, result, expected) if expected else "-"
        print(f"{name:<22} {seconds * 1000:>8.1f}ms {speedup:>10}  {verdict}")

    print()
    print(f"Peak RSS: bloodframe subprocess {bf_rss_mb:.1f} MB; "
          f"this python process (interpreter + pandas, if used) "
          f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.1f} MB")
    if expected:
        print(f"Top city: {expected[0][0]}  amount_sum = {expected[0][1]:,.2f} "
              f"({len(expected)} cities)")
    if args.keep and not args.csv:
        print(f"Generated CSV kept at: {csv_path}")
    elif tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
