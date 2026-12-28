"""The "Install on iPhone" pages. The work is done by lokpix-install.exe.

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
              "and on iOS 16 or newer turn on Settings > Privacy & Security > Developer Mode.",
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
            finished = finished or event.get("event") in ("done", "error", "devices")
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


class InstallView(tk.Frame):
    """Fills the right side of the main window until close() is called."""

    def __init__(self, parent, theme, ipa, app_name, helper_exe, on_close, on_done):
        super().__init__(parent, bg=ui.WHITE)
        self.theme, self.ipa, self.app_name, self.exe = theme, ipa, app_name, helper_exe
        self.on_close, self.on_done = on_close, on_done
        self.width = theme.px(500)
        self.helper = None
        self.devices = []
        self.closed = False
        self.picker = None
        self.id_var = tk.StringVar(self)
        self.password_var = tk.StringVar(self)
        self.show_form()
        self.refresh_devices()
        self.id_field.entry.focus_set()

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

    # ------------------------------------------------------------ first page
    def show_form(self, error=""):
        self._clear()
        self._title("Install on iPhone")
        self._text(f"{self.app_name} will be signed with your Apple ID and installed.", 4)
        if error:
            self._notice(error)

        top = tk.Frame(self, bg=ui.WHITE, width=self.width)
        top.pack(fill="x", pady=(self.theme.px(14), 0))
        tk.Label(top, text="iPhone", font=self.theme.strong, fg=ui.INK, bg=ui.WHITE, padx=0).pack(
            side="left"
        )
        ui.Button(top, self.theme, "Look again", self.refresh_devices, "quiet").pack(side="right")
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

    def refresh_devices(self):
        self._show_devices("Looking for an iPhone…")
        self._start("devices", self._on_devices)

    def _on_devices(self, event):
        if event["event"] == "devices":
            self.devices = event["items"]
            self._show_devices()
        elif event["event"] == "error":
            self.devices = []
            self._show_devices(ADVICE.get(event["kind"], event["message"]))

    def _show_devices(self, message=""):
        for child in self.device_area.winfo_children():
            child.destroy()
        previous = self.picker.value if self.picker else None
        self.picker = None
        ready = [d for d in self.devices if d["ready"]]
        if ready and not message:
            known = [d["udid"] for d in ready]
            self.picker = ui.Choices(
                self.device_area, self.theme,
                [(d["udid"], d["name"], f"iOS {d['ios']}") for d in ready], self.width,
                previous if previous in known else known[0],
            )
            self.picker.pack(anchor="w")
        else:
            if not message and self.devices:
                message = "Unlock the iPhone, tap Trust when it asks, then choose Look again."
            message = message or "Connect the iPhone with a cable and unlock it, then choose Look again."
            self._text(message, parent=self.device_area)
        self.install_btn.enable(self.picker is not None)

    # ------------------------------------------------------------ installing
    def install(self):
        if not self.picker:
            return
        apple_id, password = self.id_var.get().strip(), self.password_var.get()
        if not apple_id or not password:
            (self.password_field if apple_id else self.id_field).entry.focus_set()
            return
        udid = self.picker.value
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
        self.on_done()
        self._clear()
        self._title(f"{self.app_name} is on your iPhone")
        self._text("Before you open it the first time, do this on the iPhone:", 6)
        for title, text in (
            ("Trust your Apple ID",
             "Settings > General > VPN & Device Management. Tap your Apple ID, then Trust."),
            ("Turn on Developer Mode (iOS 16 or newer)",
             "Settings > Privacy & Security > Developer Mode."),
        ):
            self._text(title, 16, self.theme.strong, ui.INK)
            self._text(text, 2)
        self._text(
            "With a free Apple ID the app stops opening after 7 days. To renew it, drop the .ipa "
            "file on this window and install it again.", 20, self.theme.small,
        )
        self._buttons(("Finish", self.close, "primary"))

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
            if event["event"] in ("done", "error", "devices"):
                return

    def _stop_helper(self):
        if self.helper:
            self.helper.stop()
            self.helper = None

    def close(self):
        self.closed = True
        self._stop_helper()
        self.password_var.set("")
        self.on_close()


def _short(message, limit=300):
    """Keep the useful start of a long message."""
    text = " ".join(message.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
