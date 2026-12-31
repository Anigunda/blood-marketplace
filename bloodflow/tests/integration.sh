#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
BIN=./bloodflow
TOKEN="test-secret-token-123"
echo "== nodes =="
$BIN nodes | grep -q "^http"
$BIN nodes | grep -q "^vutv	needs { net }"
$BIN nodes | grep -q "^bloodframe	needs { fs }"
$BIN nodes | grep -q "^bloodsheet	needs { fs }"
$BIN nodes | grep -q "^mcp	needs { exec, net }"
echo "== validate =="
for f in templates/*.json; do $BIN validate "$f"; done
echo "== strict json validation (typo trap & invalid json) =="
printf '%s' '{"name":"bad","nodes":[' > /tmp/bf-bad.json
if $BIN validate /tmp/bf-bad.json >/dev/null 2>&1; then echo "invalid JSON should fail validate"; exit 1; fi
printf '%s' '{"name":"typo","nodes":[{"id":"a","type":"set"}],"connections":[]}' > /tmp/bf-typo.json
if $BIN validate /tmp/bf-typo.json >/dev/null 2>&1; then echo "connections typo should fail validate"; exit 1; fi
echo "== lead =="; $BIN run templates/lead-enrichment.json | grep -q '"tier":"hot"'
echo "== csv =="; $BIN run templates/api-to-csv.json | grep -q 'Meena'
echo "== cleanup =="; $BIN run templates/data-cleanup.json | grep -q 'Asha'
echo "== http (local mock server; SSRF blocked by default, allowed with opt-in) =="
python3 -c '
import http.server, threading, time
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type","application/json"); self.end_headers()
        self.wfile.write(b"{\"hello\":\"local\"}")
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", 15695), H).serve_forever()
' &
MOCK_PID=$!
trap 'kill $MOCK_PID 2>/dev/null || true' EXIT
sleep 0.3
printf '%s' '{"name":"http","nodes":[{"id":"a","type":"http","params":{"method":"GET","url":"http://127.0.0.1:15695/test"}}],"edges":[]}' > /tmp/bf-http.json
if $BIN run /tmp/bf-http.json >/dev/null 2>&1; then echo "localhost SSRF should be blocked by default"; exit 1; fi
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-http.json | grep -q '"status":200'
echo "== file path traversal blocked =="
printf '%s' '{"name":"trav","nodes":[{"id":"a","type":"file","params":{"operation":"read","path":"../../etc/passwd"}}],"edges":[]}' > /tmp/bf-trav.json
if $BIN run /tmp/bf-trav.json >/dev/null 2>&1; then echo "path traversal should fail"; exit 1; fi
echo "== shell node disabled by default =="
printf '%s' '{"name":"sh","nodes":[{"id":"a","type":"code","params":{"language":"shell","code":"echo hi"}}],"edges":[]}' > /tmp/bf-sh.json
if $BIN run /tmp/bf-sh.json >/dev/null 2>&1; then echo "shell node should be disabled by default"; exit 1; fi
BLOODFLOW_ALLOW_EXEC=1 $BIN run /tmp/bf-sh.json | grep -q '"stdout":"hi'
echo "== native bloodframe & bloodsheet nodes (no shell required, jailed to data/) =="
mkdir -p data
printf 'city,amount\nPune,100\nPune,250\nMumbai,400\n' > data/_int_bf_in.csv
printf '%s' '{"name":"bf-native","nodes":[{"id":"f","type":"bloodframe","params":{"path":"data/_int_bf_in.csv","pipeline":"groupby city sum amount | sort amount_sum desc","output":"data/_int_bf_out.csv"}},{"id":"s","type":"bloodsheet","params":{"operation":"export-xlsx","output":"data/_int_bf_out.xlsx"}}],"edges":[{"from":"f","to":"s"}]}' > /tmp/bf-native.json
$BIN run /tmp/bf-native.json | grep -q '"engine":"bloodsheet"'
test -s data/_int_bf_out.csv
test -s data/_int_bf_out.xlsx
grep -q 'Mumbai,400' data/_int_bf_out.csv
printf '%s' '{"name":"bf-json","nodes":[{"id":"f","type":"bloodframe","params":{"path":"data/_int_bf_in.csv","pipeline":"groupby city sum amount | sort amount_sum desc"}}],"edges":[]}' > /tmp/bf-json.json
$BIN run /tmp/bf-json.json | grep -q '"city":"Mumbai"'
printf '%s' '{"name":"bf-trav","nodes":[{"id":"f","type":"bloodframe","params":{"path":"../../etc/passwd","pipeline":"head 1"}}],"edges":[]}' > /tmp/bf-bftrav.json
if $BIN run /tmp/bf-bftrav.json >/dev/null 2>&1; then echo "bloodframe path traversal should fail"; exit 1; fi
rm -f data/_int_bf_in.csv data/_int_bf_out.csv data/_int_bf_out.xlsx /tmp/bf-native.json /tmp/bf-json.json /tmp/bf-bftrav.json
echo "== native vutv MQTT-TLS node (local mock TLS broker; private net blocked by default) =="
openssl req -x509 -newkey rsa:2048 -keyout /tmp/bf-vutv.key -out /tmp/bf-vutv.crt -days 1 -nodes -subj "/CN=127.0.0.1" >/dev/null 2>&1
python3 - <<'PY' &
import socket, ssl, struct, json

def mqtt_pub(topic, payload):
    t = topic.encode()
    p = payload.encode()
    body = struct.pack("!H", len(t)) + t + p
    x = len(body)
    rem = bytearray()
    while True:
        b = x % 128
        x //= 128
        if x > 0: b |= 128
        rem.append(b)
        if x == 0: break
    return bytes([0x30]) + bytes(rem) + body

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain("/tmp/bf-vutv.crt", "/tmp/bf-vutv.key")
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 16669))
srv.listen(5)
srv.settimeout(15)
for _ in range(7):
    try:
        conn, _ = srv.accept()
        with ctx.wrap_socket(conn, server_side=True) as tls:
            tls.settimeout(2)
            data = tls.recv(4096)
            if data and (data[0] >> 4) == 1:
                tls.sendall(bytes([0x20, 0x02, 0x00, 0x00]))
                more = tls.recv(4096)
                if b"gettvstate" in more:
                    tls.sendall(mqtt_pub("/remoteapp/mobile/broadcast/ui_service/state", json.dumps({"name": "YouTube", "statetype": "app"})))
                try: tls.recv(1024)
                except Exception: pass
    except Exception:
        break
srv.close()
PY
VUTV_PID=$!
sleep 0.35
printf '%s' '{"name":"tv-st","nodes":[{"id":"t","type":"vutv","params":{"host":"127.0.0.1","port":16669,"action":"status","waitMs":200}}],"edges":[]}' > /tmp/bf-vutv-st.json
if $BIN run /tmp/bf-vutv-st.json >/dev/null 2>&1; then echo "vutv private IP should be blocked by default"; kill $VUTV_PID 2>/dev/null || true; exit 1; fi
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-vutv-st.json | grep -q '"name":"YouTube"'
printf '%s' '{"name":"tv-launch","nodes":[{"id":"t","type":"vutv","params":{"host":"127.0.0.1","port":16669,"action":"launch","value":"netflix","waitMs":120}}],"edges":[]}' > /tmp/bf-vutv-ln.json
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-vutv-ln.json | grep -q 'com.netflix.ninja'
printf '%s' '{"name":"tv-vol","nodes":[{"id":"t","type":"vutv","params":{"host":"127.0.0.1","port":16669,"action":"volume","value":"24","waitMs":120}}],"edges":[]}' > /tmp/bf-vutv-vol.json
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-vutv-vol.json | grep -q '"detail":"volume=24"'
printf '%s' '{"name":"tv-on","nodes":[{"id":"t","type":"vutv","params":{"host":"127.0.0.1","port":16669,"action":"turn_on","waitMs":150}}],"edges":[]}' > /tmp/bf-vutv-on.json
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-vutv-on.json | grep -q '"already on'
printf '%s' '{"name":"tv-off","nodes":[{"id":"t","type":"vutv","params":{"host":"127.0.0.1","port":16669,"action":"turn_off","waitMs":150}}],"edges":[]}' > /tmp/bf-vutv-off.json
BLOODFLOW_ALLOW_PRIVATE_NET=1 $BIN run /tmp/bf-vutv-off.json | grep -q '"power":"turning_off"'
kill $VUTV_PID 2>/dev/null || true
rm -f /tmp/bf-vutv.key /tmp/bf-vutv.crt /tmp/bf-vutv-st.json /tmp/bf-vutv-ln.json /tmp/bf-vutv-vol.json /tmp/bf-vutv-on.json /tmp/bf-vutv-off.json
echo "== error path =="
printf '%s' '{"name":"err","nodes":[{"id":"a","type":"file","params":{"operation":"read","path":"data/does-not-exist.json"}}],"edges":[]}' > /tmp/bf-err.json
if $BIN run /tmp/bf-err.json >/dev/null 2>&1; then echo "expected failure"; exit 1; fi
echo "== server + auth =="
BLOODFLOW_TOKEN="$TOKEN" $BIN serve 15679 > /tmp/bf-server.log 2>&1 &
PID=$!
trap 'kill $PID $MOCK_PID 2>/dev/null || true' EXIT
sleep 0.5
curl -sf http://127.0.0.1:15679/api/health | grep -q '"authRequired":true'
curl -sf http://127.0.0.1:15679/ | grep -q BloodFlow
# Unauthenticated API call must return 401
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:15679/api/templates)" = "401"
# Authenticated calls must pass
curl -sf -H "Authorization: Bearer $TOKEN" http://127.0.0.1:15679/api/templates | grep -q templates
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/run -H 'Content-Type: application/json' -d @templates/data-cleanup.json | grep -q success
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/webhook/demo -H 'Content-Type: application/json' -d '{"x":1}' | grep -q success
echo "== folders & settings APIs (env vars, secret masking, allowPrivateNet) =="
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/folders -H 'Content-Type: application/json' -d '{"folders":["Home Automation","Data Pipelines"]}' | grep -q "Home Automation"
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/settings -H 'Content-Type: application/json' -d '{"allowPrivateNet":false,"hostLabel":"Pi Zero Test","env":[{"key":"TV_HOST","value":"192.0.2.10","secret":false},{"key":"MY_API_KEY","value":"supersecretvalue123","secret":true}]}' | grep -q "su••••23"
# Secret value must NOT leak in plain text via GET /api/settings
if curl -sf -H "Authorization: Bearer $TOKEN" http://127.0.0.1:15679/api/settings | grep -q "supersecretvalue123"; then echo "secret leaked in GET /api/settings"; exit 1; fi
# Env variable resolves via ${env.TV_HOST} inside workflows
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/run -H 'Content-Type: application/json' -d '{"name":"env-test","nodes":[{"id":"a","type":"set","params":{"fields":{"host":"${env.TV_HOST}"}}}],"edges":[]}' | grep -q "192.0.2.10"
echo "== 1-call saved workflow trigger + built-in /mcp endpoint =="
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/workflows/mcp-demo -H 'Content-Type: application/json' -d '{"name":"MCP Demo","folder":"Agents","description":"Greets caller","nodes":[{"id":"a","type":"set","params":{"fields":{"greeting":"hello ${name}"}}}],"edges":[]}' | grep -q '"saved":true'
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/api/workflows/mcp-demo/run -H 'Content-Type: application/json' -d '{"name":"Muse"}' | grep -q 'hello Muse'
# /mcp requires auth
test "$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:15679/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}')" = "401"
# /mcp initialize, tools/list, list_workflows, run_workflow
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' | grep -q '"name":"bloodflow"'
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_workflows","arguments":{"folder":"Agents"}}}' | grep -q 'mcp-demo'
curl -sf -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:15679/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"run_workflow","arguments":{"slug":"mcp-demo","input":{"name":"Pi"}}}}' | grep -q 'hello Pi'
# Refuses --no-auth when binding to 0.0.0.0
if $BIN serve 15680 --host 0.0.0.0 --no-auth >/dev/null 2>&1; then echo "0.0.0.0 --no-auth should be refused"; exit 1; fi
rm -f data/folders.json data/settings.json data/workflows/mcp-demo.json
kill $PID $MOCK_PID 2>/dev/null || true
trap - EXIT
rm -f /tmp/bf-bad.json /tmp/bf-typo.json /tmp/bf-http.json /tmp/bf-trav.json /tmp/bf-sh.json /tmp/bf-err.json
echo "ALL INTEGRATION TESTS PASSED"
