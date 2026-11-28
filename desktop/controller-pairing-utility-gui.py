#!/usr/bin/env python3
import argparse
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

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

BG = "#1b1e23"
SURFACE = "#23272e"
ROW_HOVER = "#2d333b"
BORDER = "#323842"
TEXT = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#66c0f4"
GREEN = "#a4d007"
GOLD = "#f5c542"
DANGER = "#e05d5d"


def run_privileged(cmd, stdin_text=None):
    if os.geteuid() == 0:
        full_cmd = cmd
    else:
        chk = subprocess.run(
            ["sudo", "-n", "true"],
            capture_output=True,
            text=True,
        )
        prefix = ["sudo", "-n"] if chk.returncode == 0 else ["pkexec"]
        full_cmd = prefix + cmd
    return subprocess.run(
        full_cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=15,
    )


def write_text_root(path, content):
    py = (
        "import pathlib, sys; "
        "p = pathlib.Path(sys.argv[1]); "
        "p.parent.mkdir(parents=True, exist_ok=True); "
        "t = p.with_name(p.name + chr(46) + chr(116) + chr(109) + chr(112)); "
        "t.write_text(sys.stdin.read()); "
        "t.chmod(0o644); "
        "t.replace(p)"
    )
    res = run_privileged(["python3", "-c", py, str(path)], stdin_text=content)
    return res.returncode == 0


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
    except Exception:
        return {}


def write_config(controllers):
    payload = json.dumps({"controllers": controllers}, indent=2) + "\n"
    return write_text_root(CONFIG_PATH, payload)


def bt_info(mac):
    try:
        res = subprocess.run(
            ["bluetoothctl", "info", mac],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception:
        return {
            "exists": False,
            "connected": False,
            "name": "",
            "alias": "",
            "icon": "",
            "dev_class": "",
            "modalias": "",
        }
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
    run_privileged([
        "busctl", "set-property",
        "org.bluez", dev_path,
        "org.bluez.Device1", "Alias", "s", alias,
    ])


def get_connected_macs():
    try:
        res = subprocess.run(
            ["bluetoothctl", "devices", "Connected"],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except Exception:
        return []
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
        return max(0, rem)
    except Exception:
        return 0


def get_status():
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


def set_enabled(enabled):
    if not enabled and OPEN_FILE.exists():
        run_privileged(["rm", "-f", str(OPEN_FILE)])
    action = "start" if enabled else "stop"
    run_privileged(["systemctl", action, SERVICE])


def set_open_pairing(seconds):
    if seconds > 0:
        write_text_root(OPEN_FILE, str(time.time() + seconds) + "\n")
        run_privileged(["systemctl", "start", SERVICE])
    else:
        run_privileged(["rm", "-f", str(OPEN_FILE)])


def save_controller(mac, alias, remove_on_disconnect, favorite):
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


def toggle_favorite(mac):
    norm = mac.strip().upper()
    controllers = load_config()
    if norm not in controllers:
        return
    controllers[norm]["favorite"] = not controllers[norm]["favorite"]
    write_config(controllers)


def delete_controller(mac):
    norm = mac.strip().upper()
    controllers = load_config()
    if norm in controllers:
        del controllers[norm]
        write_config(controllers)


def launch_gui():
    import tkinter as tk

    class EditDialog(tk.Toplevel):
        def __init__(self, parent, mac, alias, remove_on_dc, favorite, is_existing, on_done):
            super().__init__(parent)
            self.mac = mac
            self.on_done = on_done
            self.title("Edit Controller" if is_existing else "Add Controller")
            self.configure(bg=BG)
            self.resizable(False, False)
            self.transient(parent)
            self.grab_set()

            pad = {"padx": 16}
            tk.Label(
                self,
                text="Edit Controller" if is_existing else "Add Controller",
                bg=BG,
                fg=TEXT,
                font=("Sans", 12, "bold"),
            ).pack(anchor="w", pady=(14, 2), **pad)

            tk.Label(
                self,
                text=f"MAC: {mac}",
                bg=BG,
                fg=MUTED,
                font=("Monospace", 9),
            ).pack(anchor="w", pady=(0, 10), **pad)

            tk.Label(self, text="Display Alias", bg=BG, fg=TEXT, font=("Sans", 10)).pack(
                anchor="w", **pad
            )
            self.alias_var = tk.StringVar(value=alias)
            entry = tk.Entry(
                self,
                textvariable=self.alias_var,
                bg=SURFACE,
                fg=TEXT,
                insertbackground=TEXT,
                relief="flat",
                highlightthickness=1,
                highlightbackground=BORDER,
                highlightcolor=ACCENT,
                width=34,
                font=("Sans", 10),
            )
            entry.pack(fill="x", pady=(4, 12), ipady=5, **pad)
            entry.focus_set()
            entry.select_range(0, "end")

            self.fav_var = tk.BooleanVar(value=favorite)
            tk.Checkbutton(
                self,
                text="Favorite (pin to top)",
                variable=self.fav_var,
                bg=BG,
                fg=TEXT,
                activebackground=BG,
                activeforeground=TEXT,
                selectcolor=SURFACE,
                font=("Sans", 10),
            ).pack(anchor="w", pady=(0, 6), **pad)

            self.rm_var = tk.BooleanVar(value=remove_on_dc)
            tk.Checkbutton(
                self,
                text="Forget on disconnect (NS-Input / Switch mode)",
                variable=self.rm_var,
                bg=BG,
                fg=TEXT,
                activebackground=BG,
                activeforeground=TEXT,
                selectcolor=SURFACE,
                font=("Sans", 10),
            ).pack(anchor="w", pady=(0, 2), **pad)

            tk.Label(
                self,
                text="Disable for X-Input, D-Input, DualSense, or Xbox controllers.",
                bg=BG,
                fg=MUTED,
                font=("Sans", 8),
            ).pack(anchor="w", pady=(0, 14), **pad)

            btn_row = tk.Frame(self, bg=BG)
            btn_row.pack(fill="x", pady=(0, 14), **pad)

            if is_existing:
                tk.Button(
                    btn_row,
                    text="Remove",
                    command=self.handle_delete,
                    bg=SURFACE,
                    fg=DANGER,
                    activebackground=ROW_HOVER,
                    activeforeground=DANGER,
                    relief="flat",
                    padx=10,
                    pady=5,
                    cursor="hand2",
                ).pack(side="left")

            tk.Button(
                btn_row,
                text="Save",
                command=self.handle_save,
                bg=ACCENT,
                fg="#111418",
                activebackground="#82cdf8",
                activeforeground="#111418",
                relief="flat",
                font=("Sans", 10, "bold"),
                padx=14,
                pady=5,
                cursor="hand2",
            ).pack(side="right")

            tk.Button(
                btn_row,
                text="Cancel",
                command=self.destroy,
                bg=SURFACE,
                fg=TEXT,
                activebackground=ROW_HOVER,
                activeforeground=TEXT,
                relief="flat",
                padx=12,
                pady=5,
                cursor="hand2",
            ).pack(side="right", padx=(0, 8))

            self.bind("<Return>", lambda _e: self.handle_save())
            self.bind("<Escape>", lambda _e: self.destroy())

            self.update_idletasks()
            x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")

        def handle_save(self):
            alias = self.alias_var.get()
            rm = self.rm_var.get()
            fav = self.fav_var.get()
            self.destroy()
            self.on_done("save", self.mac, alias, rm, fav)

        def handle_delete(self):
            self.destroy()
            self.on_done("delete", self.mac)

    class GuardApp:
        def __init__(self, root):
            self.root = root
            self.root.title("Controller Pairing Utility")
            self.root.configure(bg=BG)
            self.root.geometry("390x480")
            self.root.minsize(340, 380)

            self.active = False
            self.open_seconds = 0
            self.busy = False
            self.last_list_sig = None

            self.build_ui()
            self.poll_loop()

        def build_ui(self):
            header = tk.Frame(self.root, bg=BG)
            header.pack(fill="x", padx=16, pady=(14, 10))
            tk.Label(
                header,
                text="Controller Pairing Utility",
                bg=BG,
                fg=TEXT,
                font=("Sans", 13, "bold"),
            ).pack(side="left")

            self.badge = tk.Label(
                header,
                text="Idle",
                bg=SURFACE,
                fg=MUTED,
                font=("Sans", 9, "bold"),
                padx=8,
                pady=2,
            )
            self.badge.pack(side="right")

            controls = tk.Frame(
                self.root,
                bg=SURFACE,
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            controls.pack(fill="x", padx=16, pady=(0, 12))

            top_row = tk.Frame(controls, bg=SURFACE)
            top_row.pack(fill="x", padx=12, pady=(10, 6))
            text_col = tk.Frame(top_row, bg=SURFACE)
            text_col.pack(side="left", fill="x", expand=True)

            tk.Label(
                text_col,
                text="Pairing Mode (Saved)",
                bg=SURFACE,
                fg=TEXT,
                font=("Sans", 10, "bold"),
            ).pack(anchor="w")
            self.mode_desc = tk.Label(
                text_col,
                text="Idle (default Bluetooth behavior)",
                bg=SURFACE,
                fg=MUTED,
                font=("Sans", 8),
            )
            self.mode_desc.pack(anchor="w")

            self.toggle_btn = tk.Button(
                top_row,
                text="OFF",
                width=5,
                command=self.on_toggle,
                bg=ROW_HOVER,
                fg=MUTED,
                activebackground=BORDER,
                activeforeground=TEXT,
                relief="flat",
                font=("Sans", 9, "bold"),
                pady=4,
                cursor="hand2",
            )
            self.toggle_btn.pack(side="right")

            self.open_btn = tk.Button(
                controls,
                text="Pair Any Gamepad (60s)",
                command=self.on_open_pairing,
                bg=ROW_HOVER,
                fg=TEXT,
                activebackground=BORDER,
                activeforeground=TEXT,
                relief="flat",
                font=("Sans", 10),
                pady=6,
                cursor="hand2",
            )
            self.open_btn.pack(fill="x", padx=12, pady=(4, 12))

            list_hdr = tk.Frame(self.root, bg=BG)
            list_hdr.pack(fill="x", padx=16, pady=(0, 6))
            tk.Label(
                list_hdr,
                text="CONTROLLERS",
                bg=BG,
                fg=MUTED,
                font=("Sans", 9, "bold"),
            ).pack(side="left")
            tk.Label(
                list_hdr,
                text="Click to edit  •  ★ to pin",
                bg=BG,
                fg=MUTED,
                font=("Sans", 8),
            ).pack(side="right")

            list_box = tk.Frame(
                self.root,
                bg=SURFACE,
                highlightthickness=1,
                highlightbackground=BORDER,
            )
            list_box.pack(fill="both", expand=True, padx=16, pady=(0, 14))

            self.canvas = tk.Canvas(
                list_box,
                bg=SURFACE,
                highlightthickness=0,
                bd=0,
            )
            scrollbar = tk.Scrollbar(
                list_box,
                orient="vertical",
                command=self.canvas.yview,
                bg=SURFACE,
                troughcolor=BG,
                activebackground=BORDER,
                relief="flat",
                width=10,
            )
            self.list_inner = tk.Frame(self.canvas, bg=SURFACE)
            self.list_window = self.canvas.create_window(
                (0, 0), window=self.list_inner, anchor="nw"
            )
            self.canvas.configure(yscrollcommand=scrollbar.set)

            self.canvas.pack(side="left", fill="both", expand=True, padx=4, pady=4)
            scrollbar.pack(side="right", fill="y")

            self.list_inner.bind(
                "<Configure>",
                lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
            )
            self.canvas.bind(
                "<Configure>",
                lambda e: self.canvas.itemconfigure(self.list_window, width=e.width),
            )
            list_box.bind("<Enter>", self.bind_scroll)
            list_box.bind("<Leave>", self.unbind_scroll)

        def bind_scroll(self, _event=None):
            self.root.bind_all("<Button-4>", lambda _e: self.canvas.yview_scroll(-1, "units"))
            self.root.bind_all("<Button-5>", lambda _e: self.canvas.yview_scroll(1, "units"))
            self.root.bind_all(
                "<MouseWheel>",
                lambda e: self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"),
            )

        def unbind_scroll(self, _event=None):
            self.root.unbind_all("<Button-4>")
            self.root.unbind_all("<Button-5>")
            self.root.unbind_all("<MouseWheel>")

        def set_busy(self, state):
            self.busy = state
            btn_state = "disabled" if state else "normal"
            self.toggle_btn.configure(state=btn_state)
            self.open_btn.configure(state=btn_state)

        def run_action(self, fn):
            if self.busy:
                return
            self.set_busy(True)

            def worker():
                try:
                    fn()
                    data = get_status()
                finally:
                    self.root.after(0, lambda: self.finish_action(data if "data" in locals() else None))

            threading.Thread(target=worker, daemon=True).start()

        def finish_action(self, data):
            self.set_busy(False)
            if data is not None:
                self.apply_status(data)

        def on_toggle(self):
            target = not self.active
            self.run_action(lambda: set_enabled(target))

        def on_open_pairing(self):
            secs = 0 if self.open_seconds > 0 else 60
            self.run_action(lambda: set_open_pairing(secs))

        def on_toggle_fav(self, mac):
            self.run_action(lambda: toggle_favorite(mac))

        def on_modal_done(self, action, *args):
            if action == "save":
                self.run_action(lambda: save_controller(*args))
            elif action == "delete":
                self.run_action(lambda: delete_controller(*args))

        def open_edit(self, mac, alias, remove_on_dc, favorite, is_existing):
            EditDialog(
                self.root,
                mac,
                alias,
                remove_on_dc,
                favorite,
                is_existing,
                self.on_modal_done,
            )

        def poll_loop(self):
            def worker():
                try:
                    data = get_status()
                except Exception:
                    data = None
                if data is not None:
                    self.root.after(0, lambda: self.apply_status(data))
                self.root.after(2000, self.poll_loop)

            threading.Thread(target=worker, daemon=True).start()

        def apply_status(self, data):
            self.active = data["active"]
            self.open_seconds = data["open_seconds"]

            if self.active:
                self.badge.configure(text="Scanning", fg=GREEN)
                self.mode_desc.configure(text="Scanning — turn off once connected")
                self.toggle_btn.configure(text="ON", bg=GREEN, fg="#111418")
            else:
                self.badge.configure(text="Idle", fg=MUTED)
                self.mode_desc.configure(text="Idle (default Bluetooth behavior)")
                self.toggle_btn.configure(text="OFF", bg=ROW_HOVER, fg=MUTED)

            if self.open_seconds > 0:
                self.open_btn.configure(
                    text=f"Cancel Open Pairing ({self.open_seconds}s)",
                    bg=ACCENT,
                    fg="#111418",
                )
            else:
                self.open_btn.configure(
                    text="Pair Any Gamepad (60s)",
                    bg=ROW_HOVER,
                    fg=TEXT,
                )

            sig = json.dumps([data["unsaved"], data["saved"]], sort_keys=True)
            if sig == self.last_list_sig:
                return
            self.last_list_sig = sig

            for child in self.list_inner.winfo_children():
                child.destroy()

            if not data["unsaved"] and not data["saved"]:
                tk.Label(
                    self.list_inner,
                    text="No controllers yet.\nUse Pair Any Gamepad above to add one.",
                    bg=SURFACE,
                    fg=MUTED,
                    justify="center",
                    font=("Sans", 9),
                    pady=24,
                ).pack(fill="x")
                return

            for u in data["unsaved"]:
                self.add_row(
                    label=u["name"],
                    status="Save",
                    status_color=ACCENT,
                    dimmed=False,
                    star_text="+",
                    star_color=ACCENT,
                    on_star=None,
                    on_click=lambda item=u: self.open_edit(
                        item["mac"], item["name"], item["suggested_remove"], False, False
                    ),
                )

            for c in data["saved"]:
                self.add_row(
                    label=c["alias"],
                    status="Connected" if c["connected"] else "Offline",
                    status_color=GREEN if c["connected"] else MUTED,
                    dimmed=not c["connected"],
                    star_text="★" if c["favorite"] else "☆",
                    star_color=GOLD if c["favorite"] else BORDER,
                    on_star=lambda m=c["mac"]: self.on_toggle_fav(m),
                    on_click=lambda item=c: self.open_edit(
                        item["mac"],
                        item["alias"],
                        item["remove_on_disconnect"],
                        item["favorite"],
                        True,
                    ),
                )

        def add_row(self, label, status, status_color, dimmed, star_text, star_color, on_star, on_click):
            row = tk.Frame(self.list_inner, bg=SURFACE, cursor="hand2")
            row.pack(fill="x", padx=4, pady=1)

            star = tk.Label(
                row,
                text=star_text,
                bg=SURFACE,
                fg=star_color,
                font=("Sans", 11, "bold"),
                width=2,
                cursor="hand2",
            )
            star.pack(side="left", padx=(4, 2), pady=5)

            name_lbl = tk.Label(
                row,
                text=label,
                bg=SURFACE,
                fg=MUTED if dimmed else TEXT,
                font=("Sans", 10),
                anchor="w",
            )
            name_lbl.pack(side="left", fill="x", expand=True, padx=(2, 8), pady=5)

            status_lbl = tk.Label(
                row,
                text=status,
                bg=SURFACE,
                fg=status_color,
                font=("Sans", 9),
                anchor="e",
            )
            status_lbl.pack(side="right", padx=(0, 8), pady=5)

            widgets = (row, star, name_lbl, status_lbl)

            def set_bg(color):
                for w in widgets:
                    w.configure(bg=color)

            for w in widgets:
                w.bind("<Enter>", lambda _e: set_bg(ROW_HOVER))
                w.bind("<Leave>", lambda _e: set_bg(SURFACE))

            if on_star:
                star.bind("<Button-1>", lambda _e: on_star())
            else:
                star.bind("<Button-1>", lambda _e: on_click())

            for w in (row, name_lbl, status_lbl):
                w.bind("<Button-1>", lambda _e: on_click())

    root = tk.Tk()
    GuardApp(root)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(
        prog="controller-pairing-utility",
        description="Controller Pairing Utility desktop GUI and CLI",
    )
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("on", help="Start saved-controller pairing mode")
    sub.add_parser("off", help="Stop pairing mode and open pairing")
    p_open = sub.add_parser("open", help="Open gamepad pairing for N seconds (default 60)")
    p_open.add_argument("seconds", nargs="?", type=int, default=60)
    sub.add_parser("status", help="Show daemon and controller status")
    args = parser.parse_args()

    if args.cmd == "on":
        set_enabled(True)
        print("Pairing mode ON")
    elif args.cmd == "off":
        set_enabled(False)
        print("Pairing mode OFF")
    elif args.cmd == "open":
        set_open_pairing(args.seconds)
        print(f"Open gamepad pairing enabled for {args.seconds}s")
    elif args.cmd == "status":
        st = get_status()
        state = "active" if st["active"] else "inactive"
        rem = st["open_seconds"]
        open_msg = f" (open pairing: {rem}s left)" if rem > 0 else ""
        print(f"Service: {state}{open_msg}")
        for u in st["unsaved"]:
            uname = u["name"]
            umac = u["mac"]
            print(f"  [+] {uname} ({umac}) - Unsaved")
        for c in st["saved"]:
            star = "★" if c["favorite"] else " "
            conn = "Connected" if c["connected"] else "Offline"
            alias = c["alias"]
            print(f"  {star} {alias} - {conn}")
    else:
        launch_gui()


if __name__ == "__main__":
    main()
