"""LokPix IPA Generator - the desktop window."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import webbrowser

import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageTk

import ui
from iphone_install import DeveloperModeView, InstallView, IphonePanel, find_helper
from ipaconverter import (
    APP_NAME,
    ConverterError,
    OutputExistsError,
    __version__,
    format_size,
    generate,
    read_ipa,
)

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # dropping files is optional
    DND_FILES = TkinterDnD = None

APP_TITLE = APP_NAME
APP_ID = "LokPix.IPAGenerator"
HOME_URL = "https://github.com/lokmenmessabhia/lokpix-ipa-generator"
STEPS = ("Choose your app", "Make the .ipa", "Install on iPhone")


def asset(name):
    """Path of a bundled file: in the built exe, the source tree or a pip install."""
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for path in (
        os.path.join(here, "assets", name),
        os.path.join(sys.prefix, "share", "lokpix-ipa-generator", name),
    ):
        if os.path.isfile(path):
            return path
    raise FileNotFoundError(name)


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


def _new_root():
    if TkinterDnD:
        try:
            return TkinterDnD.Tk()
        except (RuntimeError, tk.TclError):
            pass
    return tk.Tk()


class BrandPanel(tk.Canvas):
    """The left side: the logo, and how far the user has come."""

    def __init__(self, parent, theme, on_about):
        self.theme = theme
        super().__init__(parent, width=theme.px(264), bd=0, highlightthickness=0, bg=ui.OCEAN)
        self.step = 0
        self.on_about = on_about
        with Image.open(asset("mark-white.png")) as mark:
            height = theme.px(196)
            self._mark = mark.convert("RGBA").resize(
                (round(mark.width * height / mark.height), height), Image.LANCZOS
            )
        self.bind("<Configure>", lambda _e: self._draw())

    def set_step(self, step):
        """Steps before this one are finished; 3 means all are."""
        self.step = step
        self._draw()

    def _background(self, width, height):
        k = 2
        image = ui.gradient(width * k, height * k, ui.SKY, ui.DEEP, diagonal=True)
        # The sweep in the corner of the LokPix artwork, one shade lighter.
        shade = Image.new("L", image.size, 0)
        r = round(width * k * 1.55)
        ImageDraw.Draw(shade).ellipse(
            (round(width * k * 0.30), height * k - round(r * 0.62),
             round(width * k * 0.30) + 2 * r, height * k - round(r * 0.62) + 2 * r),
            fill=26,
        )
        image.paste(Image.new("RGB", image.size, "white"), (0, 0), shade)
        return image.resize((width, height), Image.LANCZOS)

    def _draw(self):
        width, height = self.winfo_width(), self.winfo_height()
        if width < 10 or height < 10:
            return
        px = self.theme.px
        self.delete("all")
        left = px(32)
        image = self._background(width, height)
        image.paste(self._mark, (left, px(34)), self._mark)

        top = height - px(196)
        dots = ImageDraw.Draw(image)
        small = px(22)
        for i in range(len(STEPS)):
            # Drawn four times larger, then reduced, for smooth circles.
            dot = Image.new("RGBA", (small * 4, small * 4), (255, 255, 255, 0))
            draw = ImageDraw.Draw(dot)
            box = (6, 6, small * 4 - 7, small * 4 - 7)
            if i < self.step:
                draw.ellipse(box, fill="white")
                s = small * 4
                draw.line(
                    [(s * .29, s * .52), (s * .44, s * .67), (s * .72, s * .36)],
                    fill=ui.DEEP, width=max(6, s // 11), joint="curve",
                )
            elif i == self.step:
                draw.ellipse(box, outline="white", width=9)
                m = small * 4 * 0.33
                draw.ellipse((m, m, small * 4 - m, small * 4 - m), fill="white")
            else:
                draw.ellipse(box, outline=(255, 255, 255, 150), width=6)
            dot = dot.resize((small, small), Image.LANCZOS)
            y = top + i * px(38)
            if i:
                x = left + small // 2
                dots.line([(x, y - px(38) + small + px(3)), (x, y - px(4))], fill="#A9CDEB", width=px(2))
            image.paste(dot, (left, y), dot)

        self._image = ImageTk.PhotoImage(image)
        self.create_image(0, 0, image=self._image, anchor="nw")
        self.create_text(left, px(246), text="LokPix", font=self.theme.brand, fill="white", anchor="nw")
        self.create_text(
            left + px(1), px(290), text="IPA Generator", font=self.theme.body, fill="white", anchor="nw"
        )
        for i, name in enumerate(STEPS):
            self.create_text(
                left + small + px(12), top + i * px(38) + small // 2, text=name, anchor="w",
                font=self.theme.strong if i == self.step else self.theme.body, fill="white",
            )
        about = self.create_text(
            left, height - px(34), text=f"About version {__version__}", font=self.theme.small,
            fill="white", anchor="w",
        )
        self.tag_bind(about, "<Button-1>", lambda _e: self.on_about())
        self.tag_bind(about, "<Enter>", lambda _e: self.configure(cursor="hand2"))
        self.tag_bind(about, "<Leave>", lambda _e: self.configure(cursor=""))


class App:
    def __init__(self, root=None):
        _prepare_windows()
        self.root = root or _new_root()
        self.root.withdraw()
        self.theme = ui.Theme(self.root)
        self.width = self.theme.px(500)
        self.root.title(APP_TITLE)
        self.root.configure(bg=ui.WHITE)
        self.result = None
        self.view = None
        self._busy = False
        self._events = queue.Queue()
        self._set_window_icon()

        px = self.theme.px
        self.panel = BrandPanel(self.root, self.theme, self.show_about)
        self.panel.pack(side="left", fill="y")
        self.page = tk.Frame(self.root, bg=ui.WHITE, padx=px(38), pady=px(34))
        self.page.pack(side="left", fill="both", expand=True)

        helper = find_helper()
        self.iphone = None
        if helper:
            self.iphone = IphonePanel(
                self.root, self.theme, helper, self._on_devices, self.turn_on_developer_mode
            )
            self.iphone.pack(side="right", fill="y")

        self.root.bind("<Control-o>", lambda _e: self.choose_file())
        self.root.bind("<Control-Shift-O>", lambda _e: self.choose_folder())
        self.root.bind("<F1>", lambda _e: self.show_about())
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        if DND_FILES and hasattr(self.root, "drop_target_register"):
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)
        self.show_start()

        width, height = px(264) + self.width + 2 * px(38), px(690)
        if self.iphone:
            width += px(300)
        x = (self.root.winfo_screenwidth() - width) // 2
        y = max(0, (self.root.winfo_screenheight() - height) // 2 - px(24))
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(width, height)
        self.root.deiconify()

    def _set_window_icon(self):
        try:
            self.root.iconbitmap(default=asset("lokpix.ico"))
        except tk.TclError:  # not Windows
            self._icon = tk.PhotoImage(master=self.root, file=asset("logo.png"))
            self.root.iconphoto(True, self._icon)

    # ---------------------------------------------------------------- pages
    def _new_page(self, step):
        for child in self.page.winfo_children():
            child.destroy()
        self.view = None
        self.panel.set_step(step)

    def _text(self, text, gap=0, font=None, color=ui.MUTED, parent=None):
        label = tk.Label(
            parent or self.page, text=text, font=font or self.theme.body, fg=color, bg=ui.WHITE,
            justify="left", anchor="w", wraplength=self.width, bd=0, padx=0,
        )
        label.pack(anchor="w", pady=(self.theme.px(gap), 0))
        return label

    def _title(self, text):
        return self._text(text, font=self.theme.title, color=ui.INK)

    def show_start(self, error=""):
        self._new_page(0)
        px = self.theme.px
        self._title("Choose your app")
        self._text("LokPix turns it into an .ipa and can install it on your iPhone.", 4)
        if error:
            ui.notice(self.page, self.theme, error, self.width).pack(
                anchor="w", fill="x", pady=(px(14), 0)
            )
        height = px(300)
        zone = tk.Canvas(
            self.page, width=self.width, height=height, bg=ui.WHITE, bd=0, highlightthickness=0
        )
        zone.pack(anchor="w", pady=(px(22), 0))
        self._zone_image = ui.rounded(
            self.width, height, px(18), ui.MIST, ui.OCEAN, px(2), dash=px(8)
        )
        zone.create_image(0, 0, image=self._zone_image, anchor="nw")
        middle = self.width // 2
        lead = "Drop it here" if DND_FILES else "Pick it from this computer"
        zone.create_text(middle, px(76), text=lead, font=(self.theme.title[0], 18), fill=ui.INK)
        zone.create_text(
            middle, px(120), width=self.width - px(80), justify="center", font=self.theme.body,
            fill=ui.MUTED,
            text="A zip with an .app inside, an .app folder, or a finished .ipa",
        )
        row = tk.Frame(zone, bg=ui.MIST)
        self.file_btn = ui.Button(
            row, self.theme, "Choose a file", self.choose_file, "primary", ui.MIST
        )
        self.file_btn.pack(side="left")
        ui.Button(
            row, self.theme, "Choose a folder", self.choose_folder, "secondary", ui.MIST
        ).pack(side="left", padx=(px(10), 0))
        zone.create_window(middle, px(198), window=row)
        self._text(
            "The app must already be compiled for a real iPhone. LokPix does not compile Xcode "
            "projects.", 18, self.theme.small,
        )

    def show_working(self, name):
        self._new_page(1)
        self._title("Making the .ipa")
        self._text(name, 6)
        self.bar = ui.Progress(self.page, self.theme, self.width)
        self.bar.pack(anchor="w", pady=(self.theme.px(22), 0))

    def show_result(self):
        result = self.result
        self._new_page(2)
        px = self.theme.px
        self._title(result.name)
        self._text(
            f"{os.path.basename(result.output)} is ready, {format_size(result.size)}.", 4
        )
        for warning in result.warnings:
            ui.notice(self.page, self.theme, warning, self.width, "warning").pack(
                anchor="w", fill="x", pady=(px(12), 0)
            )
        table = tk.Frame(self.page, bg=ui.WHITE)
        table.pack(anchor="w", pady=(px(20), 0))
        for row, (name, value) in enumerate((
            ("Version", result.version),
            ("Bundle ID", result.bundle_id),
            ("Minimum iOS", result.minimum_ios),
            ("Contents", f"{result.files} files, {result.execs} executables, "
                         f"{format_size(result.bytes)}"),
            ("Saved in", os.path.dirname(result.output)),
        )):
            tk.Label(table, text=name, font=self.theme.body, fg=ui.MUTED, bg=ui.WHITE, padx=0).grid(
                row=row, column=0, sticky="nw", pady=px(5)
            )
            tk.Label(
                table, text=value or "Not set", font=self.theme.body, fg=ui.INK, bg=ui.WHITE,
                justify="left", wraplength=self.width - px(130),
            ).grid(row=row, column=1, sticky="nw", padx=(px(22), 0), pady=px(5))

        buttons = tk.Frame(self.page, bg=ui.WHITE)
        buttons.pack(anchor="w", pady=(px(26), 0))
        install = ui.Button(
            buttons, self.theme, "Install on iPhone", self.install_on_iphone, "primary"
        )
        install.pack(side="left")
        ui.Button(buttons, self.theme, "Show in folder", self.open_output_folder).pack(
            side="left", padx=(px(10), 0)
        )
        ui.Button(self.page, self.theme, "Choose another app", self.show_start, "quiet").pack(
            anchor="w", pady=(px(14), 0)
        )
        if not self.iphone:
            install.enable(False)
            self._text("Installing on an iPhone needs the Windows app from the releases page.", 10,
                       self.theme.small)

    # ---------------------------------------------------------------- choosing
    def _locked(self):
        """True while something runs that a new app must not interrupt."""
        return self._busy or self.view is not None

    def _on_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if paths and not self._locked():
            # Return to Windows first, so Explorer is not blocked by our work.
            self.root.after(10, self.open_path, paths[0])
        return event.action

    def choose_file(self):
        if self._locked():
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a zipped .app or an .ipa",
            filetypes=[("Zip and IPA files", "*.zip *.ipa"), ("All files", "*.*")],
        )
        if path:
            self.open_path(path)

    def choose_folder(self):
        if self._locked():
            return
        path = filedialog.askdirectory(
            parent=self.root, title="Choose an .app folder", mustexist=True
        )
        if path:
            self.open_path(path)

    def open_path(self, path, overwrite=False):
        """Make the .ipa in the background, so the window keeps responding."""
        if self._locked():
            return
        self._busy = True
        self.show_working(os.path.basename(os.path.normpath(path)))
        threading.Thread(target=self._work, args=(path, overwrite), daemon=True).start()
        self._poll(path)

    def _work(self, path, overwrite):
        def progress(fraction):
            self._events.put(("progress", fraction))

        try:
            if path.lower().endswith(".ipa") and os.path.isfile(path):
                self._events.put(("done", read_ipa(path)))
            else:
                self._events.put(("done", generate(path, None, overwrite, progress)))
        except OutputExistsError as exc:
            self._events.put(("exists", exc.path))
        except ConverterError as exc:
            self._events.put(("error", str(exc)))
        except Exception as exc:
            self._events.put(("error", f"Unexpected error: {exc}"))

    def _poll(self, path):
        latest = None
        while True:
            try:
                kind, value = self._events.get_nowait()
            except queue.Empty:
                if latest is not None:
                    self.bar.set(latest)
                self.root.after(40, self._poll, path)
                return
            if kind == "progress":
                latest = value
                continue
            self._busy = False
            if kind == "done":
                self.result = value
                self.show_result()
            elif kind == "exists":
                self._ask_overwrite(path, value)
            else:
                self.show_start(value[:1].upper() + value[1:] + ".")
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
            self.open_path(path, overwrite=True)
        else:
            self.show_start()

    # ---------------------------------------------------------------- results
    def _output_ready(self):
        if os.path.isfile(self.result.output):
            return True
        self.show_start("The .ipa is no longer there. Choose the app again.")
        return False

    def install_on_iphone(self):
        if self._output_ready():
            self._new_page(2)
            self.view = InstallView(
                self.page, self.theme, self.iphone.exe,
                (self.iphone.devices, self.iphone.problem), self.show_result,
                self.result.output, self.result.name, lambda: self.panel.set_step(3),
                self.turn_on_developer_mode,
            )
            self.view.pack(fill="both", expand=True)

    def turn_on_developer_mode(self, udid):
        if self._busy or (self.view and not self.view.finished):
            messagebox.showinfo(
                APP_TITLE, "Finish or cancel what is open first.", parent=self.root
            )
            return
        back = self.show_result if self.result else self.show_start
        self._new_page(2 if self.result else 0)
        self.view = DeveloperModeView(
            self.page, self.theme, self.iphone.exe,
            (self.iphone.devices, self.iphone.problem), back, udid,
        )
        self.view.pack(fill="both", expand=True)

    def _on_devices(self, devices, problem):
        if self.view:
            self.view.set_devices(devices, problem)

    def open_output_folder(self):
        if not self._output_ready():
            return
        path = os.path.normpath(self.result.output)
        try:
            if os.name == "nt":
                launch_external(f'explorer /select,"{path}"')
            elif sys.platform == "darwin":
                launch_external(["open", "-R", path])
            else:
                launch_external(["xdg-open", os.path.dirname(path)])
        except OSError as exc:
            messagebox.showerror(APP_TITLE, f"Could not open the folder: {exc}", parent=self.root)

    def show_about(self):
        if messagebox.askyesno(
            f"About {APP_TITLE}",
            f"{APP_TITLE}\nVersion {__version__}\n\n"
            "Packages a compiled iOS .app bundle into an .ipa file, and can sign and "
            "install it on an iPhone. It does not compile apps.\n\n"
            "Not affiliated with Apple.\n\n"
            "Open the project page on GitHub?",
            icon="info",
            default="no",
            parent=self.root,
        ):
            webbrowser.open(HOME_URL)

    def quit(self):
        if self.view:
            self.view.close()  # stops the helper program too
        if self.iphone:
            self.iphone.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    app = App()
    # A file or folder dropped on the exe (or its shortcut) is opened at once.
    if len(sys.argv) > 1:
        app.root.after(100, app.open_path, sys.argv[1])
    app.run()


if __name__ == "__main__":
    main()
