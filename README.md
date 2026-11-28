# Controller Pairing Utility

Automatic BlueZ Bluetooth gamepad pairing daemon with a Decky Loader Quick Access Menu plugin (Game Mode / Big Picture) and a PyQt6 desktop system tray utility + CLI.

## Features
- Starts on boot and automatically stops scanning when a Steam game launches (zero Bluetooth scan jitter mid-game)
- Per-controller aliases, favorites pinned to top, and optional auto-forget on disconnect (fixes Switch/NS-Input reconnect hangs)
- Timed 60-second **Pair Any Gamepad** mode with gamepad-only filtering so keyboards, mice, and audio devices are ignored
- Unified config at `/etc/controller-pairing-utility/controllers.json` synced live between Decky QAM, KDE/desktop tray UI, and CLI

## Quick Install (Prebuilt Release — No Node.js Required)
Download the latest `controller-pairing-utility-v*.tar.gz` from **Releases**, extract it, and run:
```bash
tar -xzf controller-pairing-utility-v*.tar.gz
cd controller-pairing-utility-v*
./install.sh
```

Optional flags: `--no-decky`, `--no-desktop`, `--no-autostart`, `--skip-deps`.

## Install from Source
Requires `nodejs` and `pnpm` (installed automatically on Arch/Debian/Fedora if omitted):
```bash
git clone [https://github.com/](https://github.com/)<your-username>/controller-pairing-utility.git
cd controller-pairing-utility
./install.sh
```

## Uninstall
```bash
./uninstall.sh          # keeps /etc/controller-pairing-utility/controllers.json
./uninstall.sh --purge  # removes saved controllers as well
```
