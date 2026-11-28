#!/usr/bin/env python3
import json
import os
import pathlib
import pty
import re
import select
import signal
import subprocess
import sys
import termios
import time

CONFIG_PATH = pathlib.Path("/etc/controller-pairing-utility/controllers.json")
OPEN_FILE = pathlib.Path("/run/controller-pairing-utility/open_until")
HID_DEV_DIR = pathlib.Path("/sys/bus/hid/devices")
HID_BIND_PATH = pathlib.Path("/sys/bus/hid/drivers/nintendo/bind")

ANSI_RE = re.compile(chr(27) + r"\[[0-9;?]*[a-zA-Z]")
PROMPT_RE = re.compile(r"^\[[^\]]+\][>#]\s*")
DEV_EVENT_RE = re.compile(
    r"\[(NEW|CHG)\]\s+Device\s+((?:[0-9A-F]{2}:){5}[0-9A-F]{2})\s*(.*)",
    re.IGNORECASE,
)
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

def log(msg):
    print(msg, flush=True)

def strip_prompt(text):
    while True:
        updated = PROMPT_RE.sub("", text).strip()
        if updated == text:
            return updated
        text = updated

def bt_powered():
    try:
        res = subprocess.run(
            ["bluetoothctl", "show"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return "Powered: yes" in res.stdout
    except Exception:
        return False

def detect_running_game(extra_procs=()):
    proc_root = pathlib.Path("/proc")
    nul = bytes([0])
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        parts = [p.decode(errors="ignore") for p in raw.split(nul) if p]
        if not parts:
            continue
        exe_name = os.path.basename(parts[0]).lower()
        if exe_name == "reaper" and "SteamLaunch" in parts:
            for arg in parts:
                if arg.startswith("AppId="):
                    app_id = arg.split("=", 1)[1]
                    if app_id and app_id != "0":
                        return f"Steam AppId {app_id}"
        if extra_procs and exe_name in extra_procs:
            return exe_name
    return None

def bt_info(mac):
    res = subprocess.run(
        ["bluetoothctl", "info", mac],
        capture_output=True,
        text=True,
        timeout=5,
    )
    out = res.stdout
    info = {
        "exists": res.returncode == 0 and "Device " in out,
        "paired": "Paired: yes" in out,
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

def set_alias(mac, alias):
    if not alias:
        return
    dev_path = "/org/bluez/hci0/dev_" + mac.replace(":", "_")
    res = subprocess.run(
        [
            "busctl", "set-property",
            "org.bluez", dev_path,
            "org.bluez.Device1", "Alias", "s", alias,
        ],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if res.returncode == 0:
        log(f"Set alias for {mac} -> {alias}")
    else:
        err = res.stderr.strip()
        log(f"Alias update failed for {mac}: {err}")

def rebind_once(attempted_ids):
    current_ids = set()
    if not HID_DEV_DIR.exists():
        return
    for dev in HID_DEV_DIR.glob("*057E:2009*"):
        dev_id = dev.name
        current_ids.add(dev_id)
        if not (dev / "driver").exists() and dev_id not in attempted_ids:
            attempted_ids.add(dev_id)
            if HID_BIND_PATH.exists():
                log(f"Attempting one-time HID bind for {dev_id}")
                try:
                    HID_BIND_PATH.write_text(dev_id)
                except OSError as exc:
                    log(f"HID bind failed for {dev_id}: {exc}")
    attempted_ids.intersection_update(current_ids)

class BtGuard:
    def __init__(self):
        self.master_fd, slave_fd = pty.openpty()
        attrs = termios.tcgetattr(slave_fd)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
        self.proc = subprocess.Popen(
            ["bluetoothctl"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
        )
        os.close(slave_fd)
        self.buf = ""
        self.scanning = False
        self.connected = set()
        self.cooldown = {}
        self.attempted_hid = set()
        self.controllers = {}
        self.stop_on_game_launch = True
        self.extra_game_processes = set()
        self.config_mtime = -1.0
        self.was_open = False
        self.game_was_running = False
        self.stopping = False

    def handle_signal(self, _signum, _frame):
        self.stopping = True

    def load_config(self, force=False):
        if not CONFIG_PATH.exists():
            self.controllers = {}
            self.stop_on_game_launch = True
            self.extra_game_processes = set()
            return
        try:
            mtime = CONFIG_PATH.stat().st_mtime
            if not force and mtime == self.config_mtime:
                return
            data = json.loads(CONFIG_PATH.read_text())
            raw = data.get("controllers", {})
            parsed = {}
            for mac, entry in raw.items():
                m = mac.upper()
                if isinstance(entry, str):
                    parsed[m] = {"alias": entry, "remove_on_disconnect": True}
                elif isinstance(entry, dict):
                    parsed[m] = {
                        "alias": str(entry.get("alias", "")),
                        "remove_on_disconnect": bool(entry.get("remove_on_disconnect", True)),
                    }
            self.controllers = parsed
            self.stop_on_game_launch = bool(data.get("stop_on_game_launch", True))
            self.extra_game_processes = {
                str(x).strip().lower()
                for x in data.get("extra_game_processes", [])
                if str(x).strip()
            }
            self.config_mtime = mtime
            count = len(self.controllers)
            log(f"Loaded {count} controller(s) from {CONFIG_PATH} (stop_on_game_launch={self.stop_on_game_launch})")
        except Exception as exc:
            log(f"Failed to load {CONFIG_PATH}: {exc}")

    def open_remaining(self):
        if not OPEN_FILE.exists():
            return 0.0
        try:
            until = float(OPEN_FILE.read_text().strip())
            rem = until - time.time()
            if rem <= 0:
                OPEN_FILE.unlink(missing_ok=True)
                return 0.0
            return rem
        except Exception:
            return 0.0

    def send(self, cmd):
        os.write(self.master_fd, (cmd + chr(10)).encode())

    def read_lines(self, timeout=0.25):
        lines = []
        end = time.monotonic() + timeout
        while True:
            rem = end - time.monotonic()
            if rem <= 0:
                break
            r, _, _ = select.select([self.master_fd], [], [], rem)
            if not r:
                break
            try:
                chunk = os.read(self.master_fd, 4096).decode(errors="ignore")
            except OSError:
                break
            if not chunk:
                break
            self.buf += chunk.replace(chr(13), "")
            while chr(10) in self.buf:
                line, self.buf = self.buf.split(chr(10), 1)
                clean = strip_prompt(ANSI_RE.sub("", line).strip())
                if clean:
                    lines.append(clean)
            if "(yes/no)" in self.buf:
                clean = strip_prompt(ANSI_RE.sub("", self.buf).strip())
                if clean:
                    lines.append(clean)
                self.buf = ""
            if lines:
                break
        return lines

    def wait_for(self, predicate, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self.read_lines(min(0.25, deadline - time.monotonic())):
                if "Confirm passkey" in line or "Authorize service" in line or "(yes/no)" in line:
                    self.send("yes")
                if predicate(line):
                    return line
        return None

    def set_scan(self, on):
        if on and not self.scanning:
            if not bt_powered():
                return
            self.send("scan on")
            self.scanning = True
        elif not on and self.scanning:
            self.send("scan off")
            self.scanning = False

    def shutdown(self):
        self.set_scan(False)
        OPEN_FILE.unlink(missing_ok=True)
        try:
            self.send("quit")
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.terminate()
        try:
            os.close(self.master_fd)
        except OSError:
            pass

    def startup_cleanup(self):
        self.load_config(force=True)
        deadline = time.monotonic() + 15.0
        while not bt_powered() and time.monotonic() < deadline and not self.stopping:
            time.sleep(0.5)
        self.send("agent NoInputNoOutput")
        time.sleep(0.3)
        self.send("default-agent")
        time.sleep(0.3)
        self.read_lines(0.2)
        for mac, cfg in sorted(self.controllers.items()):
            info = bt_info(mac)
            if info["connected"]:
                self.connected.add(mac)
                if cfg["alias"]:
                    set_alias(mac, cfg["alias"])
                log(f"Startup: {mac} already connected")
            elif info["exists"] and cfg["remove_on_disconnect"]:
                log(f"Startup: removing stale disconnected entry {mac}")
                self.send(f"remove {mac}")
                time.sleep(0.4)

    def pair_and_connect(self, mac, info=None):
        now = time.monotonic()
        if now < self.cooldown.get(mac, 0):
            return
        self.cooldown[mac] = now + 10

        info = info or bt_info(mac)
        if info["connected"] and info["paired"]:
            self.connected.add(mac)
            return

        cfg = self.controllers.get(mac)
        label = cfg["alias"] if (cfg and cfg["alias"]) else (info["name"] or "Unknown Gamepad")
        log(f"Pairing mode detected for {mac} ({label})")

        if info["paired"]:
            log(f"Clearing stale bond for {mac} while scanning...")
            self.set_scan(True)
            self.send(f"remove {mac}")
            rediscovered = self.wait_for(
                lambda l: f"[NEW] Device {mac}" in l.upper(),
                timeout=12.0,
            )
            if not rediscovered:
                log(f"Did not rediscover {mac} after remove; will retry next scan")
                return

        self.set_scan(False)
        time.sleep(0.3)
        self.send("default-agent")
        time.sleep(0.2)

        log(f"Pairing {mac}...")
        self.send(f"pair {mac}")
        res = self.wait_for(
            lambda l: any(k in l for k in ("Pairing successful", "Already Exists", "Failed to pair")),
            timeout=10.0,
        )
        res_text = res if res else "timeout"
        log(f"Pair result for {mac}: {res_text}")
        if not res or "Failed to pair" in res:
            self.send(f"remove {mac}")
            return

        self.send(f"trust {mac}")
        time.sleep(0.4)

        log(f"Connecting HID profile for {mac}...")
        self.send(f"connect {mac}")
        cres = self.wait_for(
            lambda l: any(k in l for k in ("Connection successful", "Failed to connect", "not available")),
            timeout=10.0,
        )
        cres_text = cres if cres else "timeout"
        log(f"Connect result for {mac}: {cres_text}")

        if (cres and "Connection successful" in cres) or bt_info(mac)["connected"]:
            self.connected.add(mac)
            if cfg and cfg["alias"]:
                set_alias(mac, cfg["alias"])
            log(f"{mac} HID profile connected!")
            time.sleep(1.5)
            rebind_once(self.attempted_hid)
        else:
            log(f"{mac} did not finish connecting — removing for clean retry")
            self.send(f"remove {mac}")

    def handle_line(self, line):
        if "Failed to start discovery" in line or "Powered: no" in line:
            self.scanning = False
            log(f"Discovery warning: {line}")

        m = DEV_EVENT_RE.search(line)
        if not m:
            return
        kind, mac, detail = m.group(1).upper(), m.group(2).upper(), m.group(3)
        cfg = self.controllers.get(mac)
        open_mode = self.open_remaining() > 0

        if not cfg and not open_mode:
            return

        if "Connected: yes" in detail:
            if cfg:
                self.connected.add(mac)
                alias = cfg["alias"]
                if alias:
                    set_alias(mac, alias)
                log(f"Controller {mac} ({alias}) connected")
            return

        if "Connected: no" in detail:
            was_conn = mac in self.connected
            self.connected.discard(mac)
            if cfg and cfg["remove_on_disconnect"]:
                alias = cfg["alias"]
                self.cooldown[mac] = time.monotonic() + 2
                if was_conn or bt_info(mac)["exists"]:
                    log(f"Controller {mac} ({alias}) disconnected — removing stale BlueZ entry")
                    self.send(f"remove {mac}")
            return

        if mac in self.connected:
            return

        discovery_hit = kind == "NEW" or "RSSI:" in detail or "Icon: input-gaming" in detail
        if not discovery_hit:
            return

        if cfg:
            self.pair_and_connect(mac)
        elif open_mode:
            info = bt_info(mac)
            if is_gamepad(info):
                self.pair_and_connect(mac, info=info)

    def run(self):
        signal.signal(signal.SIGTERM, self.handle_signal)
        signal.signal(signal.SIGINT, self.handle_signal)
        self.startup_cleanup()

        initial_game = detect_running_game(self.extra_game_processes)
        self.game_was_running = initial_game is not None
        if initial_game:
            log(f"Started while game already running ({initial_game}) — staying active until manually stopped")

        next_toggle = time.monotonic()
        next_cfg_check = time.monotonic()
        next_game_check = time.monotonic() + 1.0

        while self.proc.poll() is None and not self.stopping:
            now = time.monotonic()
            if now >= next_cfg_check:
                self.load_config()
                next_cfg_check = now + 1.5

            if self.stop_on_game_launch and now >= next_game_check:
                running_game = detect_running_game(self.extra_game_processes)
                if running_game and not self.game_was_running:
                    log(f"Game launched ({running_game}) — stopping pairing service cleanly")
                    self.shutdown()
                    sys.exit(0)
                self.game_was_running = running_game is not None
                next_game_check = now + 1.5

            is_open = self.open_remaining() > 0
            if is_open != self.was_open:
                log("Open gamepad pairing mode ENABLED" if is_open else "Open gamepad pairing mode expired")
                self.was_open = is_open

            saved_connected = len(self.connected & set(self.controllers.keys()))
            want_scan = is_open or (len(self.controllers) > 0 and saved_connected < len(self.controllers))

            if want_scan:
                if now >= next_toggle:
                    self.set_scan(not self.scanning)
                    next_toggle = now + (12.0 if self.scanning else 2.0)
            else:
                self.set_scan(False)

            for line in self.read_lines(0.25):
                self.handle_line(line)

        self.shutdown()
        sys.exit(0 if self.stopping else 1)

if __name__ == "__main__":
    BtGuard().run()
