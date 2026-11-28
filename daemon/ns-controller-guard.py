#!/usr/bin/env python3
import os
import pathlib
import pty
import re
import select
import subprocess
import sys
import termios
import time

TARGET_ALIASES = {
    "E4:17:D8:59:01:7A": "SN30 Pro #1 (NS-Input) - Green",
    "E4:17:D8:33:02:37": "SN30 Pro #2 (NS-Input) - Gray",
    "E4:17:D8:38:55:7E": "SN30 Pro #3 (NS-Input) - Gray",
    "E4:17:D8:79:31:5B": "SN30 Pro #4 (NS-Input) - Gray",
}
TARGET_MACS = set(TARGET_ALIASES.keys())

ANSI_RE = re.compile(chr(27) + r"\[[0-9;?]*[a-zA-Z]")
PROMPT_RE = re.compile(r"^\[[^\]]+\][>#]\s*")
DEV_EVENT_RE = re.compile(
    r"\[(NEW|CHG)\]\s+Device\s+([0-9A-F]{2}:[0-9A-F]{2}:[0-9A-F]{2}:[0-9A-F]{2}:[0-9A-F]{2}:[0-9A-F]{2})\s*(.*)",
    re.IGNORECASE,
)
HID_DEV_DIR = pathlib.Path("/sys/bus/hid/devices")
HID_BIND_PATH = pathlib.Path("/sys/bus/hid/drivers/nintendo/bind")

def log(msg):
    print(msg, flush=True)

def strip_prompt(text):
    while True:
        updated = PROMPT_RE.sub("", text).strip()
        if updated == text:
            return updated
        text = updated

def bt_info(mac):
    res = subprocess.run(
        ["bluetoothctl", "info", mac],
        capture_output=True,
        text=True,
        timeout=5,
    )
    out = res.stdout
    return {
        "exists": res.returncode == 0 and "Device " in out,
        "paired": "Paired: yes" in out,
        "connected": "Connected: yes" in out,
    }

def set_alias(mac):
    alias = TARGET_ALIASES.get(mac)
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
        log(f"Alias update failed for {mac}: {res.stderr.strip()}")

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
            self.send("scan on")
            self.scanning = True
        elif not on and self.scanning:
            self.send("scan off")
            self.scanning = False

    def startup_cleanup(self):
        self.send("agent NoInputNoOutput")
        time.sleep(0.3)
        self.send("default-agent")
        time.sleep(0.3)
        self.read_lines(0.2)
        for mac in sorted(TARGET_MACS):
            info = bt_info(mac)
            if info["connected"]:
                self.connected.add(mac)
                set_alias(mac)
                log(f"Startup: {mac} already connected")
            elif info["exists"]:
                log(f"Startup: removing stale disconnected entry {mac}")
                self.send(f"remove {mac}")
                time.sleep(0.4)

    def pair_and_connect(self, mac):
        now = time.monotonic()
        if now < self.cooldown.get(mac, 0):
            return
        self.cooldown[mac] = now + 10

        info = bt_info(mac)
        if info["connected"] and info["paired"]:
            self.connected.add(mac)
            return

        log(f"Pairing mode detected for {mac} ({TARGET_ALIASES[mac]})")

        if info["paired"]:
            log(f"Clearing stale bond for {mac} while scanning...")
            self.set_scan(True)
            self.send(f"remove {mac}")
            rediscovered = self.wait_for(
                lambda l: f"[NEW] Device {mac}" in l.upper(),
                timeout=6.0,
            )
            if not rediscovered:
                log(f"Did not rediscover {mac} after remove; will retry next scan")
                return

        self.set_scan(False)
        time.sleep(0.4)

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
            set_alias(mac)
            log(f"{mac} HID profile connected!")
            time.sleep(1.5)
            rebind_once(self.attempted_hid)
        else:
            log(f"{mac} did not finish connecting — removing for clean retry")
            self.send(f"remove {mac}")

    def handle_line(self, line):
        m = DEV_EVENT_RE.search(line)
        if not m:
            return
        kind, mac, detail = m.group(1).upper(), m.group(2).upper(), m.group(3)
        if mac not in TARGET_MACS:
            return

        if "Connected: yes" in detail:
            self.connected.add(mac)
            set_alias(mac)
            log(f"Controller {mac} ({TARGET_ALIASES[mac]}) connected")
            return

        if "Connected: no" in detail:
            was_conn = mac in self.connected
            self.connected.discard(mac)
            self.cooldown[mac] = time.monotonic() + 2
            if was_conn or bt_info(mac)["exists"]:
                log(f"Controller {mac} ({TARGET_ALIASES[mac]}) disconnected — removing stale BlueZ entry")
                self.send(f"remove {mac}")
            return

        if mac not in self.connected and (kind == "NEW" or "RSSI:" in detail):
            self.pair_and_connect(mac)

    def run(self):
        self.startup_cleanup()
        next_toggle = time.monotonic()
        while self.proc.poll() is None:
            now = time.monotonic()
            if len(self.connected) < len(TARGET_MACS):
                if now >= next_toggle:
                    self.set_scan(not self.scanning)
                    next_toggle = now + (4.0 if self.scanning else 3.0)
            else:
                self.set_scan(False)

            for line in self.read_lines(0.25):
                self.handle_line(line)

        sys.exit(1)

if __name__ == "__main__":
    BtGuard().run()
