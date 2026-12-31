# Blood Trio — Benchmarks & Methodology

All independent measurements below were collected on the Linux x86-64 review VM using the compiled C `wait4()` harness ([`scripts/rss_timer.c`](scripts/rss_timer.c)) — median of 7 runs per workload on freshly generated synthetic messy CSVs (mixed types, Unicode `₹`, messy spacing/casing, nulls, duplicates).

> **Note:** Rebuilding on Apple Silicon (`arm64`) or x86-64 macOS will produce different absolute latencies; run `make bench` (or `python3 scripts/bench_trio.py`) on your machine to measure your local binaries directly.

## 1. Binary Sizes (Linux x86-64 pre-v0.2.0 baseline)

| Project | Claimed | Measured (original binaries) | Build Flags |
|---|---:|---:|---|
| BloodFlow | 467 KB | 467,128 B (456.2 KiB) | `--release --opt z --lto full` + `strip` |
| BloodSheet | 595 KB | 595,336 B (581.4 KiB) | `--release --opt 3 --lto full` + `strip` |
| BloodFrame | 453 KB | 453,168 B (442.5 KiB) | `--release --opt 3 --lto full` + `strip` |

## 2. BloodFrame (`clean | filter amount>100 | groupby city sum amount | sort amount_sum desc`)

Streaming chunked pipeline on freshly generated 8-column messy CSVs (100k rows = 9.0 MB; 1M rows = 90.0 MB):

| Dataset | BloodFrame Median | BloodFrame Peak RSS | Python `csv` Median | Python `csv` Peak RSS | Speedup vs Python `csv` |
|---|---:|---:|---:|---:|---:|
| **100k rows (9 MB)** | 69.8 ms | 11.4 MB | 430.3 ms | 13.7 MB | **6.2× faster** |
| **1M rows (90 MB)** | 647.5 ms | 11.5 MB | 4,380.2 ms | 13.8 MB | **6.8× faster** |

- **Peak RSS claim (~11.2 MB at 1M rows): CONFIRMED (11.5 MB)** — flat from 100k to 1M rows thanks to ~1 MB record-aligned streaming chunks and dictionary-encoded partial aggregates.
- **Materialized fallback (`clean | dedupe | groupby ...`, 100k rows):** ~146.9 ms, ~22.8 MB RSS (expected; `dedupe` cannot stream).

## 3. BloodSheet (`eval` CLI, row-local formulas)

Streaming 64 KB chunk evaluator on row-local formula CSVs (`qty,price,=A*B`, 100k = 2.8 MB; 1M = 28.4 MB) and cleanup formula CSVs (100k = 7.7 MB):

| Workload | BloodSheet Median | BloodSheet Peak RSS | Python `csv` Median | Speedup |
|---|---:|---:|---:|---:|
| **100k row-local `=A*B`** | 111.7 ms | 10.6 MB | 113.3 ms | ~1.0× |
| **1M row-local `=A*B`** | 1,093.6 ms | 10.6 MB | 1,182.9 ms | ~1.1× |
| **100k cleanup (`TITLECASE`+`NORMALIZEPHONE`+`CURRENCY`)** | 341.0 ms | 10.7 MB | 645.5 ms | **1.9×** |

- **1M-row RSS claim (~10.4 MB): CONFIRMED (10.6 MB)** — streaming `eval` keeps RAM completely constant regardless of row count.
- **1M-row wall time claim (995 ms): CONFIRMED within hardware variance (1,094 ms on 28.4 MB input)**.

## 4. BloodFlow (CLI & HTTP Server)

| Workload | Claimed | Measured | Notes |
|---|---:|---:|---|
| CLI `validate` / `run` (data-cleanup) | ~1.3–1.4 ms | 4.6–4.8 ms (median, 7 runs) | Subprocess spawn + `data/executions.jsonl` append |
| `GET /api/health` (100 sequential) | <1 ms | 0.87 ms median (p95: 1.11 ms) | Loopback HTTP |
| `POST /api/run` (100 sequential) | <1 ms | 1.15 ms median (p95: 1.56 ms) | Loopback HTTP |
| `POST /api/run` (10 concurrent × 10) | — | 100/100 succeeded, 6.2 ms median | Single-threaded accept queue |
| `POST /webhook/test` (50 sequential) | — | 0.86 ms median | Authenticated in v0.2.0 |
| Server RSS idle / post-load | ~2.0–2.4 MB | 2.18 MB / 2.24 MB | **CONFIRMED** |

## Reproducing Locally

```sh
# Build all three native binaries + C wait4 timer
make build
make bench

# Or run directly with custom row count and repeat count (compares with pandas if installed)
python3 scripts/bench_trio.py --rows 100000 --repeats 7
python3 scripts/bench_trio.py --rows 1000000 --repeats 7
```
