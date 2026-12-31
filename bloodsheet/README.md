# BloodSheet

Excel-compatible spreadsheet in [Blood](https://github.com/anomalyco/blood) — single binary, web grid UI, formula engine, CSV + XLSX export. **595 KB binary, no Node, no Docker.**

Folio exists in the Blood ecosystem; BloodSheet differentiates on Excel compatibility **plus pandas-style data cleanup built into formulas** — the messy-data work Excel pushes to Power Query, helper columns, or Python is one formula here.

## Why not regular Excel?

| Messy-data job | Excel | BloodSheet |
|---|---|---|
| Collapse spaces + fix case | `=PROPER(TRIM(SUBSTITUTE(...)))` nesting | `=TITLECASE(A2)` |
| Pull email/phone from a text blob | Flash Fill / regex add-in | `=EXTRACT(A2,"email")` |
| Indian phone to +91 | Manual formulas | `=NORMALIZEPHONE(A2)` |
| `Rs. 1,25,000`, `1.5L`, `2Cr` to number | Find/replace + VALUE | `=CURRENCY(A2)` |
| Mixed date formats to ISO | Locale luck | `=PARSEDATE(A2)` (day-first) |
| PAN / GSTIN check | Regex via VBA/LAMBDA | `=VALIDATEPAN(A2)` `=VALIDATEGST(A2)` |
| Profile a column | Pivot + COUNTBLANK combo | `=UNIQUECOUNT` `=DUPECOUNT` `=MISSING` |
| Pivot cell | PivotTable UI | `=GROUPBY(B2:B99,C2:C99,"sum","Delhi")` |
| Outlier flag | Quartile helper cells | `=OUTLIER(C2,C2:C99)` (1.5×IQR) |
| Regex replace | Newer Excel only | `=REGEXREPLACE(A2,"[0-9]+","#")` |

> Blood pinned **0.0.25**, early pre-alpha. Experiment, not production.

## Run

```sh
export PATH="$HOME/.blood/bin:$PATH"   # Blood 0.0.25 + clang 16+ (or Xcode CLT on macOS)
blood build --release --opt 3 --lto full bloodsheet.main -o bloodsheet
strip bloodsheet
./bloodsheet serve 5679               # prints http://127.0.0.1:5679/#token=<hex>
# or set BLOODSHEET_TOKEN=my-secret; use --no-auth only on isolated local setups
./bloodsheet demo
./bloodsheet eval budget.csv
./bloodsheet export-xlsx budget.csv budget.xlsx
```

## Security & Correctness Fixes (v0.2.0)

- **API Authentication & Headers:** `serve` requires `Authorization: Bearer <token>` on `/api/workbook`, `/api/eval`, `/api/export.csv`, and `/api/export.xlsx` (`BLOODSHEET_TOKEN` or a random 128-bit hex token printed at startup). CORS wildcard is removed, `Host` header is restricted to loopback, `POST` routes require `Content-Type: application/json`, payloads are capped at 1 MB (`413`), and CSP/security headers are set.
- **Binary-Safe `GET /api/export.xlsx`:** Streams raw ZIP bytes directly over HTTP (no longer corrupts to 0 bytes via UTF-8 decoding).
- **XLSX Cell Typing & Escaping:** Explicit `Value.Num`/`Bool`/`Err`/`Text` serialization (preserving booleans and `+91...` phone strings), escaping `&apos;` and stripping illegal XML 1.0 control characters.
- **Parser & Regex Safety:** Depth limit (128) on JSON and formula parsers (preventing stack overflow), fixed `REGEXMATCH` unquantified literal matching + 50,000-step ReDoS budget, fixed `FORMATINR` rounding carry (`99.999 -> 100`), fixed `AVERAGEIF`/`GROUPBY` non-numeric counts, O(n) `Set`-backed `UNIQUECOUNT`/`DUPECOUNT`.
- **UI Hardening:** Hex color validation (`safeColor`) before writing `style.fill`/`style.color`, `#token=` capture into `sessionStorage`, and `#CYCLE!` parity with the backend.
- **macOS & Linux Socket Portability:** Dual Linux/Darwin `sockaddr_in` and `setsockopt` with 10s read/write timeouts.

## Features

- Grid UI: 26×50 editable cells, formula bar, formatting toolbar (bold/italic/fill/align/number format), sheet tabs, bar chart from selection, CSV import/export, save/load
- Formulas: `SUM AVERAGE MIN MAX COUNT IF VLOOKUP INDEX MATCH CONCAT ROUND ABS`, refs `$A$1`, ranges, sheet prefixes `Data!A1`, operators, comparisons, concat, cycle detection, Excel error values
- **Cleanup formulas** (`cleanup.blood`, mirrored in UI JS): `TRIMALL/CLEANSPACES TITLECASE/PROPER UPPER LOWER SLUGIFY STRIPHTML WORDCOUNT`, `EXTRACT(x,"email|phone|number|letters|digits")` + `EXTRACTEMAIL` etc., `SPLIT/SPLITCOUNT REPLACEALL REGEXREPLACE/REGEXMATCH/REGEXEXTRACT` (subset regex with 50k-step budget), `NORMALIZEPHONE` (+91), `CURRENCY` (₹/Rs/commas/`(neg)`/L/lakh/Cr/k), `FORMATINR` (Indian grouping), `PARSEDATE` (day-first, month names → ISO) + `YEAR/MONTH/DAY`, `ISVALID(x,"email|phone|date|pan|gst|number|url")` + `VALIDATEPAN/VALIDATEGST` (GSTIN structure; checksum not verified), `TYPEOF`, `FILLBLANK/COALESCE`, `FILLDOWN(range,pos)`, `UNIQUECOUNT/DUPECOUNT/ISDUPE/MISSING/COUNTA`, `SUMIF/COUNTIF/AVERAGEIF` (comparison + `*wildcard*` criteria), `GROUPBY/PIVOT(keys,values,"sum|count|avg|min|max",key)`, `RANK OUTLIER` (Tukey IQR), `MEDIAN STDEV PERCENTILE`
- **Data cleanup panel** in UI: one-click Trim / Title / @ Email / +91 / Fill ↓ / Dedupe rows on the selection (undoable, formula cells skipped) + `fx?` formula help (click to insert)
- Demo: `demo/messy.csv` → `./bloodsheet eval demo/clean-demo.csv` (cleaned columns + profile/pivot summary)
- Multiple sheets, CSV import/export (formulas preserved), XLSX export (stored-zip OOXML writer in pure Blood, formulas + cached values, binary-safe via CLI and HTTP API)
- Low-memory CLI eval: row-local formula sheets stream in 64KB chunks (never stored); other sheets dense-import at 8 bytes/cell over the retained input and export in row chunks
- API: `GET /api/health` (public), `GET/POST /api/workbook`, `POST /api/eval`, `GET /api/export.csv`, `GET /api/export.xlsx` (Bearer-authenticated)
- CLI: `serve [port] [--no-auth]` / `demo` / `eval <csv-file>` / `export-xlsx <csv-file> <out.xlsx>`

## Tests

```sh
blood check
blood test                 # unit tests (cleanup, eval cache, dense/streaming CSV, JSON/formula depth, XLSX types)
sh tests/integration.sh    # CLI + XLSX zip validation + Bearer auth + server API
node tests/ui_js_test.mjs  # UI formula engine, source + minified embedded copy
python3 scripts/bench.py ./bloodsheet 5
```

## Architecture

`lib.blood` model (sparse map + dense packed import block) · `formula.blood` depth-bounded parser/evaluator (packed-u64 memo keys, generation-reset caches, streamed-row source) · `cleanup.blood` data-cleanup functions · `csv.blood` span scanner + stream plan/eval · `xlsx.blood` OOXML+CRC32+zip writer · `json.blood` depth-bounded strict JSON · `main.blood` CLI (chunked file streaming) + cross-platform Linux/macOS TCP server · `ui/index.html` embedded via `ui.blood` (`python3 scripts/embed.py` to regenerate)

## Speed / memory

See root `BENCHMARKS.md` for independent 100k/1M-row reproduction numbers (`rss_timer` / `wait4`). Key properties:
- **Streaming CLI eval** handles 1M row-local formula rows in ~10.4 MB peak RSS (files never loaded whole into RAM).
- **Dense fallback** handles cross-row formulas/aggregates at ~8 bytes/cell + input text.
- **Web UI grid** is fixed 26×50 (large sheets are a CLI path).

## Limitations

- XLSX import not yet (export only); formatting in UI is client-side, not persisted in XLSX yet; XLSX zip entries are stored (uncompressed) and built whole in memory
- UI grid fixed 26×50 (import truncates); large sheets are CLI-only
- Streaming eval reads the file twice (plan + eval) and only for row-local formulas; a single row over 16 MB or cross-row formulas use dense fallback
- Single-threaded loopback server with single Bearer token (no multi-user RBAC)

MIT. Not affiliated with Microsoft or Anomaly.
