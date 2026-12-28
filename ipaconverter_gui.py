"""LokPix IPA Generator - the desktop window."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import webbrowser

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from ipaconverter import (
    APP_NAME,
    ConverterError,
    OutputExistsError,
    __version__,
    format_size,
    generate,
)

APP_TITLE = APP_NAME
APP_ID = "LokPix.IPAGenerator"
HOME_URL = "https://github.com/lokmenmessabhia/lokpix-ipa-generator"

BG = "#F1F5F3"
CARD = "#FFFFFF"
BORDER = "#D3DEDA"
TEXT = "#12302B"
MUTED = "#5A706A"
ACCENT = "#0E6B5A"
ACCENT_HOVER = "#0A5749"
ACCENT_PRESSED = "#08473C"
DISABLED_BG = "#E3EAE7"
DISABLED_FG = "#93A39E"
ERROR = "#B3261E"
WARNING = "#8A5A00"
SUCCESS = "#0E6B5A"
FONT = "Segoe UI"
SEMIBOLD = "Segoe UI Semibold"


def asset(name):
    """Path of a bundled file: in the built exe, the source tree or a pip install."""
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for path in (
        os.path.join(here, "assets", name),
        os.path.join(sys.prefix, "share", "lokpix-ipa-generator", name),
    ):
        if os.path.isfile(path):
            return path
    return None


def _prepare_windows():
    """Sharp text on scaled displays, and our own icon on the taskbar."""
    if os.name != "nt":
        return
    import ctypes

    for call in (
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(1),
        lambda: ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID),
    ):
        try:
            call()
        except Exception:
            pass


def launch_external(args, cwd=None):
    """Start another program without leaking the built exe's own environment.

    PyInstaller points Tcl/Tk and the DLL search path at its private files.
    Another program that inherits those can load the wrong libraries.
    """
    env = dict(os.environ)
    frozen_dir = getattr(sys, "_MEIPASS", None)
    if frozen_dir:
        for key in list(env):
            if key.startswith("_PYI") or key in ("TCL_LIBRARY", "TK_LIBRARY"):
                del env[key]
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    set_dll_dir = None
    if frozen_dir and os.name == "nt":
        import ctypes

        set_dll_dir = ctypes.windll.kernel32.SetDllDirectoryW
        set_dll_dir(None)
    try:
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) if os.name == "nt" else 0
        subprocess.Popen(args, cwd=cwd, env=env, creationflags=flags, close_fds=True)
    finally:
        if set_dll_dir:
            set_dll_dir(ctypes.c_wchar_p(frozen_dir))


def find_sideloadly():
    """Locate sideloadly.exe: SIDELOADLY_PATH, common folders, PATH, App Paths."""
    candidates = []
    env = os.environ.get("SIDELOADLY_PATH", "").strip().strip('"')
    if env:
        candidates.append(env)
    for base in (
        os.environ.get("LOCALAPPDATA"),
        os.environ.get("APPDATA"),
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
    ):
        if base:
            candidates.append(os.path.join(base, "Sideloadly", "sideloadly.exe"))
            candidates.append(os.path.join(base, "Sideloadly", "Sideloadly.exe"))
    on_path = shutil.which("sideloadly")
    if on_path:
        candidates.append(on_path)
    if os.name == "nt":
        try:
            import winreg

            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for sub in (
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\sideloadly.exe",
                    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\sideloadly.exe",
                ):
                    try:
                        with winreg.OpenKey(root, sub) as key:
                            val, _ = winreg.QueryValueEx(key, None)
                            if val:
                                candidates.append(str(val).strip('"'))
                    except OSError:
                        pass
        except Exception:
            pass
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


class App:
    FIELDS = ("Version", "Bundle ID", "Minimum iOS", "Contents", "Saved to")

    def __init__(self, root=None):
        _prepare_windows()
        self.root = root or tk.Tk()
        self.root.withdraw()
        self.scale = self.root.winfo_fpixels("1i") / 96
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        self._last_output = None
        self._sideloadly_exe = None
        self._busy = False
        self._events = queue.Queue()
        self._logo = self._load_logo(52)

        self.name_var = tk.StringVar()
        self.warning_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready.")
        self.field_vars = {name: tk.StringVar() for name in self.FIELDS}

        self._setup_style()
        self._set_window_icon()
        self._build()
        self.root.bind("<Control-o>", lambda _e: self.import_zip())
        self.root.bind("<Control-Shift-O>", lambda _e: self.import_folder())
        self.root.bind("<F1>", lambda _e: self.show_about())
        self._center(self.px(720), self.px(560))
        self.root.minsize(self.px(620), self.px(540))
        self.root.deiconify()

    def px(self, n):
        return round(n * self.scale)

    def _center(self, width, height):
        x = (self.root.winfo_screenwidth() - width) // 2
        y = max(0, (self.root.winfo_screenheight() - height) // 2 - self.px(20))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    # ---------------------------------------------------------------- styling
    def _setup_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)

        def label(name, bg, fg, size, family=FONT):
            style.configure(name, background=bg, foreground=fg, font=(family, size))

        label("Title.TLabel", BG, TEXT, 19, SEMIBOLD)
        label("Sub.TLabel", BG, MUTED, 10)
        label("Name.TLabel", CARD, TEXT, 16, SEMIBOLD)
        label("Body.TLabel", CARD, MUTED, 10)
        label("Key.TLabel", CARD, MUTED, 10)
        label("Value.TLabel", CARD, TEXT, 10)
        label("Warning.TLabel", CARD, WARNING, 10)

        def button(name, bg, fg, hover, pressed, border, font, pad):
            style.configure(
                name,
                background=bg,
                foreground=fg,
                font=font,
                padding=(self.px(pad[0]), self.px(pad[1])),
                borderwidth=1,
                relief="raised",
                bordercolor=border,
                lightcolor=bg,
                darkcolor=bg,
                focuscolor=fg,
                focusthickness=1,
            )
            states = [("disabled", DISABLED_BG), ("pressed", pressed), ("active", hover)]
            style.map(
                name,
                background=states,
                lightcolor=states,
                darkcolor=states,
                bordercolor=[("disabled", DISABLED_BG)],
                foreground=[("disabled", DISABLED_FG)],
                relief=[("pressed", "raised")],
            )

        button("Primary.TButton", ACCENT, "#FFFFFF", ACCENT_HOVER, ACCENT_PRESSED,
               ACCENT, (SEMIBOLD, 11), (20, 10))
        button("Secondary.TButton", CARD, TEXT, "#E9F0ED", "#DCE7E2",
               "#B9C9C3", (FONT, 11), (18, 10))
        button("Send.TButton", ACCENT, "#FFFFFF", ACCENT_HOVER, ACCENT_PRESSED,
               ACCENT, (SEMIBOLD, 10), (16, 7))
        button("Small.TButton", CARD, TEXT, "#E9F0ED", "#DCE7E2",
               "#B9C9C3", (FONT, 10), (16, 7))
        button("Quiet.TButton", BG, MUTED, "#E3EAE7", "#D6E0DC",
               BG, (FONT, 10), (10, 5))
        style.configure(
            "Work.Horizontal.TProgressbar",
            background=ACCENT,
            troughcolor=BORDER,
            bordercolor=BORDER,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            borderwidth=0,
            thickness=self.px(6),
        )

    def _load_logo(self, size):
        path = asset("logo.png")
        if not path:
            return None
        try:
            # The source is 256 px wide; Tk can only shrink by whole-number steps.
            image = tk.PhotoImage(master=self.root, file=path)
            return image.subsample(max(1, round(256 / self.px(size))))
        except tk.TclError:
            return None

    def _set_window_icon(self):
        ico = asset("lokpix.ico")
        if os.name == "nt" and ico:
            try:
                self.root.iconbitmap(default=ico)
                return
            except tk.TclError:
                pass
        if self._logo:
            self.root.iconphoto(True, self._logo)

    # ---------------------------------------------------------------- layout
    def _build(self):
        px = self.px
        page = ttk.Frame(self.root, padding=(px(28), px(24), px(28), px(16)))
        page.pack(fill="both", expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        if self._logo:
            tk.Label(header, image=self._logo, bg=BG, bd=0).grid(
                row=0, column=0, rowspan=2, padx=(0, px(14))
            )
        ttk.Label(header, text=APP_TITLE, style="Title.TLabel").grid(
            row=0, column=1, sticky="sw"
        )
        ttk.Label(
            header,
            text="Package a compiled iOS .app into an .ipa file.",
            style="Sub.TLabel",
        ).grid(row=1, column=1, sticky="nw")
        ttk.Button(
            header, text="About", style="Quiet.TButton", command=self.show_about
        ).grid(row=0, column=2, sticky="ne")

        actions = ttk.Frame(page)
        actions.grid(row=1, column=0, sticky="w", pady=(px(22), px(18)))
        self.import_btn = ttk.Button(
            actions,
            text="Import zipped .app…",
            style="Primary.TButton",
            command=self.import_zip,
        )
        self.import_btn.pack(side="left")
        self.folder_btn = ttk.Button(
            actions,
            text="Import .app folder…",
            style="Secondary.TButton",
            command=self.import_folder,
        )
        self.folder_btn.pack(side="left", padx=(px(10), 0))

        border = tk.Frame(
            page, bg=CARD, highlightbackground=BORDER, highlightcolor=BORDER, highlightthickness=1
        )
        border.grid(row=2, column=0, sticky="nsew")
        self.empty = ttk.Frame(border, style="Card.TFrame", padding=px(24))
        ttk.Label(self.empty, text="No app imported yet", style="Name.TLabel").pack(anchor="w")
        self.empty_text = ttk.Label(
            self.empty,
            text=(
                "Import a zip that contains an .app bundle, or the .app folder itself. "
                "The .ipa is saved next to it.\n\n"
                "The app must already be compiled for iPhone. The .ipa still has to be "
                "signed, for example with Sideloadly, before an iPhone will install it."
            ),
            style="Body.TLabel",
            justify="left",
        )
        self.empty_text.pack(anchor="w", pady=(px(8), 0), fill="x")
        self.empty.pack(fill="both", expand=True)

        self.card = card = ttk.Frame(border, style="Card.TFrame", padding=px(24))
        card.columnconfigure(1, weight=1)
        self.name_label = ttk.Label(card, textvariable=self.name_var, style="Name.TLabel")
        self.name_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, px(10)))
        self.value_labels = []
        for row, name in enumerate(self.FIELDS, start=1):
            ttk.Label(card, text=name, style="Key.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, px(24)), pady=px(3)
            )
            value = ttk.Label(
                card, textvariable=self.field_vars[name], style="Value.TLabel", justify="left"
            )
            value.grid(row=row, column=1, sticky="nw", pady=px(3))
            self.value_labels.append(value)
        self.warning_label = ttk.Label(
            card, textvariable=self.warning_var, style="Warning.TLabel", justify="left"
        )
        self.warning_label.grid(row=7, column=0, columnspan=2, sticky="w", pady=(px(10), 0))
        self.warning_label.grid_remove()
        card.rowconfigure(8, weight=1)
        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=9, column=0, columnspan=2, sticky="sw", pady=(px(16), 0))
        self.sideload_btn = ttk.Button(
            buttons,
            text="Send to Sideloadly",
            style="Send.TButton",
            command=self.send_to_sideloadly,
        )
        self.sideload_btn.pack(side="left")
        self.open_btn = ttk.Button(
            buttons,
            text="Open output folder",
            style="Small.TButton",
            command=self.open_output_folder,
        )
        self.open_btn.pack(side="left", padx=(px(10), 0))
        border.bind("<Configure>", self._rewrap)

        footer = ttk.Frame(page)
        footer.grid(row=3, column=0, sticky="ew", pady=(px(14), 0))
        footer.columnconfigure(0, weight=1)
        self.status_label = tk.Label(
            footer, textvariable=self.status_var, bg=BG, fg=MUTED, font=(FONT, 10), anchor="w", padx=0, bd=0
        )
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.progress = ttk.Progressbar(
            footer, style="Work.Horizontal.TProgressbar", length=px(180), maximum=1.0
        )
        self.progress.grid(row=0, column=1, sticky="e")
        self.progress.grid_remove()

    def _rewrap(self, event):
        inner = event.width - 2 * self.px(24) - 4
        self.empty_text.configure(wraplength=inner)
        self.name_label.configure(wraplength=inner)
        self.warning_label.configure(wraplength=inner)
        for label in self.value_labels:
            label.configure(wraplength=max(self.px(200), inner - self.px(130)))

    # ---------------------------------------------------------------- actions
    def import_zip(self):
        if self._busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a zipped .app bundle",
            filetypes=[("Zip files", "*.zip"), ("All files", "*.*")],
        )
        if path:
            self.convert_path(path)

    def import_folder(self):
        if self._busy:
            return
        path = filedialog.askdirectory(
            parent=self.root, title="Choose an .app folder", mustexist=True
        )
        if path:
            self.convert_path(path)

    def convert_path(self, path, overwrite=False):
        """Convert in the background, so the window keeps responding."""
        if self._busy:
            return
        self._set_busy(True)
        self._set_status(f"Packaging {os.path.basename(os.path.normpath(path))}…")
        threading.Thread(target=self._work, args=(path, overwrite), daemon=True).start()
        self._poll(path)

    def _work(self, path, overwrite):
        def progress(fraction):
            self._events.put(("progress", fraction))

        try:
            self._events.put(("done", generate(path, None, overwrite, progress)))
        except OutputExistsError as exc:
            self._events.put(("exists", exc.path))
        except ConverterError as exc:
            self._events.put(("error", str(exc)))
        except Exception as exc:
            self._events.put(("error", f"Unexpected error: {exc}"))

    def _poll(self, path):
        while True:
            try:
                kind, value = self._events.get_nowait()
            except queue.Empty:
                self.root.after(40, self._poll, path)
                return
            if kind == "progress":
                self.progress["value"] = value
                continue
            self._set_busy(False)
            if kind == "done":
                self._show_result(value)
            elif kind == "exists":
                self._ask_overwrite(path, value)
            else:
                self._set_status("The .ipa was not created.", ERROR)
                text = value[:1].upper() + value[1:]
                messagebox.showerror(APP_TITLE, text, parent=self.root)
            return

    def _ask_overwrite(self, path, ipa):
        folder, name = os.path.split(ipa)
        if messagebox.askyesno(
            APP_TITLE,
            f"{name} already exists in:\n{folder}\n\nReplace it?",
            icon="warning",
            default="no",
            parent=self.root,
        ):
            self.convert_path(path, overwrite=True)
        else:
            self._set_status("Cancelled. The existing .ipa was kept.")

    def _show_result(self, result):
        values = (
            result.version,
            result.bundle_id,
            result.minimum_ios and f"iOS {result.minimum_ios}",
            f"{result.files} files, {result.execs} executables, {format_size(result.bytes)}",
            result.output,
        )
        self.name_var.set(result.name)
        for name, value in zip(self.FIELDS, values):
            self.field_vars[name].set(value or "Not set")
        self.warning_var.set("\n".join(result.warnings))
        if result.warnings:
            self.warning_label.grid()
        else:
            self.warning_label.grid_remove()
        self._last_output = result.output
        self.empty.pack_forget()
        self.card.pack(fill="both", expand=True)
        name = os.path.basename(result.output)
        self._set_status(f"{name} is ready ({format_size(result.size)}).", SUCCESS)

    def _output_ready(self):
        if self._last_output and os.path.isfile(self._last_output):
            return True
        self._set_status("The .ipa is no longer there. Import the app again.", ERROR)
        return False

    def send_to_sideloadly(self):
        if not self._output_ready():
            return
        exe = self._sideloadly_exe or find_sideloadly()
        if not exe or not os.path.isfile(exe):
            if not messagebox.askokcancel(
                APP_TITLE,
                "Sideloadly was not found on this computer.\n\n"
                "It is a separate program that you install yourself. "
                "If you already have it, press OK and choose sideloadly.exe.",
                parent=self.root,
            ):
                return
            exe = filedialog.askopenfilename(
                parent=self.root,
                title="Find sideloadly.exe",
                filetypes=[("Sideloadly", "sideloadly.exe"), ("Programs", "*.exe")],
            )
            if not exe:
                return
        try:
            launch_external([exe, self._last_output], cwd=os.path.dirname(exe))
        except OSError as exc:
            self._set_status("Could not start Sideloadly.", ERROR)
            messagebox.showerror(
                APP_TITLE, f"Could not start Sideloadly:\n{exc}", parent=self.root
            )
            return
        self._sideloadly_exe = exe
        self._set_status("Sent to Sideloadly. Sign and install it from there.", SUCCESS)

    def open_output_folder(self):
        if not self._output_ready():
            return
        path = os.path.normpath(self._last_output)
        try:
            if os.name == "nt":
                launch_external(f'explorer /select,"{path}"')
            elif sys.platform == "darwin":
                launch_external(["open", "-R", path])
            else:
                launch_external(["xdg-open", os.path.dirname(path)])
        except OSError as exc:
            self._set_status(f"Could not open the folder: {exc}", ERROR)

    def show_about(self):
        if messagebox.askyesno(
            f"About {APP_TITLE}",
            f"{APP_TITLE}\nVersion {__version__}\n\n"
            "Packages a compiled iOS .app bundle into an .ipa file. "
            "It does not compile or sign apps.\n\n"
            "Not affiliated with Apple or Sideloadly.\n\n"
            "Open the project page on GitHub?",
            icon="info",
            default="no",
            parent=self.root,
        ):
            webbrowser.open(HOME_URL)

    # ---------------------------------------------------------------- helpers
    def _set_busy(self, busy):
        self._busy = busy
        state = ["disabled"] if busy else ["!disabled"]
        for button in (self.import_btn, self.folder_btn, self.open_btn, self.sideload_btn):
            button.state(state)
        self.progress["value"] = 0
        if busy:
            self.progress.grid()
        else:
            self.progress.grid_remove()

    def _set_status(self, text, color=MUTED):
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def run(self):
        self.root.mainloop()


def main():
    app = App()
    # A file or folder dropped on the exe (or its shortcut) is converted at once.
    if len(sys.argv) > 1:
        app.root.after(100, app.convert_path, sys.argv[1])
    app.run()


if __name__ == "__main__":
    main()
