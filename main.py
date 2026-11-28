import json
import pathlib
import subprocess
import time
import decky

SERVICE = "controller-pairing-utility.service"
CONFIG_PATH = pathlib.Path("/etc/controller-pairing-utility/controllers.json")
OPEN_FILE = pathlib.Path("/run/controller-pairing-utility/open_until")

GAMEPAD_NAME_HINTS = (
    "pro controller",
    "joy-con",
    "8bitdo",
    "wireless controller",
    "dualsense",
    "xbox",
    "gamepad",
    "stadia",
)
IGNORED_ICONS = (
    "input-keyboard",
    "input-mouse",
    "audio-headset",
    "audio-headphones",
    "audio-card",
    "phone",
    "computer",
)

def load_config():
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = json.loads(CONFIG_PATH.read_text())
        raw = data.get("controllers", {})
        result = {}
        for mac, entry in raw.items():
            m = mac.upper()
            if isinstance(entry, str):
                result[m] = {
                    "alias": entry,
                    "remove_on_disconnect": True,
                    "favorite": False,
                }
            elif isinstance(entry, dict):
                result[m] = {
                    "alias": str(entry.get("alias", "")),
                    "remove_on_disconnect": bool(entry.get("remove_on_disconnect", True)),
                    "favorite": bool(entry.get("favorite", False)),
                }
        return result
    except Exception as exc:
        decky.logger.error(f"Failed reading {CONFIG_PATH}: {exc}")
        return {}

def write_config(controllers):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text())
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass
    data["controllers"] = controllers
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_PATH)

def bt_info(mac):
    res = subprocess.run(
        ["bluetoothctl", "info", mac],
        capture_output=True,
        text=True,
        timeout=3,
    )
    out = res.stdout
    info = {
        "exists": res.returncode == 0 and "Device " in out,
        "connected": "Connected: yes" in out,
        "name": "",
        "alias": "",
        "icon": "",
        "dev_class": "",
        "modalias": "",
    }
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("Name: "):
            info["name"] = s[6:].strip()
        elif s.startswith("Alias: "):
            info["alias"] = s[7:].strip()
        elif s.startswith("Icon: "):
            info["icon"] = s[6:].strip().lower()
        elif s.startswith("Class: "):
            info["dev_class"] = s[7:].split()[0].lower()
        elif s.startswith("Modalias: "):
            info["modalias"] = s[10:].strip().lower()
    return info

def is_gamepad(info):
    if info["icon"] in IGNORED_ICONS:
        return False
    if info["icon"] == "input-gaming":
        return True
    cls = info["dev_class"]
    if cls.startswith("0x"):
        try:
            val = int(cls, 16)
            major = (val >> 8) & 0x1F
            minor = (val >> 2) & 0x3F
            if major == 0x05 and minor in (0x01, 0x02):
                return True
        except ValueError:
            pass
    name_l = info["name"].lower()
    return any(h in name_l for h in GAMEPAD_NAME_HINTS)

def is_switch_controller(info):
    return "v057ep2009" in info["modalias"] or info["name"].lower() == "pro controller"

def apply_live_alias(mac, alias):
    if not alias:
        return
    dev_path = "/org/bluez/hci0/dev_" + mac.replace(":", "_")
    subprocess.run(
        [
            "busctl", "set-property",
            "org.bluez", dev_path,
            "org.bluez.Device1", "Alias", "s", alias,
        ],
        capture_output=True,
        text=True,
        timeout=3,
    )

def get_connected_macs():
    res = subprocess.run(
        ["bluetoothctl", "devices", "Connected"],
        capture_output=True,
        text=True,
        timeout=3,
    )
    macs = []
    for line in res.stdout.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == "Device":
            macs.append(parts[1].upper())
    return macs

def open_seconds_left():
    if not OPEN_FILE.exists():
        return 0
    try:
        rem = int(float(OPEN_FILE.read_text().strip()) - time.time())
        if rem <= 0:
            OPEN_FILE.unlink(missing_ok=True)
            return 0
        return rem
    except Exception:
        return 0

class Plugin:
    async def _main(self):
        decky.logger.info("Controller Pairing Utility Decky plugin loaded")

    async def _unload(self):
        decky.logger.info("Controller Pairing Utility Decky plugin unloaded")

    async def get_status(self):
        svc = subprocess.run(
            ["systemctl", "is-active", SERVICE],
            capture_output=True,
            text=True,
        )
        active = svc.stdout.strip() == "active"
        controllers = load_config()
        connected_macs = set(get_connected_macs())

        saved = []
        for mac, cfg in controllers.items():
            saved.append({
                "mac": mac,
                "alias": cfg["alias"] or mac,
                "remove_on_disconnect": cfg["remove_on_disconnect"],
                "favorite": cfg["favorite"],
                "connected": mac in connected_macs,
            })

        saved.sort(key=lambda item: (not item["favorite"], item["alias"].lower()))

        unsaved = []
        for mac in sorted(connected_macs):
            if mac in controllers:
                continue
            info = bt_info(mac)
            if is_gamepad(info):
                unsaved.append({
                    "mac": mac,
                    "name": info["alias"] or info["name"] or mac,
                    "suggested_remove": is_switch_controller(info),
                })

        return {
            "active": active,
            "open_seconds": open_seconds_left(),
            "saved": saved,
            "unsaved": unsaved,
        }

    async def set_enabled(self, enabled: bool):
        if not enabled:
            OPEN_FILE.unlink(missing_ok=True)
        action = "start" if enabled else "stop"
        subprocess.run(["systemctl", action, SERVICE], check=False)
        svc = subprocess.run(
            ["systemctl", "is-active", SERVICE],
            capture_output=True,
            text=True,
        )
        return svc.stdout.strip() == "active"

    async def set_open_pairing(self, seconds: int):
        if seconds > 0:
            OPEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            OPEN_FILE.write_text(str(time.time() + seconds))
            subprocess.run(["systemctl", "start", SERVICE], check=False)
        else:
            OPEN_FILE.unlink(missing_ok=True)
        return open_seconds_left()

    async def save_controller(
        self,
        mac: str,
        alias: str,
        remove_on_disconnect: bool,
        favorite: bool = False,
    ):
        norm = mac.strip().upper()
        clean_alias = alias.strip() or norm
        controllers = load_config()
        controllers[norm] = {
            "alias": clean_alias,
            "remove_on_disconnect": bool(remove_on_disconnect),
            "favorite": bool(favorite),
        }
        write_config(controllers)
        if bt_info(norm)["exists"]:
            apply_live_alias(norm, clean_alias)
        return True

    async def toggle_favorite(self, mac: str):
        norm = mac.strip().upper()
        controllers = load_config()
        if norm not in controllers:
            return False
        controllers[norm]["favorite"] = not controllers[norm]["favorite"]
        write_config(controllers)
        return controllers[norm]["favorite"]

    async def delete_controller(self, mac: str):
        norm = mac.strip().upper()
        controllers = load_config()
        if norm in controllers:
            del controllers[norm]
            write_config(controllers)
        return True
