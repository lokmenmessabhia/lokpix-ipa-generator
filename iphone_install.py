"""The iPhone panel and the "Install on iPhone" pages. The work is done by lokpix-install.exe.

The two programs talk over a private pipe, one JSON object per line. See
installer-helper/src/main.rs for the messages.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading

import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

import ui

HELPER_NAME = "lokpix-install.exe"

PRIVACY = (
    "Your password is sent only to Apple and is not saved. Apple's sign-in also needs "
    "device data from a helper server, ani.iloader.app. That server does not get your "
    "Apple ID or password."
)

# What to do about each kind of error the helper reports.
ADVICE = {
    "locked": "Apple has locked this account. Unlock it at iforgot.apple.com, then try again.",
    "login": "Check your Apple ID and password. Too many wrong tries can lock the account.",
    "certificates": "This Apple ID already has the most certificates Apple allows.",
    "developer": "Apple refused the request. Sign in once at developer.apple.com and accept "
                 "any new agreement, then try again.",
    "bundle": "The app inside this .ipa cannot be signed.",
    "max_apps": "A free Apple ID can only have a few apps on an iPhone at once. "
                "Delete one that you installed this way, then try again.",
    "app_ids": "A free Apple ID can only register a few new apps each week. "
               "Try again in some days, or use another Apple ID.",
    "helper_server": "The helper server did not answer. Check your internet connection, "
                     "or try again later.",
    "no_service": "Install iTunes from Apple. It contains the driver Windows needs for an iPhone.",
    "trust": "Unlock the iPhone, tap Trust when it asks, then try again.",
    "device": "The connection to the iPhone failed. Unlock it, check the cable, "
              "and turn on Developer Mode if the panel on the right says it is off.",
}


def find_helper():
    """Path of lokpix-install.exe, or None (it is only built for Windows)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (
        os.path.join(getattr(sys, "_MEIPASS", here), HELPER_NAME),
        os.path.join(here, "installer-helper", "target", "release", HELPER_NAME),
    ):
        if os.path.isfile(path):
            return path
    return None


class Helper:
    """One run of lokpix-install.exe. Its messages arrive in self.events."""

    def __init__(self, exe, command):
        self.events = queue.Queue()
        self._temp = tempfile.mkdtemp(prefix="lokpix-install-")
        # The app is unpacked in the temporary folder; use one we can remove.
        env = dict(os.environ, TEMP=self._temp, TMP=self._temp)
        self._process = subprocess.Popen(
            [exe, command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        finished = False
        for line in self._process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            finished = finished or event.get("event") in ("done", "error")
            self.events.put(event)
        self._process.wait()
        shutil.rmtree(self._temp, ignore_errors=True)
        if not finished:
            self.events.put(
                {"event": "error", "kind": "other", "message": "The installer stopped early."}
            )

    def send(self, message):
        try:
            self._process.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
            self._process.stdin.flush()
        except OSError:
            pass  # it has stopped; the reader reports that

    def stop(self):
        if self._process.poll() is None:
            self._process.kill()


MODELS = {
    "8,1": "6s", "8,2": "6s Plus", "8,4": "SE", "9,1": "7", "9,3": "7", "9,2": "7 Plus",
    "9,4": "7 Plus", "10,1": "8", "10,4": "8", "10,2": "8 Plus", "10,5": "8 Plus", "10,3": "X",
    "10,6": "X", "11,2": "XS", "11,4": "XS Max", "11,6": "XS Max", "11,8": "XR", "12,1": "11",
    "12,3": "11 Pro", "12,5": "11 Pro Max", "12,8": "SE (2nd generation)", "13,1": "12 mini",
    "13,2": "12", "13,3": "12 Pro", "13,4": "12 Pro Max", "14,4": "13 mini", "14,5": "13",
    "14,2": "13 Pro", "14,3": "13 Pro Max", "14,6": "SE (3rd generation)", "14,7": "14",
    "14,8": "14 Plus", "15,2": "14 Pro", "15,3": "14 Pro Max", "15,4": "15", "15,5": "15 Plus",
    "16,1": "15 Pro", "16,2": "15 Pro Max", "17,1": "16 Pro", "17,2": "16 Pro Max", "17,3": "16",
    "17,4": "16 Plus", "17,5": "16e", "18,1": "17 Pro", "18,2": "17 Pro Max", "18,3": "17",
    "18,4": "Air",
}
HOME_BUTTON = {"8,1", "8,2", "8,4", "9,1", "9,2", "9,3", "9,4", "10,1", "10,2", "10,4", "10,5",
               "12,8", "14,6"}


def model_name(product_type):
    """"iPhone11,8" becomes "iPhone XR"; an unknown model keeps Apple's code."""
    code = (product_type or "").replace("iPhone", "")
    return f"iPhone {MODELS[code]}" if code in MODELS else product_type or "iPhone"


def connect_advice(devices, problem):
    if problem:
        return ADVICE.get(problem, "Windows cannot reach the iPhone. Connect it again.")
    if devices:
        return "Unlock the iPhone and tap Trust when it asks."
    return "Connect it with a cable and unlock it."


class IphonePanel(tk.Frame):
    """The right side of the window: the connected iPhone, kept up to date."""

    def __init__(self, parent, theme, helper_exe, on_change, on_developer_mode):
        super().__init__(parent, bg=ui.MIST, width=theme.px(300))
        self.pack_propagate(False)
        self.theme, self.exe, self.on_change = theme, helper_exe, on_change
        self.on_developer_mode = on_developer_mode
        self.width = theme.px(252)
        self.devices, self.problem = [], None
        self.shown = 0  # which one, when several are connected
        self.helper = None
        self._drawn = None
        self.body = tk.Frame(self, bg=ui.MIST)
        self.body.pack(padx=theme.px(24), pady=(theme.px(28), 0), fill="both", expand=True)
        self._draw()
        self._watch()

    # ------------------------------------------------------------ live data
    def _watch(self):
        try:
            self.helper = Helper(self.exe, "watch")
        except OSError:
            self.after(5000, self._watch)
            return
        self._poll()

    def _poll(self):
        while self.helper:
            try:
                event = self.helper.events.get_nowait()
            except queue.Empty:
                self.after(150, self._poll)
                return
            if event["event"] == "devices":
                self.devices, self.problem = event["items"], event["problem"]
                self._draw()
                self.on_change(self.devices, self.problem)
            elif event["event"] == "error":  # it stopped; start it again
                self.after(5000, self._watch)
                return

    def stop(self):
        if self.helper:
            self.helper.stop()
            self.helper = None

    # ------------------------------------------------------------ drawing
    def _label(self, text, gap=0, font=None, color=ui.INK):
        label = tk.Label(
            self.body, text=text, font=font or self.theme.body, fg=color, bg=ui.MIST, bd=0, padx=0,
            justify="left", anchor="w", wraplength=self.width,
        )
        label.pack(anchor="w", pady=(self.theme.px(gap), 0))
        return label

    def _draw(self):
        self.shown = min(self.shown, max(0, len(self.devices) - 1))
        device = self.devices[self.shown] if self.devices else None
        state = (device, self.problem, len(self.devices))
        if state == self._drawn:
            return
        self._drawn = state
        for child in self.body.winfo_children():
            child.destroy()
        ready = bool(device and device["ready"])
        self._picture = self._phone(device if ready else None)
        top = tk.Frame(self.body, bg=ui.MIST)
        top.pack(fill="x")
        tk.Label(top, image=self._picture, bg=ui.MIST, bd=0).pack(side="left")
        if len(self.devices) > 1:
            ui.Button(
                top, self.theme, f"Next iPhone ({self.shown + 1} of {len(self.devices)})",
                self._next, "quiet", ui.MIST,
            ).pack(side="right", anchor="n")
        if not ready:
            title = "Waiting for the iPhone" if device else "No iPhone connected"
            self._label(title, 18, (self.theme.title[0], 14))
            self._label(connect_advice(self.devices, self.problem), 4, color=ui.MUTED)
            return

        self._label(device["name"], 14, (self.theme.title[0], 14))
        total = device.get("disk_total")
        size = f", {round(total / 1e9)} GB" if total else ""
        self._label(f"{model_name(device.get('type'))}{size}", 1, color=ui.MUTED)
        battery, free = device.get("battery"), device.get("disk_free")
        if battery is not None:
            self._meter("Battery", f"{battery}%" + (", charging" if device.get("charging") else ""),
                        battery / 100)
        if total and free is not None:
            self._meter("Storage", f"{free / 1e9:.1f} GB free", 1 - free / total)

        table = tk.Frame(self.body, bg=ui.MIST)
        table.pack(fill="x", pady=(self.theme.px(14), 0))
        table.columnconfigure(1, weight=1)
        mode = device.get("developer_mode")
        health, heat = device.get("health"), device.get("temperature")
        build = f" ({device['build']})" if device.get("build") else ""
        rows = (
            ("Battery health", f"About {health}%" if health else None, None),
            ("Charge cycles", device.get("cycles"), None),
            ("Battery heat", f"{heat:.0f} °C" if heat else None, None),
            ("iOS", f"{device.get('ios')}{build}", None),
            ("Developer Mode", {True: "On", False: "Off"}.get(mode), None),
            ("Activation", _activation(device.get("activation")), None),
            ("Model", device.get("model"), None),
            ("Serial number", device.get("serial"), "copy"),
            ("IMEI", device.get("imei"), "copy"),
            ("UDID", device["udid"], "copy"),
        )
        for row, (name, value, copy) in enumerate(rows):
            if value in (None, ""):
                continue
            tk.Label(table, text=name, font=self.theme.small, fg=ui.MUTED, bg=ui.MIST, padx=0,
                     bd=0).grid(row=row, column=0, sticky="w", pady=self.theme.px(3))
            self._value(table, row, str(value), copy)
        self._label("Click a number to copy it.", 6, self.theme.small, ui.MUTED)
        if mode is False:
            ui.Button(
                self.body, self.theme, "Turn on Developer Mode",
                lambda: self.on_developer_mode(device["udid"]), "secondary", ui.MIST,
            ).pack(anchor="w", pady=(self.theme.px(10), 0))

    def _value(self, table, row, value, copy):
        short = value if len(value) <= 17 else f"{value[:8]}…{value[-6:]}"
        label = tk.Label(table, text=short, font=self.theme.small, bg=ui.MIST, padx=0, bd=0,
                         fg=ui.DEEP if copy else ui.INK, cursor="hand2" if copy else "")
        label.grid(row=row, column=1, sticky="e")
        if copy:
            def do_copy(_event):
                self.clipboard_clear()
                self.clipboard_append(value)
                label.configure(text="Copied")
                self.after(1200, lambda: label.winfo_exists() and label.configure(text=short))

            label.bind("<Button-1>", do_copy)

    def _meter(self, name, value, fraction):
        row = tk.Frame(self.body, bg=ui.MIST)
        row.pack(fill="x", pady=(self.theme.px(12), self.theme.px(5)))
        for text, side, color in ((name, "left", ui.INK), (value, "right", ui.MUTED)):
            tk.Label(row, text=text, font=self.theme.small, fg=color, bg=ui.MIST, padx=0, bd=0).pack(
                side=side
            )
        bar = ui.Progress(self.body, self.theme, self.width, back=ui.MIST, track="#D3E8F6")
        bar.pack(anchor="w")
        bar.set(fraction)

    def _next(self):
        self.shown = (self.shown + 1) % len(self.devices)
        self._draw()

    def _phone(self, device):
        """A drawing of the phone, with the home button, notch or island it really has."""
        k = 4
        width, height = self.theme.px(62) * k, self.theme.px(124) * k
        unit = width / 76
        code = ((device or {}).get("type") or "").replace("iPhone", "")
        image = Image.new("RGB", (width, height), ui.MIST)
        draw = ImageDraw.Draw(image)
        home = code in HOME_BUTTON
        radius = (11 if home else 15) * unit
        draw.rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=ui.INK if device else ui.LINE)
        edge = 3.2 * unit
        top = 17 * unit if home else edge
        box = tuple(round(v) for v in (edge, top, width - edge, height - top))
        mask = Image.new("L", image.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(box, 2 * unit if home else radius - edge, fill=255)
        screen = ui.gradient(width, height, ui.SKY, ui.DEEP, diagonal=True) if device else (
            Image.new("RGB", image.size, ui.WHITE)
        )
        image.paste(screen, (0, 0), mask)
        middle = width / 2
        if home:
            r = 5 * unit
            y = height - 8.5 * unit
            draw.ellipse((middle - r, y - r, middle + r, y + r), outline=ui.LINE, width=round(unit))
        elif device:
            major, _, minor = code.partition(",")
            island = (int(major or 0), int(minor or 0)) >= (15, 2) and code != "17,5"
            if island:
                draw.rounded_rectangle((middle - 10 * unit, 7 * unit, middle + 10 * unit, 13 * unit),
                                       3 * unit, fill=ui.INK)
            else:
                draw.rounded_rectangle((middle - 17 * unit, 0, middle + 17 * unit, 9 * unit),
                                       4 * unit, fill=ui.INK)
        return ImageTk.PhotoImage(
            image.resize((width // k, height // k), Image.LANCZOS), master=self
        )


def _activation(state):
    return {"Activated": "Activated", "Unactivated": "Not activated"}.get(state, state)


class Page(tk.Frame):
    """Fills the middle of the main window until close() is called."""

    def __init__(self, parent, theme, helper_exe, devices, on_close):
        super().__init__(parent, bg=ui.WHITE)
        self.theme, self.exe, self.on_close = theme, helper_exe, on_close
        self.devices, self.problem = devices
        self.width = theme.px(500)
        self.helper = None
        self.closed = False

    # ------------------------------------------------------------ small parts
    def _clear(self):
        for child in self.winfo_children():
            child.destroy()

    def _text(self, text, gap=0, font=None, color=ui.MUTED, parent=None):
        label = tk.Label(
            parent or self, text=text, font=font or self.theme.body, fg=color, bg=ui.WHITE,
            justify="left", anchor="w", wraplength=self.width, bd=0, padx=0,
        )
        label.pack(anchor="w", pady=(self.theme.px(gap), 0))
        return label

    def _title(self, text):
        return self._text(text, font=self.theme.title, color=ui.INK)

    def _notice(self, text, kind="error"):
        ui.notice(self, self.theme, text, self.width, kind).pack(
            anchor="w", fill="x", pady=(self.theme.px(12), 0)
        )

    def _field(self, label, variable, show=""):
        self._text(label, 12, self.theme.strong, ui.INK)
        field = ui.Field(self, self.theme, variable, self.width, show)
        field.pack(anchor="w", pady=(self.theme.px(5), 0))
        return field

    def _buttons(self, *buttons, gap=20):
        """buttons: (text, command, kind). Returns the first one."""
        row = tk.Frame(self, bg=ui.WHITE)
        row.pack(anchor="w", pady=(self.theme.px(gap), 0))
        made = [ui.Button(row, self.theme, *button) for button in buttons]
        for button in made:
            button.pack(side="left", padx=(0, self.theme.px(10)))
        return made[0]

    # ------------------------------------------------------------ the helper
    def _start(self, command, handler):
        self._stop_helper()
        try:
            self.helper = Helper(self.exe, command)
        except OSError as exc:
            self.after(0, handler, {"event": "error", "kind": "other",
                                    "message": f"Could not start the installer: {exc}"})
            return
        self._poll(self.helper, handler)

    def _poll(self, helper, handler):
        while not self.closed and helper is self.helper:
            try:
                event = helper.events.get_nowait()
            except queue.Empty:
                self.after(60, self._poll, helper, handler)
                return
            handler(event)
            if event["event"] in ("done", "error"):
                return

    def _stop_helper(self):
        if self.helper:
            self.helper.stop()
            self.helper = None

    def close(self):
        self.closed = True
        self._stop_helper()
        self.on_close()


class InstallView(Page):
    def __init__(self, parent, theme, helper_exe, devices, on_close, ipa, app_name, on_done,
                 on_developer_mode):
        super().__init__(parent, theme, helper_exe, devices, on_close)
        self.ipa, self.app_name = ipa, app_name
        self.on_done, self.on_developer_mode = on_done, on_developer_mode
        self.finished = False
        self.udid = None
        self.picker = None
        self.id_var = tk.StringVar(self)
        self.password_var = tk.StringVar(self)
        self.show_form()
        self.id_field.entry.focus_set()

    # ------------------------------------------------------------ first page
    def show_form(self, error=""):
        self._clear()
        self._title("Install on iPhone")
        self._text(f"{self.app_name} will be signed with your Apple ID and installed.", 4)
        if error:
            self._notice(error)

        self._text("iPhone", 14, self.theme.strong, ui.INK)
        self.device_area = tk.Frame(self, bg=ui.WHITE)
        self.device_area.pack(anchor="w", fill="x", pady=(self.theme.px(4), 0))

        self.id_field = self._field("Apple ID", self.id_var)
        self.password_field = self._field("Password", self.password_var, "•")
        self.id_field.entry.bind(
            "<Return>", lambda _e: self.password_field.entry.focus_set()
        )
        self.password_field.entry.bind("<Return>", lambda _e: self.install())
        self._text(PRIVACY, 12, self.theme.small)
        self.install_btn = self._buttons(
            ("Install", self.install, "primary"), ("Back", self.close, "secondary"), gap=16
        )
        self._show_devices()

    def set_devices(self, devices, problem):
        """Called whenever an iPhone is connected, unlocked or removed."""
        def key(items):
            return [(d["udid"], d["ready"], d.get("name"), d.get("ios")) for d in items]

        changed = (key(devices), problem) != (key(self.devices), self.problem)
        self.devices, self.problem = devices, problem
        if changed and self.device_area.winfo_exists():
            self._show_devices()

    def _show_devices(self):
        for child in self.device_area.winfo_children():
            child.destroy()
        previous = self.picker.value if self.picker else None
        self.picker = None
        ready = [d for d in self.devices if d["ready"]]
        if ready:
            known = [d["udid"] for d in ready]
            self.picker = ui.Choices(
                self.device_area, self.theme,
                [(d["udid"], d["name"], f"iOS {d['ios']}") for d in ready], self.width,
                previous if previous in known else known[0],
            )
            self.picker.pack(anchor="w")
        else:
            self._text(connect_advice(self.devices, self.problem), parent=self.device_area)
        self.install_btn.enable(self.picker is not None)

    # ------------------------------------------------------------ installing
    def install(self):
        if not self.picker:
            return
        apple_id, password = self.id_var.get().strip(), self.password_var.get()
        if not apple_id or not password:
            (self.password_field if apple_id else self.id_field).entry.focus_set()
            return
        udid = self.udid = self.picker.value
        self.password_var.set("")
        self.show_working("Starting…")
        self._start("install", self._on_install)
        if self.helper:
            self.helper.send(
                {"apple_id": apple_id, "password": password, "ipa": self.ipa, "udid": udid}
            )

    def show_working(self, text):
        self._clear()
        self._title(f"Installing {self.app_name}")
        self.working_label = self._text(text, 6)
        self.bar = ui.Progress(self, self.theme, self.width)
        self.bar.pack(anchor="w", pady=(self.theme.px(22), 0))
        self._text("Keep the iPhone connected and unlocked.", 18, self.theme.small)
        self._buttons(("Cancel", self.close, "secondary"))

    def _on_install(self, event):
        kind = event["event"]
        if kind == "status":
            self.working_label.configure(text=event["text"])
        elif kind == "progress":
            self.bar.set(event["value"])
        elif kind == "code":
            self.show_code(event)
        elif kind == "certificates":
            self.show_certificates(event["items"])
        elif kind == "done":
            self.show_done()
        elif kind == "error":
            advice = ADVICE.get(event["kind"], "")
            self.show_form("\n\n".join(x for x in (advice, _short(event["message"])) if x))

    def _answer(self, message, status):
        self.show_working(status)
        self.helper.send(message)

    def show_code(self, event):
        self._clear()
        self._title("Enter the code from Apple")
        where = "sent by text message." if event["sms"] else "shown on your Apple devices."
        self._text(f"Type the 6-digit code {where}", 6)
        if event.get("error"):
            self._notice(event["error"])
        code = tk.StringVar(self)
        field = ui.Field(self, self.theme, code, self.theme.px(190))
        field.entry.configure(font=(self.theme.title[0], 18), justify="center")
        field.pack(anchor="w", pady=(self.theme.px(18), 0))

        def submit(_event=None):
            digits = "".join(c for c in code.get() if c.isdigit())
            if digits:
                self._answer({"code": digits}, "Checking the code…")

        field.entry.bind("<Return>", submit)
        self._buttons(("Continue", submit, "primary"), ("Cancel", self.close, "secondary"))

        others = [
            (f"Send a text message to {n['number']}", {"sms": n["id"]})
            for n in event.get("numbers") or []
        ]
        if event["sms"] or event.get("unknown"):
            others.append(("Show the code on my Apple devices", {"devices": True}))
        if not event.get("unknown"):
            others.append(("Send a new code", {"resend": True}))
        self._text("No code?", 24, self.theme.strong, ui.INK)
        for text, message in others:
            ui.Button(
                self, self.theme, text,
                lambda m=message: self._answer(m, "Asking Apple for a code…"), "quiet",
            ).pack(anchor="w", pady=(self.theme.px(2), 0))
        field.entry.focus_set()

    def show_certificates(self, items):
        self._clear()
        self._title("Remove an old certificate?")
        self._text(
            "This Apple ID already has the most certificates Apple allows. To continue, one must "
            "be removed.", 6,
        )
        self._notice(
            "Apps signed with the one you remove, on this or another computer, stop opening "
            "until you install them again.", "warning",
        )
        picker = ui.Choices(
            self, self.theme,
            [(i["serial"], i.get("name") or "Certificate", i.get("machine") or "") for i in items],
            self.width,
        )
        picker.pack(anchor="w", pady=(self.theme.px(16), 0))

        def remove():
            if picker.value:
                self._answer({"revoke": [picker.value]}, "Removing the old certificate…")

        self._buttons(
            ("Remove and continue", remove, "primary"), ("Cancel", self.close, "secondary"), gap=14
        )

    def show_done(self):
        self.finished = True
        self.on_done()
        self._clear()
        self._title(f"{self.app_name} is on your iPhone")
        self._text("Before you open it the first time, do this on the iPhone:", 6)
        self._text("Trust your Apple ID", 16, self.theme.strong, ui.INK)
        self._text(
            "Settings > General > VPN & Device Management. Tap your Apple ID, then Trust.", 2
        )
        device = next((d for d in self.devices if d["udid"] == self.udid), {})
        off = device.get("developer_mode") is False
        if off:
            self._text("Turn on Developer Mode", 16, self.theme.strong, ui.INK)
            self._text("It is off on this iPhone, so the app cannot open yet.", 2)
        self._text(
            "With a free Apple ID the app stops opening after 7 days. To renew it, drop the .ipa "
            "file on this window and install it again.", 20, self.theme.small,
        )
        if off:
            self._buttons(
                ("Turn on Developer Mode", lambda: self.on_developer_mode(self.udid), "primary"),
                ("Finish", self.close, "secondary"),
            )
        else:
            self._buttons(("Finish", self.close, "primary"))

    def close(self):
        self.password_var.set("")
        super().close()


class DeveloperModeView(Page):
    """Turns on Developer Mode, which iOS 16 and newer need for apps like these."""

    def __init__(self, parent, theme, helper_exe, devices, on_close, udid):
        super().__init__(parent, theme, helper_exe, devices, on_close)
        self.finished = False
        self.udid = udid
        self.show_start()

    def set_devices(self, devices, problem):
        self.devices, self.problem = devices, problem
        if not self.finished and any(
            d["udid"] == self.udid and d.get("developer_mode") for d in devices
        ):
            self._stop_helper()
            self.show_on()

    def show_start(self, error=""):
        self._clear()
        self._title("Turn on Developer Mode")
        self._text(
            "On iOS 16 or newer, apps that you install yourself only open when Developer Mode "
            "is on.", 6,
        )
        if error:
            self._notice(error)
        self._notice(
            "Developer Mode makes the iPhone's protection weaker, so Apple keeps it off. You can "
            "turn it off again in Settings. The iPhone restarts once.", "warning",
        )
        self._buttons(("Turn on", self.turn_on, "primary"), ("Back", self.close, "secondary"))

    def turn_on(self):
        self._clear()
        self._title("Turn on Developer Mode")
        self._text("Asking the iPhone…", 6)
        self._buttons(("Cancel", self.close, "secondary"))
        self._start("developer-mode", self._on_event)
        if self.helper:
            self.helper.send({"udid": self.udid})

    def _on_event(self, event):
        kind = event["event"]
        if kind == "error":
            advice = ADVICE.get(event["kind"], "")
            self.show_start("\n\n".join(x for x in (advice, _short(event["message"])) if x))
        elif kind == "restarting":
            self.show_steps(
                "The iPhone is restarting",
                "Wait until it has started again, then unlock it.",
                "Tap Turn On when the iPhone asks about Developer Mode.",
            )
        elif event["result"] == "on":
            self.show_on()
        elif event["result"] == "confirm":
            self.show_steps(
                "Confirm it on the iPhone",
                "Unlock the iPhone.",
                "Tap Turn On when it asks about Developer Mode.",
            )
        else:
            self.show_steps(
                "Finish on the iPhone",
                "Open Settings > Privacy & Security.",
                "Scroll down, tap Developer Mode and turn it on.",
                "Tap Restart.",
                "After the restart, unlock the iPhone, tap Turn On and enter your passcode.",
                note="Your iPhone has a passcode, so Apple only lets you turn this on yourself. "
                     "If Settings was already open, close it and open it again.",
            )

    def show_steps(self, title, *steps, note=""):
        self._clear()
        self._title(title)
        if note:
            self._text(note, 6)
        for number, step in enumerate(steps, 1):
            self._text(f"{number}.  {step}", 14 if number == 1 else 8, color=ui.INK)
        self._text("This page changes by itself when Developer Mode is on.", 20, self.theme.small)
        self._buttons(("Close", self.close, "secondary"))

    def show_on(self):
        self.finished = True
        self._clear()
        self._title("Developer Mode is on")
        self._text("Apps that you install with LokPix can now open on this iPhone.", 6)
        self._buttons(("Finish", self.close, "primary"))


def _short(message, limit=300):
    """Keep the useful start of a long message."""
    text = " ".join(message.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
