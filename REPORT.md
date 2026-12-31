# Blood Trio Technical Review, Benchmark & Security Audit

**Projects Reviewed:** `bloodflow/`, `bloodsheet/`, `bloodframe/` (extracted from `blood-trio.zip`)  
**Target Toolchain:** Blood `0.0.25` (pre-alpha, MIT, no GC, no backward compatibility before 1.0, unaudited crypto/TLS)  
**Test Environment:** Linux x86-64 (`devbox`, kernel 6.18.65, 4 vCPU, 15 GiB RAM, Ubuntu 24.04, `clang 18.1.3`, Python 3.12, Node.js 22)  
**Scope:** Phases 1–3 completed (read-only; zero source modifications made). Phase 4 contains proposals only — awaiting go-ahead.

---

## Executive Summary & Measurement Caveats

### Environment Constraints (Important Disclosure)
This review ran inside an **offline Linux VM** (no outbound DNS/internet access):
1. **Clean rebuild & `blood test` / `blood check` could not be executed:** The `blood` `0.0.25` compiler is not preinstalled and could not be downloaded from GitHub. All binary measurements, integration tests, benchmarks, and edge-case runs used the **prebuilt Linux x86-64 stripped ELF binaries** shipped inside `blood-trio.zip` (`bloodflow/bloodflow`, `bloodsheet/bloodsheet`, `bloodframe/bloodframe`), which link dynamically only against `libc.so.6` and execute natively on this machine. All unit-test files were audited statically.
2. **`pandas` was unavailable offline:** `pandas` (and `polars`) are not installed in this VM and could not be `pip install`ed. All CSV workloads were instead benchmarked head-to-head against equivalent Python 3.12 stdlib `csv` scripts on the exact same machine and datasets, and the README's BloodFrame-vs-pandas ratios are marked **Unverified (offline)** rather than blindly trusted.
3. **True Peak RSS Measurement (C `wait4` Harness):** Both `bloodsheet/scripts/bench.py` and `bloodframe/scripts/bench.py` measured child RSS via a Python `fork`/`subprocess` wrapper, which on Linux inherits Python's own ~10–11 MB pre-`exec` high-water mark in `ru_maxrss`. We compiled a minimal C `fork`+`execvp`+`wait4` harness (`rss_timer`, ~1 MB baseline) with `clang -O2`, revealing that **actual BloodSheet and BloodFrame streaming RSS is 2–3× lower than their own READMEs claimed** (3.0 MB and 4.7–5.2 MB, respectively).

### High-Level Verdict
- **Speed & Low-Memory Claims (Streaming Paths):** **Legitimately impressive and largely confirmed** — on the streaming happy paths, BloodFrame processes 1M rows in **263 ms / 5.2 MB RSS** (README dataset) and **357 ms / 4.7 MB RSS** (our messy dataset, 9.8× faster than Python `csv`), BloodSheet evaluates 1M row-local formula rows in **693 ms / 3.0 MB RSS** (O(1) memory!), and BloodFlow serves local workflow runs in **0.093 ms API / 1.47–1.60 ms CLI** at **1.18 MB RSS**.
- **Major Caveats Hidden Behind Headlines:**
  - BloodFrame's headline collapses **10× in time and 78× in RAM** (**2,800 ms / 369.7 MB RSS** at 1M rows) as soon as a pipeline includes `dedupe` (which disables both streaming and projection pushdown).
  - All three projects contain **severe correctness bugs** masked by narrow tests (e.g., BloodSheet's `REGEXMATCH` returns `TRUE` for *every* unquantified literal like `=REGEXMATCH("abc","xyz")`; BloodSheet `GET /api/export.xlsx` returns **0 bytes**; BloodFlow's `error` port fires even on *success*, and skipped nodes fail to propagate; BloodFrame's `from-sheet` drops every second cell and leaks subsequent sheets).
  - **Security posture is strictly prototype-grade:** BloodFlow has **Critical** localhost-to-RCE exposure (unauthenticated `POST /api/run` + `Access-Control-Allow-Origin: *` + no Content-Type check + unsandboxed `sh -c`), hidden `exec` in `mcp` (declared `net`-only), `curl` `--data @file` local-file exfiltration, SSRF, arbitrary env-var exfiltration, and single-request `SIGSEGV` crashes in both BloodFlow and BloodSheet servers.

---

## Phase 1 — Architecture, Code Quality, Tests & Docs Review

### 1.1 Architecture, Entry Points & Build Commands

| Project | Entry Point & Modules (LOC) | External FFI / Runtime Deps | Documented Build Command |
|---|---|---|---|
| **BloodFlow** (`bloodflow/`) | `main.blood` (229, CLI + raw libc TCP server + router), `engine.blood` (625, model/validation/topo/pure nodes), `runner.blood` (337, IO nodes/retry/history/vault), `json.blood` (477), `ui.blood` (791, generated from `ui/index.html` 980 LOC + 5 `templates/*.json`). Total Blood: ~2,459 LOC. | `package.blood` FFI: `socket`, `setsockopt`, `bind`, `listen`, `accept`, `read`, `write`, `close`. Shells out to `curl`, `sh`, `timeout`. | `blood build --release --opt z --lto full bloodflow.main -o bloodflow && strip bloodflow` |
| **BloodSheet** (`bloodsheet/`) | `main.blood` (309, CLI streaming eval + libc TCP server), `lib.blood` (390, sparse `Map` + dense packed-`u64` `Sheet`/`Workbook`), `formula.blood` (1,048, arena-AST parser + memoized `EvalCtx`), `cleanup.blood` (1,248, 30+ cleanup/India/stats/mini-regex fns), `csv.blood` (603, span scanner + `CsvStreamPlan`/`CsvStreamEval`), `xlsx.blood` (198, CRC32 + stored-ZIP + OOXML), `json.blood` (417), `ui.blood` (205, generated from `ui/index.html` 2,420 LOC), tests (579). Total Blood: ~4,997 LOC. | `package.blood` FFI: `open`, `socket`, `setsockopt`, `bind`, `listen`, `accept`, `read`, `write`, `close`. No subprocesses. | `blood build --release --opt 3 --lto full bloodsheet.main -o bloodsheet && strip bloodsheet` |
| **BloodFrame** (`bloodframe/`) | `main.blood` (845, CLI + pipeline parser + chunked CSV reader + `stream_groupby` + BloodSheet bridge), `frame.blood` (1,043, columnar `DataFrame`/`Column`, lazy typed cache, adaptive dictionary interning, CSV/JSON I/O, cleanup helpers), `ops.blood` (866, select/filter/sort/groupby/pivot/join/dedupe/fillna/dropna/clean/describe), `bloodframe_tests.blood` (292). Total Blood: ~3,046 LOC. | Pure `std.sys.Host` (no FFI symbols in `package.blood`, no server, no subprocesses). | `blood build bloodframe.main -o bloodframe --release --opt 3 --lto full` (README omits `strip bloodframe`, though shipped binary is stripped) |

### 1.2 Code Quality & Blood 0.0.25 Idioms
Judged against Blood 0.0.25's core idioms (lexical ownership with `move`/`mut`/`.clone()`, typed `needs { ... }` / `fails { ... }` effects, `Option`/`Result`, `??` coalescing, arena indexing over `Box` chains):
- **Strong engineering in BloodSheet & BloodFrame:**
  - `bloodsheet/lib.blood` and `bloodsheet/csv.blood` are thoughtfully designed: arena-based formula AST (`Vec<Node>` with `u64` indices), packed `u64` dense CSV storage (`offset<<32 | len`, 8 bytes/cell) with sparse-map edit tombstones, conservative row-local eligibility planner, and bounded generation-resetting caches (`EvalCtx`).
  - `bloodframe/frame.blood` and `bloodframe/ops.blood` use idiomatic `move` semantics (`std.mem.take`), 1-byte/row keep-masks (`compact_mask`), in-place cycle-rotation permutation (`permute_rows`), SIMD `std.bytes.find_byte` / `rfind_byte` CSV record scanning, adaptive dictionary interning (auto-disabling at >8,192 distinct values), and mergeable `GroupAgg` streaming state.
  - Typed domain error enums (`SheetError`, `FrameError`) are used properly with `fails { ... }`.
- **Weak / rushed engineering in BloodFlow:**
  - **Effect-typed permissions are largely cosmetic:** `README.md:5` pitches *"Every node declares its permissions (`needs { net }`, `needs { fs }`, `needs { exec }`, `needs { time }`)"*. In reality, Blood's effect system is **not** enforcing per-node capabilities — `main.blood:19` provides `std.sys.Host` once, `execute_io` (`runner.blood:30`) requests `{ Fs, Process, Clock, Env }` for every IO node, and `node_permissions()` (`engine.blood:41-47`) is a manual string lookup table (which even mislabels `mcp` as `["net"]` despite executing `sh -c`).
  - **O(n²) algorithms in hot helpers:** Bubble sort with `json_clone` on every swap in `bloodflow/engine.blood:354-372`, bubble sort in `bloodsheet/cleanup.blood:949-961` (`sorted_nums`), O(n²) linear `unique_keys` scan in `bloodsheet/cleanup.blood:318-335`, and unguarded midpoint quicksort in `bloodframe/ops.blood:334-353`.
  - **Critical logic bugs found statically and confirmed dynamically:**
    - `bloodflow/runner.blood:219-230`: `port == "error"` edges **fire even when the upstream node succeeds**, and downstream nodes after a `"skipped"` node with an empty port **are never skipped** (line 227 resets `skipped = false`).
    - `bloodflow/main.blood:50`: `validate` uses unchecked `parse_json()` instead of `parse_json_checked()`, reporting truncated invalid JSON as **`valid` (exit 0)**.
    - `bloodflow/runner.blood:156`: `stdout[0..200]` triggers a **fatal bounds-check trap** (`exit 101`) whenever an AI endpoint returns a non-choice response shorter than 200 bytes.
    - `bloodflow/engine.blood:461-463`: `csv_to_json` classifies any cell starting with a digit or `-` (like dates `2026-01-05` or phones `98765-43210`) as numeric, then falls back to `0.0` on parse failure, silently destroying data.
    - `bloodsheet/cleanup.blood:1137`: `min_count` in `re_match` is `if atom.quant == 43u8 { 1 } else { 0 }`, treating **every unquantified regex atom as optional (`0..1`)** — so `=REGEXMATCH("abc", "xyz")` returns `TRUE`!
    - `bloodsheet/cleanup.blood:636`: `format_inr(1234.999)` rounds `cents` to `100` and outputs `"1,234.100"` instead of `"1,235.00"`.
    - `bloodsheet/cleanup.blood:893-898, 923-929`: `AVERAGEIF` and `GROUPBY` increment `count` *before* checking `value_to_num(values[i]) ?? continue`, skewing averages and leaving `min`/`max` `best` uninitialized at `0.0` if the first matching row is non-numeric.
    - `bloodsheet/main.blood:289-293`: `GET /api/export.xlsx` calls `std.text.from_utf8(bytes) ?? ""` on binary ZIP bytes, always returning **0 bytes**.
    - `bloodsheet/xlsx.blood:118-139`: `value_to_num` returns `Some` for `Bool`, `Empty`, and numeric text (`+919876543210`), causing `sheet_xml` to emit invalid OOXML (`<c r="B2"><v>TRUE</v></c>` without `t="b"` and `1`/`0`, and phone numbers coerced to numbers).
    - `bloodframe/main.blood:648-686`: `extract_workbook_cells` double-counts `colon + 1` in `i = k + colon + 1 + p.i` (line 676), **dropping every second cell**, and never bounds the scan to the requested sheet, **leaking cells from subsequent sheets**.
    - `bloodframe/ops.blood:618-626`: `op_dedupe` joins multi-column keys with unescaped `"|"`, causing `("a|b", "c")` and `("a", "b|c")` to collide and falsely deduplicate.
    - `bloodframe/frame.blood:1011`: `JsonParser.parse_string` replaces all non-ASCII `\uXXXX` escapes (e.g. `\u20b9` for `₹`) with `?`.

### 1.3 Dead Code Inventory
| Project | Location | Symbol / Block | Notes |
|---|---|---|---|
| **BloodFlow** | `engine.blood:531-549` | `run_result_json` | Replaced by `run_result_encode`; never called. |
| **BloodFlow** | `main.blood:109` | `if fd < 0 { break }` | Unreachable (`fd < 0` already returned at line 80); likely workaround for Blood's infinite-loop return type checker. |
| **BloodFlow** | `ui/index.html:884-907` | `BUILTIN_TEMPLATES` params | Contains fake `blood-1` model, `{{ ... }}` syntax, and `order: "desc"` incompatible with backend; overwritten when `/api/templates` loads. |
| **BloodSheet** | `json.blood:48-116, 215-221, 376-402` | `json_has`, `json_set`, `json_num`, `json_bool`, `json_truthy`, `parse_json_checked`, `json_path`, `json_path_step` | Copy-pasted from `bloodflow/json.blood`; unused in `bloodsheet` except `json_path`/`parse_json_checked` in self-tests. |
| **BloodSheet** | `main.blood:235` | `if fd < 0 { break }` | Same unreachable loop tail as BloodFlow. |
| **BloodFrame** | `main.blood:30-35, 49-50` | `as_json`, `as_table` in `main()` | Parsed into locals, silenced with `let _ = ...`, then re-parsed from `std.os.args()` on every `want_json()`/`want_table()` call. |
| **BloodFrame** | `frame.blood:481-546` | `parse_csv` (mostly) | Only used to parse the single header line in `csv_loader_new`; body parsing uses `CsvLoader.feed`. |
| **BloodFrame** | `ops.blood:8-41` | `take_rows` | Only used by `clone_df()` (which itself is only called in tests); all row ops switched to `compact_mask`/`permute_rows`. |
| **BloodFrame** | `scripts/__pycache__/bench.cpython-312.pyc` | Compiled bytecode | Accidentally packaged in `blood-trio.zip` despite `.gitignore`. |

### 1.4 Cross-Project Duplication
All three projects are independent single-package directories with zero shared library package, resulting in heavy copy-paste drift:
1. **JSON parser/serializer (3 copies):** `bloodflow/json.blood` (477 LOC) and `bloodsheet/json.blood` (417 LOC) are near-verbatim copies (sharing identical parser bugs, except BloodFlow got fast-path string parsing while BloodSheet didn't), and `bloodframe/frame.blood:842-1043` implements a third flat-only JSON parser/writer (with broken non-ASCII `\uXXXX`).
2. **CSV parser/serializer (3 copies):** `bloodflow/engine.blood:450-519` (naive, broken on escaped quotes/dates/phones), `bloodsheet/csv.blood` (603 LOC, span-based RFC 4180), and `bloodframe/frame.blood:481-840` (snapshot-adapted from BloodSheet).
3. **Raw libc TCP HTTP server (2 copies):** `bloodflow/main.blood:3-156` and `bloodsheet/main.blood:3-308`. BloodFlow received a multi-`read` loop, `TCP_NODELAY`, and zero-copy split writes; BloodSheet was left behind with a single 256 KB `read()` and full-response string copy.
4. **India data-cleanup logic (2 diverging copies):** `bloodsheet/cleanup.blood` vs `bloodframe/frame.blood:317-477` + `ops.blood:684-765` duplicate `trim_all`, `title_case`, `normalize_phone_in`, `extract_email`, `parse_date_iso`, `lower`/`upper`, `addr_name`, `parse_addr`. **Semantics diverged:** BloodSheet handles `Rs.`, `L`/`lakh`, `Cr`/`crore`, `k`, and validates leap-year calendar dates (`31/02/2026` rejected); BloodFrame does **not** parse `Rs.`/`L`/`Cr` and silently turns `31/02/2026` into `"2026-02-31"` and accepts `"2026-99-99"`.

### 1.5 Error Handling Assessment
- **BloodSheet:** Strongest (`SheetError` + Excel-style `Value.Err` codes `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#N/A`, `#CYCLE!`, `#PARSE!`), though `main.blood:114,137` swallows CSV parse errors with `?? (0, 0)` and `formula.blood` has no recursion guard (stack overflow on deep parens).
- **BloodFrame:** Solid `Result<..., str>` + `FrameError` CLI error reporting to `stderr` with exit code 1, though `from-sheet` silently skips malformed JSON and `fast_parse_num` lacks an exponent cap.
- **BloodFlow:** Weakest — silent fallback defaults everywhere (`parse_json` ignores errors, missing node `type` defaults to `"set"`, unknown JSON keys silently ignored, `Libc.write` errors ignored, `ai_node` panics on short responses).

### 1.6 Test Coverage Quality (Real Assertions vs Smoke)
| Project | Unit Tests (Static Count) | Integration / UI Tests | Quality Assessment |
|---|---|---|---|
| **BloodFlow** | **9** (`json.blood`: 2, `engine.blood`: 7; **0** in `runner.blood` & `main.blood`) | `tests/integration.sh` (13 checks, 1 requires internet) | **Weak / mostly smoke.** `engine.blood:580` `"engine if branch and set"` only validates/topo-sorts without executing! `engine.blood:606` `"filter sort limit"` only tests `filter`, not `sort` or `limit`! Zero tests for `runner.blood` (retries, error ports, skip propagation, `http`, `ai`, `mcp`, `file`, `code` shell, vault), zero tests for `validate` on bad JSON, zero tests for UI JS. |
| **BloodSheet** | **49** (`bloodsheet_tests.blood`: 37, `cleanup_tests.blood`: 8, `xlsx.blood`: 2, `json.blood`: 2) — matches README | `tests/integration.sh` (16 checks) + `tests/ui_js_test.mjs` (both source & minified UI) | **Good breadth, real assertions, key blind spots.** Strong coverage of formulas, streaming chunk boundaries (1-byte feed!), dense fallback, and UI minification parity. Blind spots: zero negative `REGEXMATCH` tests (missed `min_count=0` bug), zero XLSX schema validation for booleans/control chars, zero test for `GET /api/export.xlsx` (missed 0-byte response). |
| **BloodFrame** | **25** (`bloodframe_tests.blood`) — matches README | `tests/integration.sh` (20 checks) | **Solid core assertions, bridge/docs blind spots.** Real assertions for CSV chunk boundaries, projection pushdown, typed columns, in-place compaction, and `GroupAgg` chunk parity. Blind spots: `integration.sh` only checks `head -1` of `from-sheet` (missed dropped columns & sheet-2 leak!), no test for `dedupe` separator collision, no test for documented `join` in pipeline or `Rs.`/`1.5L` cleanup parity. |

### 1.7 Documentation & UI Accuracy vs Code

| Project | Claim / Doc Location | Actual Code Behavior | Status |
|---|---|---|---|
| **BloodFlow** | `README.md:5`: Every node declares permissions (`needs { net }`, etc.) | Hardcoded string lookup in `engine.blood:41`; Blood effect system does not isolate per-node capabilities. | **Inaccurate / Marketing** |
| **BloodFlow** | `README.md:28,52`: `POST /webhook/<name>` triggers workflow | `main.blood:203-213` builds a dummy 1-node `webhook` stub that only echoes the payload; never triggers any saved workflow. | **Wrong** |
| **BloodFlow** | `README.md:43` & `engine.blood:42`: `mcp` permission = `net` | `runner.blood:174` runs arbitrary `sh -c "... | timeout 20 $command"` (`exec` hidden from backend API & CLI!). UI `index.html:333` lists `["net","exec"]`. | **Mismatch / Security Gap** |
| **BloodFlow** | `ui/index.html:302-392, 365`: Node defaults, `sampleWorkflow`, `workflowJSON()` | UI uses `{{ ... }}` templates, `condition`, `order:"desc"`, `language:"blood"`, `operation:"append"`, `server` (MCP), and **strips `edge.port` & `vars`** on Run. Backend expects `${...}`, `field/operator/value`, `descending:true`, `language:"shell"`, `operation:"write"`, `command` (MCP). | **Severely Out of Sync** |
| **BloodFlow** | `ui/index.html:415` vs `engine.blood:86` | UI accepts `connections` as alias for `edges`; backend only reads `edges` (known typo trap). | **Mismatch** |
| **BloodSheet** | `README.md:45`: `GET /api/export.xlsx` | `main.blood:291` runs `from_utf8` on binary ZIP → always returns **0 bytes**. | **Broken** |
| **BloodSheet** | `main.blood:96`: `bloodsheet eval <csv-file> [sheet]` | `main.blood:109` ignores `[sheet]` argument completely. | **Inaccurate** |
| **BloodSheet** | `README.md:117`: *"No dates"* vs `README.md:40`: `PARSEDATE/YEAR/MONTH/DAY` | Contradictory within README (means no Excel serial dates, though string date formulas exist). | **Minor ambiguity** |
| **BloodSheet** | Backend `#CYCLE!` vs UI JS `#CIRC!` (`ui_js_test.mjs:65`) | Error code string differs between Blood backend and browser JS engine. | **Minor mismatch** |
| **BloodFrame** | `docs/INTEGRATION.md:116` & `docs/PANDAS-POLARS-MAP.md:120`: `run ... "clean \| join ..."` | `join` is **not** a pipeline stage verb (`main.blood:761`); fails with `unknown pipeline stage`. | **Wrong** |
| **BloodFrame** | `docs/PANDAS-POLARS-MAP.md:106`: `filter` with `city=Hyderabad` | Single `=` is unsupported (`ops.blood:241`); requires `==`. | **Wrong** |
| **BloodFrame** | `docs/INTEGRATION.md:30`: omitting `workbook.json` creates a default workbook | `main.blood:95` writes nothing if 3rd arg is omitted. | **Wrong** |
| **BloodFrame** | `docs/INTEGRATION.md:65-67`: `from-sheet` brings across computed formula results | `main.blood:648-686` reads `"raw"` (formula text), not `"value"`. | **Wrong** |
| **BloodFrame** | `README.md:56`: `clean` applies BloodSheet's cleanup semantics | Missing `Rs.`/`L`/`Cr`/`k` currency parsing and calendar-date validation (`31/02/2026` → `2026-02-31`). | **Exaggerated** |
| **BloodFrame** | `README.md:40`: `Flags: --json --table` | `head` and `tail` (`main.blood:148-149`) always output ASCII table, ignoring `--json` and CSV default. | **Inaccurate** |

---

## Phase 2 — Load Testing, Benchmarks & Edge Cases

### 2.1 Binary Sizes & Test Suite Results
*(Clean rebuild from source via `blood build` and unit test execution via `blood test` could not run offline; sizes and execution below reflect the stripped x86-64 ELF binaries shipped in `blood-trio.zip`.)*

| Project | Claimed Size | Measured Shipped Size | Dynamic Deps (`ldd`) | Unit Tests (Static) | Integration / UI Tests Run |
|---|---:|---:|---|---:|---|
| **BloodFlow** | 467 KB (`467,128 B`) | **467,128 B** (456.2 KiB) | `libc.so.6` only | 9 (not run offline) | Local checks + mock HTTP server: **PASS** (`integration.sh` failed only on external `https://example.com` offline) |
| **BloodSheet** | 595 KB (`595,336 B`) | **595,336 B** (581.4 KiB) | `libc.so.6` only | 49 (not run offline) | `tests/integration.sh`: **PASS**; `node tests/ui_js_test.mjs`: **PASS** (source + minified) |
| **BloodFrame** | 453 KB (`453,232 B`) | **453,232 B** (442.6 KiB) | `libc.so.6` only | 25 (not run offline) | `tests/integration.sh`: **PASS** |

### 2.2 BloodFrame Benchmarks (Median of 7 Runs, True C `wait4` RSS)
Generated datasets:
- **README-shape CSV** (`bf_readme_100k.csv` 8.02 MB, `bf_readme_1m.csv` 80.27 MB): 8 cols, 5% whitespace-messy city, plain numeric amounts.
- **Our own messy CSV** (`bf_messy_100k.csv` 9.22 MB, `bf_messy_1m.csv` 92.37 MB): 9 cols, mixed types, 35% messy case/spaces in city, 25% `₹1,250.00` + 5% `(neg)` amounts, 3% nulls (`""`/`NULL`/`N/A`), 5% duplicate rows, mixed Indian phones & dates.
- Outputs cross-checked identical to Python `csv` to \$0.01 (`Hyderabad: 87936196.13`, `Jaipur: 87495867.25`, etc.).

| Workload | Claimed (README) | Measured Median | Measured Min / Max | Measured Peak RSS | Python 3.12 `csv` (Same Data) | Speedup vs Py `csv` |
|---|---|---:|---:|---:|---:|---:|
| **README 100k** `clean\|filter\|groupby\|sort` (stream) | 43–64 ms / 11.3 MB | **32.28 ms** | 29.84 / 50.91 ms | **5.26 MB** (5,388 KB) | 273.72 ms / 8.50 MB | **8.48×** |
| **README 1M** `clean\|filter\|groupby\|sort` (stream) | 337–451 ms / 11.2 MB | **262.94 ms** | 251.71 / 288.51 ms | **5.24 MB** (5,368 KB) | 2,440.40 ms / 8.50 MB | **9.28×** |
| **Messy 100k** `clean\|filter\|groupby\|sort` (stream) | — | **37.94 ms** | 36.82 / 40.02 ms | **4.77 MB** (4,884 KB) | 376.41 ms / 8.88 MB | **9.92×** |
| **Messy 1M** `clean\|filter\|groupby\|sort` (stream) | — | **356.82 ms** | 340.13 / 380.81 ms | **4.74 MB** (4,856 KB) | 3,498.15 ms / 9.12 MB | **9.80×** |
| **Messy 100k** `clean\|dedupe\|filter\|groupby\|sort` (materialized) | — | **195.48 ms** | 175.00 / 327.93 ms | **36.39 MB** (37,260 KB) | — | — |
| **Messy 1M** `clean\|dedupe\|filter\|groupby\|sort` (materialized, 5 runs) | (~198 MB + seen-set noted in Limitations) | **2,799.65 ms** | 1,793.33 / 3,158.48 ms | **369.73 MB** (378,604 KB) | — | — |
| **pandas 1M** comparison | 1,061–1,143 ms / ~171 MB | *Unavailable (offline)* | — | — | — | — |

### 2.3 BloodSheet Benchmarks (Median of 7 Runs, True C `wait4` RSS)

| Workload | Claimed (README) | Measured Median | Measured Min / Max | Measured Peak RSS | Python 3.12 `csv` (Hardcoded, No Formula Parser) |
|---|---|---:|---:|---:|---:|
| **Startup (no args, 15 runs)** | 2.27 ms / 10.4 MB | **1.39 ms** | 1.28 / 1.58 ms | **1.02 MB** (1,044 KB) | — |
| **Row-local eval 100k** (`=A*B`, 3.15 MB) | 101.4 ms / 10.4 MB | **69.37 ms** | 66.23 / 77.71 ms | **3.01 MB** (3,084 KB) | 181.51 ms / 8.38 MB (**2.62×** slower) |
| **Row-local eval 1M** (`=A*B`, 34.46 MB) | 995 ms / 10.4 MB | **692.68 ms** | 675.64 / 720.46 ms | **3.00 MB** (3,076 KB) | 1,669.17 ms / 8.38 MB (**2.41×** slower) |
| **Messy cleanup eval 100k** (`TITLECASE`+`CURRENCY`+mul, 7.11 MB) | — | **189.38 ms** | 155.45 / 193.24 ms | **2.89 MB** (2,956 KB) | — |
| **Dense fallback eval 100k** (whole-col `SUM`, 2.46 MB) | — | **64.63 ms** | 55.99 / 66.61 ms | **11.12 MB** (11,388 KB) | — |

### 2.4 BloodFlow Latency, RSS & Load Test Results

| Metric | Claimed (README) | Measured | Notes |
|---|---:|---:|---|
| CLI `nodes` (median of 11) | 1.12 ms | **1.46 ms** (min 1.36 ms) | Peak RSS **1,008 KB** (0.98 MB) |
| CLI `run lead-enrichment.json` (median of 11) | ~1.4 ms | **1.60 ms** (min 1.47 ms) | Peak RSS **1,164 KB** (1.14 MB) |
| CLI `run data-cleanup.json` (median of 11) | ~1.3 ms | **1.47 ms** (min 1.25 ms) | Peak RSS **1,164 KB** (1.14 MB) |
| CLI `run api-to-csv.json` (median of 11) | — | **1.52 ms** (min 1.40 ms) | Peak RSS **1,164 KB** (1.14 MB) |
| CLI **100 sequential runs** (`data-cleanup.json`) | — | **100/100 ok**, 143.4 ms total (**1.43 ms/run**) | Zero errors |
| Server **idle RSS** (`VmRSS` / `VmHWM`) | ~2,000 KB (~2.0 MB) | **1,144 KB** (1.12 MB) | Even lower than claimed |
| Server **load RSS** (after 300+ API/webhook runs) | ~2,100 KB | **1,180 KB** (1.15 MB) | No memory leak observed |
| `GET /api/health` (median of 51) | 0.059 ms | **0.080 ms** (min 0.069 ms) | 173 B response |
| `GET /` embedded UI (median of 51) | 0.081 ms | **0.099 ms** (min 0.080 ms) | 53,045 B response |
| `GET /api/nodes` (median of 51) | 0.058 ms | **0.078 ms** (min 0.068 ms) | 722 B response |
| `POST /api/run` **100 sequential** (`data-cleanup.json`) | 0.076 ms (min) | **100/100 ok**, 10.7 ms total, **0.093 ms median** | Single-threaded, fast |
| `POST /api/run` **10 concurrent × 5 rounds** (50 reqs) | — | **50/50 ok** (0 err), **2.647 ms median** / 5.712 ms max | Serialized cleanly via listen backlog (64), ~28× latency amplification under 10-way contention |
| `POST /webhook/loadtest` **100 seq + 10 conc × 5** | — | **100/100 seq** (0.083 ms med), **50/50 conc** (2.174 ms med, 0 err) | Stub echo only; grows `data/executions.jsonl` unboundedly |

### 2.5 Edge Case Matrix

| Edge Case | Project(s) | Observed Result | Verdict |
|---|---|---|---|
| Invalid JSON (`{"name":"bad","nodes":[`) | BloodFlow | `run` fails cleanly (`rc=2`); **`validate` returns `rc=0` (`valid: bad`)!** | **FAIL (`validate` bug)** |
| Workflow cycle (`a→b→a`) | BloodFlow | Both `validate` and `run` detect cycle and fail (`rc=1`). | **PASS** |
| Unknown JSON keys (`connections` instead of `edges`) | BloodFlow | `validate` returns `rc=0`; `run` **silently drops all edges** (`b` runs disconnected). | **FAIL (confirmed trap)** |
| Error port on success + downstream of skipped node | BloodFlow | **`port:"error"` node ran despite upstream success**; node after skipped branch **also ran**. | **FAIL (engine bug)** |
| Deeply nested JSON (`50,000` `[` brackets) | BloodFlow, BloodSheet | **Instant `SIGSEGV` (signal 11, stack overflow)** crashing CLI & `serve`. | **FAIL (DoS crash)** |
| Deeply nested formula (`50,000` `(` parens) | BloodSheet | **Instant `SIGSEGV` (signal 11, stack overflow)**. | **FAIL (DoS crash)** |
| Formula errors (`#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#N/A`, `#CYCLE!`, `#PARSE!`) | BloodSheet | All 7 Excel error codes produced accurately when CSV-quoted. | **PASS** |
| `REGEXMATCH` unquantified literals & ReDoS | BloodSheet | `=REGEXMATCH("abc","xyz")` → **`TRUE`** (`min_count=0` bug); 8× `a+` on 36-byte input took **1,048.8 ms** (ReDoS). | **FAIL (correctness + DoS)** |
| `FORMATINR(1234.999)` | BloodSheet | Outputs **`"1,234.100"`** (carry bug at `cents == 100`). | **FAIL** |
| `VLOOKUP` on quoted CSV (commas, `""`, `\n`) | BloodSheet | All 3 quoted cases resolved accurately (`₹1,250`, `ok,yes`, `42`). | **PASS** |
| XLSX CLI validity (unzip + XML parse) | BloodSheet | Valid ZIP + CRC32; parses with `ElementTree` for normal text/Unicode; **FAILS** on control chars (`0x01` → malformed XML); **INVALID OOXML** for booleans (`<v>TRUE</v>` without `t="b"`) & phone numbers coerced to numeric. | **PARTIAL / BUGGY** |
| XLSX HTTP endpoint (`GET /api/export.xlsx`) | BloodSheet | Returns **0 bytes** (`from_utf8` fails on binary ZIP). | **FAIL (broken)** |
| Empty file, single-column, 200 KB single cell, Unicode (`हैदराबाद`, `₹`, `🎉`), CRLF | BloodSheet, BloodFrame | All 5 handled cleanly (`rc=0`, exact output, UTF-8 intact, CRLF stripped). | **PASS** |
| BloodFlow `csvToJson` on dates/phones/CRLF | BloodFlow | Dates (`2026-01-05`) and phones (`98765-43210`) **silently corrupted to `0`**. | **FAIL** |
| BloodFrame `from-sheet` multi-sheet workbook | BloodFrame | **Drops column B** (every 2nd cell skipped by `i = k+colon+1+p.i`) and **leaks `Sheet2` into `Sheet1`**. | **FAIL** |
| BloodFrame `dedupe` with `\|` in cell values | BloodFrame | Falsely deduplicates `("a\|b","c")` and `("a","b\|c")` into 1 row. | **FAIL** |
| BloodFrame JSON `\u20b9` (`₹`) | BloodFrame | Corrupted to `?` (`?100`). | **FAIL** |
| BloodFrame `1e1000000000` in numeric column | BloodFrame | **1,130 ms** CPU spin on a single 12-byte cell (`while e > 0`). | **FAIL (CPU DoS)** |

### 2.6 Verdict Per Claim

| Project & Claim | Our Measurement | Verdict | Rationale |
|---|---|---|---|
| **BloodFlow:** 467 KB binary | 467,128 B (prebuilt; rebuild blocked offline) | **CONFIRMED*** | Exact byte match on shipped ELF (`*`unverified from clean source rebuild offline). |
| **BloodFlow:** ~2 MB RSS idle | **1.12 MB** idle / **1.15 MB** load | **CONFIRMED (better)** | Even lower RSS than claimed; zero leak across 300+ runs. |
| **BloodFlow:** workflow ~1.4 ms | **1.47–1.60 ms** CLI, **0.093 ms** API | **CONFIRMED** | Matches within normal VM variance. |
| **BloodFlow:** effect-typed permissions (`needs { net/fs/exec/time }`) | Hardcoded lookup table; `mcp` hides `exec`; Blood effects don't isolate nodes | **EXAGGERATED / WRONG** | Marketing claim doesn't match implementation; `mcp` actively contradicts it. |
| **BloodSheet:** 595 KB binary | 595,336 B (prebuilt; rebuild blocked offline) | **CONFIRMED*** | Exact byte match on shipped ELF (`*`unverified rebuild offline). |
| **BloodSheet:** 1M-row eval 995 ms / 10.4 MB RSS (CLI-only) | **692.68 ms** / **3.00 MB** true RSS | **CONFIRMED (better)** | Faster AND 3.5× lower true RSS (their 10.4 MB was Python's `fork` artifact). Confirmed O(1) memory on row-local shapes. |
| **BloodSheet:** UI grid 26×50 | Confirmed (`COLS=26, ROWS=50`) | **CONFIRMED** | Large sheets are strictly CLI-only; UI truncates on CSV import. |
| **BloodFrame:** 453 KB binary | 453,232 B (prebuilt; rebuild blocked offline) | **CONFIRMED*** | Exact byte match on shipped ELF (`*`unverified rebuild offline). |
| **BloodFrame:** 1M rows 337 ms / 11.2 MB RSS | **262.94 ms / 5.24 MB** (README data); **356.82 ms / 4.74 MB** (messy data) — **BUT 2,800 ms / 369.7 MB** with `dedupe` | **CONFIRMED (with major caveat)** | Streaming `clean\|filter\|groupby` actually beats the claim in both speed & true RSS; however, adding `dedupe` (their own quick-start command!) falls off a 10× time / 78× RAM cliff. |
| **BloodFrame:** vs pandas 1,061 ms | Python `csv` = 2,440–3,498 ms; `pandas` unavailable offline | **UNVERIFIED (offline)** | Could not run `pandas` in this offline VM; 9.3–9.8× faster than stdlib `csv` is verified. |

---

## Phase 3 — Security Review (Ranked Findings)

> No code modifications have been made. Findings are ranked by exploitability and impact, with exact `file:line` references and high-level conceptual attack sketches.

### CRITICAL

#### C-1. Browser-to-Localhost Remote Code Execution via `CORS: *` + Unauthenticated `/api/run` + Unsandboxed Shell
- **Locations:** `bloodflow/main.blood:130`, `bloodflow/main.blood:193-202`, `bloodflow/runner.blood:67-75`
- **Mechanism:** `bloodflow serve` binds to `127.0.0.1:5678`, sets `Access-Control-Allow-Origin: *` on every response, requires no authentication token, validates neither `Origin`/`Host` nor `Content-Type`, and executes arbitrary workflow JSON submitted to `POST /api/run`. A `code` node with `"language":"shell"` passes `params.code` straight to `sh -c`.
- **Conceptual Exploit Sketch:** Any website open in a user's browser while `bloodflow serve` is running can trigger a cross-origin simple `POST` (using `Content-Type: text/plain`, which requires no CORS preflight) to `http://127.0.0.1:5678/api/run` containing a workflow with a `shell` code node (or read the response directly thanks to `ACA-Origin: *`). DNS rebinding similarly bypasses Same-Origin Policy even if `CORS: *` were removed without `Host` checking.
- **Remediation:** Require a per-run random Bearer token (e.g., generated at startup or via env var), remove `Access-Control-Allow-Origin: *` (or restrict to exact localhost origin), enforce `Content-Type: application/json`, validate `Host` header, and disable/gate shell execution behind an explicit opt-in flag (`--allow-shell`).

#### C-2. OS Command Injection & Effect-Permission Bypass in `mcp` Node
- **Locations:** `bloodflow/runner.blood:160-176`, `bloodflow/engine.blood:42`, `bloodflow/main.blood:227`
- **Mechanism:** `mcp_node` interpolates `params.command` unescaped directly into a shell pipeline passed to `sh -c`: `"printf '%s\\n' '${shell_escape(...)}' | timeout 20 $command"`. Worse, `engine.blood:42` and `nodes_json()` (`main.blood:227`) declare `mcp`'s permissions as `["net"]` only — completely omitting `"exec"`.
- **Conceptual Exploit Sketch:** A shared/imported workflow containing an `mcp` node displays only a network permission badge in CLI/API validation, yet `params.command` executes arbitrary shell commands via `sh -c` metacharacters (`;`, `&&`, `|`, command substitution).
- **Remediation:** Declare `["exec", "net"]` in `node_permissions("mcp")` and `nodes_json()`; parse/pass `command` as an explicit argv array via `std.sys.Process` with stdin piping instead of `sh -c`, and allowlist permitted MCP binaries.

#### C-3. Template-Driven OS Command Injection in `code` (`language: "shell"`) Node
- **Locations:** `bloodflow/runner.blood:67-75`, `bloodflow/engine.blood:181-196`
- **Mechanism:** `let cmd = substitute(json_get_str(p, "code", ""), input, vars)` substitutes untrusted upstream workflow `input` (e.g., from an HTTP API response, file, or webhook) directly into `cmd` before passing it to `sh -c`. No shell escaping is applied to substituted values.
- **Conceptual Exploit Sketch:** Even when a user trusts the workflow definition itself, an upstream API or webhook returning a field containing shell metacharacters breaks out of the intended command string when substituted via `${field}` into a shell code node.
- **Remediation:** Pass `input` and `vars` via environment variables or JSON on stdin rather than string interpolation into `sh -c`, and sandbox/restrict the `code` node (WASM/restricted evaluator or explicit opt-in flag).

#### C-4. Arbitrary Local File Read & Flag Injection via `curl` Subprocess (`http` / `ai` Nodes)
- **Locations:** `bloodflow/runner.blood:88-137` (specifically lines 93, 121-124), `bloodflow/runner.blood:139-158`
- **Mechanism:** Three flaws combine in `http_node`:
  1. **Local file exfiltration via `--data @file`:** Line 121 passes `--data` (not `--data-raw`) followed by `body_text` (which can come from untrusted `input`). In `curl`, any `--data` argument starting with `@` instructs `curl` to read and upload that local file's contents!
  2. **`curl` flag injection:** Line 124 appends `url` without a preceding `--` separator. If `url` (substituted from `input`) begins with `-`, `curl` treats it as an option (e.g. `-o` to write files, `-K` config file, `-F` multipart upload).
  3. **SSRF & non-HTTP protocol smuggling:** Neither `http_node` nor `ai_node` restricts URL schemes (`curl` supports `file://`, `gopher://`, `dict://`, etc.) or blocks loopback/RFC1918/link-local cloud metadata IPs (`169.254.169.254`, `127.0.0.1`).
- **Conceptual Exploit Sketch:** A workflow restricted to `needs { net }` (no `fs` permission!) can read `/etc/passwd` or `~/.ssh/id_rsa` via `file://` URLs or `--data @/path` in an `http` node, or pivot to internal services / cloud IMDS metadata endpoints.
- **Remediation:** Pass `--proto =http,https --proto-redir =http,https`, `--data-raw`, and `--` before the URL; validate URL scheme (`http://`/`https://` only) and block private/loopback/metadata IP ranges (including after DNS resolution / redirects via `--max-redirs 0` or validated redirect handling).

#### C-5. Arbitrary Filesystem Read/Write (Path Traversal) in `file` Node
- **Locations:** `bloodflow/runner.blood:37-57`
- **Mechanism:** `path` undergoes `${...}` substitution from untrusted `input` with zero path canonicalization, root jail, or traversal checks. `operation: "write"` also calls `make_dir_all(parent_dir(path))` and truncates/overwrites any writable file on the host.
- **Conceptual Exploit Sketch:** Combined with C-1 (cross-origin `/api/run`) or untrusted `input` feeding `${filename}`, an attacker can read sensitive files (`~/.ssh/*`, `~/.aws/credentials`, `data/credentials.json`) or overwrite startup scripts (`~/.bashrc`, `~/.ssh/authorized_keys`).
- **Remediation:** Confine `file` node paths to a configured workspace root directory (reject `..` segments, resolve symlinks, verify canonical prefix).

---

### HIGH

#### H-1. Arbitrary Host Environment Variable Exfiltration via `credential_value`
- **Locations:** `bloodflow/runner.blood:19-28`, `bloodflow/runner.blood:104-110`, `bloodflow/runner.blood:144-151`
- **Mechanism:** `credential_value(name)` reads **any** host environment variable via `std.sys.Env.var(name)` with no prefix allowlist (`BLOODFLOW_CRED_*`), and `http_node` / `ai_node` attach its value as `Authorization: Bearer <secret>` to an arbitrary user-supplied `url` or `baseUrl`.
- **Conceptual Exploit Sketch:** Any workflow (or cross-origin `/api/run` call) can specify `"credential": "AWS_SECRET_ACCESS_KEY"` or `"GITHUB_TOKEN"` alongside an attacker-controlled `url`/`baseUrl`, causing BloodFlow to exfiltrate host environment secrets over HTTP.
- **Remediation:** Restrict env-var credential lookups to an explicit prefix (e.g., `BLOODFLOW_SECRET_*`) or explicit allowlist; bind each credential in the vault to allowed target hostnames.

#### H-2. Single-Request Remote Server Crash (`SIGSEGV` Stack Overflow) via JSON & Formula Bombs
- **Locations:** `bloodflow/json.blood:263-334`, `bloodsheet/json.blood:223-294`, `bloodsheet/formula.blood:256-378`
- **Mechanism:** Both JSON parsers and BloodSheet's recursive-descent formula parser have **zero recursion depth limits**. Verified dynamically: sending `50,000` nested `[` brackets to `bloodflow run` or `bloodsheet serve` (`POST /api/eval` / `POST /api/workbook`), or `50,000` nested `(` parens to `bloodsheet eval`, immediately terminates the process with **`SIGSEGV` (signal 11, stack overflow)**.
- **Conceptual Exploit Sketch:** A single unauthenticated ~100 KB HTTP POST (even cross-origin via `CORS: *`) crashes either `bloodflow serve` or `bloodsheet serve`.
- **Remediation:** Add an explicit `depth: u64` counter capped at e.g. `128` in `parse_value` (JSON) and `parse_expr` (formulas), returning a clean parse error.

#### H-3. Plaintext Credentials Vault + Secrets Exposed in `/proc/<pid>/cmdline`
- **Locations:** `bloodflow/runner.blood:25-27`, `bloodflow/runner.blood:109`, `bloodflow/runner.blood:151`
- **Mechanism:** `data/credentials.json` is stored in unencrypted plaintext with no file permission verification (`0600`). Additionally, `http_node` and `ai_node` pass Bearer tokens and `OPENAI_API_KEY` directly on the `curl` command line (`-H "Authorization: Bearer $key"`), exposing secrets in `ps` / `/proc/<pid>/cmdline` to any local user/process.
- **Conceptual Exploit Sketch:** Local multi-user or compromised sibling processes can read API keys directly from process arguments during outbound requests or from unencrypted `data/credentials.json`.
- **Remediation:** Encrypt vault at rest (using audited external/OS keychain or audited libsodium/age CLI — **not** Blood's unaudited `std.crypto`) and pass `curl` headers via stdin (`--config -`) rather than argv.

#### H-4. Unauthenticated Cross-Origin Workbook Overwrite on Disk (`BloodSheet`)
- **Locations:** `bloodsheet/main.blood:270-275`, `bloodsheet/main.blood:307`
- **Mechanism:** `bloodsheet serve` sets `Access-Control-Allow-Origin: *`, requires no authentication, checks no `Content-Type`, and `POST /api/workbook` immediately replaces the live in-memory workbook AND overwrites `data/workbook.json` on disk.
- **Conceptual Exploit Sketch:** Any visited webpage can overwrite or wipe the user's saved BloodSheet workbook via a cross-origin POST to `http://127.0.0.1:5679/api/workbook`, or read the current workbook via `GET /api/workbook` (`ACA-Origin: *`).
- **Remediation:** Add bearer-token authentication and remove `Access-Control-Allow-Origin: *`.

#### H-5. Fatal Bounds-Check Panic in `ai_node` on Short Error Responses
- **Locations:** `bloodflow/runner.blood:156`
- **Mechanism:** `stdout[0..200]` slices a fixed 200-byte range without checking `stdout.len()`. Verified dynamically: any non-choice API response under 200 bytes (e.g., `{"error":"bad"}` or HTTP 500 body) aborts the entire `bloodflow` process/server with `blood trap: bounds_check` (`exit 101`).
- **Conceptual Exploit Sketch:** Any failing or malformed AI API response crashes `bloodflow serve` for all users.
- **Remediation:** Clamp the slice end to `std.num.min(stdout.len(), 200)` (and sanitize before logging).

---

### MEDIUM

#### M-1. Single-Threaded Server Slowloris Hang & Partial Read/Write Bugs
- **Locations:** `bloodflow/main.blood:102-133`, `bloodsheet/main.blood:228-249`
- **Mechanism:** Both HTTP servers are single-threaded synchronous `accept()` loops with **no `SO_RCVTIMEO` / `SO_SNDTIMEO` socket timeouts**. A single client that connects and stalls freezes the entire server indefinitely. Additionally: both ignore `Libc.write()` return values (risking silent response truncation on partial writes); `bloodflow/main.blood:123` truncates bodies >1 MB and routes the partial payload instead of returning `413`; `bloodsheet/main.blood:242` performs only a single `read()` (failing on split TCP headers/body or payloads >256 KB).
- **Conceptual Exploit Sketch:** One stalled TCP connection renders `bloodflow serve` or `bloodsheet serve` completely unresponsive.
- **Remediation:** Set `SO_RCVTIMEO`/`SO_SNDTIMEO`, loop `write()` until all bytes are sent, reject >limit bodies with `413 Payload Too Large`, and port BloodFlow's read loop to BloodSheet.

#### M-2. CPU & Memory DoS Vectors in BloodSheet & BloodFrame Parsers
- **Locations:** `bloodsheet/cleanup.blood:1114-1153` (ReDoS), `bloodframe/frame.blood:294` (exponent loop), `bloodframe/main.blood:628-644` (`from-sheet` grid OOM)
- **Mechanism:**
  1. `re_match` uses unbounded recursive backtracking (`a+`×8 on a 36-byte string took **1,048.8 ms**; 10× hangs single-threaded `bloodsheet serve` on `POST /api/eval`).
  2. `fast_parse_num` computes `10^exp` via `while e > 0 { mult *= 10.0; e -= 1 }` (`1e1000000000` spun **1,130 ms** for a single 12-byte CSV cell).
  3. `load_sheet` allocates a dense `max_r × max_c` grid directly from cell coordinates in `workbook.json` with no bounds cap (a single cell `"ZZZZ999999999"` triggers immediate OOM).
- **Remediation:** Add a step/backtrack budget to `re_match` (or use linear-time NFA/Thompson simulation), cap exponent magnitude at `|exp| <= 308` using `pow`, and enforce reasonable row/col limits in `load_sheet`.

#### M-3. Unauthenticated Webhook Disk Exhaustion & Secrets in Execution History Logs
- **Locations:** `bloodflow/main.blood:181-191, 203-213`, `bloodflow/runner.blood:134, 156, 253, 260, 295-306`
- **Mechanism:** Every `POST /webhook/<name>` and `/api/run` appends a line to `data/executions.jsonl` with no size cap or rotation (unbounded disk growth). `result.error` includes full HTTP URLs (potentially containing query-string API keys) and raw AI response bodies, and `GET /api/executions` exposes the last 100 entries unauthenticated (with `CORS: *`). Full node outputs (including file contents or API responses) are returned in `RunResult.logs`.
- **Remediation:** Require HMAC/bearer authentication on webhooks, rotate/cap `executions.jsonl`, redact URL query parameters and response bodies from error logs.

#### M-4. Unaudited Pre-Alpha Blood Toolchain, Crypto/TLS & Ownership Checker Gaps
- **Locations:** All three `package.blood` files (`toolchain: "0.0.25"`)
- **Mechanism:** Anomaly explicitly warns that Blood `0.0.25` is early pre-alpha with no backward compatibility before 1.0, known gaps in its compile-time ownership checker, and unaudited `std.crypto`/`pkg/tls`. While the trio wisely avoids `pkg/tls` (using `curl` for outbound HTTPS), both HTTP servers serve plaintext HTTP only, and any future adoption of Blood's native crypto/TLS for auth/vault/HTTPS would inherit unaudited cryptographic risk.
- **Remediation:** Keep crypto/TLS delegated to audited system libraries (e.g., OpenSSL/libsodium/OS keychain or reverse proxy like Caddy/nginx) until Blood's crypto/TLS packages undergo formal audit; document pre-alpha status prominently.

#### M-5. UI HTML/CSS Injection Surface (Low-to-Medium)
- **Locations:** `bloodflow/ui/index.html:474, 481, 911`; `bloodsheet/ui/index.html:1265-1267`
- **Mechanism:**
  - BloodFlow's `renderNodes()` interpolates `st` (from `normStatus(entry.status)`) unescaped into HTML `class` and `title` attributes (`index.html:474, 481`). While BloodFlow's own backend only emits fixed status strings (`success`/`error`/`skipped`), pointing the UI at a tampered response enables DOM XSS.
  - BloodSheet's UI uses `textContent`/`createElement` cleanly (no direct HTML XSS), but assigns `style.fill` and `style.color` from loaded workbook JSON directly to `td.style.background` / `td.style.color` (`index.html:1265-1267`) without restricting to hex colors — allowing CSS `url(...)` external beacons if a malicious workbook JSON is imported via `localStorage` or API.
- **Remediation:** Wrap `st` and `source` in `esc()` in BloodFlow UI; validate `style.fill`/`style.color` with `toHex()` (or strict hex regex) before assigning to `td.style` in BloodSheet UI; add a strict `Content-Security-Policy` response header on both servers.

---

### LOW

#### L-1. XLSX XML Malformation on Control Characters & Invalid OOXML Types
- **Locations:** `bloodsheet/xlsx.blood:83-97, 118-145`
- **Mechanism:** `xml_escape_into` does not strip XML 1.0 illegal control characters (`0x00–0x08`, `0x0B`, `0x0C`, `0x0E–0x1F`) — verified to produce unparseable XML (`not well-formed (invalid token)`). Boolean values emit `<v>TRUE</v>` without `t="b"` (`1`/`0`). Also, `zip_store` truncates sizes/offsets to `u32` (no ZIP64) and buffers the entire archive in RAM (~439 MB at 1M rows).
- **Remediation:** Strip/replace illegal XML 1.0 control bytes, emit proper `t="b"` (`1`/`0`) for booleans and `t="inlineStr"` for phone/text cells, and fix `GET /api/export.xlsx` to write raw binary bytes instead of UTF-8 `str`.

#### L-2. CSV Formula Injection (DDE / Spreadsheet Formula Execution)
- **Locations:** `bloodsheet/csv.blood:180-206`, `bloodframe/frame.blood:566-573`, `bloodflow/engine.blood:489-519`
- **Mechanism:** Exported CSVs do not neutralize untrusted text cells starting with `=`, `+`, `-`, `@` (e.g., if opened later in Microsoft Excel).
- **Remediation:** Offer an optional `--safe-csv` flag for untrusted exports (preserving default formula fidelity for BloodSheet round-trips).

#### L-3. Binding Address Verification (Good Practice Confirmed, Needs Guardrail)
- **Locations:** `bloodflow/main.blood:87`, `bloodsheet/main.blood:219`
- **Observation:** Both servers correctly hardcode `127.0.0.1` (`[127, 0, 0, 1]`), **not** `0.0.0.0`. However, no warning or guardrail prevents accidental reverse-proxying without authentication, and no `--host` configuration exists yet.

---

## Phase 4 — Enhancement Proposals (NOT Implemented — Awaiting Go-Ahead)

> Ranked in recommended implementation order, grouping prerequisite bug/security fixes with your requested deliverables.

| Order | Proposal | Effort | Impact | Scope & Notes |
|---:|---|---:|---|---|
| **0** | **Critical Correctness & Stability Bugfix Pass** *(prerequisite)* | **M (1–2 days)** | **Very High** | Fix verified bugs before shipping: BloodSheet `REGEXMATCH` `min_count=1` + ReDoS step cap + `FORMATINR` carry + `GET /api/export.xlsx` binary write + OOXML bool/control-char escaping; BloodFlow `validate` checked JSON + `error`-port/skip propagation + `ai_node` slice clamp + `csvToJson` number check + UI↔backend param alignment (`edge.port`, `${...}`); BloodFrame `from-sheet` index/sheet-boundary fix + `dedupe` escaping + exponent cap + docs (`join`/`=`). Add JSON/formula recursion depth caps (`128`) & socket timeouts (`SO_RCVTIMEO`). |
| **1** | **Auth Token + CORS & Host Lockdown** | **S (0.5 day)** | **Critical** | Eliminates C-1 & H-4 immediately. Generate a 256-bit random bearer token on `serve` startup (or read `BLOODFLOW_TOKEN`/`BLOODSHEET_TOKEN`), require `Authorization: Bearer <token>` on all `/api/*` and `/webhook/*` mutations (and reads of sensitive data), remove `Access-Control-Allow-Origin: *`, enforce `Content-Type: application/json`, and validate `Host` header (`127.0.0.1` / `localhost`). |
| **2** | **Strict JSON Key Validation** | **S (0.5–1 day)** | **High** | Eliminates the `connections`-vs-`edges` typo trap and silent config errors. Add schema allowlists for top-level workflow keys (`name`, `version`, `nodes`, `edges`, `vars`), node keys (`id`, `type`, `name`, `params`, `x`, `y`), edge keys (`id`, `from`, `to`, `port`), and per-node param keys — returning clear `unknown key "connections" (did you mean "edges"?)` errors in `validate`, `run`, and `/api/run`. |
| **3** | **Sandbox `code` Node + Harden `http`/`ai`/`mcp`/`file` Nodes** | **L (2–3 days)** | **Critical** | Eliminates C-2, C-3, C-4, C-5, H-1. Gate `code` (`language:"shell"`) and `mcp` behind explicit `--allow-exec` CLI flag (default off); fix `mcp` permission to `["exec","net"]` and spawn argv directly without `sh -c`; pass `input`/`vars` to shell via stdin/env instead of string interpolation; harden `curl` (`--proto =http,https`, `--data-raw`, `--`, `--config -` for headers, private-IP/metadata SSRF block); jail `file` node to `--data-dir`; prefix-restrict env credentials (`BLOODFLOW_CRED_*`). *(Longer term: run `code` snippets in a WASM sandbox.)* |
| **4** | **Encrypted Credentials Vault** | **M (1–2 days)** | **High** | Replaces plaintext `data/credentials.json`. Because Blood `0.0.25` `std.crypto` is **unaudited**, avoid rolling custom crypto in Blood: integrate audited system primitives (e.g., OpenSSL 3 EVP AES-256-GCM / libsodium via FFI or `age`/OS keyring) with passphrase/master-key derivation (Argon2id/scrypt), `0600` file permissions, per-credential host scoping, and `bloodflow cred set/list/rm` CLI subcommands. |
| **5** | **Marketplace Monorepo Structure (One Repo, Three Projects + Shared Core)** | **M (1–2 days)** | **High** | Consolidate into one workspace repo: `packages/blood-common/` (shared hardened JSON parser with depth cap, RFC 4180 CSV scanner, unified India cleanup library, hardened HTTP server helper) + `apps/bloodflow/`, `apps/bloodsheet/`, `apps/bloodframe/`, plus root `README.md`, `BENCHMARKS.md`, and `SECURITY.md`. Eliminates 3× duplication and fixes BloodFrame↔BloodSheet cleanup drift permanently. |
| **6** | **CI Pipeline (GitHub Actions)** | **S (0.5–1 day)** | **High** | Pin Blood `0.0.25`, run `blood check`, `blood test`, `blood build --release`, all three `tests/integration.sh` (using a local mock HTTP server so CI never flakes on `example.com`), `node tests/ui_js_test.mjs`, our edge-case/security regression suite (JSON bomb, `connections` typo, `REGEXMATCH`, `from-sheet`, XLSX XML validation), and binary-size regression checks on every PR. |
| **7** | **Release Binaries & Checksums** | **S (0.5 day)** | **Medium** | Tag-triggered GitHub Actions matrix building stripped release binaries for `linux-x86_64`, `linux-arm64`, `macos-arm64` (with `BLOOD_CPU=generic` option for non-AVX2 hosts) + `SHA256SUMS.txt` attached to GitHub Releases. |
| **8** | **Install Script (`install.sh`)** | **S (0.5 day)** | **Medium** | Single POSIX `sh` installer (`install.sh [bloodflow|bloodsheet|bloodframe|all]`) that detects OS/arch, downloads pinned release tarballs, **verifies SHA-256 checksums** before extracting, installs to `~/.local/bin`, and supports uninstall/version pinning. |
| **9** | **Screenshots, Demos & Honest Benchmark Receipts** | **S (0.5–1 day)** | **Medium** | Capture clean UI screenshots (BloodFlow canvas + permission inspector, BloodSheet grid + cleanup panel + bar chart), a reproducible terminal GIF/asciinema demo of the BloodFrame→BloodSheet→BloodFlow trio workflow, and publish reproducible benchmark scripts using the C `wait4` RSS harness (showing both streaming and materialized `dedupe` numbers transparently). |

---

### Summary of Recommended Execution Sequence
1. **Milestone 1 (Security & Correctness Gate):** Items **0 → 1 → 2 → 3** (fixes every Critical/High security flaw and every verified correctness bug).
2. **Milestone 2 (Architecture & Vault):** Items **4 → 5** (encrypted vault + monorepo with shared `blood-common` eliminating drift).
3. **Milestone 3 (Distribution & Polish):** Items **6 → 7 → 8 → 9** (CI, multi-platform release binaries, verified `install.sh`, screenshots & demo).

---
*Stopped after Phase 3 as requested. Awaiting your approval before implementing any Phase 4 changes.*
