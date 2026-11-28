import subprocess
import decky

SERVICE = "ns-controller-guard.service"
CONTROLLERS = [
    ("E4:17:D8:59:01:7A", "#1 - Green"),
    ("E4:17:D8:33:02:37", "#2 - Gray"),
    ("E4:17:D8:38:55:7E", "#3 - Gray"),
    ("E4:17:D8:79:31:5B", "#4 - Gray"),
]

class Plugin:
    async def _main(self):
        decky.logger.info("NS Controller Guard Decky plugin loaded")

    async def _unload(self):
        decky.logger.info("NS Controller Guard Decky plugin unloaded")

    async def get_status(self):
        svc = subprocess.run(
            ["systemctl", "is-active", SERVICE],
            capture_output=True,
            text=True,
        )
        active = svc.stdout.strip() == "active"

        states = []
        for mac, label in CONTROLLERS:
            info = subprocess.run(
                ["bluetoothctl", "info", mac],
                capture_output=True,
                text=True,
                timeout=3,
            )
            states.append({
                "mac": mac,
                "label": label,
                "connected": "Connected: yes" in info.stdout,
            })

        return {"active": active, "controllers": states}

    async def set_enabled(self, enabled: bool):
        action = "start" if enabled else "stop"
        subprocess.run(["systemctl", action, SERVICE], check=False)
        if not enabled:
            subprocess.run(["bluetoothctl", "scan", "off"], check=False)
        svc = subprocess.run(
            ["systemctl", "is-active", SERVICE],
            capture_output=True,
            text=True,
        )
        return svc.stdout.strip() == "active"
