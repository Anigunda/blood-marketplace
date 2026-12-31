# Blood Trio v0.2.0 — Status, Change Log & Next Steps

**Date:** 2026-12-29  
**Target Toolchain:** Blood `0.0.25` (pinned, pre-alpha) + `clang` 16+ / Xcode CLT  
**Scope:** Local-only monorepo update (no GitHub push, no external network calls).

---

## 1. Current Status Overview

| Area | Status | Notes |
|---|---|---|
| **Phases 1–3 Audit** (Review, Load Tests, Security Audit) | **Complete** | Full report in `REPORT.md`; benchmark tables in `BENCHMARKS.md`. |
| **BloodFlow v0.2.0** (hardening, strict JSON, vault, macOS sockets, UI) | **Code Complete** | Embedded UI regenerated (`ui.blood`); JS syntax checked. Needs `blood check && blood test && blood build`. |
| **BloodSheet v0.2.0** (parser/regex/XLSX/binary HTTP/auth/macOS/UI) | **Code Complete** | Embedded UI regenerated (`ui.blood`); `node tests/ui_js_test.mjs` passed (source + minified). Needs `blood check && blood test && blood build`. |
| **BloodFrame v0.2.0** (DoS cap, India currency, dates, UTF-8 JSON, dedupe, multi-sheet) | **Code Complete** | Docs corrected (`INTEGRATION.md`, `PANDAS-POLARS-MAP.md`, `README.md`). Needs `blood check && blood test && blood build`. |
| **Monorepo Tooling** (`Makefile`, `install.sh`, CI/Release YAML, scripts, docs) | **Complete & Verified** | `sh -n`, `py_compile`, `cc -Wall -Wextra -Werror` (`rss_timer.c`), `make -n`, and static Blood/YAML audits all passed with 0 errors. |
| **Native Binary Compilation** (`blood check/test/build`) | **Pending on your Mac** | The review VM is offline with no `blood 0.0.25` toolchain; stale pre-v0.2.0 Linux ELFs were intentionally excluded from `blood-trio-v0.2.0.zip`. |

---

## 2. Full Details of Implemented Changes (v0.2.0)

### BloodFlow (`bloodflow/`)
- `json.blood`: Added max recursion depth (`128`), strict `true`/`false`/`null`/number/closing-delimiter validation, and unit tests.
- `engine.blood`: Added `validate_workflow_json` (rejects unknown keys with actionable hints like `"connections"` → `"edges"`, `"parameters"` → `"params"`, `sort.order` → `"descending"`), fixed `mcp` permissions (`["exec", "net"]`), fixed `csv_to_json` numeric coercion (`try std.num.parse_f64`), fixed `""` quote escaping & `\r`, removed dead `run_result_json`.
- `runner.blood`: Fixed error-port firing on success & skipped-node propagation; gated `code` (`language:"shell"`) and `mcp` behind `BLOODFLOW_ALLOW_EXEC=1`; removed `${...}` shell interpolation (passes input/vars as positional `$1`/`$2`); rewrote `mcp` to stage JSON in a temp file and invoke `exec "$@"` (no shell injection, no GNU `timeout`); added SSRF guard (`BLOODFLOW_ALLOW_PRIVATE_NET=1` override), `curl --proto =http,https --proto-redir =http,https --max-redirs 3`, `0600` temp `-K` header files scrubbed after run, clamped AI error preview, query-stripped URL logs; jailed `file` node inside `BLOODFLOW_DATA_DIR`; added `openssl` AES-256-CBC + PBKDF2 encrypted vault (`data/credentials.enc`) + env allowlist.
- `main.blood`: Added `cred set|list|rm` CLI; Bearer token auth (`BLOODFLOW_TOKEN` or 128-bit random hex, `--no-auth` opt-out); removed wildcard CORS; loopback `Host` validation (`403`); `Content-Type: application/json` (`415`); 1 MB body cap (`413`); CSP/security headers; 10s socket timeouts; `write_all_str` loop; dual Linux/macOS `sockaddr_in` & `setsockopt`; webhook name validation + optional `data/webhooks/<name>.json` dispatch.
- `ui/index.html` & `ui.blood`: Fixed XSS escaping (`esc(st)`, `esc(source)`), synced node defs & templates, preserved `edge.port`/`wf.vars`, added `#token=` capture + `sessionStorage` + Bearer auth with 401 prompt retry.
- `tests/integration.sh`: Rewritten to run offline with a local Python mock HTTP server, testing auth, SSRF, path traversal, shell opt-in, and strict JSON validation.

### BloodSheet (`bloodsheet/`)
- `json.blood` & `formula.blood`: Added recursion depth cap (`128`) on JSON and formula parsers (preventing `SIGSEGV` stack overflow).
- `cleanup.blood`: Fixed `REGEXMATCH` unquantified `min_count` bug (`=REGEXMATCH("abc","xyz") -> FALSE`) + 50,000-step ReDoS budget; fixed `FORMATINR` rounding carry (`99.999 -> 100`); fixed `AVERAGEIF`/`GROUPBY` non-numeric counts & `min`/`max` initialization; replaced O(n²) `unique_keys` scan with `Set.new<str>()`.
- `xlsx.blood`: Escaped `&apos;`, stripped XML 1.0 illegal control bytes, and switched `sheet_xml` to explicit `Value.Num`/`Bool`/`Err`/`Text` cell typing.
- `main.blood`: Fixed `GET /api/export.xlsx` to write raw binary ZIP bytes directly (fixing 0-byte XLSX HTTP bug); added Bearer auth (`BLOODSHEET_TOKEN` / random hex / `--no-auth`), loopback `Host` check, `Content-Type: application/json`, 1 MB multi-read cap, security headers, dual Linux/macOS sockets + 10s timeouts, and eliminated double `workbook_json` encoding.
- `ui/index.html`, `ui.blood`, `tests/ui_js_test.mjs`: Added `safeColor()` hex allowlist, `#token=` Bearer auth, aligned `#CIRC!` → `#CYCLE!` with backend.
- `cleanup_tests.blood`, `bloodsheet_tests.blood`, `tests/integration.sh`: Added regression tests for all fixes including binary HTTP XLSX ZIP verification.

### BloodFrame (`bloodframe/`)
- `frame.blood`: Capped `fast_parse_num` exponent at `308` using `pow()` (eliminating 1.13s CPU DoS) + added `Rs.`/`INR` and `Cr`/`L`/`k` India currency parity; added Gregorian calendar & leap-year validation in `parse_date_iso` across all formats; fixed `\uXXXX` full UTF-8 decoding (`₹`) and `\u00XX` control escaping in `json_quote`.
- `ops.blood`: Replaced `|` delimiter in `op_dedupe` with length-prefixed encoding + distinct null marker (eliminating key collisions).
- `main.blood`: Rewrote `extract_workbook_cells` with scoped JSON parsing (isolating the requested sheet, fixing the double-advance bug that dropped every 2nd cell, preferring evaluated `"value"` over `"raw"`); added 20M-cell grid cap in `load_sheet`; enabled `--json` on `head`/`tail`; removed dead variables.
- `bloodframe_tests.blood`, `tests/integration.sh`, `docs/INTEGRATION.md`, `docs/PANDAS-POLARS-MAP.md`: Added regression tests and fixed inaccurate CLI docs (`city==Hyderabad`, standalone `join`).

### Unified Monorepo Root
- `README.md`, `SECURITY.md`, `BENCHMARKS.md`, `REPORT.md`, `STATUS.md`, `docs/MACOS_SETUP.md`, `.gitignore`
- `Makefile` (`check`, `test`, `embed`, `build`, `integration`, `security-test`, `demo`, `bench`, `clean`)
- `install.sh` (POSIX macOS/Linux installer with SHA-256 verification and `--from-source`)
- `.github/workflows/ci.yml` & `.github/workflows/release.yml`
- `scripts/rss_timer.c`, `scripts/bench_trio.py`, `scripts/demo.sh`, `scripts/security_edge_tests.py`

---

## 3. Next Steps (In Exact Order on Your Mac)

1. **Unzip & enter the repo:**
   ```sh
   unzip blood-trio-v0.2.0.zip -d blood-trio
   cd blood-trio
   ```
2. **Install Blood `0.0.25` + Xcode Command Line Tools (if not already installed):**
   ```sh
   xcode-select --install
   curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
   export PATH="$HOME/.blood/bin:$PATH"
   blood --version
   ```
3. **Compile & run the full verification suite:**
   ```sh
   make check          # verifies all .blood files typecheck under Blood 0.0.25
   make test           # runs Blood unit tests + BloodSheet UI JS tests
   make build          # builds & strips native macOS binaries
   make integration    # runs all 3 end-to-end integration test suites
   make security-test  # verifies auth, SSRF, traversal, DoS caps, binary XLSX API
   ```
   *(If Blood `0.0.25` reports any minor compiler diagnostic on a new edit, paste the compiler output and we can patch it immediately.)*
4. **Run the 3-tool demo & local macOS benchmark:**
   ```sh
   make demo
   make bench
   # Optional 1M-row run (compares with pandas if installed):
   python3 scripts/bench_trio.py --rows 1000000 --repeats 7
   ```
5. **Start the local web apps & CLI:**
   - Terminal 1: `cd bloodflow && ./bloodflow serve 5678` → open printed `http://127.0.0.1:5678/#token=...`
   - Terminal 2: `cd bloodsheet && ./bloodsheet serve 5679` → open printed `http://127.0.0.1:5679/#token=...`
   - Terminal 3: `cd bloodframe && ./bloodframe demo`
6. **Optional — Initialize Git & Push to GitHub (when ready):**
   ```sh
   git init && git add . && git commit -m "Blood Trio v0.2.0: security hardening, macOS support, unified monorepo"
   # Push to a repo to activate .github/workflows/ci.yml
   # Tag v0.2.0 (`git tag v0.2.0 && git push --tags`) to build Linux + macOS release tarballs & SHA256SUMS.txt
   ```
