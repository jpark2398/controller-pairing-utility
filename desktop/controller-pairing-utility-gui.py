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
SOCKET_NAME = "controller-pairing-utility-tray"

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
    data = {}
    if CONFIG_PATH.exists():
        try:
            loaded = json.loads(CONFIG_PATH.read_text())
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            pass
    data["controllers"] = controllers
    payload = json.dumps(data, indent=2) + "\n"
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


def launch_gui(start_hidden=False):
    from PyQt6.QtCore import QObject, QPointF, Qt, QTimer, pyqtSignal
    from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket
    from PyQt6.QtWidgets import (
        QApplication,
        QCheckBox,
        QDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMenu,
        QPushButton,
        QScrollArea,
        QSystemTrayIcon,
        QVBoxLayout,
        QWidget,
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Controller Pairing Utility")
    app.setDesktopFileName("controller-pairing-utility")
    app.setQuitOnLastWindowClosed(False)

    # Single-instance check: focus existing tray app instead of spawning duplicates
    probe = QLocalSocket()
    probe.connectToServer(SOCKET_NAME)
    if probe.waitForConnected(200):
        probe.write(b"tray" if start_hidden else b"show")
        probe.flush()
        probe.waitForBytesWritten(200)
        probe.disconnectFromServer()
        sys.exit(0)

    def build_icon(mode="idle", size=64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = size / 24.0
        painter.scale(scale, scale)

        pad_pen = QPen(QColor("#ffffff"), 1.8)
        pad_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pad_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pad_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        pad = QPainterPath()
        pad.moveTo(6.5, 4.8)
        pad.lineTo(17.5, 4.8)
        pad.cubicTo(20.2, 4.8, 22.0, 6.8, 22.3, 10.0)
        pad.lineTo(22.7, 14.8)
        pad.cubicTo(22.9, 17.2, 21.1, 18.8, 19.2, 17.6)
        pad.lineTo(16.7, 15.9)
        pad.cubicTo(16.1, 15.5, 15.4, 15.3, 14.7, 15.3)
        pad.lineTo(9.3, 15.3)
        pad.cubicTo(8.6, 15.3, 7.9, 15.5, 7.3, 15.9)
        pad.lineTo(4.8, 17.6)
        pad.cubicTo(2.9, 18.8, 1.1, 17.2, 1.3, 14.8)
        pad.lineTo(1.7, 10.0)
        pad.cubicTo(2.0, 6.8, 3.8, 4.8, 6.5, 4.8)
        pad.closeSubpath()
        painter.drawPath(pad)

        bt_pen = QPen(QColor("#ffffff"), 1.5)
        bt_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        bt_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(bt_pen)

        bt = QPainterPath()
        bt.moveTo(9.7, 8.5)
        bt.lineTo(14.3, 11.7)
        bt.lineTo(12.0, 13.3)
        bt.lineTo(12.0, 6.9)
        bt.lineTo(14.3, 8.5)
        bt.lineTo(9.7, 11.7)
        painter.drawPath(bt)

        if mode in ("saved", "open"):
            dot_color = ACCENT if mode == "open" else GREEN
            painter.setPen(QPen(QColor(BG), 1.2))
            painter.setBrush(QColor(dot_color))
            painter.drawEllipse(QPointF(19.6, 19.6), 3.0, 3.0)

        painter.end()
        return QIcon(pix)

    icons = {
        "idle": build_icon("idle"),
        "saved": build_icon("saved"),
        "open": build_icon("open"),
    }
    app.setWindowIcon(icons["idle"])

    app.setStyleSheet(
        f"QWidget {{ background-color: {BG}; color: {TEXT}; font-size: 13px; }}"
        f"QFrame#card {{ background-color: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}"
        f"QLineEdit {{ background-color: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px 8px; }}"
        f"QLineEdit:focus {{ border-color: {ACCENT}; }}"
        f"QCheckBox {{ spacing: 8px; background: transparent; }}"
        f"QScrollArea {{ background: transparent; border: none; }}"
        f"QScrollBar:vertical {{ background: {SURFACE}; width: 8px; margin: 2px; border-radius: 4px; }}"
        f"QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 24px; }}"
        f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}"
        f"QMenu {{ background-color: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}"
        f"QMenu::item {{ padding: 6px 20px; border-radius: 4px; }}"
        f"QMenu::item:selected {{ background-color: {ROW_HOVER}; }}"
        f"QMenu::item:disabled {{ color: {MUTED}; }}"
        f"QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}"
    )

    class Signals(QObject):
        status_ready = pyqtSignal(dict)
        action_done = pyqtSignal(object)

    class EditDialog(QDialog):
        def __init__(self, parent, mac, alias, remove_on_dc, favorite, is_existing, on_done):
            super().__init__(parent)
            self.mac = mac
            self.on_done = on_done
            self.setWindowTitle("Edit Controller" if is_existing else "Add Controller")
            self.setModal(True)
            self.setFixedWidth(360)

            layout = QVBoxLayout(self)
            layout.setContentsMargins(16, 16, 16, 16)
            layout.setSpacing(10)

            title = QLabel("Edit Controller" if is_existing else "Add Controller")
            title.setStyleSheet("font-size: 15px; font-weight: 700;")
            layout.addWidget(title)

            mac_lbl = QLabel(f"MAC: {mac}")
            mac_lbl.setStyleSheet(f"color: {MUTED}; font-family: monospace; font-size: 11px;")
            layout.addWidget(mac_lbl)

            alias_lbl = QLabel("Display Alias")
            layout.addWidget(alias_lbl)

            self.alias_edit = QLineEdit(alias)
            self.alias_edit.selectAll()
            layout.addWidget(self.alias_edit)

            self.fav_cb = QCheckBox("Favorite (pin to top)")
            self.fav_cb.setChecked(favorite)
            layout.addWidget(self.fav_cb)

            self.rm_cb = QCheckBox("Forget on disconnect (NS-Input / Switch)")
            self.rm_cb.setChecked(remove_on_dc)
            layout.addWidget(self.rm_cb)

            hint = QLabel("Disable for X-Input, D-Input, DualSense, or Xbox controllers.")
            hint.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
            hint.setWordWrap(True)
            layout.addWidget(hint)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(8)

            if is_existing:
                rm_btn = QPushButton("Remove")
                rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                rm_btn.setStyleSheet(
                    f"QPushButton {{ background: {SURFACE}; color: {DANGER}; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px 12px; }}"
                    f"QPushButton:hover {{ background: {ROW_HOVER}; }}"
                )
                rm_btn.clicked.connect(self.handle_delete)
                btn_row.addWidget(rm_btn)

            btn_row.addStretch(1)

            cancel_btn = QPushButton("Cancel")
            cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            cancel_btn.setStyleSheet(
                f"QPushButton {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px 14px; }}"
                f"QPushButton:hover {{ background: {ROW_HOVER}; }}"
            )
            cancel_btn.clicked.connect(self.reject)
            btn_row.addWidget(cancel_btn)

            save_btn = QPushButton("Save")
            save_btn.setDefault(True)
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setStyleSheet(
                f"QPushButton {{ background: {ACCENT}; color: #111418; font-weight: 700; border: none; border-radius: 5px; padding: 6px 16px; }}"
                f"QPushButton:hover {{ background: #82cdf8; }}"
            )
            save_btn.clicked.connect(self.handle_save)
            btn_row.addWidget(save_btn)

            layout.addSpacing(4)
            layout.addLayout(btn_row)

        def handle_save(self):
            self.on_done(
                "save",
                self.mac,
                self.alias_edit.text(),
                self.rm_cb.isChecked(),
                self.fav_cb.isChecked(),
            )
            self.accept()

        def handle_delete(self):
            self.on_done("delete", self.mac)
            self.accept()

    class ControllerRow(QFrame):
        def __init__(self, label, status, status_color, dimmed, star_text, star_color, on_star, on_click):
            super().__init__()
            self.on_click = on_click
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setStyleSheet(
                f"QFrame {{ background: transparent; border-radius: 5px; }}"
                f"QFrame:hover {{ background: {ROW_HOVER}; }}"
            )

            row = QHBoxLayout(self)
            row.setContentsMargins(6, 5, 10, 5)
            row.setSpacing(6)

            star_btn = QPushButton(star_text)
            star_btn.setFixedWidth(24)
            star_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            star_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {star_color}; font-size: 14px; font-weight: 700; padding: 0px; }}"
            )
            star_btn.clicked.connect(lambda _checked=False: (on_star() if on_star else on_click()))
            row.addWidget(star_btn)

            name_lbl = QLabel(label)
            name_lbl.setStyleSheet(
                f"background: transparent; color: {MUTED if dimmed else TEXT}; font-size: 13px;"
            )
            row.addWidget(name_lbl, 1)

            status_lbl = QLabel(status)
            status_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            status_lbl.setStyleSheet(
                f"background: transparent; color: {status_color}; font-size: 12px;"
            )
            row.addWidget(status_lbl)

        def mousePressEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                self.on_click()
            super().mousePressEvent(event)

    class MainWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Controller Pairing Utility")
            self.setWindowIcon(icons["idle"])
            self.resize(390, 480)
            self.setMinimumSize(340, 380)

            self.active = False
            self.open_seconds = 0
            self.busy = False
            self.polling = False
            self.force_quit = False
            self.last_list_sig = None
            self.current_icon_mode = "idle"

            self.signals = Signals()
            self.signals.status_ready.connect(self.apply_status)
            self.signals.action_done.connect(self.finish_action)

            self.build_ui()
            self.build_tray()

            self.timer = QTimer(self)
            self.timer.timeout.connect(self.poll_once)
            self.timer.start(2000)
            self.poll_once()

        def build_ui(self):
            root = QVBoxLayout(self)
            root.setContentsMargins(16, 14, 16, 14)
            root.setSpacing(12)

            header = QHBoxLayout()
            title = QLabel("Controller Pairing Utility")
            title.setStyleSheet("font-size: 15px; font-weight: 700;")
            header.addWidget(title)
            header.addStretch(1)

            self.badge = QLabel("Idle")
            self.badge.setStyleSheet(
                f"background: {SURFACE}; color: {MUTED}; border: 1px solid {BORDER}; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
            )
            header.addWidget(self.badge)
            root.addLayout(header)

            card = QFrame()
            card.setObjectName("card")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(12, 10, 12, 12)
            card_lay.setSpacing(10)

            top_row = QHBoxLayout()
            mode_col = QVBoxLayout()
            mode_col.setSpacing(2)
            mode_title = QLabel("Pairing Mode (Saved)")
            mode_title.setStyleSheet("background: transparent; font-weight: 700;")
            self.mode_desc = QLabel("Idle (default Bluetooth behavior)")
            self.mode_desc.setStyleSheet(f"background: transparent; color: {MUTED}; font-size: 11px;")
            mode_col.addWidget(mode_title)
            mode_col.addWidget(self.mode_desc)
            top_row.addLayout(mode_col, 1)

            self.toggle_btn = QPushButton("OFF")
            self.toggle_btn.setFixedWidth(56)
            self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.toggle_btn.clicked.connect(self.on_toggle)
            top_row.addWidget(self.toggle_btn)
            card_lay.addLayout(top_row)

            self.open_btn = QPushButton("Pair Any Gamepad (60s)")
            self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.open_btn.clicked.connect(self.on_open_pairing)
            card_lay.addWidget(self.open_btn)
            root.addWidget(card)

            list_hdr = QHBoxLayout()
            sec_lbl = QLabel("CONTROLLERS")
            sec_lbl.setStyleSheet(f"color: {MUTED}; font-size: 11px; font-weight: 700;")
            hint_lbl = QLabel("Click to edit  •  ★ to pin")
            hint_lbl.setStyleSheet(f"color: {MUTED}; font-size: 11px;")
            list_hdr.addWidget(sec_lbl)
            list_hdr.addStretch(1)
            list_hdr.addWidget(hint_lbl)
            root.addLayout(list_hdr)

            list_card = QFrame()
            list_card.setObjectName("card")
            list_card_lay = QVBoxLayout(list_card)
            list_card_lay.setContentsMargins(4, 4, 4, 4)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            self.list_container = QWidget()
            self.list_container.setStyleSheet(f"background-color: {SURFACE};")
            self.list_layout = QVBoxLayout(self.list_container)
            self.list_layout.setContentsMargins(2, 2, 2, 2)
            self.list_layout.setSpacing(2)
            self.list_layout.addStretch(1)
            scroll.setWidget(self.list_container)
            list_card_lay.addWidget(scroll)
            root.addWidget(list_card, 1)

            self.style_controls()

        def build_tray(self):
            self.tray = QSystemTrayIcon(icons["idle"], self)
            self.tray.setToolTip("Controller Pairing Utility — Idle")

            menu = QMenu()
            self.tray_status_act = QAction("Status: Idle", menu)
            self.tray_status_act.setEnabled(False)
            menu.addAction(self.tray_status_act)
            menu.addSeparator()

            self.tray_toggle_act = QAction("Pairing Mode (Saved)", menu)
            self.tray_toggle_act.setCheckable(True)
            self.tray_toggle_act.triggered.connect(self.on_tray_toggle)
            menu.addAction(self.tray_toggle_act)

            self.tray_open_act = QAction("Pair Any Gamepad (60s)", menu)
            self.tray_open_act.triggered.connect(self.on_open_pairing)
            menu.addAction(self.tray_open_act)

            menu.addSeparator()
            show_act = QAction("Show / Hide Window", menu)
            show_act.triggered.connect(self.toggle_window)
            menu.addAction(show_act)

            quit_act = QAction("Quit", menu)
            quit_act.triggered.connect(self.quit_app)
            menu.addAction(quit_act)

            self.tray.setContextMenu(menu)
            self.tray.activated.connect(self.on_tray_activated)
            self.tray.show()

        def on_tray_activated(self, reason):
            if reason in (
                QSystemTrayIcon.ActivationReason.Trigger,
                QSystemTrayIcon.ActivationReason.DoubleClick,
            ):
                self.toggle_window()

        def toggle_window(self):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_and_focus()

        def show_and_focus(self):
            self.show()
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
            self.raise_()
            self.activateWindow()

        def closeEvent(self, event):
            if self.force_quit or not self.tray.isVisible():
                event.accept()
            else:
                event.ignore()
                self.hide()

        def quit_app(self):
            self.force_quit = True
            self.tray.hide()
            app.quit()

        def style_controls(self):
            if self.active:
                self.badge.setText("Scanning")
                self.badge.setStyleSheet(
                    f"background: {SURFACE}; color: {GREEN}; border: 1px solid {BORDER}; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
                )
                self.mode_desc.setText("Scanning — turn off once connected")
                self.toggle_btn.setText("ON")
                self.toggle_btn.setStyleSheet(
                    f"QPushButton {{ background: {GREEN}; color: #111418; font-weight: 700; border: none; border-radius: 5px; padding: 6px; }}"
                )
            else:
                self.badge.setText("Idle")
                self.badge.setStyleSheet(
                    f"background: {SURFACE}; color: {MUTED}; border: 1px solid {BORDER}; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
                )
                self.mode_desc.setText("Idle (default Bluetooth behavior)")
                self.toggle_btn.setText("OFF")
                self.toggle_btn.setStyleSheet(
                    f"QPushButton {{ background: {ROW_HOVER}; color: {MUTED}; font-weight: 700; border: 1px solid {BORDER}; border-radius: 5px; padding: 6px; }}"
                    f"QPushButton:hover {{ color: {TEXT}; }}"
                )

            if self.open_seconds > 0:
                self.open_btn.setText(f"Cancel Open Pairing ({self.open_seconds}s)")
                self.open_btn.setStyleSheet(
                    f"QPushButton {{ background: {ACCENT}; color: #111418; font-weight: 700; border: none; border-radius: 5px; padding: 7px; }}"
                )
            else:
                self.open_btn.setText("Pair Any Gamepad (60s)")
                self.open_btn.setStyleSheet(
                    f"QPushButton {{ background: {ROW_HOVER}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 7px; }}"
                    f"QPushButton:hover {{ background: {BORDER}; }}"
                )

        def set_busy(self, state):
            self.busy = state
            self.toggle_btn.setEnabled(not state)
            self.open_btn.setEnabled(not state)
            self.tray_toggle_act.setEnabled(not state)
            self.tray_open_act.setEnabled(not state)

        def run_action(self, fn):
            if self.busy:
                return
            self.set_busy(True)

            def worker():
                data = None
                try:
                    fn()
                    data = get_status()
                finally:
                    self.signals.action_done.emit(data)

            threading.Thread(target=worker, daemon=True).start()

        def finish_action(self, data):
            self.set_busy(False)
            if isinstance(data, dict):
                self.apply_status(data)

        def on_toggle(self):
            target = not self.active
            self.run_action(lambda: set_enabled(target))

        def on_tray_toggle(self, checked):
            self.run_action(lambda: set_enabled(checked))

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
            dlg = EditDialog(
                self,
                mac,
                alias,
                remove_on_dc,
                favorite,
                is_existing,
                self.on_modal_done,
            )
            dlg.exec()

        def poll_once(self):
            if self.polling:
                return
            self.polling = True

            def worker():
                try:
                    data = get_status()
                    self.signals.status_ready.emit(data)
                except Exception:
                    pass
                finally:
                    self.polling = False

            threading.Thread(target=worker, daemon=True).start()

        def apply_status(self, data):
            self.active = data["active"]
            self.open_seconds = data["open_seconds"]
            self.style_controls()

            connected_cnt = sum(1 for c in data["saved"] if c["connected"]) + len(data["unsaved"])
            if self.open_seconds > 0:
                icon_mode = "open"
                status_text = f"Open Pairing ({self.open_seconds}s)"
            elif self.active:
                icon_mode = "saved"
                status_text = "Scanning (Saved)"
            else:
                icon_mode = "idle"
                status_text = "Idle"

            if icon_mode != self.current_icon_mode:
                self.current_icon_mode = icon_mode
                self.tray.setIcon(icons[icon_mode])

            self.tray.setToolTip(f"Controller Pairing Utility — {status_text} ({connected_cnt} connected)")
            self.tray_status_act.setText(f"Status: {status_text}")

            self.tray_toggle_act.blockSignals(True)
            self.tray_toggle_act.setChecked(self.active)
            self.tray_toggle_act.blockSignals(False)

            if self.open_seconds > 0:
                self.tray_open_act.setText(f"Cancel Open Pairing ({self.open_seconds}s)")
            else:
                self.tray_open_act.setText("Pair Any Gamepad (60s)")

            sig = json.dumps([data["unsaved"], data["saved"]], sort_keys=True)
            if sig == self.last_list_sig:
                return
            self.last_list_sig = sig

            while self.list_layout.count():
                item = self.list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()

            if not data["unsaved"] and not data["saved"]:
                empty = QLabel("No controllers yet.\nUse Pair Any Gamepad above to add one.")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setStyleSheet(f"background: transparent; color: {MUTED}; padding: 24px;")
                self.list_layout.addWidget(empty)
                self.list_layout.addStretch(1)
                return

            for u in data["unsaved"]:
                row = ControllerRow(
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
                self.list_layout.addWidget(row)

            for c in data["saved"]:
                row = ControllerRow(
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
                self.list_layout.addWidget(row)

            self.list_layout.addStretch(1)

    window = MainWindow()

    QLocalServer.removeServer(SOCKET_NAME)
    server = QLocalServer()
    server.listen(SOCKET_NAME)

    def on_new_connection():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(200)
        msg = bytes(conn.readAll()).decode(errors="ignore").strip()
        conn.disconnectFromServer()
        if msg != "tray":
            window.show_and_focus()

    server.newConnection.connect(on_new_connection)

    if not start_hidden:
        window.show()

    sys.exit(app.exec())


def main():
    parser = argparse.ArgumentParser(
        prog="controller-pairing-utility",
        description="Controller Pairing Utility desktop tray/GUI and CLI",
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Start minimized directly to the system tray",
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
        launch_gui(start_hidden=args.tray)


if __name__ == "__main__":
    main()
