#!/usr/bin/env bash
# CardDeck Companion — Linux systemd --user Service Manager (Pop!_OS 24.04 / Linux)
# Usage: ./companion/linux/manage.sh {install|start|stop|restart|status|update|logs|uninstall} [extra companion args...]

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
shift || true
EXTRA_ARGS="${CARDDECK_ARGS:-$*}"

pick_python() {
  if [[ -x "/usr/bin/python3" ]]; then
    echo "/usr/bin/python3"
  else
    command -v python3
  fi
}

ensure_venv() {
  local py
  py="$(pick_python)"
  if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    echo "Creating Python venv at ${VENV_DIR} using ${py}..."
    "${py}" -m venv "${VENV_DIR}"
  fi
  "${VENV_DIR}/bin/pip" install --quiet --upgrade pip
  "${VENV_DIR}/bin/pip" install --quiet -r "${COMPANION_DIR}/requirements.txt"
}

sync_session_env() {
  # Ensure X11/Wayland/D-Bus display variables are visible to systemd --user
  local vars=()
  for v in DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_SESSION_TYPE XDG_CURRENT_DESKTOP; do
    if [[ -n "${!v:-}" ]]; then
      vars+=("${v}")
    fi
  done
  if [[ ${#vars[@]} -gt 0 ]]; then
    systemctl --user import-environment "${vars[@]}" 2>/dev/null || true
  fi
}

write_unit() {
  mkdir -p "${USER_UNIT_DIR}"
  cat > "${UNIT_DEST}" <<EOF
[Unit]
Description=CardDeck Companion Service (LAN Remote Display + Pocket + optional Cardputer)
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
    sync_session_env
    write_unit
    systemctl --user enable --now "${UNIT_NAME}"
    echo "Installed and started ${UNIT_NAME}. Config preserved in ${REPO_ROOT}/config."
    echo "LAN-only UFW firewall rules (run with sudo if UFW is active):"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47321 proto tcp comment 'CardDeck HTTP'"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47322 proto udp comment 'CardDeck Discovery'"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47323 proto tcp comment 'CardDeck Mouse Bridge'"
    echo "  sudo ufw allow from 192.168.0.0/16 to any port 47324 proto tcp comment 'CardDeck Pocket Remote'"
    ;;
  start)
    sync_session_env
    systemctl --user start "${UNIT_NAME}"
    ;;
  stop)
    systemctl --user stop "${UNIT_NAME}"
    ;;
  restart)
    sync_session_env
    systemctl --user restart "${UNIT_NAME}"
    ;;
  status)
    systemctl --user status "${UNIT_NAME}" --no-pager || true
    ;;
  update)
    systemctl --user stop "${UNIT_NAME}" || true
    ensure_venv
    sync_session_env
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
    echo "Usage: $0 {install|start|stop|restart|status|update|logs|uninstall} [extra args...]" >&2
    exit 2
    ;;
esac
