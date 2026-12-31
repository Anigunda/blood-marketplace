#!/usr/bin/env sh
# Universal minimal installer for Raspberry Pi (ARM64) and Hosted Linux VMs (x86_64 / ARM64).
# Installs BloodFlow + BloodFrame + BloodSheet (~2 MB total) under /opt/bloodflow as a systemd service.
set -eu

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="/opt/bloodflow"
ENV_FILE="/etc/bloodflow.env"
SERVICE_FILE="/etc/systemd/system/bloodflow.service"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run with sudo: sudo sh deploy/install-linux.sh" >&2
  exit 1
fi

for bin in bloodflow/bloodflow bloodframe/bloodframe bloodsheet/bloodsheet; do
  if [ ! -x "$REPO_ROOT/$bin" ]; then
    echo "Missing native binary $REPO_ROOT/$bin" >&2
    echo "Build first on this Linux machine (or cross-compile): make build" >&2
    exit 1
  fi
done

# Create unprivileged service user if needed
if ! id -u bloodflow >/dev/null 2>&1; then
  useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin bloodflow
fi

mkdir -p "$INSTALL_DIR/data/workflows"
cp "$REPO_ROOT/bloodflow/bloodflow" "$INSTALL_DIR/bloodflow"
cp "$REPO_ROOT/bloodframe/bloodframe" "$INSTALL_DIR/bloodframe"
cp "$REPO_ROOT/bloodsheet/bloodsheet" "$INSTALL_DIR/bloodsheet"
chmod 755 "$INSTALL_DIR/bloodflow" "$INSTALL_DIR/bloodframe" "$INSTALL_DIR/bloodsheet"

# Generate strong 32-byte token once (never overwrites existing /etc/bloodflow.env)
if [ ! -f "$ENV_FILE" ]; then
  TOKEN="$(openssl rand -hex 24)"
  umask 077
  cat > "$ENV_FILE" <<EOF
# BloodFlow runtime configuration (0600 — keep secret!)
BLOODFLOW_HOST=0.0.0.0
BLOODFLOW_TOKEN=$TOKEN
BLOODFLOW_DATA_DIR=$INSTALL_DIR/data
BLOODFRAME_BIN=$INSTALL_DIR/bloodframe
BLOODSHEET_BIN=$INSTALL_DIR/bloodsheet
# Uncomment on a hosted VPS with a custom domain behind Caddy/Nginx:
# BLOODFLOW_ALLOWED_HOSTS=flow.yourdomain.com
# Uncomment to allow LAN/local HTTP & smart-home requests from env (or toggle in UI Settings):
BLOODFLOW_ALLOW_PRIVATE_NET=1
EOF
  chmod 600 "$ENV_FILE"
  chown root:bloodflow "$ENV_FILE"
  chmod 640 "$ENV_FILE"
fi

chown -R bloodflow:bloodflow "$INSTALL_DIR"
chmod 700 "$INSTALL_DIR/data"

cp "$REPO_ROOT/deploy/bloodflow.service" "$SERVICE_FILE"
systemctl daemon-reload
systemctl enable --now bloodflow.service

TOKEN_VAL="$(grep '^BLOODFLOW_TOKEN=' "$ENV_FILE" | cut -d= -f2-)"
LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -z "$LAN_IP" ] && LAN_IP="127.0.0.1"

echo ""
echo "BloodFlow installed and running!"
echo "  UI (LAN):      http://$LAN_IP:5678/#token=$TOKEN_VAL"
echo "  MCP endpoint:  POST http://$LAN_IP:5678/mcp"
echo "  Auth header:   Authorization: Bearer $TOKEN_VAL"
echo "  Logs:          journalctl -u bloodflow -f"
echo ""
echo "Cron example (trigger any saved workflow):"
echo "  0 20 * * * curl -sf -X POST http://127.0.0.1:5678/api/workflows/daily-digest/run -H 'Authorization: Bearer $TOKEN_VAL'"
