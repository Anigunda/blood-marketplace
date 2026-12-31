#!/usr/bin/env sh
# 1-command zero-sudo LaunchAgent installer for Mac Mini / macOS.
# Installs BloodFlow + BloodFrame + BloodSheet into ~/.bloodflow and auto-starts on login.
set -eu

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOME_DIR="$HOME/.bloodflow"
PLIST="$HOME/Library/LaunchAgents/local.bloodflow.plist"
ENV_FILE="$HOME_DIR/env"

for bin in bloodflow/bloodflow bloodframe/bloodframe bloodsheet/bloodsheet; do
  if [ ! -x "$REPO_ROOT/$bin" ]; then
    echo "Missing binary $REPO_ROOT/$bin — run 'make build' first." >&2
    exit 1
  fi
done

mkdir -p "$HOME_DIR/bin" "$HOME_DIR/data/workflows" "$HOME/Library/LaunchAgents"
cp "$REPO_ROOT/bloodflow/bloodflow" "$HOME_DIR/bin/bloodflow"
cp "$REPO_ROOT/bloodframe/bloodframe" "$HOME_DIR/bin/bloodframe"
cp "$REPO_ROOT/bloodsheet/bloodsheet" "$HOME_DIR/bin/bloodsheet"
chmod 755 "$HOME_DIR/bin/bloodflow" "$HOME_DIR/bin/bloodframe" "$HOME_DIR/bin/bloodsheet"
chmod 700 "$HOME_DIR/data"

if [ ! -f "$ENV_FILE" ]; then
  TOKEN="$(openssl rand -hex 24)"
  umask 077
  cat > "$ENV_FILE" <<EOF
BLOODFLOW_HOST=0.0.0.0
BLOODFLOW_TOKEN=$TOKEN
BLOODFLOW_DATA_DIR=$HOME_DIR/data
BLOODFRAME_BIN=$HOME_DIR/bin/bloodframe
BLOODSHEET_BIN=$HOME_DIR/bin/bloodsheet
BLOODFLOW_ALLOW_PRIVATE_NET=1
EOF
  chmod 600 "$ENV_FILE"
fi

TOKEN_VAL="$(grep '^BLOODFLOW_TOKEN=' "$ENV_FILE" | cut -d= -f2-)"

cat > "$HOME_DIR/run.sh" <<EOF
#!/bin/sh
set -a
. "$ENV_FILE"
set +a
cd "$HOME_DIR"
exec "$HOME_DIR/bin/bloodflow" serve 5678 --host "\${BLOODFLOW_HOST:-0.0.0.0}"
EOF
chmod 700 "$HOME_DIR/run.sh"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>local.bloodflow</string>
  <key>ProgramArguments</key>
  <array>
    <string>$HOME_DIR/run.sh</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$HOME_DIR/bloodflow.log</string>
  <key>StandardErrorPath</key>
  <string>$HOME_DIR/bloodflow.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load -w "$PLIST"

LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo 127.0.0.1)"
echo ""
echo "BloodFlow LaunchAgent installed and running!"
echo "  UI (Local):    http://127.0.0.1:5678/#token=$TOKEN_VAL"
echo "  UI (LAN):      http://$LAN_IP:5678/#token=$TOKEN_VAL"
echo "  MCP endpoint:  POST http://$LAN_IP:5678/mcp"
echo "  Auth header:   Authorization: Bearer $TOKEN_VAL"
echo "  Logs:          tail -f $HOME_DIR/bloodflow.log"
echo "  Stop:          launchctl unload $PLIST"
