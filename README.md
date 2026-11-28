# NS Controller Guard (Decky Plugin)

Quick Access Menu toggle and systemd pairing daemon for 8BitDo SN30 Pro (NS-Input / Switch mode) controllers on Linux systems with Realtek Bluetooth adapters.

## Structure
- `daemon/ns-controller-guard.py` — BlueZ auto-grab + HID rebind daemon
- `daemon/ns-controller-guard.service` — On-demand systemd unit
- `main.py` & `src/index.tsx` — Decky Loader plugin backend and QAM UI

## Build
```bash
pnpm install
pnpm run build
```
