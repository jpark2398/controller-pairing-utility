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

Pass flags using `bash -s --`:
```bash
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/install.sh) | bash -s -- --no-decky
```

### Install Flags
| Flag | Description |
| :--- | :--- |
| `--no-decky` | Skip installing the Decky Loader plugin (auto-skipped if `~/homebrew/plugins` is missing). |
| `--no-desktop` | Skip installing the PyQt6 desktop tray app, CLI, icon, and `.desktop` launcher. |
| `--no-autostart` | Install the desktop app without adding it to `~/.config/autostart/`. |
| `--skip-deps` | Skip automatic dependency installation via `pacman`, `apt`, or `dnf`. |
| `--local` | Install from the local repository directory instead of downloading the latest GitHub release. |
| `-h`, `--help` | Show usage information and exit. |

## Install from Source
Requires `nodejs` and `pnpm` (installed automatically on Arch/Debian/Fedora if omitted):
```bash
git clone [https://github.com/jpark2398/controller-pairing-utility.git](https://github.com/jpark2398/controller-pairing-utility.git)
cd controller-pairing-utility
./install.sh --local
```

## Uninstall
```bash
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh) | bash
# To also delete /etc/controller-pairing-utility/controllers.json:
curl -fsSL [https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh](https://raw.githubusercontent.com/jpark2398/controller-pairing-utility/main/uninstall.sh) | bash -s -- --purge
```
