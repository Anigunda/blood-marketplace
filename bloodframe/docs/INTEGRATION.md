# BloodFrame ⇄ BloodSheet integration

BloodFrame is the pipeline/CLI side; BloodSheet is the spreadsheet side
(a workbook you open, look at, and edit by hand). They meet at two commands
and one file format:

- `bloodframe to-sheet` — push a CSV (usually a pipeline result) into a workbook.
- `bloodframe from-sheet` — pull a workbook back out as CSV for the next pipeline.
- **CSV is the interchange format.** No proprietary lock-in in either direction:
  anything that reads CSV can sit on either side of the bridge.

```sh
# CSV -> workbook (workbook.json names the target; omit it for the default)
bloodframe to-sheet in.csv out.csv workbook.json

# workbook -> CSV
bloodframe from-sheet workbook.json Data > out.csv
```

## `to-sheet`

```sh
bloodframe to-sheet in.csv out.csv [workbook.json]
```

| Argument | Meaning |
|---|---|
| `in.csv` | Source CSV. Typically the output of a pipeline, redirected to a file first (see below). |
| `out.csv` | The sheet-ready CSV written alongside the workbook: the exact rows/columns that were loaded, so you can diff or re-import them. |
| `workbook.json` | Optional. If provided, writes a BloodSheet workbook JSON (sheet `Data`). If omitted, only `out.csv` is written. |

Typical flow — clean and aggregate in BloodFrame, present in BloodSheet:

```sh
bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount | sort amount_sum desc" > revenue-by-city.csv
bloodframe to-sheet revenue-by-city.csv revenue-by-city.sheet.csv workbook.json
```

What crosses the bridge:

- Header row becomes the sheet's column headers.
- Numbers stay numbers (amounts cleaned by `clean` arrive as plain numbers,
  not `"₹2,499.00"` text), dates stay ISO dates, text stays text — so sorting,
  totalling and charting in BloodSheet behave without re-parsing.
- Column order and row order are preserved exactly as in `in.csv`. If you
  want it sorted in the sheet, sort in the pipeline (`sort amount_sum desc`)
  before `to-sheet`; the sheet shows what you sent.

## `from-sheet`

```sh
bloodframe from-sheet workbook.json Data > out.csv
```

Writes the workbook's current contents to `out.csv`, ready for the next
pipeline stage:

```sh
bloodframe from-sheet workbook.json Data > edited.csv
bloodframe run edited.csv "filter amount_sum>10000 | sort amount_sum desc"
```

This is the round-trip for human edits: fix a city spelling, adjust an
amount, delete a junk row in BloodSheet, then pull it back and let
BloodFrame re-aggregate. Edits made in the sheet are plain values in the
CSV — when BloodSheet saves `"value"` alongside `"raw"`, `from-sheet` prefers
the evaluated `"value"` and falls back to `"raw"` when `"value"` is absent.

## CSV interchange rules

- **Encoding:** UTF-8. The `₹` sign and Indian names survive the round-trip.
- **Header:** first row is always the header. Column names are stable across
  the bridge (`city`, `amount_sum`, …), so pipelines written against the CSV
  keep working after a sheet round-trip.
- **Quoting:** standard CSV quoting. Values containing commas (an un-cleaned
  `"₹2,499.00"`, a name like `"Sharma, Ananya"`) are quoted on write and
  unquoted on read — no manual escaping anywhere.
- **Missing values:** empty cell in the sheet ⇄ empty field in the CSV.
  Decide what they mean in the pipeline (`fillna` / `dropna`), not in the
  sheet, so the rule is written down in the command you ran.
- **Types:** inferred on read (`schema` shows the inference). If a column
  must be a specific type after a round-trip, pin it with
  `clean` in the pipeline rather than formatting cells
  by hand.

## Snapshot note

`to-sheet` and `from-sheet` are **snapshots, not a live link.**

- `to-sheet` copies the CSV as it is at that moment into the workbook.
  Re-running the pipeline later does **not** update the sheet until you run
  `to-sheet` again.
- `from-sheet` copies the workbook as it is at that moment into the CSV.
  Later edits in BloodSheet do **not** appear in `out.csv` until you run
  `from-sheet` again.
- There is no background sync, watcher, or two-way merge. If both sides
  changed since the last transfer, the side you transfer **from** wins and
  overwrites the other. Pick one direction per round-trip:
  pipeline → sheet for presentation, sheet → pipeline after manual edits,
  never both against the same files at once.

That explicitness is deliberate: the command you ran is the record of which
copy was authoritative and when, the same way redirecting pipeline output
to a file is. If you want a refreshed sheet, re-run the two commands:

```sh
bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount | sort amount_sum desc" > revenue-by-city.csv
bloodframe to-sheet revenue-by-city.csv revenue-by-city.sheet.csv workbook.json
```

## Worked round-trip

```sh
# 1. Start from the messy demo data, clean + dedupe, join regions (standalone join command), then aggregate.
bloodframe run demo/messy.csv "clean | dedupe" > cleaned.csv
bloodframe join cleaned.csv demo/regions.csv city left > joined.csv
bloodframe run joined.csv "groupby region sum amount | sort amount_sum desc" > revenue-by-region.csv

# 2. Hand it to BloodSheet for a human look / presentation.
bloodframe to-sheet revenue-by-region.csv revenue-by-region.sheet.csv workbook.json

# 3. ... edits happen in BloodSheet ...

# 4. Pull the edited workbook back and keep analysing.
bloodframe from-sheet workbook.json Data > revenue-by-region.edited.csv
bloodframe describe revenue-by-region.edited.csv
```

See [PANDAS-POLARS-MAP.md](PANDAS-POLARS-MAP.md) for the full verb list.
