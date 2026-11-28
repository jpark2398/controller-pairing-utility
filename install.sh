#!/usr/bin/env bash
set -euo pipefail

GITHUB_REPO="jpark2398/controller-pairing-utility"
INSTALL_DECKY=1
INSTALL_DESKTOP=1
INSTALL_AUTOSTART=1
SKIP_DEPS=0
FORCE_RELEASE=0

for arg in "$@"; do
  case "$arg" in
    --no-decky) INSTALL_DECKY=0 ;;
    --no-desktop) INSTALL_DESKTOP=0 ;;
    --no-autostart) INSTALL_AUTOSTART=0 ;;
    --skip-deps) SKIP_DEPS=1 ;;
    --from-release) FORCE_RELEASE=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--no-decky] [--no-desktop] [--no-autostart] [--skip-deps] [--from-release]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run install.sh as your regular user (not with sudo). It will invoke sudo only where needed." >&2
  exit 1
fi

TMP_DIR=""
cleanup() {
  [[ -n "$TMP_DIR" ]] && rm -rf "$TMP_DIR"
}
trap cleanup EXIT

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
LOCAL_DIR=""
if [[ -n "$SCRIPT_PATH" && -f "$SCRIPT_PATH" ]]; then
  LOCAL_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
fi

if [[ "$FORCE_RELEASE" -eq 0 && -n "$LOCAL_DIR" && -f "$LOCAL_DIR/daemon/controller-pairing-utility-daemon.py" ]]; then
  REPO_DIR="$LOCAL_DIR"
else
  if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1; then
    echo "Error: curl and tar are required to download the latest release." >&2
    exit 1
  fi
  echo "Fetching latest release for $GITHUB_REPO..."
  LATEST_URL="$(curl -fsSL -o /dev/null -w "%{url_effective}" "https://github.com/$GITHUB_REPO/releases/latest")"
  if [[ "$LATEST_URL" != */releases/tag/* ]]; then
    echo "Error: No published GitHub releases found for $GITHUB_REPO." >&2
    exit 1
  fi
  TAG="${LATEST_URL##*/}"
  TARBALL_URL="https://github.com/$GITHUB_REPO/releases/download/${TAG}/controller-pairing-utility-${TAG}.tar.gz"
  TMP_DIR="$(mktemp -d)"
  echo "Downloading $TAG..."
  curl -fL "$TARBALL_URL" -o "$TMP_DIR/release.tar.gz"
  tar -xzf "$TMP_DIR/release.tar.gz" -C "$TMP_DIR"
  REPO_DIR="$TMP_DIR/controller-pairing-utility-${TAG}"
  if [[ ! -d "$REPO_DIR" ]]; then
    REPO_DIR="$(find "$TMP_DIR" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  fi
  if [[ -z "$REPO_DIR" || ! -f "$REPO_DIR/daemon/controller-pairing-utility-daemon.py" ]]; then
    echo "Error: Extracted release archive is missing expected files." >&2
    exit 1
  fi
fi

if [[ "$INSTALL_DECKY" -eq 1 && ! -d "$HOME/homebrew/plugins" ]]; then
  echo "Decky Loader not detected ($HOME/homebrew/plugins missing) — skipping Decky plugin."
  INSTALL_DECKY=0
fi

NEED_BUILD=0
if [[ "$INSTALL_DECKY" -eq 1 && ! -f "$REPO_DIR/dist/index.js" ]]; then
  NEED_BUILD=1
fi

install_deps() {
  if command -v pacman >/dev/null 2>&1; then
    local pkgs=(python bluez bluez-utils)
    [[ "$INSTALL_DESKTOP" -eq 1 ]] && pkgs+=(python-pyqt6)
    [[ "$NEED_BUILD" -eq 1 ]] && pkgs+=(nodejs pnpm)
    echo "Installing dependencies via pacman: ${pkgs[*]}"
    sudo pacman -S --needed --noconfirm "${pkgs[@]}"
  elif command -v apt-get >/dev/null 2>&1; then
    local pkgs=(python3 bluez)
    [[ "$INSTALL_DESKTOP" -eq 1 ]] && pkgs+=(python3-pyqt6)
    [[ "$NEED_BUILD" -eq 1 ]] && pkgs+=(nodejs npm)
    echo "Installing dependencies via apt: ${pkgs[*]}"
    sudo apt-get update
    sudo apt-get install -y "${pkgs[@]}"
    if [[ "$NEED_BUILD" -eq 1 ]] && ! command -v pnpm >/dev/null 2>&1; then
      sudo npm install -g pnpm
    fi
  elif command -v dnf >/dev/null 2>&1; then
    local pkgs=(python3 bluez)
    [[ "$INSTALL_DESKTOP" -eq 1 ]] && pkgs+=(python3-pyqt6)
    [[ "$NEED_BUILD" -eq 1 ]] && pkgs+=(nodejs pnpm)
    echo "Installing dependencies via dnf: ${pkgs[*]}"
    sudo dnf install -y "${pkgs[@]}"
  else
    echo "Unsupported package manager — ensure python3, bluez (bluetoothctl), and PyQt6 are installed."
  fi
}

if [[ "$SKIP_DEPS" -eq 0 ]]; then
  install_deps
fi

# 1. Config (never overwrite existing saved controllers)
if [[ ! -f /etc/controller-pairing-utility/controllers.json ]]; then
  echo "Creating initial /etc/controller-pairing-utility/controllers.json..."
  sudo mkdir -p /etc/controller-pairing-utility
  sudo tee /etc/controller-pairing-utility/controllers.json >/dev/null <<"EOF"
{
  "stop_on_game_launch": true,
  "extra_game_processes": [],
  "controllers": {}
}
EOF
else
  echo "Keeping existing /etc/controller-pairing-utility/controllers.json"
fi

# 2. Daemon and systemd unit
echo "Installing pairing daemon and systemd service..."
sudo install -Dm755 "$REPO_DIR/daemon/controller-pairing-utility-daemon.py" /usr/local/bin/controller-pairing-utility-daemon.py
sudo install -Dm644 "$REPO_DIR/daemon/controller-pairing-utility.service" /etc/systemd/system/controller-pairing-utility.service
sudo systemctl daemon-reload
sudo systemctl enable controller-pairing-utility.service
sudo systemctl restart controller-pairing-utility.service

# 3. Decky plugin
if [[ "$INSTALL_DECKY" -eq 1 ]]; then
  if [[ "$NEED_BUILD" -eq 1 ]]; then
    echo "Building Decky frontend (dist/index.js not found)..."
    (cd "$REPO_DIR" && pnpm install --frozen-lockfile && pnpm run build)
  fi
  PLUGIN_DIR="$HOME/homebrew/plugins/controller-pairing-utility"
  echo "Installing Decky plugin to $PLUGIN_DIR..."
  sudo mkdir -p "$PLUGIN_DIR/dist"
  sudo cp "$REPO_DIR/plugin.json" "$REPO_DIR/package.json" "$REPO_DIR/main.py" "$PLUGIN_DIR/"
  sudo cp -r "$REPO_DIR/dist/"* "$PLUGIN_DIR/dist/"
  if systemctl is-active --quiet plugin_loader.service; then
    sudo systemctl restart plugin_loader.service
  fi
fi

# 4. Desktop tray GUI, CLI, icon, launcher, and autostart
if [[ "$INSTALL_DESKTOP" -eq 1 ]]; then
  echo "Installing desktop tray utility and launcher..."
  sudo install -Dm755 "$REPO_DIR/desktop/controller-pairing-utility-gui.py" /usr/local/bin/controller-pairing-utility
  sudo install -Dm644 "$REPO_DIR/desktop/controller-pairing-utility.svg" /usr/share/icons/hicolor/scalable/apps/controller-pairing-utility.svg
  install -Dm644 "$REPO_DIR/desktop/controller-pairing-utility.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/controller-pairing-utility.svg"
  install -Dm644 "$REPO_DIR/desktop/controller-pairing-utility.desktop" "$HOME/.local/share/applications/controller-pairing-utility.desktop"

  if [[ "$INSTALL_AUTOSTART" -eq 1 ]]; then
    mkdir -p "$HOME/.config/autostart"
    sed "s|^Exec=.*|Exec=/usr/local/bin/controller-pairing-utility --tray|" "$REPO_DIR/desktop/controller-pairing-utility.desktop" > "$HOME/.config/autostart/controller-pairing-utility.desktop"
  fi

  sudo gtk-update-icon-cache -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
  if command -v kbuildsycoca6 >/dev/null 2>&1; then
    rm -f "$HOME/.cache/icon-cache.kcache"
    kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
  fi

  pkill -f "/usr/local/bin/controller-pairing-utility --tray" 2>/dev/null || true
  if [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    nohup /usr/local/bin/controller-pairing-utility --tray >/dev/null 2>&1 &
  fi
fi

echo ""
echo "Installation complete."
echo "  Daemon status: $(systemctl is-active controller-pairing-utility.service || true)"
echo "  Config file:   /etc/controller-pairing-utility/controllers.json"
[[ "$INSTALL_DESKTOP" -eq 1 ]] && echo "  CLI usage:     controller-pairing-utility [on|off|open|status]"
