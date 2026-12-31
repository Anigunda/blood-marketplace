#!/usr/bin/env python3
"""Reproducible local benchmark suite for BloodFrame & BloodSheet (macOS & Linux).

Generates synthetic messy CSVs (mixed types, Unicode ₹, messy whitespace/case,
nulls, duplicates) and measures median wall time + peak RSS via scripts/rss_timer.
Also compares against Python stdlib csv and pandas (if installed).
"""
import argparse
import csv
import os
import re
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMER = os.path.join(ROOT, "scripts", "rss_timer")
BF = os.path.join(ROOT, "bloodframe", "bloodframe")
BS = os.path.join(ROOT, "bloodsheet", "bloodsheet")


def run_timed(cmd, discard_stdout=True):
    args = [TIMER] + (["-q"] if discard_stdout else []) + cmd
    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    m = re.search(r"ms=([0-9.]+) rss_kb=(\d+) rc=(\d+)", p.stderr)
    if not m:
        raise RuntimeError(f"rss_timer failed for {cmd}: {p.stderr}")
    ms, rss_kb, rc = float(m.group(1)), int(m.group(2)), int(m.group(3))
    if rc != 0:
        raise RuntimeError(f"command {cmd} exited {rc}: {p.stderr}")
    return ms, rss_kb / 1024.0


def median_run(cmd, repeats):
    times, rsses = [], []
    for _ in range(repeats):
        ms, mb = run_timed(cmd, discard_stdout=True)
        times.append(ms)
        rsses.append(mb)
    return statistics.median(times), statistics.median(rsses)


def generate_messy_csv(path, rows):
    cities = ["  hyderabad ", "MUMBAI", "Delhi", "bengaluru ", "CHENNAI", " pune", "Kolkata", "Surat"]
    amounts = ["₹1,250.50", "₹2,499.00", "500", "₹12,500", "(200)", "", "₹99.50", "3500"]
    dates = ["05/01/2026", "2026-01-06", "Jan 7, 2026", "08-01-2026"]
    phones = ["9876543210", "+91 98111 22222", "09822233333", ""]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order_id", "customer", "city", "amount", "quantity", "order_date", "phone", "payment_method"])
        for i in range(rows):
            w.writerow([
                f"ORD-{i + 1}",
                f"  user_{i % 500}  ",
                cities[i % len(cities)],
                amounts[i % len(amounts)],
                str((i % 5) + 1),
                dates[i % len(dates)],
                phones[i % len(phones)],
                "UPI" if i % 2 == 0 else "Card",
            ])


def generate_formula_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("qty,price,total\n")
        for i in range(rows):
            r = i + 2
            f.write(f"{(i % 9) + 1},{(i % 50) * 10 + 5},=A{r}*B{r}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=100000)
    ap.add_argument("--repeats", type=int, default=7)
    args = ap.parse_args()

    for req in (TIMER, BF, BS):
        if not os.path.exists(req):
            print(f"Missing {req}. Run 'make build && make scripts/rss_timer' first.", file=sys.stderr)
            sys.exit(1)

    with tempfile.TemporaryDirectory() as tmp:
        messy_csv = os.path.join(tmp, "messy.csv")
        formula_csv = os.path.join(tmp, "formula.csv")
        print(f"Generating {args.rows:,}-row synthetic CSVs in {tmp}...")
        generate_messy_csv(messy_csv, args.rows)
        generate_formula_csv(formula_csv, args.rows)
        print(f"  messy.csv:   {os.path.getsize(messy_csv) / 1e6:.1f} MB")
        print(f"  formula.csv: {os.path.getsize(formula_csv) / 1e6:.1f} MB\n")

        bf_ms, bf_mb = median_run(
            [BF, "run", messy_csv, "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"],
            args.repeats,
        )
        bs_ms, bs_mb = median_run([BS, "eval", formula_csv], args.repeats)

        py_csv_script = (
            "import csv, sys; tot={}\n"
            "with open(sys.argv[1], encoding='utf-8') as f:\n"
            "  r=csv.DictReader(f)\n"
            "  for row in r:\n"
            "    a=row['amount'].strip().replace('₹','').replace(',','')\n"
            "    if not a: continue\n"
            "    if a.startswith('(') and a.endswith(')'): a='-'+a[1:-1]\n"
            "    v=float(a)\n"
            "    if v>100:\n"
            "      c=row['city'].strip().title()\n"
            "      tot[c]=tot.get(c,0.0)+v\n"
            "for k,v in sorted(tot.items(), key=lambda x:-x[1]): print(f'{k},{v}')\n"
        )
        py_ms, py_mb = median_run([sys.executable, "-c", py_csv_script, messy_csv], args.repeats)

        print(f"Results (median of {args.repeats} runs, {args.rows:,} rows):")
        print(f"  BloodFrame streaming groupby : {bf_ms:8.1f} ms | Peak RSS {bf_mb:5.1f} MB")
        print(f"  Python stdlib csv baseline   : {py_ms:8.1f} ms | Peak RSS {py_mb:5.1f} MB ({py_ms / bf_ms:.1f}x slower)")
        print(f"  BloodSheet streaming eval    : {bs_ms:8.1f} ms | Peak RSS {bs_mb:5.1f} MB")

        has_pandas = subprocess.run([sys.executable, "-c", "import pandas"], stderr=subprocess.DEVNULL).returncode == 0
        if has_pandas:
            pd_script = (
                "import pandas as pd, sys\n"
                "df=pd.read_csv(sys.argv[1], usecols=['city','amount'])\n"
                "df['city']=df['city'].astype(str).str.strip().str.title()\n"
                "s=df['amount'].astype(str).str.strip().str.replace('₹','',regex=False).str.replace(',','',regex=False)\n"
                "s=s.str.replace(r'^\\((.*)\\)$', r'-\\1', regex=True)\n"
                "df['amount']=pd.to_numeric(s, errors='coerce')\n"
                "out=df[df['amount']>100].groupby('city')['amount'].sum().sort_values(ascending=False)\n"
                "print(out.to_csv())\n"
            )
            pd_ms, pd_mb = median_run([sys.executable, "-c", pd_script, messy_csv], args.repeats)
            print(f"  pandas subprocess baseline   : {pd_ms:8.1f} ms | Peak RSS {pd_mb:5.1f} MB ({pd_ms / bf_ms:.1f}x slower)")
        else:
            print("  pandas                       : not installed (pip install pandas to compare)")


if __name__ == "__main__":
    main()
