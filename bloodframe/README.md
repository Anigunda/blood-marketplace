# BloodFrame

Pandas/Polars-style DataFrames in [Blood](https://github.com/anomalyco/blood)
0.0.25 — one ~453 KB native binary, no Python, no pip, no venv.
Columnar storage (`Vec<Column>` + null bitmaps), type inference,
messy-India-data cleanup built in, and first-class integration with
BloodSheet (the Excel rewrite in this marketplace).

> Blood is early pre-alpha; crypto/TLS unaudited. Experiment, not production.

## Quick start

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood build bloodframe.main -o bloodframe --release --opt 3 --lto full

./bloodframe demo
./bloodframe schema demo/messy.csv
./bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount | sort amount_sum desc"
```

## Commands

```
head|tail|schema|describe <file.csv|file.json> [n]
select <file> col1,col2
filter <file> "amount>100"        # > >= < <= == != ~=contains ^=startswith
sort <file> <col> [desc]
groupby <file> <key> <sum|count|mean|min|max> [value-col]
join <left> <right> <key> [left|inner]
pivot <file> <key> <pivot-col> <agg> [value-col]
dedupe|dropna <file> [col1,col2]
fillna <file> <col> <value|mean|ffill|zero>
clean <file> [col]
convert <in> <out.csv|out.json>
run <file> "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc | head 5"
to-sheet <in> <out.csv> [workbook.json]
from-sheet <in.csv|workbook.json> [sheet]
demo
Flags: --json  --table
```

Pipeline stages are parsed into a plan first (unknown stage fails before
any output), then executed left-to-right — the lazy-query surface v1.
Pipelines shaped `[clean|filter|dropna|select]* | groupby ... | ...`
(and the `groupby` command) execute streaming: the CSV is read in
~1 MB record-aligned chunks, row-local stages run per chunk, and
partial aggregates merge in dictionary-encoded group state, so peak
RSS is one chunk + the groups, independent of file size. Other shapes
(dedupe/fillna/sort/head before groupby, pivot, join) materialise the
frame, but the CSV read itself still streams in chunks — the
whole-file text buffer is gone on every CSV path.

## Clean: the differentiator

`clean` applies BloodSheet's cleanup semantics column-wise, by column
name + content: trim/collapse spaces, title-case name/city/state/region,
Indian phones to `+91XXXXXXXXXX`, emails extracted/lowercased, dates
(`05/01/2026`, `5 Jan 2026`, `Jan 5, 2026`, `2026/01/05`, with full leap-year
and calendar validation) to ISO, money (`₹1,250.50`, `Rs. 1,25,000`, `INR 500`,
`1.5L`, `2Cr`, `25k`, `(500)`) to plain numbers.

## Correctness & Hardening Fixes (v0.2.0)

- **Numeric Exponent DoS Fix:** Exponents > 308 are rejected in O(1) using `pow()` instead of an unbounded multiplication loop.
- **India Currency Parity:** `fast_parse_num` now supports `Rs.`/`Rs`/`INR` prefixes and `Cr`/`crore`, `L`/`lakh`/`lac`, `k` suffixes matching BloodSheet.
- **Calendar Date Validation:** `parse_date_iso` enforces per-month day counts and Gregorian leap years on all paths (rejects `31/02/2026` and `2026-99-99`).
- **Collision-Free `dedupe`:** Length-prefixed encoding prevents `"a|b","c"` from colliding with `"a","b|c"` and distinguishes `null` from `""`.
- **Full UTF-8 JSON Escapes:** `\uXXXX` decodes to proper UTF-8 (e.g., `\u20b9` → `₹`), and `json_quote` emits `\u00XX` for control bytes.
- **Multi-Sheet `from-sheet` & Grid Cap:** Scoped JSON parser isolates the requested sheet's `"cells"` object (no cross-sheet bleed, no dropped cells), prefers evaluated `"value"` over `"raw"`, and caps grid size at 20M cells (preventing OOM DoS).
- **`--json` Support on `head`/`tail`:** Both `head` and `tail` now honor `--json`.

## BloodSheet integration

```sh
./bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount" > demo/city-revenue.csv
../bloodsheet/bloodsheet eval demo/city-revenue.csv        # open in BloodSheet
./bloodframe to-sheet demo/messy.csv /tmp/out.csv /tmp/workbook.json
./bloodframe from-sheet /tmp/workbook.json Data > back.csv
```

See `docs/INTEGRATION.md` and `docs/PANDAS-POLARS-MAP.md`.
Integration is snapshot CSV/workbook-JSON interchange, not a live link.

## Benchmark

See root `BENCHMARKS.md` for independent 100k/1M-row reproduction numbers (`rss_timer` / `wait4`).
Streaming groupby runs 1M rows (~80 MB CSV) in ~337–451 ms at ~11.2 MB peak RSS.

## Tests

```sh
blood check
blood test              # unit tests (incl. exponent cap, India currency, dates, UTF-8 JSON, dedupe, multi-sheet)
sh tests/integration.sh # CLI end-to-end incl. BloodSheet round-trip
```

## Limitations

- No Parquet/Arrow yet; CSV/JSON only. JSON = array of flat objects.
- Single-threaded; streaming groupby covers row-local pre-stages (`clean`/`filter`/`dropna`/`select`) + `groupby`, while `dedupe`/`fillna`/`sort`/`head`/`tail` before `groupby` and `pivot`/`join` materialize the frame.
- `join` is a standalone CLI command (`bloodframe join`), not a `run` pipeline stage.
- Blood pre-alpha pinned **0.0.25**.

## Layout

- `frame.blood` — columnar core, CSV/JSON, types, cleanup helpers
- `ops.blood` — select/filter/sort/groupby/join/pivot/dedupe/fillna/dropna/clean/describe
- `main.blood` — CLI, pipeline, BloodSheet to/from-sheet
- `demo/` — messy.csv, regions.csv, city-revenue.csv
- `scripts/bench.py`, `docs/`, `tests/integration.sh`

MIT. Part of the Blood Trio suite (BloodFlow, BloodSheet, BloodFrame).
