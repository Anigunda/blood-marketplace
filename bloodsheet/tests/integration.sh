#!/bin/sh
set -e
cd "$(dirname "$0")/.."
./bloodsheet demo | grep -q "Subtotal,4099"
printf 'Item,Qty,Price,Total\nCoffee,2,250,=B2*C2\n' > /tmp/bs.csv
./bloodsheet eval /tmp/bs.csv | grep -q "Coffee,2,250,500"
./bloodsheet export-xlsx /tmp/bs.csv /tmp/bs.xlsx
python3 -c "import zipfile; z=zipfile.ZipFile('/tmp/bs.xlsx'); assert 'xl/workbook.xml' in z.namelist(); assert b'<f>B2*C2</f><v>500</v>' in z.read('xl/worksheets/sheet1.xml')"
BLOODSHEET_TOKEN="test-bs-token" ./bloodsheet serve 15681 > /tmp/bs.log 2>&1 &
PID=$!
trap 'kill $PID 2>/dev/null || true' EXIT
sleep 1
curl -s http://127.0.0.1:15681/api/health | grep -q BloodSheet
curl -s http://127.0.0.1:15681/ | grep -qi bloodsheet
# Unauthenticated API requests must be rejected with 401.
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:15681/api/workbook)" = "401"
test "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:15681/api/eval -H 'Content-Type: application/json' -d '{"sheet":"Budget","formula":"=1+1"}')" = "401"
# Non-JSON POST must be rejected with 415; malformed JSON with 400.
test "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:15681/api/eval -H 'Authorization: Bearer test-bs-token' -H 'Content-Type: text/plain' -d '{"sheet":"Budget","formula":"=1+1"}')" = "415"
test "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:15681/api/eval -H 'Authorization: Bearer test-bs-token' -H 'Content-Type: application/json' -d '{bad')" = "400"
# Authenticated API routes.
curl -s -H 'Authorization: Bearer test-bs-token' http://127.0.0.1:15681/api/workbook | grep -q Budget
curl -s -X POST http://127.0.0.1:15681/api/eval -H 'Authorization: Bearer test-bs-token' -H 'Content-Type: application/json' -d '{"sheet":"Budget","formula":"=SUM(D2:D4)"}' | grep -q 4099
curl -s -H 'Authorization: Bearer test-bs-token' http://127.0.0.1:15681/api/export.csv | grep -q Subtotal
# Binary-safe XLSX over HTTP API (previously returned 0 bytes).
curl -s -H 'Authorization: Bearer test-bs-token' http://127.0.0.1:15681/api/export.xlsx -o /tmp/bs-api.xlsx
python3 -c "import zipfile; z=zipfile.ZipFile('/tmp/bs-api.xlsx'); assert 'xl/workbook.xml' in z.namelist(); assert b'Budget' in z.read('xl/workbook.xml')"
./bloodsheet eval demo/clean-demo.csv > /tmp/bs-clean.csv
grep -q "Aarav Mehta,aarav@example.com,+919876543210,125000,2026-12-29,TRUE" /tmp/bs-clean.csv
grep -q "Priya Sharma,priya@test.in,+919811122222,150000,2027-01-05,TRUE" /tmp/bs-clean.csv
grep -q "bad date,FALSE" /tmp/bs-clean.csv
grep -q "unique_names,4,missing_names,1" /tmp/bs-clean.csv
grep -q "2,01,97,500" /tmp/bs-clean.csv
curl -s http://127.0.0.1:15681/ | grep -q "Data cleanup"
curl -s -X POST http://127.0.0.1:15681/api/eval -H 'Authorization: Bearer test-bs-token' -H 'Content-Type: application/json' -d '{"sheet":"Budget","formula":"=TITLECASE(\"aarav MEHTA\")"}' | grep -q "Aarav Mehta"
# Streaming row-local eval: quoted multiline + trailing empty rows/cols.
printf 'name,qty,price,total\n"a,b",2,10,=B2*C2\npen,3,5,=SUM(B3:C3)\n,,\n' > /tmp/bs-stream.csv
./bloodsheet eval /tmp/bs-stream.csv > /tmp/bs-stream.out
printf 'name,qty,price,total\n"a,b",2,10,20\npen,3,5,8\n' | cmp - /tmp/bs-stream.out
# Dense fallback: cross-row chain + whole-column aggregate.
printf '1,=A1\n1,=B1+A2\n1,=B2+A3\n=SUM(A1:A3),=SUM(B1:B3)\n' > /tmp/bs-dense.csv
./bloodsheet eval /tmp/bs-dense.csv > /tmp/bs-dense.out
printf '1,1\n1,2\n1,3\n3,6\n' | cmp - /tmp/bs-dense.out
# XLSX export reads dense storage (quoted + formula cells).
./bloodsheet export-xlsx /tmp/bs-stream.csv /tmp/bs-stream.xlsx
python3 -c "import zipfile; x=zipfile.ZipFile('/tmp/bs-stream.xlsx').read('xl/worksheets/sheet1.xml'); assert b'a,b' in x and b'<f>B2*C2</f><v>20</v>' in x"
echo "ALL BLOODSHEET INTEGRATION TESTS PASSED"
