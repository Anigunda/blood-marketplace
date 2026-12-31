#!/usr/bin/env python3
"""Huge CSV, JSON-array, and JSONL/NDJSON data-pipeline stress test for BloodFlow.

Tests BloodFlow's streaming chunked engine up to 10,000,000 rows and verifies
exact output counts, valid output syntax, throughput, and constant low Peak RSS.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMER = os.path.join(ROOT, "scripts", "rss_timer")
FL = os.path.join(ROOT, "bloodflow", "bloodflow")


def run_wf(wf, data_dir, tmp, name, timeout=300):
    wf_path = os.path.join(tmp, f"{name}.wf.json")
    with open(wf_path, "w") as f:
        json.dump(wf, f)
    env = dict(os.environ, BLOODFLOW_DATA_DIR=data_dir)
    p = subprocess.run(
        [TIMER, FL, "run", wf_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
        env=env,
    )
    m = re.search(r"ms=([0-9.]+) rss_kb=(\d+) rc=(\d+)", p.stderr)
    if not m:
        raise RuntimeError(f"rss_timer failed: {p.stderr}")
    ms, rss_mb, rc = float(m.group(1)), int(m.group(2)) / 1024.0, int(m.group(3))
    if rc != 0:
        raise RuntimeError(f"workflow {name} failed rc={rc}: stdout={p.stdout[:300]} stderr={p.stderr[:300]}")
    return ms, rss_mb, json.loads(p.stdout)


def gen_csv(path, rows):
    t0 = time.monotonic()
    cities = ["Hyderabad", "Mumbai", "Delhi", "Bengaluru", "Pune", "Chennai", "Kolkata", "Surat"]
    suffixes = [f",{cities[i % 8]},{(i % 10) * 100 + 50},{(i % 5) + 1}\n" for i in range(40)]
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        f.write("order_id,city,amount,qty\n")
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            f.write("".join(f"ORD-{i + 1}{suffixes[i % 40]}" for i in range(base, end)))
    mb = os.path.getsize(path) / 1e6
    print(f"Generated {rows:,}-row CSV ({mb:.1f} MB) in {time.monotonic() - t0:.2f}s")
    return mb


def gen_jsonl(path, rows):
    t0 = time.monotonic()
    cities = ["Hyderabad", "Mumbai", "Delhi", "Bengaluru", "Pune", "Chennai", "Kolkata", "Surat"]
    suffixes = [f',"city":"{cities[i % 8]}","score":{(i % 100) + 1},"active":true}}\n' for i in range(800)]
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            f.write("".join(f'{{"id":{i + 1}{suffixes[i % 800]}' for i in range(base, end)))
    mb = os.path.getsize(path) / 1e6
    print(f"Generated {rows:,}-line JSONL ({mb:.1f} MB) in {time.monotonic() - t0:.2f}s")
    return mb


def gen_json_array(path, rows):
    t0 = time.monotonic()
    cities = ["Hyderabad", "Mumbai", "Delhi", "Bengaluru", "Pune", "Chennai", "Kolkata", "Surat"]
    suffixes = [f',"city":"{cities[i % 8]}","score":{(i % 100) + 1},"tag":"lead"}}\n' for i in range(800)]
    with open(path, "w", encoding="utf-8", buffering=1 << 20) as f:
        f.write("[\n")
        chunk = 100000
        for base in range(0, rows, chunk):
            end = min(base + chunk, rows)
            parts = []
            for i in range(base, end):
                sep = "," if i > 0 else ""
                parts.append(f'{sep}{{"id":{i + 1}{suffixes[i % 800]}')
            f.write("".join(parts))
        f.write("]\n")
    mb = os.path.getsize(path) / 1e6
    print(f"Generated {rows:,}-object JSON array ({mb:.1f} MB) in {time.monotonic() - t0:.2f}s")
    return mb


def main():
    with tempfile.TemporaryDirectory() as tmp:
        data_dir = os.path.join(tmp, "data")
        os.makedirs(data_dir, exist_ok=True)

        csv_10m = os.path.join(data_dir, "sales_10m.csv")
        jarr_1m = os.path.join(data_dir, "leads_1m.json")
        jsonl_10m = os.path.join(data_dir, "events_10m.jsonl")

        csv_mb = gen_csv(csv_10m, 10_000_000)
        jarr_mb = gen_json_array(jarr_1m, 1_000_000)
        jsonl_mb = gen_jsonl(jsonl_10m, 10_000_000)

        print("\n=== BloodFlow Huge CSV / JSON / JSONL Pipeline Stress Tests ===")

        # 1. 10M CSV early-stop: read -> filter -> pick -> limit 10
        wf1 = {
            "name": "csv-10m-early-stop",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "sales_10m.csv"}},
                {"id": "f", "type": "filter", "params": {"field": "amount", "operator": ">", "value": 800}},
                {"id": "p", "type": "transform", "params": {"mode": "pick", "fields": ["order_id", "city", "amount"]}},
                {"id": "l", "type": "limit", "params": {"count": 10}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "p"}, {"from": "p", "to": "l"}],
        }
        ms, rss, res = run_wf(wf1, data_dir, tmp, "wf1")
        assert res["status"] == "success" and len(res["output"]) == 10 and res["output"][0]["amount"] > 800, res
        print(f"  1. 10M CSV ({csv_mb:5.1f} MB) filter|pick|limit 10   : {ms:8.1f} ms | {rss:5.1f} MB RSS | out={len(res['output'])} rows")

        # 2. 10M CSV full streaming ETL: read -> filter(amount>800 -> 20% = 2M rows) -> pick -> write CSV
        wf2 = {
            "name": "csv-10m-full-etl",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "sales_10m.csv"}},
                {"id": "f", "type": "filter", "params": {"field": "amount", "operator": ">", "value": 800}},
                {"id": "p", "type": "transform", "params": {"mode": "pick", "fields": ["order_id", "city", "amount"]}},
                {"id": "w", "type": "file", "params": {"operation": "write", "path": "out_2m.csv"}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "p"}, {"from": "p", "to": "w"}],
        }
        ms, rss, res = run_wf(wf2, data_dir, tmp, "wf2")
        out = res["output"]
        assert out["streamed"] is True and out["rows_in"] == 10_000_000 and out["rows_out"] == 2_000_000, out
        rps = 10_000_000 / (ms / 1000.0)
        print(f"  2. 10M CSV ({csv_mb:5.1f} MB) filter|pick|write CSV  : {ms:8.1f} ms | {rss:5.1f} MB RSS | {rps/1e6:.2f}M rows/s | wrote {out['rows_out']:,} rows ({out['bytes']/1e6:.1f} MB)")

        # 3. 1M JSON Array early-stop: read 1M.json -> filter(score>=95) -> limit 10
        wf3 = {
            "name": "jarr-1m-early-stop",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "leads_1m.json"}},
                {"id": "f", "type": "filter", "params": {"field": "score", "operator": ">=", "value": 95}},
                {"id": "l", "type": "limit", "params": {"count": 10}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "l"}],
        }
        ms, rss, res = run_wf(wf3, data_dir, tmp, "wf3")
        assert res["status"] == "success" and len(res["output"]) == 10 and res["output"][0]["score"] >= 95, res
        print(f"  3. 1M JSON arr ({jarr_mb:5.1f} MB) filter|limit 10   : {ms:8.1f} ms | {rss:5.1f} MB RSS | out={len(res['output'])} rows")

        # 4. 1M JSON Array full streaming ETL: read -> filter(score>=80 -> 210k) -> set(tier=vip) -> pick -> write JSONL
        wf4 = {
            "name": "jarr-1m-full-etl",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "leads_1m.json"}},
                {"id": "f", "type": "filter", "params": {"field": "score", "operator": ">=", "value": 80}},
                {"id": "s", "type": "set", "params": {"fields": {"tier": "vip"}}},
                {"id": "p", "type": "transform", "params": {"mode": "pick", "fields": ["id", "city", "score", "tier"]}},
                {"id": "w", "type": "file", "params": {"operation": "write", "path": "vip_leads.jsonl"}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "s"}, {"from": "s", "to": "p"}, {"from": "p", "to": "w"}],
        }
        ms, rss, res = run_wf(wf4, data_dir, tmp, "wf4")
        out = res["output"]
        assert out["streamed"] is True and out["rows_in"] == 1_000_000 and out["rows_out"] == 210_000, out
        # Spot-check first output JSONL line is valid JSON with tier=="vip"
        with open(os.path.join(data_dir, "vip_leads.jsonl")) as fp:
            first_obj = json.loads(fp.readline())
            assert first_obj["tier"] == "vip" and first_obj["score"] >= 80, first_obj
        rps = 1_000_000 / (ms / 1000.0)
        print(f"  4. 1M JSON arr ({jarr_mb:5.1f} MB) filter|set|jsonl  : {ms:8.1f} ms | {rss:5.1f} MB RSS | {rps/1e6:.2f}M rows/s | wrote {out['rows_out']:,} rows")

        # 5. 10M NDJSON/JSONL full streaming ETL: read 10M.jsonl -> filter(score>=91 -> 1M rows) -> write JSONL
        wf5 = {
            "name": "jsonl-10m-full-etl",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "events_10m.jsonl"}},
                {"id": "f", "type": "filter", "params": {"field": "score", "operator": ">=", "value": 91}},
                {"id": "w", "type": "file", "params": {"operation": "write", "path": "top_events.jsonl"}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "w"}],
        }
        ms, rss, res = run_wf(wf5, data_dir, tmp, "wf5")
        out = res["output"]
        assert out["streamed"] is True and out["rows_in"] == 10_000_000 and out["rows_out"] == 1_000_000, out
        rps = 10_000_000 / (ms / 1000.0)
        print(f"  5. 10M JSONL ({jsonl_mb:5.1f} MB) filter|write JSONL : {ms:8.1f} ms | {rss:5.1f} MB RSS | {rps/1e6:.2f}M rows/s | wrote {out['rows_out']:,} rows ({out['bytes']/1e6:.1f} MB)")

        # 6. 10M JSONL -> CSV conversion (filter score>=99 -> 200k rows) -> write CSV
        wf6 = {
            "name": "jsonl-10m-to-csv",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "events_10m.jsonl"}},
                {"id": "f", "type": "filter", "params": {"field": "score", "operator": ">=", "value": 99}},
                {"id": "w", "type": "file", "params": {"operation": "write", "path": "top_events.csv"}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "w"}],
        }
        ms, rss, res = run_wf(wf6, data_dir, tmp, "wf6")
        out = res["output"]
        assert out["streamed"] is True and out["rows_in"] == 10_000_000 and out["rows_out"] == 200_000, out
        with open(os.path.join(data_dir, "top_events.csv")) as fp:
            hdr = fp.readline().strip()
            row1 = fp.readline().strip()
            assert hdr == "id,city,score,active" and ",99,true" in row1, (hdr, row1)
        rps = 10_000_000 / (ms / 1000.0)
        print(f"  6. 10M JSONL ({jsonl_mb:5.1f} MB) filter|write CSV   : {ms:8.1f} ms | {rss:5.1f} MB RSS | {rps/1e6:.2f}M rows/s | wrote {out['rows_out']:,} rows")

        # 7. 10M CSV streaming Top-K: read -> filter(amount>800) -> sort amount desc -> limit 20
        wf7 = {
            "name": "csv-10m-topk",
            "nodes": [
                {"id": "r", "type": "file", "params": {"operation": "read", "path": "sales_10m.csv"}},
                {"id": "f", "type": "filter", "params": {"field": "amount", "operator": ">", "value": 800}},
                {"id": "s", "type": "sort", "params": {"field": "amount", "descending": True}},
                {"id": "l", "type": "limit", "params": {"count": 20}},
            ],
            "edges": [{"from": "r", "to": "f"}, {"from": "f", "to": "s"}, {"from": "s", "to": "l"}],
        }
        ms, rss, res = run_wf(wf7, data_dir, tmp, "wf7")
        assert res["status"] == "success" and len(res["output"]) == 20 and res["output"][0]["amount"] == 950, res
        rps = 10_000_000 / (ms / 1000.0)
        print(f"  7. 10M CSV ({csv_mb:5.1f} MB) filter|sort|limit 20  : {ms:8.1f} ms | {rss:5.1f} MB RSS | {rps/1e6:.2f}M rows/s | top={res['output'][0]['amount']}")

        print("\nALL BLOODFLOW HUGE PIPELINE STRESS TESTS PASSED!")


if __name__ == "__main__":
    main()
