#!/bin/sh
# End-to-end showcase connecting BloodFrame -> BloodSheet -> BloodFlow locally.
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
BF="$ROOT/bloodframe/bloodframe"
BS="$ROOT/bloodsheet/bloodsheet"
FL="$ROOT/bloodflow/bloodflow"

for bin in "$BF" "$BS" "$FL"; do
    if [ ! -x "$bin" ]; then
        echo "Missing binary: $bin — run 'make build' first." >&2
        exit 1
    fi
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "=== 1. BloodFrame: clean, dedupe & aggregate messy Indian sales CSV ==="
"$BF" run "$ROOT/bloodframe/demo/messy.csv" \
    "clean | dedupe | groupby city sum amount | sort amount_sum desc" \
    | tee "$TMP/revenue_by_city.csv"

echo ""
echo "=== 2. BloodFrame -> BloodSheet bridge: write CSV + workbook JSON ==="
"$BF" to-sheet "$TMP/revenue_by_city.csv" "$TMP/sheet.csv" "$TMP/workbook.json"

echo ""
echo "=== 3. BloodSheet: evaluate cleanup formulas & export XLSX ==="
"$BS" eval "$ROOT/bloodsheet/demo/clean-demo.csv" | head -n 6
"$BS" export-xlsx "$ROOT/bloodsheet/demo/clean-demo.csv" "$TMP/clean-demo.xlsx"
ls -lh "$TMP/clean-demo.xlsx"

echo ""
echo "=== 4. BloodFlow: strictly validate & run embedded lead-enrichment workflow ==="
"$FL" validate "$ROOT/bloodflow/templates/lead-enrichment.json"
"$FL" run "$ROOT/bloodflow/templates/lead-enrichment.json" | head -c 300
echo ""
echo ""
echo "DEMO COMPLETE — start web UIs with:"
echo "  ./bloodflow/bloodflow serve 5678"
echo "  ./bloodsheet/bloodsheet serve 5679"
