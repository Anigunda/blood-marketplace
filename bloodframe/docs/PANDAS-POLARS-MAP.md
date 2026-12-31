# Pandas / Polars → BloodFrame CLI

BloodFrame is the shell-first version of the dataframe verbs you already know.
One command per verb, CSV in, CSV out, pipe stages with `run` when you want a
whole pipeline in one line. No imports, no notebook, no index to reset.

```sh
bloodframe run demo/messy.csv "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"
```

Conventions used below:

- `file.csv` is any CSV. Every command reads it and writes CSV to stdout, so
  output redirects and pipes like any Unix tool: `bloodframe clean file.csv > clean.csv`
- Column names are used as-is: `city`, `amount`, `order_date`.
- Aggregated columns are named `<column>_<agg>`: `groupby city sum amount`
  produces `city,amount_sum`.
- `run` stages are separated by `|` and applied left to right, exactly like a
  pandas method chain or a Polars lazy pipeline.

## The map

| Task | pandas | Polars | BloodFrame |
|---|---|---|---|
| Preview rows | `df.head(10)` | `df.head(10)` | `bloodframe head file.csv` |
| Column names + types | `df.dtypes` / `df.info()` | `df.schema` | `bloodframe schema file.csv` |
| Summary stats | `df.describe()` | `df.describe()` | `bloodframe describe file.csv` |
| Pick columns | `df[["city", "amount"]]` | `df.select("city", "amount")` | `bloodframe select file.csv city,amount` |
| Filter rows | `df[df.amount > 100]` | `df.filter(pl.col("amount") > 100)` | `bloodframe filter file.csv "amount>100"` |
| Sort | `df.sort_values("amount", ascending=False)` | `df.sort("amount", descending=True)` | `bloodframe sort file.csv amount desc` |
| Group + aggregate | `df.groupby("city")["amount"].sum()` | `df.group_by("city").agg(pl.col("amount").sum())` | `bloodframe groupby file.csv city sum amount` |
| Join / merge | `df.merge(regions, on="city")` | `df.join(regions, on="city")` | `bloodframe join file.csv demo/regions.csv city` |
| Pivot | `df.pivot_table(index="city", columns="payment_method", values="amount", aggfunc="sum")` | `df.pivot(on="payment_method", index="city", values="amount", aggregate_function="sum")` | `bloodframe pivot file.csv city payment_method sum amount` |
| Drop duplicates | `df.drop_duplicates()` | `df.unique()` | `bloodframe dedupe file.csv` |
| Fill missing | `df.fillna(0)` | `df.fill_null(0)` | `bloodframe fillna file.csv amount 0` |
| Drop missing | `df.dropna()` | `df.drop_nulls()` | `bloodframe dropna file.csv` |
| Clean messy text | `df.assign(city=df.city.str.strip().str.title())` (+ currency/date parsing by hand) | `df.with_columns(pl.col("city").str.strip_chars().str.to_titlecase())` (+ more) | `bloodframe clean file.csv` |
| Cast a column | `df.astype({"amount": float})` | `df.with_columns(pl.col("amount").cast(pl.Float64))` | `bloodframe clean file.csv amount` (money/date/phone normalise) + `convert in.csv out.json` for format |
| Chain everything | method chain | lazy pipeline `.collect()` | `bloodframe run file.csv "stage \| stage \| stage"` |
| Try it with sample data | — | — | `bloodframe demo` |

## Worked example: revenue by city

The same question in all three dialects, on the messy demo data
(`demo/messy.csv`: stray spaces, `MUMBAI` vs `Mumbai`, `"₹2,499.00"` amounts,
three date formats, a duplicate row, missing phones).

**pandas** — cleaning is your problem before the verb even starts:

```python
import pandas as pd

df = pd.read_csv("demo/messy.csv")
df["city"] = df["city"].str.strip().str.title()
df["amount"] = (
    df["amount"].astype(str)
    .str.replace("₹", "", regex=False)
    .str.replace(",", "", regex=False)
    .astype(float)
)
out = (
    df.drop_duplicates()
      .query("amount > 100")
      .groupby("city", as_index=False)["amount"].sum()
      .rename(columns={"amount": "amount_sum"})
      .sort_values("amount_sum", ascending=False)
)
```

**Polars** — closer, still hand-rolled cleaning:

```python
import polars as pl

out = (
    pl.scan_csv("demo/messy.csv")
      .unique()
      .with_columns(
          pl.col("city").str.strip_chars().str.to_titlecase(),
          pl.col("amount").str.replace_all("[₹,]", "").cast(pl.Float64),
      )
      .filter(pl.col("amount") > 100)
      .group_by("city")
      .agg(pl.col("amount").sum().alias("amount_sum"))
      .sort("amount_sum", descending=True)
      .collect()
)
```

**BloodFrame** — `clean` is a verb, not a preamble:

```sh
bloodframe run demo/messy.csv "clean | dedupe | filter amount>100 | groupby city sum amount | sort amount_sum desc"
```

## Verb notes

### `head`, `schema`, `describe`
The three "what am I looking at?" commands. `schema` infers a type per column
(string / number / date) after looking at the values, so `"₹2,499.00"` reports
as money-ish numeric rather than plain text. `describe` gives count, missing,
min/max/mean for numeric columns and top values for text columns — the
`df.describe(include="all")` you wish was the default.

### `select`, `filter`, `sort`
`filter` takes a compact predicate: `amount>100`, `city==Hyderabad`,
`quantity>=2` (also `!=`, `~=` contains, `^=` startswith). Quote it so the shell does not eat `>` as redirection.
`sort <column> desc` (or `asc`); sorting by an aggregated column
(`amount_sum`) is the usual groupby follow-up.

### `groupby <key> <agg> <column>`
Aggregations: `sum`, `mean`, `count`, `min`, `max`. Output column is
`<column>_<agg>`. This is `groupby(...).agg(...)` with the common case —
one key, one aggregation — as the whole syntax.

### `join <left.csv> <right.csv> <key> [left|inner]`
Standalone join command on a shared key column (not a `run` stage), e.g. attaching a region to every order:

```sh
bloodframe clean demo/messy.csv > cleaned.csv
bloodframe join cleaned.csv demo/regions.csv city left > joined.csv
bloodframe run joined.csv "groupby region sum amount | sort amount_sum desc"
```

Clean first: ` hyderabad ` and `HYDERABAD` will not match `Hyderabad` in
`demo/regions.csv` until `clean` normalises them. Same gotcha as a pandas
merge on un-cleaned keys, just cheaper to fix.

### `pivot <index> <columns> <agg> <values>`
`pivot city payment_method sum amount` gives one row per city, one column per
payment method, cells summed. The `pivot_table` / `pivot` equivalent.

### `dedupe`, `fillna`, `dropna`
`dedupe` drops exact duplicate rows (the demo file contains one on purpose).
`fillna <column> <value>` fills missing cells in one column;
`dropna` drops rows with any missing value. Order matters: `fillna` before
`groupby` if missing amounts should count as 0, `dropna` if they should not
count at all.

### `clean`
The opinionated one, and the reason BloodFrame exists. In one pass it:
trims stray whitespace, normalises city/name casing (`MUMBAI`, ` hyderabad `
→ `Mumbai`, `Hyderabad`), strips `₹` and thousands commas from amounts into
plain numbers, unifies mixed date formats (`01/12/2026`, `Dec 2 2026`,
`2026/12/03`) to ISO dates, and normalises Indian phone variants
(`+91 98765 43210`, `09876543211`, `919876543214`) to one form.
In pandas/Polars this is 10–20 lines you rewrite per file; here it is a stage
you put first in the pipeline.

### `convert <in> <out.csv|out.json>` + `clean [col]`
Format conversion is `convert in.csv out.json`. Casting/normalising is
`clean` (all columns or one): money to plain numbers, dates to ISO,
phones to +91, names/cities title-case. The `astype` / `cast`
equivalent.

### `run`
Stages joined by `|`, applied left to right, one process, one read of the
file. Stage syntax drops the filename (it is given once, up front):

```sh
bloodframe run demo/messy.csv "clean | filter amount>100 | groupby city sum amount | sort amount_sum desc"
#        ^^^^^^^^^^^^ file      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ pipeline
```

### `to-sheet` / `from-sheet`
Not a pandas/Polars concept — this is the BloodSheet bridge. See
[INTEGRATION.md](INTEGRATION.md).

## When to still reach for pandas/Polars

BloodFrame covers the daily 90%: inspect, clean, filter, aggregate, join,
pivot, export. Reach for pandas/Polars when you need window functions,
rolling/resampling time series, statistical modelling, plotting, or
multi-gigabyte out-of-core work. The CSV BloodFrame writes is the hand-off:
`bloodframe clean messy.csv > clean.csv`, then `pd.read_csv("clean.csv")`
starts from data that is already sane.

## Benchmark

`scripts/bench.py` runs the revenue-by-city pipeline over a generated
100k-row CSV in BloodFrame, stdlib `csv`, pandas and Polars (the last two
only if installed) and prints a timing table with a correctness check:

```sh
python3 scripts/bench.py
```
