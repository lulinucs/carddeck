#!/usr/bin/env bash
# CardDeck Companion — Linux systemd --user Service Manager
# Prepared architecture for Pop!_OS 24.04 / Linux (NOT yet validated on physical Linux hardware).
# Usage: ./companion/linux/manage.sh {install|start|stop|restart|status|update|logs|uninstall}

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPANION_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${COMPANION_DIR}/.." && pwd)"
VENV_DIR="${COMPANION_DIR}/.venv"
UNIT_NAME="carddeck-companion.service"
USER_UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_DEST="${USER_UNIT_DIR}/${UNIT_NAME}"
LOG_FILE="${XDG_STATE_HOME:-$HOME/.local/state}/carddeck/logs/companion.log"

ACTION="${1:-status}"
EXTRA_ARGS="${CARDDECK_ARGS:-}"

ensure_venv() {
  if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    echo "Creating Python venv at ${VENV_DIR}..."
    python3 -m venv "${VENV_DIR}"
  fi
  "${VENV_DIR}/bin/pip" install --quiet --upgrade pip
  "${VENV_DIR}/bin/pip" install --quiet -r "${COMPANION_DIR}/requirements.txt"
}

write_unit() {
  mkdir -p "${USER_UNIT_DIR}"
  cat > "${UNIT_DEST}" <<EOF
[Unit]
Description=CardDeck Companion Service (LAN Remote Display + optional Cardputer)
After=graphical-session.target pipewire.service pulseaudio.service network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${COMPANION_DIR}
ExecStart=${VENV_DIR}/bin/python -m carddeck_companion ${EXTRA_ARGS}
Restart=on-failure
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
}

case "${ACTION}" in
  install)
    ensure_venv
    write_unit
    systemctl --user enable --now "${UNIT_NAME}"
    echo "Installed and started ${UNIT_NAME}. Config preserved in ${REPO_ROOT}/config."
    echo "Optional LAN-only UFW firewall rules (run with sudo if UFW is active):"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47321 proto tcp"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47322 proto udp"
    ;;
  start)
    systemctl --user start "${UNIT_NAME}"
    ;;
  stop)
    systemctl --user stop "${UNIT_NAME}"
    ;;
  restart)
    systemctl --user restart "${UNIT_NAME}"
    ;;
  status)
    systemctl --user status "${UNIT_NAME}" --no-pager || true
    ;;
  update)
    systemctl --user stop "${UNIT_NAME}" || true
    ensure_venv
    write_unit
    systemctl --user start "${UNIT_NAME}"
    echo "Updated ${UNIT_NAME} (config/ preserved)."
    ;;
  logs)
    if [[ -f "${LOG_FILE}" ]]; then
      tail -n 50 "${LOG_FILE}"
    else
      journalctl --user -u "${UNIT_NAME}" -n 50 --no-pager
    fi
    ;;
  uninstall)
    systemctl --user disable --now "${UNIT_NAME}" || true
    rm -f "${UNIT_DEST}"
    systemctl --user daemon-reload
    echo "Uninstalled ${UNIT_NAME}. Local config/ and logs preserved."
    ;;
  *)
    echo "Usage: $0 {install|start|stop|restart|status|update|logs|uninstall}" >&2
    exit 2
    ;;
esac
