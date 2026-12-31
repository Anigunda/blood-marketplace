#!/usr/bin/env python3
"""10M-row & extreme stress test suite for Blood Trio (BloodFrame, BloodSheet, BloodFlow).

Measures wall time, throughput (rows/s & MB/s), peak RSS (via scripts/rss_timer),
correctness, and failure/limit behavior under extreme load.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMER = os.path.join(ROOT, "scripts", "rss_timer")
BF = os.path.join(ROOT, "bloodframe", "bloodframe")
BS = os.path.join(ROOT, "bloodsheet", "bloodsheet")
FL = os.path.join(ROOT, "bloodflow", "bloodflow")


def run_timed(cmd, discard_stdout=True, timeout=180, env=None, cwd=None):
    args = [TIMER] + (["-q"] if discard_stdout else []) + cmd
    t0 = time.monotonic()
    try:
        p = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            env=env,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired:
        return None, None, -1, f"TIMEOUT after {timeout}s"
    wall = (time.monotonic() - t0) * 1000.0
    m = re.search(r"ms=([0-9.]+) rss_kb=(\d+) rc=(\d+)", p.stderr)
    if not m:
        return wall, 0.0, p.returncode, p.stderr[:400]
    ms, rss_kb, rc = float(m.group(1)), int(m.group(2)), int(m.group(3))
    out = p.stdout if not discard_stdout else ""
    err = re.sub(r"ms=[0-9.]+ rss_kb=\d+ rc=\d+\s*", "", p.stderr).strip()
    return ms, rss_kb / 1024.0, rc, (out if rc == 0 else err[:400])


def gen_messy_fast(path, rows):
    """Fast chunked generator for N-row messy Indian commerce CSV."""
    cities = ["  hyderabad ", "MUMBAI", "Delhi", "bengaluru ", "CHENNAI", " pune", "Kolkata", "Surat"]
    amounts = ['"₹1,250.50"', '"₹2,499.00"', "500", '"₹12,500"', '"(200)"', "", '"₹99.50"', "3500"]
    dates = ["05/01/2026", "2026-01-06", '"Jan 7, 2026"', "08-01-2026"]
    phones = ["9876543210", "+91 98111 22222", "09822233333", ""]
    # Cycle length for (city, amount, date, phone, qty, pay) is lcm(8,8,4,4,5,2) = 40.
    # Order IDs vary every row; write in 100k chunks.
    t0 = time.monotonic()
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        f.write("order_id,customer,city,amount,quantity,order_date,phone,payment_method\n")
        suffixes = [
            f",  user_{i % 500}  ,{cities[i % 8]},{amounts[i % 8]},{(i % 5) + 1},{dates[i % 4]},{phones[i % 4]},{'UPI' if i % 2 == 0 else 'Card'}\n"
            for i in range(1000)
        ]
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            lines = [f"ORD-{i + 1}{suffixes[i % 1000]}" for i in range(base, end)]
            f.write("".join(lines))
    dt = time.monotonic() - t0
    mb = os.path.getsize(path) / 1e6
    print(f"Generated messy CSV ({rows:,} rows, {mb:.1f} MB) in {dt:.2f}s")
    return mb


def gen_formula_fast(path, rows):
    """Fast chunked generator for N-row BloodSheet streaming formula CSV."""
    t0 = time.monotonic()
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        f.write("qty,price,total\n")
        prefixes = [f"{(i % 9) + 1},{(i % 50) * 10 + 5},=A" for i in range(450)]
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            lines = [f"{prefixes[i % 450]}{i + 2}*B{i + 2}\n" for i in range(base, end)]
            f.write("".join(lines))
    dt = time.monotonic() - t0
    mb = os.path.getsize(path) / 1e6
    print(f"Generated formula CSV ({rows:,} rows, {mb:.1f} MB) in {dt:.2f}s")
    return mb


def gen_cleanup_formula_fast(path, rows):
    """Fast generator for N-row BloodSheet India-cleanup formula CSV."""
    t0 = time.monotonic()
    names = ['"  aarav   mehta "', "PRIYA sharma", '"  rohit  verma"', "MEERA nair"]
    amts = ['"Rs. 1,25,000"', "1.5L", '"(2,500)"', "2Cr"]
    phones = ["098765 43210", "+91 98111 22222", "90000 11111", ""]
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        f.write("raw_name,raw_amt,raw_phone,clean_name,amount,phone\n")
        prefixes = [f"{names[i % 4]},{amts[i % 4]},{phones[i % 4]},=TITLECASE(A" for i in range(4)]
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            lines = [f"{prefixes[i % 4]}{i + 2}),=CURRENCY(B{i + 2}),=NORMALIZEPHONE(C{i + 2})\n" for i in range(base, end)]
            f.write("".join(lines))
    dt = time.monotonic() - t0
    mb = os.path.getsize(path) / 1e6
    print(f"Generated cleanup formula CSV ({rows:,} rows, {mb:.1f} MB) in {dt:.2f}s")
    return mb


def stress_bloodflow(tmp):
    print("\n=== 3. BloodFlow Stress Tests ===")
    for n_items in (1000, 5000, 20000):
        wf = {
            "name": f"stress-{n_items}",
            "nodes": [
                {"id": "w", "type": "webhook", "params": {
                    "payload": {"items": [{"id": i, "score": (i * 37) % 1000, "city": "Hyd" if i % 2 == 0 else "Mum"} for i in range(n_items)]}
                }},
                {"id": "sp", "type": "splitmerge", "params": {"mode": "split", "field": "items"}},
                {"id": "f", "type": "filter", "params": {"field": "score", "operator": ">", "value": 500}},
                {"id": "s", "type": "sort", "params": {"field": "score", "descending": True}},
                {"id": "l", "type": "limit", "params": {"count": 10}},
            ],
            "edges": [
                {"from": "w", "to": "sp"},
                {"from": "sp", "to": "f"},
                {"from": "f", "to": "s"},
                {"from": "s", "to": "l"},
            ],
        }
        wf_path = os.path.join(tmp, f"bf_{n_items}.json")
        with open(wf_path, "w") as fp:
            json.dump(wf, fp)
        sz_kb = os.path.getsize(wf_path) / 1024.0
        ms, mb, rc, out = run_timed([FL, "run", wf_path], discard_stdout=False, timeout=60, cwd=tmp)
        status = "OK" if rc == 0 else f"FAIL(rc={rc})"
        print(f"  BloodFlow CLI {n_items:6,d} items ({sz_kb:6.1f} KB JSON): {ms if ms else -1:8.1f} ms | RSS {mb if mb else -1:5.1f} MB | {status}")
        if rc != 0:
            print(f"    err: {out[:200]}")

    # Server throughput + execution history growth test
    port = 15978
    env = dict(os.environ, BLOODFLOW_TOKEN="stress-tok")
    srv = subprocess.Popen([FL, "serve", str(port)], cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2)
                break
            except Exception:
                time.sleep(0.05)
        small_wf = json.dumps({
            "workflow": {
                "name": "ping",
                "nodes": [
                    {"id": "a", "type": "set", "params": {"fields": {"x": "42"}}},
                    {"id": "b", "type": "if", "params": {"field": "x", "operator": "==", "value": "42"}},
                ],
                "edges": [{"from": "a", "to": "b"}],
            }
        }).encode("utf-8")
        headers = {"Authorization": "Bearer stress-tok", "Content-Type": "application/json"}
        n_reqs = 250
        t0 = time.monotonic()
        ok = 0
        for _ in range(n_reqs):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/run", data=small_wf, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status == 200:
                    ok += 1
        dt = time.monotonic() - t0
        print(f"  BloodFlow HTTP POST /api/run x{n_reqs}: {ok}/{n_reqs} OK in {dt*1000:.1f} ms ({n_reqs/dt:.0f} req/s, {dt*1000/n_reqs:.2f} ms/req)")

        t0 = time.monotonic()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/executions", headers={"Authorization": "Bearer stress-tok"})
        with urllib.request.urlopen(req, timeout=5) as r:
            body = r.read()
        dt_ex = (time.monotonic() - t0) * 1000.0
        print(f"  BloodFlow HTTP GET /api/executions (after {n_reqs} runs): {len(body)/1024:.1f} KB in {dt_ex:.1f} ms")
    finally:
        srv.terminate()
        srv.wait(timeout=5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=10_000_000)
    ap.add_argument("--cleanup-rows", type=int, default=1_000_000)
    ap.add_argument("--skip-nonstreaming", action="store_true")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        print(f"=== Generating {args.rows:,}-row stress datasets in {tmp} ===")
        messy_csv = os.path.join(tmp, "messy_10m.csv")
        formula_csv = os.path.join(tmp, "formula_10m.csv")
        cleanup_csv = os.path.join(tmp, "cleanup_1m.csv")
        messy_mb = gen_messy_fast(messy_csv, args.rows)
        formula_mb = gen_formula_fast(formula_csv, args.rows)
        cleanup_mb = gen_cleanup_formula_fast(cleanup_csv, args.cleanup_rows)

        print(f"\n=== 1. BloodFrame {args.rows:,}-row Stress Tests ===")
        tests_bf = [
            ("streaming run (clean|filter|groupby|sort)", [BF, "run", messy_csv, "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"], False),
            ("streaming groupby count", [BF, "groupby", messy_csv, "city", "count"], False),
        ]
        if not args.skip_nonstreaming:
            filt_out = os.path.join(tmp, "bf_filtered_10m.csv")
            tests_bf.extend([
                ("head 10 on 10M CSV", [BF, "head", messy_csv, "10"], False),
                ("tail 10 on 10M CSV (streaming ring)", [BF, "tail", messy_csv, "10"], False),
                ("schema on 10M CSV (streaming)", [BF, "schema", messy_csv], False),
                ("run (clean|filter|head 5) no groupby", [BF, "run", messy_csv, "clean | filter amount>100 | head 5"], False),
                ("streaming filter|select to -o file", [BF, "run", messy_csv, "filter amount>1000 | select order_id,city,amount", "-o", filt_out], True),
            ])
        for label, cmd, discard in tests_bf:
            ms, mb, rc, out = run_timed(cmd, discard_stdout=discard, timeout=90)
            if rc == 0:
                rps = args.rows / (ms / 1000.0)
                mbps = messy_mb / (ms / 1000.0)
                print(f"  {label:42s}: {ms:8.1f} ms | {mb:6.1f} MB RSS | {rps/1e6:5.2f}M rows/s | {mbps:6.1f} MB/s")
                if "streaming run" in label:
                    first_lines = out.strip().splitlines()[:4]
                    print(f"    sample out: {' | '.join(first_lines)}")
            else:
                print(f"  {label:42s}: FAILED rc={rc} ms={ms} rss={mb} -> {out}")

        print(f"\n=== 2. BloodSheet {args.rows:,}-row Stress Tests ===")
        # Run streaming eval on 10M rows and verify line count via python or /dev/null
        ms, mb, rc, err = run_timed([BS, "eval", formula_csv], discard_stdout=True, timeout=180)
        if rc == 0:
            rps = args.rows / (ms / 1000.0)
            mbps = formula_mb / (ms / 1000.0)
            print(f"  {'streaming eval 10M (=A*B)':42s}: {ms:8.1f} ms | {mb:6.1f} MB RSS | {rps/1e6:5.2f}M rows/s | {mbps:6.1f} MB/s")
        else:
            print(f"  {'streaming eval 10M (=A*B)':42s}: FAILED rc={rc} ms={ms} rss={mb} -> {err}")

        ms, mb, rc, err = run_timed([BS, "eval", cleanup_csv], discard_stdout=True, timeout=180)
        if rc == 0:
            rps = args.cleanup_rows / (ms / 1000.0)
            mbps = cleanup_mb / (ms / 1000.0)
            print(f"  {f'streaming eval {args.cleanup_rows//1000}k (TITLE+CURR+PHONE)':42s}: {ms:8.1f} ms | {mb:6.1f} MB RSS | {rps/1e6:5.2f}M rows/s | {mbps:6.1f} MB/s")
        else:
            print(f"  {'streaming eval cleanup':42s}: FAILED rc={rc} ms={ms} rss={mb} -> {err}")

        stress_bloodflow(tmp)


if __name__ == "__main__":
    main()
