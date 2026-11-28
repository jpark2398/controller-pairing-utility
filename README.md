# Controller Pairing Utility

On-demand BlueZ gamepad pairing daemon with a Decky Loader Quick Access Menu plugin (Game Mode / Big Picture) and a native Linux desktop GUI/CLI.

## Structure
- `daemon/controller-pairing-utility-daemon.py` — BlueZ auto-grab, alias restoration, timed open gamepad pairing, and Switch HID rebind daemon
- `daemon/controller-pairing-utility.service` — On-demand systemd unit
- `daemon/controllers.example.json` — Example config for `/etc/controller-pairing-utility/controllers.json`
- `main.py` & `src/index.tsx` — Decky Loader plugin backend and QAM UI
- `desktop/controller-pairing-utility-gui.py` — Desktop Tkinter GUI and CLI (`on`, `off`, `open`, `status`)

## Build Decky Frontend
```bash
pnpm install
pnpm run build
```
