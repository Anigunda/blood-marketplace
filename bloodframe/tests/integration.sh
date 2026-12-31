#!/bin/sh
set -e
cd "$(dirname "$0")/.."
./bloodframe demo | grep -q "Delhi"
./bloodframe schema demo/messy.csv | grep -q "quantity	int"
./bloodframe describe demo/messy.csv | grep -q "amount (float)"
./bloodframe head demo/messy.csv 3 | grep -q "order_id"
./bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount | sort amount_sum desc" | grep -q "Surat,27898"
# Streaming chunked groupby (row-local stages + groupby, no dedupe)
./bloodframe run demo/messy.csv "clean | filter amount>1000 | groupby city sum amount | sort amount_sum desc" | grep -q "Surat,27898"
./bloodframe groupby demo/messy.csv city sum amount | grep -q "Surat,27898"
./bloodframe groupby demo/messy.csv city count | grep -q "city,count"
./bloodframe filter demo/messy.csv "quantity>=3" | grep -q "order_id"
./bloodframe select demo/messy.csv city,amount | head -1 | grep -qx "city,amount"
./bloodframe clean demo/messy.csv > /tmp/bf-clean.csv
./bloodframe join /tmp/bf-clean.csv demo/regions.csv city left | grep -q "region"
./bloodframe pivot /tmp/bf-clean.csv city payment_method sum amount | grep -q "city"
./bloodframe convert demo/messy.csv /tmp/bf.json
./bloodframe head /tmp/bf.json 2 | grep -q "order_id"
./bloodframe to-sheet /tmp/bf-clean.csv /tmp/bf-sheet.csv /tmp/bf-workbook.json | grep -q "BloodSheet"
./bloodframe from-sheet /tmp/bf-workbook.json Data | head -1 | grep -q "order_id"
./bloodframe from-sheet /tmp/bf-sheet.csv | head -1 | grep -q "order_id"
./bloodframe head demo/messy.csv 2 --json | grep -q '"order_id"'
# Multi-sheet workbook isolation & formula value preference
printf '{"sheets":[{"name":"S1","cells":{"A1":{"raw":"item","value":"item"},"B1":{"raw":"total","value":"total"},"A2":{"raw":"Tea","value":"Tea"},"B2":{"raw":"=10*2","value":"20"}}},{"name":"S2","cells":{"A1":{"raw":"leak","value":"leak"}}}]}\n' > /tmp/bf-multi.json
./bloodframe from-sheet /tmp/bf-multi.json S1 > /tmp/bf-s1.csv
grep -q "Tea,20" /tmp/bf-s1.csv
if grep -q "leak" /tmp/bf-s1.csv; then echo "Sheet2 leaked into Sheet1"; exit 1; fi
# Grid OOM cap
printf '{"sheets":[{"name":"Huge","cells":{"ZZZ9999999":{"raw":"boom"}}}]}\n' > /tmp/bf-huge.json
if ./bloodframe from-sheet /tmp/bf-huge.json Huge 2>/dev/null; then echo "huge sheet grid should fail"; exit 1; fi
if ./bloodframe run demo/messy.csv "frobnicate" 2>/dev/null; then echo "unknown stage should fail"; exit 1; fi
echo "ALL BLOODFRAME INTEGRATION TESTS PASSED"
