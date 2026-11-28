#!/usr/bin/env bash
set -euo pipefail

PURGE=0
for arg in "$@"; do
  case "$arg" in
    --purge) PURGE=1 ;;
    -h|--help)
      echo "Usage: ./uninstall.sh [--purge]"
      echo "  --purge  Also delete /etc/controller-pairing-utility/controllers.json"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run ./uninstall.sh as your regular user (not with sudo)." >&2
  exit 1
fi

pkill -f "/usr/local/bin/controller-pairing-utility" 2>/dev/null || true
sudo systemctl disable --now controller-pairing-utility.service 2>/dev/null || true

sudo rm -f \
  /etc/systemd/system/controller-pairing-utility.service \
  /usr/local/bin/controller-pairing-utility-daemon.py \
  /usr/local/bin/controller-pairing-utility \
  /usr/share/icons/hicolor/scalable/apps/controller-pairing-utility.svg
sudo rm -rf /run/controller-pairing-utility
sudo systemctl daemon-reload

rm -f \
  "$HOME/.local/share/applications/controller-pairing-utility.desktop" \
  "$HOME/.config/autostart/controller-pairing-utility.desktop" \
  "$HOME/.local/share/icons/hicolor/scalable/apps/controller-pairing-utility.svg"

if [[ -d "$HOME/homebrew/plugins/controller-pairing-utility" ]]; then
  sudo rm -rf "$HOME/homebrew/plugins/controller-pairing-utility"
  if systemctl is-active --quiet plugin_loader.service; then
    sudo systemctl restart plugin_loader.service
  fi
fi

if [[ "$PURGE" -eq 1 ]]; then
  sudo rm -rf /etc/controller-pairing-utility
  echo "Removed saved configuration (/etc/controller-pairing-utility)."
else
  echo "Kept /etc/controller-pairing-utility/controllers.json (pass --purge to delete)."
fi

sudo gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
if command -v kbuildsycoca6 >/dev/null 2>&1; then
  rm -f "$HOME/.cache/icon-cache.kcache"
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi

echo "Controller Pairing Utility uninstalled."
