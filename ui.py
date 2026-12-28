"""Colours, fonts and the few custom-drawn controls of the LokPix window."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageChops, ImageDraw, ImageTk

# From the LokPix logo.
SKY = "#3ABCEE"
OCEAN = "#1F74C0"
DEEP = "#1B46A0"
# Built around them.
WHITE = "#FFFFFF"
INK = "#10264F"
MUTED = "#4F6687"
MIST = "#F1F8FD"
TINT = "#DFF2FC"
LINE = "#B7D3E8"
OFF_BG = "#E4ECF3"
OFF_TEXT = "#8094AC"
ERROR = "#B3261E"
ERROR_BG = "#FDEEEC"
WARNING = "#7A4B00"
WARNING_BG = "#FFF4DC"


class Theme:
    """Sizes for this display, and the fonts that this Windows version has."""

    def __init__(self, root):
        self.scale = root.winfo_fpixels("1i") / 96
        families = set(tkfont.families(root))

        def pick(*names):
            return next((n for n in names if n in families), "TkDefaultFont")

        head = pick("Bahnschrift SemiBold", "Segoe UI Semibold")
        light = pick("Bahnschrift Light", "Segoe UI Light")
        text = pick("Segoe UI Variable Text", "Segoe UI")
        strong = pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold", text)
        self.brand = (light, 25)
        self.title = (head, 21)
        self.body = (text, 11)
        self.small = (text, 10)
        self.strong = (strong, 11)

    def px(self, n):
        return round(n * self.scale)


def gradient(width, height, first, last, diagonal=False):
    """first to last, left to right or from corner to corner."""
    a, b = (Image.new("RGB", (1, 1), c).getpixel((0, 0)) for c in (first, last))
    small = Image.new("RGB", (64, 64 if diagonal else 1))
    count = 126 if diagonal else 63
    curve = 0.6 if diagonal else 1  # reach the darker colour early, for readable white text
    small.putdata([
        tuple(round(p + (q - p) * ((x + y) / count) ** curve) for p, q in zip(a, b))
        for y in range(small.height) for x in range(64)
    ])
    return small.resize((max(1, width), max(1, height)), Image.BICUBIC)


def rounded(width, height, radius, fill, outline=None, line=1, back=WHITE, dash=0):
    """A smooth rounded box on a plain background, as an image for Tk.

    fill is a colour or a (first, last) gradient; dash breaks the outline up.
    """
    k = 4
    size = (width * k, height * k)

    def mask(inset):
        m = Image.new("L", size, 0)
        i = inset * k
        ImageDraw.Draw(m).rounded_rectangle(
            (i, i, size[0] - 1 - i, size[1] - 1 - i), max(0, radius - inset) * k, fill=255
        )
        return m

    outer = mask(0)
    base = Image.new("RGB", size, back)
    paint = gradient(*size, *fill) if isinstance(fill, tuple) else Image.new("RGB", size, fill)
    base.paste(paint, (0, 0), outer)
    if outline:
        ring = ImageChops.subtract(outer, mask(line))
        if dash:
            gaps = Image.new("L", size, 0)
            draw = ImageDraw.Draw(gaps)
            step = dash * k
            r = radius * k
            for x in range(r, size[0] - r, step * 2):
                draw.rectangle((x, 0, x + step, size[1]), fill=255)
            sides = Image.new("L", size, 0)
            draw = ImageDraw.Draw(sides)
            for y in range(r, size[1] - r, step * 2):
                draw.rectangle((0, y, size[0], y + step), fill=255)
            draw.rectangle((r, 0, size[0] - r, size[1]), fill=0)
            corners = Image.new("L", size, 0)
            draw = ImageDraw.Draw(corners)
            for x in (0, size[0] - r):
                for y in (0, size[1] - r):
                    draw.rectangle((x, y, x + r, y + r), fill=255)
            draw = ImageDraw.Draw(gaps)
            draw.rectangle((0, 0, r, size[1]), fill=0)
            draw.rectangle((size[0] - r, 0, size[0], size[1]), fill=0)
            ring = ImageChops.multiply(
                ring, ImageChops.lighter(ImageChops.lighter(gaps, sides), corners)
            )
        base.paste(Image.new("RGB", size, outline), (0, 0), ring)
    return ImageTk.PhotoImage(base.resize((width, height), Image.LANCZOS))


class Button(tk.Canvas):
    """kind: "primary" (one per page), "secondary" or "quiet"."""

    STYLES = {
        # kind: normal, hover, pressed, text, outline
        "primary": ((OCEAN, DEEP), ("#1A66AC", "#163C8C"), ("#165A99", "#12327A"), WHITE, None),
        "secondary": (WHITE, MIST, TINT, DEEP, LINE),
        "quiet": (None, MIST, TINT, DEEP, None),
    }

    def __init__(self, parent, theme, text, command, kind="secondary", back=WHITE):
        self.theme, self.text, self.command = theme, text, command
        self.kind, self.back = kind, back
        self.font = theme.strong
        px = theme.px
        pad = px(3 if kind == "quiet" else 22)
        width = tkfont.Font(parent, font=self.font).measure(text) + 2 * pad
        height = px(34 if kind == "quiet" else 44)
        super().__init__(
            parent, width=width, height=height, bg=back, bd=0, highlightthickness=0,
            takefocus=True, cursor="hand2",
        )
        self._size = (width, height)
        self._images = {}
        self.enabled, self._hover, self._down = True, False, False
        for event, change in (
            ("<Enter>", {"_hover": True}),
            ("<Leave>", {"_hover": False, "_down": False}),
            ("<ButtonPress-1>", {"_down": True}),
        ):
            self.bind(event, lambda _e, c=change: self._change(c))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda _e: self._draw())
        self.bind("<FocusOut>", lambda _e: self._draw())
        self.bind("<space>", lambda _e: self.invoke())
        self.bind("<Return>", lambda _e: self.invoke())
        self._draw()

    def _change(self, values):
        self.__dict__.update(values)
        self._draw()

    def _release(self, _event):
        was_down = self._down
        self._change({"_down": False})
        if was_down:
            self.invoke()

    def invoke(self):
        if self.enabled:
            self.command()

    def enable(self, on):
        self.enabled = on
        self.configure(cursor="hand2" if on else "", takefocus=on)
        self._draw()

    def _draw(self):
        if not self.winfo_exists():
            return
        normal, hover, pressed, color, outline = self.STYLES[self.kind]
        fill = pressed if self._down else hover if self._hover else normal
        if not self.enabled:
            fill, color, outline = OFF_BG, OFF_TEXT, None
        focused = self.enabled and self.focus_displayof() is self
        if focused:
            outline = SKY
        key = (fill, outline)
        width, height = self._size
        if key not in self._images:
            px = self.theme.px
            self._images[key] = rounded(
                width, height, px(10), fill or self.back, outline, px(2) if focused else 1, self.back
            )
        self.delete("all")
        self.create_image(0, 0, image=self._images[key], anchor="nw")
        self.create_text(width // 2, height // 2, text=self.text, fill=color, font=self.font)


class Field(tk.Canvas):
    """A text box with a rounded outline. Use .entry for the text itself."""

    def __init__(self, parent, theme, variable, width, show=""):
        self.theme = theme
        height = theme.px(42)
        super().__init__(parent, width=width, height=height, bg=WHITE, bd=0, highlightthickness=0)
        self.entry = tk.Entry(
            self, textvariable=variable, show=show, font=theme.body, bg=MIST, fg=INK, bd=0,
            highlightthickness=0, insertbackground=DEEP, selectbackground=OCEAN,
            selectforeground=WHITE,
        )
        pad = theme.px(14)
        self._images = [
            rounded(width, height, theme.px(10), MIST, LINE, 1),
            rounded(width, height, theme.px(10), MIST, OCEAN, theme.px(2)),
        ]
        self._box = self.create_image(0, 0, image=self._images[0], anchor="nw")
        self.create_window(pad, height // 2, window=self.entry, anchor="w", width=width - 2 * pad)
        self.entry.bind("<FocusIn>", lambda _e: self.itemconfigure(self._box, image=self._images[1]))
        self.entry.bind("<FocusOut>", lambda _e: self.itemconfigure(self._box, image=self._images[0]))
        self.bind("<Button-1>", lambda _e: self.entry.focus_set())


class Choices(tk.Frame):
    """Rows of which one can be picked. items: [(value, title, detail)]."""

    def __init__(self, parent, theme, items, width, value=None):
        super().__init__(parent, bg=WHITE)
        self.value = value
        self._rows = []
        px = theme.px
        height = px(46)
        self._images = {
            (on, focus): rounded(
                width, height, px(10), TINT if on else WHITE,
                OCEAN if on or focus else LINE, px(2) if on or focus else 1,
            )
            for on in (True, False) for focus in (True, False)
        }
        for item, title, detail in items:
            row = tk.Canvas(
                self, width=width, height=height, bg=WHITE, bd=0, highlightthickness=0,
                takefocus=True, cursor="hand2",
            )
            row.pack(pady=(0, px(6)))
            box = row.create_image(0, 0, anchor="nw")
            row.create_text(px(16), height // 2, text=title, font=theme.strong, fill=INK, anchor="w")
            row.create_text(
                width - px(16), height // 2, text=detail, font=theme.small, fill=MUTED, anchor="e"
            )
            self._rows.append((row, box, item))
            for event in ("<Button-1>", "<space>", "<Return>"):
                row.bind(event, lambda _e, v=item: self.pick(v))
            for event in ("<FocusIn>", "<FocusOut>"):
                row.bind(event, lambda _e: self._draw())
        self._draw()

    def pick(self, value):
        self.value = value
        self._draw()

    def _draw(self):
        focus = self.focus_displayof()
        for row, box, item in self._rows:
            row.itemconfigure(box, image=self._images[item == self.value, row is focus])


class Progress(tk.Canvas):
    """A bar in the logo's colours."""

    def __init__(self, parent, theme, width, back=WHITE, track=TINT):
        self._size = (width, theme.px(10))
        super().__init__(
            parent, width=width, height=self._size[1], bg=back, bd=0, highlightthickness=0
        )
        radius = self._size[1] // 2
        self._track = rounded(*self._size, radius, track, back=back)
        self._full = rounded(*self._size, radius, (SKY, DEEP), back=back)
        self.create_image(0, 0, image=self._track, anchor="nw")
        self._bar = None
        self.set(0)

    def set(self, fraction):
        width, height = self._size
        done = round(width * min(1, max(0, fraction)))
        if self._bar:
            self.delete("bar")
        if done >= height:
            # Copy the finished part of the full bar, so the colours stay in place.
            self._bar = tk.PhotoImage(master=self, width=done, height=height)
            self.tk.call(self._bar, "copy", self._full, "-from", 0, 0, done, height)
            self.create_image(0, 0, image=self._bar, anchor="nw", tags="bar")


def notice(parent, theme, text, width, kind="error"):
    """A message in a tinted box."""
    color, back = (ERROR, ERROR_BG) if kind == "error" else (WARNING, WARNING_BG)
    pad = theme.px(14)
    return tk.Label(
        parent, text=text, font=theme.small, fg=color, bg=back, justify="left", anchor="w",
        wraplength=width - 2 * pad, padx=pad, pady=theme.px(10),
    )
