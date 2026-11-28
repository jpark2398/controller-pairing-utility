# Controller Pairing Utility

Automatic BlueZ Bluetooth gamepad pairing daemon with a Decky Loader Quick Access Menu plugin (Game Mode / Big Picture) and a PyQt6 desktop system tray utility + CLI.

## Features
- Starts on boot and automatically stops scanning when a Steam game launches (zero Bluetooth scan jitter mid-game)
- Per-controller aliases, favorites pinned to top, and optional auto-forget on disconnect (fixes Switch/NS-Input reconnect hangs)
- Timed 60-second **Pair Any Gamepad** mode with gamepad-only filtering so keyboards, mice, and audio devices are ignored
- Unified config at `/etc/controller-pairing-utility/controllers.json` synced live between Decky QAM, KDE/desktop tray UI, and CLI

## Quick Install (Latest Prebuilt Release — No Node.js Required)
```bash
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh) | bash
```

Pass optional flags with `bash -s --` (available: `--no-decky`, `--no-desktop`, `--no-autostart`, `--skip-deps`, `--from-release`):
```bash
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh) | bash -s -- --no-decky
```

## Install from Source
Requires `nodejs` and `pnpm` (installed automatically on Arch/Debian/Fedora if omitted):
```bash
git clone [https://github.com/jpark2398/controller-pairing-utility.git](https://github.com/jpark2398/controller-pairing-utility.git)
cd controller-pairing-utility
./install.sh
```

## Uninstall
```bash
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh) | bash
# To also delete /etc/controller-pairing-utility/controllers.json:
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh) | bash -s -- --purge
```
