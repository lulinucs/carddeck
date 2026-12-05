#!/usr/bin/env bash
# CardDeck Device Manager for Linux (loopback-only local administration)
# Usage:
#   ./companion/linux/devices.sh list
#   ./companion/linux/devices.sh pair [--allow-remote] [--name "Meu Celular"] [--profile pocket|studio]
#   ./companion/linux/devices.sh allow-remote <device_id>
#   ./companion/linux/devices.sh deny-remote <device_id>
#   ./companion/linux/devices.sh revoke <device_id>

set -euo pipefail

HTTP_PORT="${CARDDECK_HTTP_PORT:-47321}"
BASE_URL="http://127.0.0.1:${HTTP_PORT}"
ACTION="${1:-list}"
shift || true

py_cmd() {
  if [[ -x "/usr/bin/python3" ]]; then
    echo "/usr/bin/python3"
  else
    command -v python3
  fi
}

PY="$(py_cmd)"

case "${ACTION}" in
  list)
    "${PY}" - "${BASE_URL}" <<'PYEOF'
import json, sys, urllib.request
base = sys.argv[1]
with urllib.request.urlopen(base + "/api/devices", timeout=5) as r:
    data = json.loads(r.read().decode("utf-8"))
devs = data.get("devices", [])
if not devs:
    print("No paired devices yet.")
    sys.exit(0)
fmt = "{:<18} {:<24} {:<8} {:<7} {:<8} {:<8} {:<15}"
print(fmt.format("DEVICE_ID", "NAME", "PROFILE", "ONLINE", "REMOTE", "REVOKED", "LAST_IP"))
print("-" * 94)
for d in devs:
    perms = d.get("permissions") or {}
    print(fmt.format(
        str(d.get("device_id", ""))[:18],
        str(d.get("name", ""))[:24],
        str(d.get("profile", ""))[:8],
        "yes" if d.get("online") else "no",
        "yes" if perms.get("remote_input") else "no",
        "yes" if d.get("revoked") else "no",
        str(d.get("last_ip", ""))[:15],
    ))
PYEOF
    ;;

  pair)
    ALLOW_REMOTE="false"
    NAME=""
    PROFILE="pocket"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --allow-remote|-r) ALLOW_REMOTE="true"; shift ;;
        --name|-n) NAME="${2:-}"; shift 2 ;;
        --profile|-p) PROFILE="${2:-pocket}"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
      esac
    done
    "${PY}" - "${BASE_URL}" "${ALLOW_REMOTE}" "${PROFILE}" "${NAME}" <<'PYEOF'
import json, sys, urllib.request
base, allow_remote, profile, name = sys.argv[1:5]
body = json.dumps({
    "allow_remote": allow_remote == "true",
    "profile": profile,
    "name": name,
    "ttl_s": 180,
}).encode("utf-8")
req = urllib.request.Request(base + "/api/admin/pair", data=body, headers={"Content-Type": "application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=5) as r:
    resp = json.loads(r.read().decode("utf-8"))
print("\n=========================================")
print(f"  CARDDECK PAIRING PIN:  {resp['pin']}")
print("=========================================")
print(f"  Profile:      {resp['profile']}")
print(f"  Remote Input: {resp['allow_remote']}")
print(f"  Expires in:   {resp['expires_in_s']}s (single use)\n")
PYEOF
    ;;

  allow-remote|deny-remote)
    DEV_ID="${1:-}"
    if [[ -z "${DEV_ID}" ]]; then
      echo "Usage: $0 ${ACTION} <device_id>" >&2
      exit 2
    fi
    VAL="true"
    [[ "${ACTION}" == "deny-remote" ]] && VAL="false"
    "${PY}" - "${BASE_URL}" "${DEV_ID}" "${VAL}" <<'PYEOF'
import json, sys, urllib.request
base, dev_id, val = sys.argv[1:4]
body = json.dumps({"device_id": dev_id, "remote_input": val == "true"}).encode("utf-8")
req = urllib.request.Request(base + "/api/admin/devices/permissions", data=body, headers={"Content-Type": "application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=5) as r:
    resp = json.loads(r.read().decode("utf-8"))
dev = resp.get("device") or {}
state = "ENABLED" if val == "true" else "DISABLED"
print(f"Remote input {state} for {dev.get('name', dev_id)} ({dev.get('device_id', dev_id)}).")
PYEOF
    ;;

  revoke)
    DEV_ID="${1:-}"
    if [[ -z "${DEV_ID}" ]]; then
      echo "Usage: $0 revoke <device_id>" >&2
      exit 2
    fi
    "${PY}" - "${BASE_URL}" "${DEV_ID}" <<'PYEOF'
import json, sys, urllib.request
base, dev_id = sys.argv[1:3]
body = json.dumps({"device_id": dev_id}).encode("utf-8")
req = urllib.request.Request(base + "/api/admin/devices/revoke", data=body, headers={"Content-Type": "application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=5) as r:
    resp = json.loads(r.read().decode("utf-8"))
print(f"Device {resp.get('revoked', dev_id)} REVOKED immediately (HTTP + Pocket Remote invalidated).")
PYEOF
    ;;

  *)
    echo "Usage: $0 {list|pair|allow-remote|deny-remote|revoke}" >&2
    exit 2
    ;;
esac
