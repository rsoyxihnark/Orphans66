"""Tkinter GUI for Orphans66 - cute, minimal, 100% local."""

from __future__ import annotations

import ctypes
import math
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, font as tkfont, messagebox, ttk

from . import APP_NAME, APP_TAGLINE, __version__, config, core

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

CREAM = "#FBF6EF"
PAPER = "#FFFFFF"
INK = "#2F2A26"
INK_HOVER = "#423A34"
MUTED = "#8B7E72"
FAINT = "#B6A99D"
LINE = "#EBE0D5"
SOFT = "#F7F0E8"
SOFT_HEAD = "#FCF8F3"
ACCENT = "#E26D4F"
ACCENT_HOVER = "#D25F43"
ACCENT_DARK = "#C25436"
PEACH = "#FBE3D7"
PEACH_LINE = "#F3CDBB"
PEACH_INK = "#9C4A33"
GREEN = "#6E9C7D"
DISABLED_BG = "#F1EAE2"
DISABLED_FG = "#B9ACA0"

KIND_PALETTE = {
    core.KIND_SHORTCUT: ("#FBE3D7", "#A64A33"),
    core.KIND_REFERENCE: ("#F8ECC9", "#846214"),
    core.KIND_SYMLINK: ("#EAE4F6", "#5F4D8C"),
    core.KIND_JUNCTION: ("#DDEFEA", "#2F6D62"),
}

KIND_FILTERS = ["All kinds", "Shortcuts", "References", "Symlinks", "Junctions"]
KIND_FILTER_MAP = {
    "All kinds": None,
    "Shortcuts": core.KIND_SHORTCUT,
    "References": core.KIND_REFERENCE,
    "Symlinks": core.KIND_SYMLINK,
    "Junctions": core.KIND_JUNCTION,
}

COLUMN_LABELS = {
    "kind": "Kind",
    "name": "Name",
    "folder": "Location",
    "target": "Points to",
}

SORT_KEYS = {
    "kind": lambda f: (core.KIND_ORDER.index(f.kind) if f.kind in core.KIND_ORDER else 9, f.name.lower(), f.path.lower()),
    "name": lambda f: (f.name.lower(), f.path.lower()),
    "folder": lambda f: (f.folder.lower(), f.name.lower()),
    "target": lambda f: (f.target.lower(), f.name.lower()),
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, relative)
    project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(project, relative)


def rounded_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, radius: float, **kwargs):
    radius = max(1.0, min(radius, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + radius, y1,
        x2 - radius, y1,
        x2, y1,
        x2, y1 + radius,
        x2, y2 - radius,
        x2, y2,
        x2 - radius, y2,
        x1 + radius, y2,
        x1, y2,
        x1, y2 - radius,
        x1, y1 + radius,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def elide_middle(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    if max_chars < 4:
        return text[:max_chars]
    tail = (max_chars * 2) // 3
    head = max_chars - tail - 1
    return text[:head] + "…" + text[-tail:]


def elide_middle_px(text: str, font: tkfont.Font, max_px: int) -> str:
    if font.measure(text) <= max_px:
        return text
    ellipsis = "…"
    lo, hi = 1, len(text)
    best = ellipsis
    while lo <= hi:
        keep = (lo + hi) // 2
        head = keep // 3
        tail = keep - head
        if head <= 0 or tail <= 0:
            candidate = ellipsis
        else:
            candidate = text[:head] + ellipsis + text[-tail:]
        if font.measure(candidate) <= max_px:
            best = candidate
            lo = keep + 1
        else:
            hi = keep - 1
    return best


def human_number(value: int) -> str:
    return f"{int(value):,}"


def friendly_seconds(seconds: float) -> str:
    if seconds < 1:
        return f"{seconds:.2f} s"
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes = int(seconds // 60)
    rest = int(seconds % 60)
    return f"{minutes}m {rest:02d}s"


def plural(count: int, singular: str, plural_word: str | None = None) -> str:
    return singular if count == 1 else (plural_word or singular + "s")


def explorer_select_command(path: str) -> str:
    """Fallback: Explorer requires /select, unquoted and only the path quoted."""

    explorer = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
    return f'"{explorer}" /select,"{path}"'


_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106


def reveal_in_explorer(path: str) -> bool:
    """Open the containing folder with the file selected, focused and in view.

    explorer.exe /select,"..." can highlight an item without focusing or scrolling
    it into view, so use the shell API instead. Returns False when the caller
    should fall back to explorer_select_command().
    """

    try:
        ole32 = ctypes.windll.ole32
        shell32 = ctypes.windll.shell32
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
        shell32.ILCreateFromPathW.restype = ctypes.c_void_p
        shell32.SHOpenFolderAndSelectItems.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong,
        ]
        shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        shell32.ILFree.argtypes = [ctypes.c_void_p]
        shell32.ILFree.restype = None

        hr = ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            return False
        release_com = hr >= 0
        pidl = None
        try:
            pidl = shell32.ILCreateFromPathW(path)
            if not pidl:
                return False
            return shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0) >= 0
        finally:
            if pidl:
                shell32.ILFree(pidl)
            if release_com:
                ole32.CoUninitialize()
    except Exception:
        return False


def fixed_drives() -> list[str]:
    drives: list[str] = []
    try:
        roots = list(os.listdrives())
    except Exception:
        roots = []
    for root in roots:
        try:
            import ctypes

            if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                drives.append(root)
        except Exception:
            drives.append(root)
    return drives


# --------------------------------------------------------------------------
# Custom widgets
# --------------------------------------------------------------------------


class Tooltip:
    def __init__(self, widget: tk.Widget, text: str, delay: int = 550):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after = None
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        try:
            self._after = self.widget.after(self.delay, self._show)
        except tk.TclError:
            self._after = None

    def _cancel(self):
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self):
        self._after = None
        if self._tip is not None or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + 4
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except tk.TclError:
            return
        self._tip = tk.Toplevel(self.widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        try:
            self._tip.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(
            self._tip, text=self.text, bg=INK, fg=PAPER, font=("Segoe UI", 8),
            padx=8, pady=4, bd=0,
        ).pack()

    def _hide(self, _event=None):
        self._cancel()
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


class CanvasButton(tk.Canvas):
    """A rounded, flat button drawn on a Canvas."""

    def __init__(
        self,
        master,
        text: str,
        command,
        *,
        font: tkfont.Font,
        bg: str,
        fill: str,
        hover_fill: str,
        fg: str,
        hover_fg: str | None = None,
        outline: str | None = None,
        hover_outline: str | None = None,
        padx: int = 14,
        pady: int = 7,
        radius: int = 12,
        min_width: int = 0,
        width: int | None = None,
        disabled_fill: str | None = None,
        disabled_fg: str | None = None,
        disabled_outline: str | None = None,
    ):
        self._font_obj = font
        self._command = command
        self._text = text
        self._padx = padx
        self._radius = radius
        self._auto_width = width is None
        self._min_width = min_width
        self._btn_w = width if width is not None else max(min_width, font.measure(text) + 2 * padx)
        self._btn_h = font.metrics("linespace") + 2 * pady
        super().__init__(
            master, width=self._btn_w, height=self._btn_h, bg=bg,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=1,
        )
        self._palette = {
            "fill": fill,
            "hover_fill": hover_fill,
            "fg": fg,
            "hover_fg": hover_fg or fg,
            "outline": outline,
            "hover_outline": hover_outline if hover_outline is not None else outline,
        }
        self._disabled = {
            "fill": disabled_fill or DISABLED_BG,
            "fg": disabled_fg or DISABLED_FG,
            "outline": disabled_outline,
        }
        self._enabled = True
        self._hovered = False
        self._focused = False
        self.bind("<Button-1>", self._click)
        self.bind("<Return>", self._click)
        self.bind("<space>", self._click)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self._btn_w, self._btn_h
        if not self._enabled:
            fill = self._disabled["fill"]
            fg = self._disabled["fg"]
            outline = self._disabled["outline"]
        elif self._hovered:
            fill = self._palette["hover_fill"]
            fg = self._palette["hover_fg"]
            outline = self._palette["hover_outline"]
        else:
            fill = self._palette["fill"]
            fg = self._palette["fg"]
            outline = self._palette["outline"]
        rounded_rect(
            self, 1, 1, w - 1, h - 1, self._radius,
            fill=fill, outline=outline if outline else "", width=1,
        )
        if self._focused and self._enabled:
            rounded_rect(
                self, 4, 4, w - 4, h - 4, max(2, self._radius - 3),
                fill="", outline=fg, width=1,
            )
        self.create_text(w // 2, h // 2, text=self._text, font=self._font_obj, fill=fg, anchor="center")

    def _click(self, _event=None):
        if self._enabled and self._command is not None:
            self._command()
        return "break"

    def _enter(self, _event=None):
        if self._enabled:
            self._hovered = True
            self._draw()

    def _leave(self, _event=None):
        if self._hovered:
            self._hovered = False
            self._draw()

    def _focus_in(self, _event=None):
        self._focused = True
        self._draw()

    def _focus_out(self, _event=None):
        self._focused = False
        self._draw()

    def set_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if self._enabled == enabled:
            return
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str):
        self._text = text
        if self._auto_width:
            new_w = max(self._min_width, self._font_obj.measure(text) + 2 * self._padx)
            if new_w != self._btn_w:
                self._btn_w = new_w
                self.configure(width=new_w)
        self._draw()

    def set_palette(
        self, *, fill: str, hover_fill: str, fg: str,
        hover_fg: str | None = None, outline: str | None = None, hover_outline: str | None = None,
    ):
        self._palette.update(
            fill=fill, hover_fill=hover_fill, fg=fg,
            hover_fg=hover_fg or fg, outline=outline,
            hover_outline=hover_outline if hover_outline is not None else outline,
        )
        self._draw()


class ToggleChip(tk.Canvas):
    """A pill-shaped checkbox for drives and folders."""

    def __init__(
        self,
        master,
        text: str,
        *,
        selected: bool = True,
        command=None,
        font: tkfont.Font,
        bg: str,
        tooltip: str | None = None,
    ):
        self._font_obj = font
        self._text = text
        self._command = command
        self._selected = bool(selected)
        self._hovered = False
        self._focused = False
        self._chip_h = font.metrics("linespace") + 16
        self._chip_w = 12 + 14 + 7 + font.measure(text) + 15
        super().__init__(
            master, width=self._chip_w, height=self._chip_h, bg=bg,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=1,
        )
        self.bind("<Button-1>", self._toggle)
        self.bind("<Return>", self._toggle)
        self.bind("<space>", self._toggle)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self._draw()
        if tooltip:
            self._tooltip = Tooltip(self, tooltip)

    @property
    def selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool):
        self._selected = bool(selected)
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self._chip_w, self._chip_h
        if self._selected:
            fill, outline, fg = INK, INK, PAPER
        else:
            fill = SOFT if self._hovered else CREAM
            outline = FAINT if self._hovered else LINE
            fg = INK
        rounded_rect(self, 1, 1, w - 1, h - 1, h / 2, fill=fill, outline=outline, width=1)
        if self._focused:
            rounded_rect(self, 2, 2, w - 2, h - 2, (h - 4) / 2, fill="", outline=ACCENT, width=1)
        cx, cy = 12 + 7, h / 2
        if self._selected:
            self.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill=ACCENT, outline="")
            self.create_line(
                cx - 3.5, cy, cx - 1, cy + 2.6, cx + 4, cy - 2.6,
                fill=PAPER, width=2, capstyle="round", joinstyle="round",
            )
        else:
            self.create_oval(cx - 6, cy - 6, cx + 6, cy + 6, fill=PAPER, outline="#D7C9BB", width=1)
        self.create_text(
            12 + 14 + 7, h / 2, text=self._text, anchor="w",
            font=self._font_obj, fill=fg,
        )

    def _toggle(self, _event=None):
        self._selected = not self._selected
        self._draw()
        if self._command is not None:
            self._command(self._selected)
        return "break"

    def _enter(self, _event=None):
        self._hovered = True
        self._draw()

    def _leave(self, _event=None):
        self._hovered = False
        self._draw()

    def _focus_in(self, _event=None):
        self._focused = True
        self._draw()

    def _focus_out(self, _event=None):
        self._focused = False
        self._draw()


class SearchEntry(tk.Entry):
    """Entry with a friendly placeholder that never gets returned as a value."""

    def __init__(self, master, placeholder: str, font: tkfont.Font, **kwargs):
        super().__init__(
            master, font=font, relief="flat", bd=0, highlightthickness=0,
            bg=PAPER, fg=INK, insertbackground=INK, **kwargs,
        )
        self.placeholder = placeholder
        self._showing_placeholder = False
        self.bind("<FocusIn>", self._on_focus_in, add="+")
        self.bind("<FocusOut>", self._on_focus_out, add="+")
        self._show_placeholder()

    def _show_placeholder(self):
        self._showing_placeholder = True
        self.delete(0, "end")
        self.insert(0, self.placeholder)
        self.configure(fg=FAINT)

    def _on_focus_in(self, _event=None):
        if self._showing_placeholder:
            self._showing_placeholder = False
            self.delete(0, "end")
            self.configure(fg=INK)

    def _on_focus_out(self, _event=None):
        if not super().get():
            self._show_placeholder()

    def value(self) -> str:
        if self._showing_placeholder:
            return ""
        return super().get()

    def set_value(self, value: str):
        try:
            focused = self.focus_get() is self
        except (tk.TclError, KeyError):
            focused = False
        self._showing_placeholder = False
        self.delete(0, "end")
        if value:
            self.insert(0, value)
            self.configure(fg=INK)
        elif focused:
            self.configure(fg=INK)
        else:
            self._show_placeholder()


class ActivityBar(tk.Canvas):
    """Slim progress strip: a coral pill pacing back and forth, green when done."""

    def __init__(self, master, *, bg: str, height: int = 10):
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self._active = False
        self._full = False
        self._phase = 0.0
        self._after = None
        self.bind("<Configure>", lambda _e: self._draw())

    def start(self):
        self._active = True
        self._full = False
        self._phase = 0.0
        self._draw()
        if self._after is None:
            self._after = self.after(33, self._tick)

    def stop(self, full: bool = False):
        self._active = False
        self._full = bool(full)
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        self._draw()

    def _tick(self):
        self._after = None
        if not self._active:
            return
        self._phase += 0.075
        self._draw()
        try:
            self._after = self.after(33, self._tick)
        except tk.TclError:
            self._after = None

    def _draw(self):
        w = max(self.winfo_width(), 1)
        h = max(self.winfo_height(), 1)
        self.delete("all")
        if w <= 6 or h <= 4:
            return
        rounded_rect(self, 1, 2, w - 1, h - 2, (h - 4) / 2, fill="#EFE5DA", outline="")
        if self._active:
            pill = max(46, int(w * 0.22))
            travel = max(0, w - 2 - pill)
            t = (math.sin(self._phase) + 1.0) / 2.0
            x = 1 + travel * t
            rounded_rect(self, x, 2, x + pill, h - 2, (h - 4) / 2, fill=ACCENT, outline="")
        elif self._full:
            rounded_rect(self, 1, 2, w - 1, h - 2, (h - 4) / 2, fill=GREEN, outline="")


# --------------------------------------------------------------------------
# Main application
# --------------------------------------------------------------------------


class Orphans66App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = dict(config.DEFAULT_SETTINGS)
        self._closing = False
        self._queue: queue.Queue = queue.Queue()
        self._poll_job = None
        self._filter_job = None
        self._toast_job = None

        self._scanning = False
        self._has_scanned = False
        self._cancelled = False
        self._generation = 0
        self._cancel_event: threading.Event | None = None
        self._worker: threading.Thread | None = None

        self.findings: list[core.Finding] = []
        self._iid_to_index: dict[str, int] = {}
        self._selected_index: int | None = None
        self._scopes: list[dict] = []

        self._sort_key = "folder"
        self._sort_desc = True
        self._refs: list = []

        self._build_fonts()
        self._setup_root()
        self._setup_style()
        self._build_ui()
        self._bind_keys()
        self._init_scopes()

        self._update_overlay()
        self._poll_job = self.root.after(60, self._poll_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ setup

    def _build_fonts(self):
        spec = {
            "title": ("Georgia", 24, "bold"),
            "tagline": ("Segoe UI", 10),
            "h2": ("Segoe UI", 12, "bold"),
            "section": ("Segoe UI", 8, "bold"),
            "body": ("Segoe UI", 10),
            "body_bold": ("Segoe UI", 10, "bold"),
            "small": ("Segoe UI", 9),
            "small_bold": ("Segoe UI", 9, "bold"),
            "tiny": ("Segoe UI", 8),
            "tiny_bold": ("Segoe UI", 8, "bold"),
            "button": ("Segoe UI", 10, "bold"),
            "chip": ("Segoe UI", 9, "bold"),
            "stat": ("Georgia", 22, "bold"),
            "stat_caption": ("Segoe UI", 8, "bold"),
            "tree": ("Segoe UI", 9),
            "heading": ("Segoe UI", 8, "bold"),
            "badge": ("Segoe UI", 8, "bold"),
        }
        self.f = {}
        for name, values in spec.items():
            family, size = values[0], values[1]
            weight = values[2] if len(values) > 2 else "normal"
            self.f[name] = tkfont.Font(self.root, family=family, size=size, weight=weight)

    def _setup_root(self):
        self.root.title(f"{APP_NAME} v{__version__} — a state-run orphanage for broken shortcuts")
        self.root.configure(bg=CREAM)
        w, h = 1060, 840
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 16)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(940, 720)
        try:
            self.root.iconbitmap(resource_path("assets/orphans66.ico"))
        except tk.TclError:
            pass
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Clementine.Orphans66")
        except Exception:
            pass

    def _setup_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Orphans.Treeview",
            background=PAPER, fieldbackground=PAPER, foreground=INK,
            font=self.f["tree"], rowheight=28, borderwidth=0, relief="flat",
        )
        style.map(
            "Orphans.Treeview",
            background=[("selected", PEACH)],
            foreground=[("selected", INK)],
        )
        style.configure(
            "Orphans.Treeview.Heading",
            background=PAPER, foreground=MUTED, font=self.f["heading"],
            relief="flat", borderwidth=0, padding=(4, 8, 4, 8),
        )
        style.map(
            "Orphans.Treeview.Heading",
            background=[("active", SOFT)],
            relief=[("active", "flat")],
        )
        # Keep the sort arrow beside the label, but draw it as a pixel-sized image
        # instead of an 8 pt Unicode glyph (which renders far too small).
        style.layout(
            "Orphans.Treeview.Heading",
            [
                ("Treeheading.cell", {"sticky": "nswe"}),
                ("Treeheading.border", {"sticky": "nswe", "children": [
                    ("Treeheading.padding", {"sticky": "nswe", "children": [
                        ("Treeheading.text", {"side": "left", "sticky": "w"}),
                        ("Treeheading.image", {"side": "left", "sticky": ""}),
                    ]}),
                ]}),
            ],
        )
        style.configure(
            "Orphans.Vertical.TScrollbar",
            troughcolor=PAPER, background="#D9CCBF", bordercolor=PAPER,
            darkcolor="#D9CCBF", lightcolor="#D9CCBF", arrowcolor=MUTED,
            gripcount=0, arrowsize=12, borderwidth=0,
        )
        style.map("Orphans.Vertical.TScrollbar", background=[("active", FAINT)])
        style.configure(
            "Orphans.TCombobox",
            fieldbackground=PAPER, background=PAPER, foreground=INK,
            arrowcolor=MUTED, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
            padding=(8, 4), relief="flat", arrowsize=12,
        )
        style.map(
            "Orphans.TCombobox",
            fieldbackground=[("readonly", PAPER)],
            foreground=[("readonly", INK)],
            selectbackground=[("readonly", PAPER)],
            selectforeground=[("readonly", INK)],
            bordercolor=[("focus", ACCENT)],
        )

    # -------------------------------------------------------------------- UI

    def _build_ui(self):
        outer = tk.Frame(self.root, bg=CREAM)
        outer.pack(fill="both", expand=True, padx=28, pady=(18, 12))
        self._outer = outer

        # Header ----------------------------------------------------------
        header = tk.Frame(outer, bg=CREAM)
        header.pack(fill="x")
        self._logo = tk.PhotoImage(file=resource_path("assets/logo-56.png"))
        self._refs.append(self._logo)
        tk.Label(header, image=self._logo, bg=CREAM, bd=0).pack(side="left")
        title_box = tk.Frame(header, bg=CREAM)
        title_box.pack(side="left", padx=(12, 0))
        tk.Label(title_box, text=APP_NAME, font=self.f["title"], bg=CREAM, fg=INK).pack(anchor="w")
        tk.Label(title_box, text=APP_TAGLINE, font=self.f["tagline"], bg=CREAM, fg=MUTED).pack(anchor="w")
        tk.Label(
            header, text="100% local  ·  no internet", font=self.f["tiny"],
            bg=SOFT, fg=MUTED, padx=10, pady=5,
        ).pack(side="right", anchor="n", pady=(4, 0))

        # Scope card ------------------------------------------------------
        scope = tk.Frame(outer, bg=PAPER, highlightbackground=LINE, highlightthickness=1)
        scope.pack(fill="x", pady=(14, 10))
        scope_in = tk.Frame(scope, bg=PAPER)
        scope_in.pack(fill="x", padx=16, pady=(11, 10))

        scope_row = tk.Frame(scope_in, bg=PAPER)
        scope_row.pack(fill="x")
        tk.Label(scope_row, text="LOOK IN", font=self.f["section"], bg=PAPER, fg=MUTED).pack(side="left")
        self.chips_frame = tk.Frame(scope_row, bg=PAPER)
        self.chips_frame.pack(side="left", padx=(12, 0))
        self.add_btn = CanvasButton(
            scope_row, "+ Add folder…", self._add_folder, font=self.f["small_bold"],
            bg=PAPER, fill=SOFT, hover_fill=PEACH, fg=INK, outline=LINE,
            hover_outline=PEACH_LINE, padx=11, pady=5, radius=10,
        )
        self.add_btn.pack(side="right")

        tk.Frame(scope_in, bg=LINE, height=1).pack(fill="x", pady=(10, 8))
        rules_row = tk.Frame(scope_in, bg=PAPER)
        rules_row.pack(fill="x")
        tk.Label(rules_row, text="ALSO IGNORE", font=self.f["section"], bg=PAPER, fg=MUTED).pack(side="left")
        self.rules_frame = tk.Frame(rules_row, bg=PAPER)
        self.rules_frame.pack(side="left", padx=(12, 0))
        self.rule_cross_chip = ToggleChip(
            self.rules_frame, "Ignore cross-drive",
            selected=bool(self.settings.get("ignore_cross_drive", True)),
            command=self._on_rule_changed, font=self.f["small_bold"], bg=PAPER,
            tooltip="Skip missing targets when the shortcut/link lives on one drive and its target is on another drive.",
        )
        self.rule_cross_chip.pack(side="left", padx=(0, 8))
        self.rule_mirror_chip = ToggleChip(
            self.rules_frame, "Ignore shortcut mirror saved state",
            selected=bool(self.settings.get("ignore_mirror", True)),
            command=self._on_rule_changed, font=self.f["small_bold"], bg=PAPER,
            tooltip="Skip D:\\GoogleDrive\\Clementine-Dev\\@ Programs Shortcuts Mirror (Saved State) "
                    "and ignore findings pointing into it.",
        )
        self.rule_mirror_chip.pack(side="left")
        self.rule_internal_chip = ToggleChip(
            self.rules_frame, "Ignore internal Windows links",
            selected=bool(self.settings.get("ignore_internal_windows", True)),
            command=self._on_rule_changed, font=self.f["small_bold"], bg=PAPER,
            tooltip="Skip C:\\ProgramData\\Microsoft\\Windows\\Containers and C:\\Windows\\WinSxS, "
                    "and ignore findings pointing inside them.",
        )
        self.rule_internal_chip.pack(side="left", padx=(8, 0))

        # Action row ------------------------------------------------------
        action = tk.Frame(outer, bg=CREAM)
        action.pack(fill="x", pady=(0, 11))
        self.scan_btn = CanvasButton(
            action, "Scan for orphans", self._on_scan_clicked, font=self.f["button"],
            bg=CREAM, fill=ACCENT, hover_fill=ACCENT_HOVER, fg=PAPER,
            padx=22, pady=11, radius=14, width=190,
        )
        self.scan_btn.pack(side="left")
        action_right = tk.Frame(action, bg=CREAM)
        action_right.pack(side="left", fill="x", expand=True, padx=(16, 0))
        self.status_var = tk.StringVar(value="Pick your drives, then let the sniffing begin.")
        self.status_label = tk.Label(
            action_right, textvariable=self.status_var, font=self.f["small"],
            bg=CREAM, fg=MUTED, anchor="w",
        )
        self.status_label.pack(fill="x")
        self.progress = ActivityBar(action_right, bg=CREAM, height=10)
        self.progress.pack(fill="x", pady=(7, 0))

        # Stats -----------------------------------------------------------
        summary = tk.Frame(outer, bg=CREAM)
        summary.pack(fill="x", pady=(0, 12))
        self.stat_labels: dict[str, tk.Label] = {}
        stat_defs = [
            ("orphans", "Orphans found", True),
            ("files", "Files sniffed", False),
            ("shortcuts", "Shortcuts sniffed", False),
            ("skipped", "Unreadable skipped", False),
        ]
        for i, (key, caption, accent) in enumerate(stat_defs):
            bg = PEACH if accent else PAPER
            card = tk.Frame(
                summary, bg=bg, highlightbackground=PEACH_LINE if accent else LINE,
                highlightthickness=1,
            )
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            inner = tk.Frame(card, bg=bg)
            inner.pack(fill="both", expand=True, padx=16, pady=(8, 10))
            tk.Label(
                inner, text=caption.upper(), font=self.f["stat_caption"], bg=bg,
                fg=PEACH_INK if accent else MUTED,
            ).pack(anchor="w")
            value = tk.Label(
                inner, text="0", font=self.f["stat"], bg=bg,
                fg=ACCENT_DARK if accent else INK,
            )
            value.pack(anchor="w")
            self.stat_labels[key] = value
            summary.columnconfigure(i, weight=1, uniform="stat")

        # Results card ----------------------------------------------------
        card = tk.Frame(outer, bg=PAPER, highlightbackground=LINE, highlightthickness=1)
        card.pack(fill="both", expand=True)
        self.results_card = card

        head = tk.Frame(card, bg=PAPER)
        head.pack(fill="x", padx=16, pady=(11, 8))

        self.export_btn = CanvasButton(
            head, "Export CSV", self._export_csv, font=self.f["small_bold"],
            bg=PAPER, fill=SOFT, hover_fill=PEACH, fg=INK, outline=LINE,
            hover_outline=PEACH_LINE, padx=12, pady=6, radius=10,
        )
        self.export_btn.pack(side="right")
        self.export_btn.set_enabled(False)

        self.kind_var = tk.StringVar(value="All kinds")
        self.kind_combo = ttk.Combobox(
            head, textvariable=self.kind_var, values=KIND_FILTERS,
            state="readonly", width=11, font=self.f["small"], style="Orphans.TCombobox",
        )
        self.kind_combo.pack(side="right", padx=(8, 0))
        self.kind_combo.bind("<<ComboboxSelected>>", lambda _e: self._rebuild_tree())

        self.search_box = tk.Frame(head, bg=PAPER, highlightbackground=LINE, highlightthickness=1)
        self.search_box.pack(side="right", padx=(8, 0))
        self.search_entry = SearchEntry(self.search_box, "Filter orphans…", self.f["small"], width=23)
        self.search_entry.pack(padx=(8, 6), pady=5)
        self.search_entry.bind("<KeyRelease>", self._on_search_key, add="+")
        self.search_entry.bind("<Escape>", self._on_search_escape, add="+")
        self.search_entry.bind(
            "<FocusIn>", lambda _e: self.search_box.configure(highlightbackground=ACCENT), add="+",
        )
        self.search_entry.bind(
            "<FocusOut>", lambda _e: self.search_box.configure(highlightbackground=LINE), add="+",
        )

        title_wrap = tk.Frame(head, bg=PAPER)
        title_wrap.pack(side="left")
        tk.Label(title_wrap, text="Orphans", font=self.f["h2"], bg=PAPER, fg=INK).pack(side="left")
        self.count_pill = tk.Label(
            title_wrap, text="0", font=self.f["tiny_bold"], bg=SOFT, fg=MUTED,
            padx=8, pady=2,
        )
        self.count_pill.pack(side="left", padx=(9, 0))

        self.list_holder = tk.Frame(card, bg=PAPER)
        self.list_holder.pack(fill="both", expand=True)
        self._arrow_up = tk.PhotoImage(file=resource_path("assets/arrow-up.png"))
        self._arrow_down = tk.PhotoImage(file=resource_path("assets/arrow-down.png"))
        self._refs.extend((self._arrow_up, self._arrow_down))
        tree_wrap = tk.Frame(self.list_holder, bg=PAPER)
        tree_wrap.pack(side="left", fill="both", expand=True, padx=(8, 0))
        self.tree = ttk.Treeview(
            tree_wrap, columns=("kind", "name", "folder", "target"),
            show="headings", selectmode="browse", style="Orphans.Treeview", height=7,
        )
        col_defs = [
            ("kind", 92, 80, False),
            ("name", 238, 110, False),
            ("folder", 250, 140, True),
            ("target", 340, 120, True),
        ]
        for cid, width, minw, stretch in col_defs:
            self.tree.heading(cid, text=COLUMN_LABELS[cid], anchor="w",
                              command=lambda c=cid: self._on_heading(c))
            self.tree.column(cid, width=width, minwidth=minw, stretch=stretch, anchor="w")
        self.tree.tag_configure("even", background=PAPER, foreground=INK)
        self.tree.tag_configure("odd", background=SOFT_HEAD, foreground=INK)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb = ttk.Scrollbar(
            self.list_holder, orient="vertical", command=self.tree.yview,
            style="Orphans.Vertical.TScrollbar",
        )
        vsb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _e: self._open_selected_folder())
        self.tree.bind("<Button-3>", self._on_tree_context)
        self._update_headings()

        # Empty / status overlay, placed over the list holder when needed.
        self.overlay = tk.Frame(self.list_holder, bg=PAPER)
        self._empty_img = tk.PhotoImage(file=resource_path("assets/empty.png"))
        self._refs.append(self._empty_img)
        tk.Label(self.overlay, image=self._empty_img, bg=PAPER, bd=0).pack()
        self.overlay_title = tk.Label(self.overlay, text="", font=self.f["h2"], bg=PAPER, fg=INK)
        self.overlay_title.pack(pady=(2, 3))
        self.overlay_body = tk.Label(
            self.overlay, text="", font=self.f["small"], bg=PAPER, fg=MUTED,
            justify="center", wraplength=500,
        )
        self.overlay_body.pack()

        # Details panel ---------------------------------------------------
        details = tk.Frame(card, bg=SOFT, highlightbackground=LINE, highlightthickness=1)
        details.pack(fill="x", padx=16, pady=(0, 14))
        self.details = details
        d_in = tk.Frame(details, bg=SOFT)
        d_in.pack(fill="x", padx=14, pady=10)
        d_in.columnconfigure(1, weight=1)

        self.detail_badge = tk.Label(
            d_in, text="Orphan", font=self.f["badge"], bg=SOFT, fg=MUTED, padx=9, pady=3,
        )
        self.detail_badge.grid(row=0, column=0, sticky="w")
        self.detail_path_var = tk.StringVar(value="Select an orphan to see its last known address.")
        self.detail_path = tk.Label(
            d_in, textvariable=self.detail_path_var, font=self.f["body_bold"],
            bg=SOFT, fg=INK, anchor="w",
        )
        self.detail_path.grid(row=0, column=1, columnspan=2, sticky="w", padx=(10, 0))
        self.detail_meta_var = tk.StringVar(value="Nothing is uploaded, and nothing is deleted without you.")
        self.detail_meta = tk.Label(
            d_in, textvariable=self.detail_meta_var, font=self.f["small"],
            bg=SOFT, fg=MUTED, anchor="w",
        )
        self.detail_meta.grid(row=1, column=0, columnspan=2, sticky="w", pady=(7, 0))

        btn_row = tk.Frame(d_in, bg=SOFT)
        btn_row.grid(row=1, column=2, sticky="e", pady=(6, 0))
        btn_kwargs = dict(font=self.f["small_bold"], bg=SOFT, padx=11, pady=5, radius=9)
        self.open_btn = CanvasButton(
            btn_row, "Open folder", self._open_selected_folder,
            fill=INK, hover_fill=INK_HOVER, fg=PAPER, **btn_kwargs,
        )
        self.open_btn.pack(side="left")
        self.copy_path_btn = CanvasButton(
            btn_row, "Copy path", self._copy_selected_path,
            fill=PAPER, hover_fill=PEACH, fg=INK, outline=LINE, hover_outline=PEACH_LINE,
            **btn_kwargs,
        )
        self.copy_path_btn.pack(side="left", padx=(6, 0))
        self.copy_target_btn = CanvasButton(
            btn_row, "Copy target", self._copy_selected_target,
            fill=PAPER, hover_fill=PEACH, fg=INK, outline=LINE, hover_outline=PEACH_LINE,
            **btn_kwargs,
        )
        self.copy_target_btn.pack(side="left", padx=(6, 0))
        for btn in (self.open_btn, self.copy_path_btn, self.copy_target_btn):
            btn.set_enabled(False)

        # Footer ----------------------------------------------------------
        footer = tk.Frame(outer, bg=CREAM)
        footer.pack(fill="x", pady=(8, 0))
        tk.Label(
            footer,
            text="Checks .lnk shortcuts · local .url / .website / .library-ms references · symlinks & junctions",
            font=self.f["tiny"], bg=CREAM, fg=FAINT,
        ).pack(side="left")
        tk.Label(
            footer, text="Nothing leaves your PC", font=self.f["tiny"], bg=CREAM, fg=FAINT,
        ).pack(side="right")

        # Context menu ----------------------------------------------------
        self.menu = tk.Menu(
            self.root, tearoff=0, bg=PAPER, fg=INK, activebackground=PEACH,
            activeforeground=INK, font=self.f["small"], bd=1, relief="solid",
        )
        self.menu.add_command(label="Open folder", command=self._open_selected_folder)
        self.menu.add_command(label="Copy path", command=self._copy_selected_path)
        self.menu.add_command(label="Copy target", command=self._copy_selected_target)

        # Toast -----------------------------------------------------------
        self.toast = tk.Label(
            self.root, text="", font=self.f["small_bold"], bg=INK, fg=PAPER,
            padx=14, pady=7, bd=0,
        )

    def _bind_keys(self):
        self.root.bind("<F5>", self._on_f5)
        self.root.bind("<Control-f>", self._focus_search)
        self.root.bind("<Escape>", self._on_escape)

    def _init_scopes(self):
        for root in fixed_drives():
            self._add_scope(root, root, selected=True, tooltip=root)
        if not self._scopes:
            self.status_var.set("No fixed drives found — add a folder to scan.")

    def _add_scope(self, root: str, label: str, *, selected: bool, tooltip: str | None = None):
        chip = ToggleChip(
            self.chips_frame, label, selected=selected, font=self.f["chip"], bg=PAPER,
            tooltip=tooltip,
        )
        chip.pack(side="left", padx=(0, 8))
        self._scopes.append({"root": root, "label": label, "chip": chip})

    def _short_scope_label(self, path: str) -> str:
        path = os.path.normpath(path)
        if len(path) <= 28:
            return path
        return elide_middle(path, 28)

    def _on_rule_changed(self, _selected=None):
        self.settings["ignore_cross_drive"] = bool(self.rule_cross_chip.selected)
        self.settings["ignore_mirror"] = bool(self.rule_mirror_chip.selected)
        self.settings["ignore_internal_windows"] = bool(self.rule_internal_chip.selected)
        if self._scanning:
            self.status_var.set("Rule changed — it will apply to the next scan.")
        elif self._has_scanned:
            self.status_var.set("Rules changed — press “Scan for orphans” to refresh the list.")

    # ------------------------------------------------------------- scanning

    def _selected_roots(self) -> list[str]:
        return [scope["root"] for scope in self._scopes if scope["chip"].selected]

    def _on_scan_clicked(self):
        if self._scanning:
            self._cancel_scan()
        else:
            self._start_scan()

    def _start_scan(self):
        roots = self._selected_roots()
        if not roots:
            messagebox.showinfo(
                APP_NAME,
                "The orphanage needs somewhere to look.\nPick at least one drive or add a folder first.",
                parent=self.root,
            )
            return

        self._generation += 1
        gen = self._generation
        cancel = threading.Event()
        self._cancel_event = cancel
        self._scanning = True
        self._has_scanned = False
        self._cancelled = False
        self.findings = []
        self._iid_to_index = {}
        self._selected_index = None
        self.tree.delete(*self.tree.get_children())
        self._clear_details()
        self._apply_stats(core.ScanStats(), 0)
        self._update_count_pill()

        if self._filter_job is not None:
            try:
                self.root.after_cancel(self._filter_job)
            except tk.TclError:
                pass
            self._filter_job = None
        self.search_entry.set_value("")
        self.kind_var.set("All kinds")

        self.scan_btn.set_enabled(True)
        self.scan_btn.set_text("Stop scanning")
        self.scan_btn.set_palette(fill=INK, hover_fill=INK_HOVER, fg=PAPER, outline=None)
        self.export_btn.set_enabled(False)
        self.progress.start()
        self.status_var.set("Waking up the caretaker…")
        self._update_overlay()

        options = core.ScanOptions(
            ignore_cross_drive=bool(self.rule_cross_chip.selected),
            ignore_mirror=bool(self.rule_mirror_chip.selected),
            mirror_path=config.DEFAULT_MIRROR_PATH,
            ignore_internal_windows=bool(self.rule_internal_chip.selected),
        )
        self._worker = threading.Thread(
            target=self._worker_run, args=(roots, gen, cancel, options), daemon=True,
            name=f"orphans66-scan-{gen}",
        )
        self._worker.start()

    def _cancel_scan(self):
        if not self._scanning or self._cancel_event is None:
            return
        self._cancel_event.set()
        self.scan_btn.set_enabled(False)
        self.scan_btn.set_text("Stopping…")
        self.status_var.set("Stopping gently — finishing the current folder…")

    def _worker_run(self, roots: list[str], gen: int, cancel: threading.Event, options: core.ScanOptions):
        pending: list[core.Finding] = []
        last_flush = [0.0]

        def flush(force: bool = False):
            now = time.monotonic()
            if not pending:
                return
            if force or len(pending) >= 25 or now - last_flush[0] >= 0.15:
                batch = list(pending)
                pending.clear()
                last_flush[0] = now
                self._queue.put(("findings", gen, batch))

        def on_finding(finding: core.Finding):
            pending.append(finding)
            flush(force=False)

        def on_progress(stats: core.ScanStats, current: str):
            flush(force=True)
            self._queue.put(("progress", gen, stats, current))

        try:
            result = core.scan_roots(
                roots, on_finding=on_finding, on_progress=on_progress, cancel=cancel,
                options=options,
            )
            flush(force=True)
            self._queue.put(("done", gen, result))
        except Exception as exc:  # shown to the user, never hidden
            flush(force=True)
            self._queue.put(("error", gen, f"{type(exc).__name__}: {exc}"))

    def _poll_queue(self):
        if self._closing:
            return
        try:
            while True:
                msg = self._queue.get_nowait()
                try:
                    self._dispatch(msg)
                except Exception as exc:
                    self._scan_failed(f"interface error: {type(exc).__name__}: {exc}")
        except queue.Empty:
            pass
        finally:
            if not self._closing:
                try:
                    self._poll_job = self.root.after(60, self._poll_queue)
                except tk.TclError:
                    self._poll_job = None

    def _dispatch(self, msg):
        kind = msg[0]
        gen = msg[1]
        if gen != self._generation:
            return
        if kind == "findings":
            if self._scanning:
                self._on_findings_batch(msg[2])
        elif kind == "progress":
            if self._scanning:
                self._on_progress(msg[2], msg[3])
        elif kind == "done":
            self._finish_scan(msg[2])
        elif kind == "error":
            self._scan_failed(msg[2])

    def _on_findings_batch(self, batch: list[core.Finding]):
        start = len(self.findings)
        self.findings.extend(batch)
        for offset, finding in enumerate(batch):
            idx = start + offset
            if self._matches_filter(finding):
                self._insert_tree_row(idx, finding)
        self._set_stat("orphans", len(self.findings))
        self._update_count_pill()
        self._update_overlay()

    def _on_progress(self, stats: core.ScanStats, current: str):
        self._apply_stats(stats, len(self.findings))
        short = elide_middle(current, 44)
        n = len(self.findings)
        self.status_var.set(
            f"Sniffing {short}  ·  {human_number(stats.files_checked)} files  ·  "
            f"{human_number(n)} {plural(n, 'orphan')}"
        )

    def _finish_scan(self, result: core.ScanResult):
        if not self._scanning:
            return
        self._scanning = False
        self._cancel_event = None
        self._has_scanned = True
        self._cancelled = result.cancelled
        self.findings = list(result.findings)
        self._selected_index = None

        self.scan_btn.set_enabled(True)
        self.scan_btn.set_text("Scan for orphans")
        self.scan_btn.set_palette(fill=ACCENT, hover_fill=ACCENT_HOVER, fg=PAPER, outline=None)
        self.progress.stop(full=not result.cancelled)
        self._apply_stats(result.stats, len(self.findings))
        self._rebuild_tree()
        self.export_btn.set_enabled(bool(self.findings))

        n = len(self.findings)
        secs = friendly_seconds(result.seconds)
        prefix = f"Stopped early after {secs}" if result.cancelled else f"All done in {secs}"
        parts = [
            f"{prefix} · {n:,} {plural(n, 'orphan')} found",
            f"{human_number(result.stats.files_checked)} files",
        ]
        if result.stats.skipped:
            parts.append(f"{human_number(result.stats.skipped)} skipped")
        if result.stats.unresolved:
            parts.append(f"{human_number(result.stats.unresolved)} unchecked")
        if result.stats.ignored:
            parts.append(f"{human_number(result.stats.ignored)} ignored")
        self.status_var.set(" · ".join(parts))

    def _scan_failed(self, message: str):
        if self._closing:
            return
        was_scanning = self._scanning
        self._scanning = False
        self._cancel_event = None
        self._has_scanned = True
        self.scan_btn.set_enabled(True)
        self.scan_btn.set_text("Scan for orphans")
        self.scan_btn.set_palette(fill=ACCENT, hover_fill=ACCENT_HOVER, fg=PAPER, outline=None)
        self.progress.stop(full=False)
        self.status_var.set("The scan tripped over something — see the message.")
        self.overlay_title.configure(text="Even the caretaker tripped.")
        self.overlay_body.configure(
            text="The scan stopped unexpectedly. Try again, or pick a smaller folder.\n" + message,
        )
        self.overlay.place(relx=0.5, rely=0.5, anchor="center")
        if was_scanning:
            messagebox.showerror(
                APP_NAME, "The scan stopped unexpectedly.\n\n" + message, parent=self.root,
            )

    # ------------------------------------------------------ results display

    def _matches_filter(self, finding: core.Finding) -> bool:
        kind_filter = KIND_FILTER_MAP.get(self.kind_var.get())
        if kind_filter is not None and finding.kind != kind_filter:
            return False
        query = self.search_entry.value().strip().lower()
        if not query:
            return True
        haystack = (finding.kind, finding.name, finding.folder, finding.path, finding.target, finding.reason)
        return any(query in part.lower() for part in haystack)

    def _filtered_indices(self) -> list[int]:
        indices = [i for i, f in enumerate(self.findings) if self._matches_filter(f)]
        key_fn = SORT_KEYS.get(self._sort_key, SORT_KEYS["name"])
        indices.sort(key=lambda i: key_fn(self.findings[i]), reverse=self._sort_desc)
        return indices

    def _update_headings(self):
        for col, base in COLUMN_LABELS.items():
            image = ""
            if col == self._sort_key:
                image = self._arrow_down if self._sort_desc else self._arrow_up
            self.tree.heading(col, text=base, image=image)

    def _insert_tree_row(self, idx: int, finding: core.Finding):
        iid = f"f{idx}"
        pos = len(self.tree.get_children())
        self.tree.insert(
            "", "end", iid=iid,
            values=(finding.kind, finding.name, finding.folder, finding.target or "—"),
            tags=("odd" if pos % 2 else "even",),
        )
        self._iid_to_index[iid] = idx

    def _rebuild_tree(self):
        self.tree.delete(*self.tree.get_children())
        self._iid_to_index = {}
        self._selected_index = None
        for pos, idx in enumerate(self._filtered_indices()):
            finding = self.findings[idx]
            iid = f"f{idx}"
            self.tree.insert(
                "", "end", iid=iid,
                values=(finding.kind, finding.name, finding.folder, finding.target or "—"),
                tags=("odd" if pos % 2 else "even",),
            )
            self._iid_to_index[iid] = idx
        self._update_headings()
        self._update_count_pill()
        self._clear_details()
        self._update_overlay()

    def _update_count_pill(self):
        self.count_pill.configure(text=str(len(self.findings)))

    def _update_overlay(self):
        if self._closing:
            return
        rows = self.tree.get_children()
        if rows:
            self.overlay.place_forget()
            return

        total = len(self.findings)
        self.overlay_title.configure(fg=INK)
        if self._scanning:
            title = "Sniffing around…"
            if total:
                body = (
                    "Checking shortcuts, references, symlinks and junctions.\n"
                    f"{human_number(total)} {plural(total, 'orphan')} found so far."
                )
            else:
                body = (
                    "Checking shortcuts, references, symlinks and junctions.\n"
                    "They'll appear here the moment they're found."
                )
        elif total > 0 and not rows:
            title = "No orphans match that filter."
            body = "Try a different word or set the kind back to All kinds."
        elif not self._has_scanned:
            title = "The orphanage is quiet."
            body = (
                "Pick your drives above and press “Scan for orphans”.\n"
                "Broken shortcuts, stale references, symlinks and junctions will show up here."
            )
        elif self._cancelled:
            title = "Sniffing stopped early."
            body = "No orphans were found before you stopped the scan."
        else:
            title = "No orphans today!"
            body = "Every checked link still has a home. Suspiciously tidy."
        self.overlay_title.configure(text=title)
        self.overlay_body.configure(text=body)
        self.overlay.place(relx=0.5, rely=0.5, anchor="center")

    def _apply_stats(self, stats: core.ScanStats, orphan_count: int):
        self._set_stat("orphans", orphan_count)
        self._set_stat("files", stats.files_checked)
        self._set_stat("shortcuts", stats.shortcuts_checked)
        self._set_stat("skipped", stats.skipped)

    def _set_stat(self, key: str, value: int):
        self.stat_labels[key].configure(text=human_number(int(value)))

    # ------------------------------------------------------- selection/actions

    def _clear_details(self):
        self._selected_index = None
        self.detail_badge.configure(text="Orphan", bg=SOFT, fg=MUTED)
        self.detail_path_var.set("Select an orphan to see its last known address.")
        self.detail_meta_var.set("Nothing is uploaded, and nothing is deleted without you.")
        for btn in (self.open_btn, self.copy_path_btn, self.copy_target_btn):
            btn.set_enabled(False)

    def _on_tree_select(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            self._clear_details()
            return
        idx = self._iid_to_index.get(selection[0])
        if idx is None or idx >= len(self.findings):
            self._clear_details()
            return
        self._selected_index = idx
        finding = self.findings[idx]
        bg, fg = KIND_PALETTE.get(finding.kind, (SOFT, MUTED))
        self.detail_badge.configure(text=finding.kind, bg=bg, fg=fg)
        self.detail_path_var.set(elide_middle_px(finding.path, self.f["body_bold"], 590))
        target = elide_middle_px(finding.target, self.f["small"], 320) if finding.target else "—"
        self.detail_meta_var.set(f"Points to  {target}    ·    Why  {finding.reason}")
        self.open_btn.set_enabled(True)
        self.copy_path_btn.set_enabled(True)
        self.copy_target_btn.set_enabled(bool(finding.target))

    def _selected_finding(self) -> core.Finding | None:
        if self._selected_index is None or self._selected_index >= len(self.findings):
            return None
        return self.findings[self._selected_index]

    def _on_tree_context(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self._on_tree_select()
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def _open_selected_folder(self):
        finding = self._selected_finding()
        if finding is None:
            return
        path = finding.path
        try:
            if os.path.exists(path):
                if not reveal_in_explorer(path):
                    subprocess.Popen(explorer_select_command(path))
            else:
                parent = os.path.dirname(path)
                if os.path.isdir(parent):
                    os.startfile(parent)  # type: ignore[attr-defined]
                else:
                    self._toast("That folder is gone too.")
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Could not open the folder.\n\n{exc}", parent=self.root)

    def _copy_to_clipboard(self, text: str, toast: str):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self._toast(toast)
        except tk.TclError as exc:
            messagebox.showerror(APP_NAME, f"Could not copy to the clipboard.\n\n{exc}", parent=self.root)

    def _copy_selected_path(self):
        finding = self._selected_finding()
        if finding is not None:
            self._copy_to_clipboard(finding.path, "Path copied")

    def _copy_selected_target(self):
        finding = self._selected_finding()
        if finding is not None and finding.target:
            self._copy_to_clipboard(finding.target, "Target copied")

    def _toast(self, text: str):
        if self._closing:
            return
        if self._toast_job is not None:
            try:
                self.root.after_cancel(self._toast_job)
            except tk.TclError:
                pass
        self.toast.configure(text=text)
        self.toast.place(relx=0.5, rely=1.0, y=-20, anchor="s")
        self.toast.lift()
        try:
            self._toast_job = self.root.after(1700, self._hide_toast)
        except tk.TclError:
            self._toast_job = None

    def _hide_toast(self):
        self._toast_job = None
        if not self._closing:
            try:
                self.toast.place_forget()
            except tk.TclError:
                pass

    def _export_csv(self):
        if not self.findings:
            return
        home = os.path.expanduser("~")
        desktop = os.path.join(home, "Desktop")
        initial_dir = desktop if os.path.isdir(desktop) else home
        default_name = f"orphans66-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export orphan list",
            initialdir=initial_dir,
            initialfile=default_name,
            defaultextension=".csv",
            filetypes=[("CSV file", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            count = core.write_csv(self.findings, path)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not save the CSV.\n\n{exc}", parent=self.root)
            return
        self._toast(f"Saved {count} {plural(count, 'orphan')} → {os.path.basename(path)}")

    # ------------------------------------------------------------- input bits

    def _on_heading(self, col: str):
        if col == self._sort_key:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_key = col
            self._sort_desc = False
        self._rebuild_tree()

    def _on_search_key(self, _event=None):
        if self._filter_job is not None:
            try:
                self.root.after_cancel(self._filter_job)
            except tk.TclError:
                pass
        try:
            self._filter_job = self.root.after(140, self._apply_filter_now)
        except tk.TclError:
            self._filter_job = None

    def _apply_filter_now(self):
        self._filter_job = None
        if not self._closing:
            self._rebuild_tree()

    def _on_search_escape(self, _event=None):
        if self.search_entry.value():
            self.search_entry.set_value("")
            self.root.focus_set()
            self._rebuild_tree()
            return "break"
        return None

    def _focus_search(self, _event=None):
        self.search_entry.focus_set()
        return "break"

    def _on_f5(self, _event=None):
        if self._scanning:
            self._cancel_scan()
        else:
            self._start_scan()
        return "break"

    def _on_escape(self, _event=None):
        if self._scanning:
            self._cancel_scan()
        return "break"

    def _add_folder(self):
        chosen = filedialog.askdirectory(
            parent=self.root, title="Add a folder to the orphanage",
            initialdir=os.path.expanduser("~"), mustexist=True,
        )
        if not chosen:
            return
        root = os.path.normpath(os.path.abspath(chosen))
        for scope in self._scopes:
            if os.path.normcase(scope["root"]) == os.path.normcase(root):
                scope["chip"].set_selected(True)
                if not self._scanning:
                    self.status_var.set("Folder already on the list — it's selected.")
                return
        self._add_scope(root, self._short_scope_label(root), selected=True, tooltip=root)
        if not self._scanning:
            self.status_var.set("Folder added — press “Scan for orphans” when ready.")

    # ------------------------------------------------------------------- close

    def _on_close(self):
        self._closing = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        for job in (self._poll_job, self._filter_job, self._toast_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
        self._poll_job = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def run_app() -> int:
    root = tk.Tk()
    Orphans66App(root)
    root.mainloop()
    return 0
