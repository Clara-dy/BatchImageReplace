#!/usr/bin/env python3
"""图片快速替换 - 图形界面，支持单个/批量拖放替换。"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk
from typing import Any

from rename_core import (
    MAX_BATCH_SIZE,
    RenameError,
    apply_batch_replace,
    build_batch_replace_plans,
    is_image,
)

try:
    import windnd
except ImportError:
    windnd = None

try:
    from PIL import Image, ImageDraw, ImageOps, ImageTk

    def _register_pil_plugins() -> None:
        for module_name in (
            "PIL.WebPImagePlugin",
            "PIL.AvifImagePlugin",
            "PIL.HeifImagePlugin",
            "PIL.JpegImagePlugin",
            "PIL.PngImagePlugin",
            "PIL.GifImagePlugin",
            "PIL.BmpImagePlugin",
            "PIL.TiffImagePlugin",
        ):
            try:
                __import__(module_name)
            except ImportError:
                pass

    _register_pil_plugins()
except ImportError:
    Image = None
    ImageDraw = None
    ImageOps = None
    ImageTk = None


IMAGE_TYPES = [
    ("图片文件", "*.webp *.png *.jpg *.jpeg *.gif *.bmp *.tif *.tiff *.avif *.ico"),
    ("所有文件", "*.*"),
]

SINGLE_THUMB_SIZE = (120, 120)
PAIR_THUMB_SIZE = (72, 72)
DEFAULT_WIDTH = 760
DEFAULT_HEIGHT = 520
MIN_WIDTH = 300
MIN_HEIGHT = 240
STACK_BREAK_WIDTH = 560
FONT_BASE = 15
FONT_BUTTON = 15
FONT_MIN_PX = 14
WINDOW_CORNER_RADIUS = 12
BTN_PAD_X = 8
BTN_PAD_Y = 4
TOOLBAR_HEIGHT = 36
TITLE_BAR_HEIGHT = 32
TITLE_ICON_SIZE = 16
TITLE_CTL_SIZE = 28
RESIZE_MARGIN = 8

# Low-saturation sage green theme (inspired by AndroidToolKit-style UI)
COLOR_BG = "#F7F8F2"  # main cream-green background
COLOR_SURFACE = "#F0F2F5"  # header / secondary surface
COLOR_TITLE_BG = "#E8EBE4"  # custom title bar
COLOR_ACCENT = "#D2D9C6"  # muted sage accent
COLOR_TEXT = "#1B2018"  # dark forest text
COLOR_MUTED = "#6B7364"  # secondary text
PLACEHOLDER_BG = "#E8EBE0"  # soft sage placeholder
PLACEHOLDER_FG = "#6B7360"
COLOR_BORDER = "#C5CDB8"
CORNER_RADIUS = 14
_UI_SUPERSAMPLE = 2


def _windows_window_dpi(root: tk.Misc) -> float | None:
    """Per-Monitor DPI（200% 屏上 winfo_fpixels 有时仍为 96，需用 API 校正）。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        root.update_idletasks()
        hwnd = int(root.winfo_id())
        parent = ctypes.windll.user32.GetParent(hwnd)
        if parent:
            hwnd = parent
        get_dpi = getattr(ctypes.windll.user32, "GetDpiForWindow", None)
        if get_dpi is not None:
            dpi = float(get_dpi(hwnd))
            if dpi > 0:
                return dpi
    except Exception:
        pass
    return None


def read_ui_metrics(root: tk.Misc) -> tuple[float, float]:
    """读取显示器 DPI 与统一缩放系数 scale = dpi / 96。"""
    dpi = _windows_window_dpi(root)
    if dpi is None:
        try:
            dpi = float(root.winfo_fpixels("1i"))
        except tk.TclError:
            dpi = 96.0
    return dpi, max(1.0, dpi / 96.0)


def apply_ui_metrics(root: tk.Tk) -> tuple[float, float]:
    """单一入口：同步 DPI、固定 tk scaling=1、更新高清自绘倍率。"""
    dpi, scale = read_ui_metrics(root)
    root._ui_dpi = dpi  # type: ignore[attr-defined]
    root._dpi_scale = scale  # type: ignore[attr-defined]
    try:
        root.tk.call("tk", "scaling", 1.0)
    except tk.TclError:
        pass
    global _UI_SUPERSAMPLE
    _UI_SUPERSAMPLE = max(2, int(round(scale)))
    return dpi, scale


def ui_scale(root: tk.Misc, value: int | float) -> int:
    """所有布局尺寸（窗口/边距/缩略图/字号像素）均经此函数缩放。"""
    scale = getattr(root, "_dpi_scale", None)
    if scale is None:
        try:
            top = root.winfo_toplevel()
            _, scale = read_ui_metrics(top)  # type: ignore[arg-type]
        except (tk.TclError, AttributeError):
            scale = 1.0
    return max(1, int(round(float(value) * scale)))


def _window_hwnd(root: tk.Tk) -> int:
    import ctypes

    hwnd = int(root.winfo_id())
    parent = ctypes.windll.user32.GetParent(hwnd)
    return parent if parent else hwnd


_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_SHOWWINDOW = 0x0040


def _win32_set_window_bounds(root: tk.Tk, x: int, y: int, w: int | None, h: int | None) -> bool:
    """直接调用 SetWindowPos，缩放/拖动时比 tk geometry 更顺滑。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        hwnd = _window_hwnd(root)
        flags = _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_SHOWWINDOW
        if w is None or h is None:
            w = root.winfo_width()
            h = root.winfo_height()
            flags |= _SWP_NOSIZE
        ctypes.windll.user32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h), flags)
        return True
    except Exception:
        return False


def apply_rounded_window_corners(app: tk.Tk, width: int | None = None, height: int | None = None) -> None:
    """自绘窗口外轮廓圆角（Windows SetWindowRgn + DWM）。"""
    if sys.platform != "win32" or not getattr(app, "_use_custom_chrome", False):
        return
    try:
        import ctypes

        hwnd = _window_hwnd(app)
        if getattr(app, "_is_maximized", False):
            ctypes.windll.user32.SetWindowRgn(hwnd, 0, True)
            return
        w = width if width is not None else app.winfo_width()
        h = height if height is not None else app.winfo_height()
        if w < 4 or h < 4:
            return
        radius = max(8, ui_scale(app, WINDOW_CORNER_RADIUS))
        try:
            dwm = ctypes.windll.dwmapi
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass
        region = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius * 2, radius * 2)
        ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
    except Exception:
        pass


def _enable_dpi_awareness() -> None:
    """Avoid Windows bitmap-scaling blur on high-DPI displays."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _dpi_scale(root: tk.Tk) -> float:
    return read_ui_metrics(root)[1]


def _layout_scale(root: tk.Misc, value: int) -> int:
    return ui_scale(root, value)


def _font_size_for(root: tk.Misc, base: int) -> int:
    """负数 = 像素字号，随 DPI 缩放（200% 屏约为 100% 的 2 倍）。"""
    return -max(FONT_MIN_PX, ui_scale(root, base))


def _apply_tk_scaling(root: tk.Tk) -> float:
    return apply_ui_metrics(root)[1]


def _scale_px(root: tk.Misc, value: int) -> int:
    return _layout_scale(root, value)


def _ui_font(root: tk.Misc, size: int, *, bold: bool = False) -> tuple[str, int] | tuple[str, int, str]:
    px = _font_size_for(root, size)
    if bold:
        return ("Microsoft YaHei UI", px, "bold")
    return ("Microsoft YaHei UI", px)


def _scaled_tkfont(root: tk.Misc, size: int) -> tkfont.Font:
    return tkfont.Font(family="Microsoft YaHei UI", size=_font_size_for(root, size))


def _init_ui_supersample(root: tk.Tk) -> int:
    global _UI_SUPERSAMPLE
    _, scale = read_ui_metrics(root)
    _UI_SUPERSAMPLE = max(2, int(round(scale)))
    return _UI_SUPERSAMPLE


def _widget_bg(widget: tk.Misc) -> str:
    try:
        bg = widget.cget("bg")
        if bg:
            return str(bg)
    except tk.TclError:
        pass
    return COLOR_BG


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rounded_image(
    width: int,
    height: int,
    radius: int,
    fill: str,
    outline: str | None = None,
    outline_width: int = 1,
) -> Image.Image:
    assert Image is not None and ImageDraw is not None
    w, h = max(1, width), max(1, height)
    corner = min(radius, w // 2, h // 2)
    ss = _UI_SUPERSAMPLE
    sw, sh = w * ss, h * ss
    sc = min(corner * ss, sw // 2, sh // 2)
    ow = max(1, outline_width * ss)
    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if outline and outline_width:
        half = ow / 2
        draw.rounded_rectangle(
            [half, half, sw - half - 1, sh - half - 1],
            radius=sc,
            fill=_hex_to_rgb(fill),
            outline=_hex_to_rgb(outline),
            width=ow,
        )
    else:
        draw.rounded_rectangle([0, 0, sw - 1, sh - 1], radius=sc, fill=_hex_to_rgb(fill))
    if ss > 1:
        img = img.resize((w, h), Image.Resampling.LANCZOS)
    return img


def _photo_from_image(img: Image.Image) -> ImageTk.PhotoImage:
    assert ImageTk is not None
    return ImageTk.PhotoImage(img)


class RoundedButton(tk.Frame):
    _BTN_COLORS = {
        "normal": (COLOR_ACCENT, COLOR_TEXT),
        "active": ("#C5CDB8", COLOR_TEXT),
        "pressed": ("#B8C0A8", COLOR_TEXT),
    }
    _ACCENT_COLORS = {
        "normal": ("#B8C4A4", COLOR_TEXT),
        "active": ("#A8B89A", COLOR_TEXT),
        "pressed": ("#9AAB94", COLOR_TEXT),
    }
    _PRIMARY_COLORS = {
        "normal": ("#4A5E42", "#FFFFFF"),
        "active": ("#3D4F38", "#FFFFFF"),
        "pressed": ("#354538", "#FFFFFF"),
    }

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        command=None,
        *,
        accent: bool = False,
        primary: bool = False,
    ) -> None:
        bg = _widget_bg(parent)
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self._text = text
        self._command = command
        self._accent = accent
        self._primary = primary
        self._state = "normal"
        top = parent.winfo_toplevel()
        self._font = _scaled_tkfont(top, FONT_BUTTON)
        self._pad_x = _layout_scale(top, BTN_PAD_X)
        self._pad_y = _layout_scale(top, BTN_PAD_Y)
        self._photo: Any = None
        self._label = tk.Label(
            self, text="", bd=0, highlightthickness=0, cursor="hand2", bg=bg
        )
        self._label.pack()
        self._redraw()
        for widget in (self, self._label):
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
            widget.bind("<Button-1>", self._on_press)
            widget.bind("<ButtonRelease-1>", self._on_release)

    def configure(self, cnf=None, **kwargs) -> None:
        if cnf:
            kwargs.update(cnf)
        if "text" in kwargs:
            self._text = kwargs.pop("text")
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if kwargs:
            super().configure(kwargs)
        self._redraw()

    config = configure

    def _palette(self) -> dict[str, tuple[str, str]]:
        if self._primary:
            return self._PRIMARY_COLORS
        return self._ACCENT_COLORS if self._accent else self._BTN_COLORS

    def _border_color(self) -> str:
        return "#2F3D2A" if self._primary else COLOR_BORDER

    def _redraw(self) -> None:
        fill, fg = self._palette()[self._state]
        bg = _widget_bg(self.master)
        border = self._border_color()
        if Image is None or ImageTk is None:
            self._label.configure(
                text=self._text,
                bg=fill,
                fg=fg,
                font=self._font,
                padx=self._pad_x,
                pady=self._pad_y,
            )
            return

        text_width = self._font.measure(self._text) + self._pad_x * 2
        text_height = self._font.metrics("linespace") + self._pad_y * 2
        radius = min(_layout_scale(self.master, CORNER_RADIUS), text_height // 2, text_width // 2)
        img = _rounded_image(text_width, text_height, radius, fill, border, 1)
        self._photo = _photo_from_image(img)
        self._label.configure(
            image=self._photo,
            text=self._text,
            compound="center",
            fg=fg,
            font=self._font,
            bg=bg,
        )

    def _on_enter(self, _event: tk.Event | None = None) -> None:
        if self._state != "pressed":
            self._state = "active"
            self._redraw()

    def _on_leave(self, _event: tk.Event | None = None) -> None:
        self._state = "normal"
        self._redraw()

    def _on_press(self, _event: tk.Event | None = None) -> None:
        self._state = "pressed"
        self._redraw()

    def _on_release(self, _event: tk.Event | None = None) -> None:
        if self._state != "pressed":
            return
        self._state = "active"
        self._redraw()
        if self._command:
            self._command()


class RoundedLabelFrame(tk.Frame):
    def __init__(self, parent: tk.Misc, text: str = "", *, padding: int = 10) -> None:
        bg = _widget_bg(parent)
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self._padding = padding
        self._border_photo: Any = None
        self._border_id: int | None = None

        self._canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self._canvas.place(relx=0, rely=0, relwidth=1, relheight=1)

        self.content = tk.Frame(self, bg=COLOR_BG, bd=0, highlightthickness=0)
        self.content.pack(fill="both", expand=True, padx=padding + 1, pady=padding + 1)

        self._title_label = tk.Label(
            self.content,
            text=text,
            bg=COLOR_BG,
            fg=COLOR_TEXT,
            font=_ui_font(self.winfo_toplevel(), FONT_BASE),
            anchor="w",
            justify="left",
        )
        if text:
            self._title_label.pack(anchor="w", pady=(0, 8))

        self.bind("<Configure>", self._on_frame_configure)

    def _on_frame_configure(self, _event: tk.Event | None = None) -> None:
        if not self.winfo_exists():
            return
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 4 or height < 4:
            return

        if Image is not None and ImageTk is not None:
            top = self.winfo_toplevel()
            corner = _layout_scale(top, CORNER_RADIUS)
            radius = min(corner, height // 2, width // 2)
            img = _rounded_image(width, height, radius, COLOR_BG, COLOR_BORDER, 1)
            self._border_photo = _photo_from_image(img)
            if self._border_id is None:
                self._border_id = self._canvas.create_image(
                    0, 0, anchor="nw", image=self._border_photo, tags="border"
                )
            else:
                self._canvas.itemconfigure(self._border_id, image=self._border_photo)
            try:
                self._canvas.tag_lower("border")
            except tk.TclError:
                pass

        try:
            self.content.lift()
        except tk.TclError:
            pass


class RoundedEntry(tk.Frame):
    def __init__(self, parent: tk.Misc, textvariable: tk.StringVar | None = None) -> None:
        bg = _widget_bg(parent)
        self._height = _layout_scale(parent, 34)
        self._radius = min(CORNER_RADIUS, self._height // 2)
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self._border_photo: Any = None

        self._canvas = tk.Canvas(
            self, height=self._height, bg=bg, highlightthickness=0, bd=0
        )
        self._canvas.pack(fill="x")

        self.entry = tk.Entry(
            self,
            textvariable=textvariable,
            bd=0,
            highlightthickness=0,
            bg="#FFFFFF",
            fg=COLOR_TEXT,
            insertbackground=COLOR_TEXT,
            font=_ui_font(parent, FONT_BASE),
        )
        self._canvas.bind("<Configure>", self._on_configure)
        self.after_idle(lambda: self._refresh(self._canvas.winfo_width() or 200))

    def _on_configure(self, event: tk.Event) -> None:
        self._refresh(event.width)

    def _refresh(self, width: int) -> None:
        height = self._height
        if width < 2:
            return
        radius = min(self._radius, width // 2, height // 2)
        if Image is not None and ImageTk is not None:
            img = _rounded_image(width, height, radius, "#FFFFFF", COLOR_BORDER, 1)
            self._border_photo = _photo_from_image(img)
            self._canvas.delete("all")
            self._canvas.create_image(0, 0, anchor="nw", image=self._border_photo)
        pad_y = 3
        self.entry.place(
            x=radius + 2,
            y=pad_y,
            width=max(20, width - 2 * radius - 4),
            height=height - 2 * pad_y,
        )
        self.entry.lift()

    def refresh_ui_metrics(self, root: tk.Misc) -> None:
        self._height = ui_scale(root, 34)
        self._radius = min(ui_scale(root, CORNER_RADIUS), self._height // 2)
        self._canvas.configure(height=self._height)
        self.entry.configure(font=_ui_font(root, FONT_BASE))
        self._refresh(self._canvas.winfo_width() or ui_scale(root, 200))


class RoundedThumbFrame(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        width: int,
        height: int,
        *,
        fill: str = PLACEHOLDER_BG,
    ) -> None:
        bg = _widget_bg(parent)
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self._width = width
        self._height = height
        self._fill = fill
        self._border_photo: Any = None
        self.configure(width=width, height=height)
        self.pack_propagate(False)

        self._canvas = tk.Canvas(
            self, width=width, height=height, bg=bg, highlightthickness=0, bd=0
        )
        self._canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self._canvas, bg=fill, bd=0, highlightthickness=0)
        inset = 2
        self._window_id = self._canvas.create_window(inset, inset, anchor="nw", window=self.inner)
        self._draw_border()

    def _draw_border(self) -> None:
        if Image is not None and ImageTk is not None:
            radius = min(CORNER_RADIUS, self._width // 4, self._height // 4)
            img = _rounded_image(
                self._width, self._height, radius, self._fill, COLOR_BORDER, 1
            )
            self._border_photo = _photo_from_image(img)
            self._canvas.delete("bg")
            self._canvas.create_image(0, 0, anchor="nw", image=self._border_photo, tags="bg")
            self._canvas.tag_lower("bg")
        inset = 2
        inner_w = max(1, self._width - 2 * inset)
        inner_h = max(1, self._height - 2 * inset)
        self._canvas.coords(self._window_id, inset, inset)
        self._canvas.itemconfigure(self._window_id, width=inner_w, height=inner_h)


class AppTitleBar(tk.Frame):
    """自绘标题栏：图标、标题、窗口控制；尺寸随 ui_scale 缩放。"""

    def __init__(self, app: "RenameApp") -> None:
        super().__init__(app, bg=COLOR_TITLE_BG, highlightthickness=0, bd=0)
        self._app = app
        self._drag: tuple[int, int, int, int] | None = None

        self._left = tk.Frame(self, bg=COLOR_TITLE_BG, highlightthickness=0, bd=0)
        self._left.pack(side="left", fill="y")

        self._icon_label = tk.Label(self._left, bg=COLOR_TITLE_BG, bd=0)
        self._icon_label.pack(side="left")

        self._title_label = tk.Label(
            self._left, text="图片快速替换", bg=COLOR_TITLE_BG, fg=COLOR_TEXT, bd=0
        )
        self._title_label.pack(side="left")

        self._controls = tk.Frame(self, bg=COLOR_TITLE_BG, highlightthickness=0, bd=0)
        self._controls.pack(side="right", fill="y")

        self._btn_min = self._make_ctl("—", app._window_minimize)
        self._btn_max = self._make_ctl("□", app._window_toggle_maximize)
        self._btn_close = self._make_ctl("✕", app._window_close, hover="#E81123", hover_fg="#FFFFFF")

        self.refresh_ui_metrics(app)
        for widget in (self, self._left, self._title_label, self._icon_label):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)
            widget.bind("<ButtonRelease-1>", self._stop_drag)
            widget.bind("<Double-Button-1>", lambda _e: app._window_toggle_maximize())

    def _make_ctl(self, text: str, command, *, hover: str = "#D8DED0", hover_fg: str = COLOR_TEXT) -> tk.Label:
        label = tk.Label(
            self._controls, text=text, bg=COLOR_TITLE_BG, fg=COLOR_TEXT, bd=0, cursor="hand2"
        )
        label.pack(side="left")

        def _on_click(_event: tk.Event) -> str:
            command()
            return "break"

        label.bind("<Button-1>", _on_click)
        label.bind("<Enter>", lambda _e: label.configure(bg=hover, fg=hover_fg))
        label.bind("<Leave>", lambda _e: label.configure(bg=COLOR_TITLE_BG, fg=COLOR_TEXT))
        return label

    def refresh_ui_metrics(self, app: "RenameApp") -> None:
        height = ui_scale(app, TITLE_BAR_HEIGHT)
        ctl = ui_scale(app, TITLE_CTL_SIZE)
        pad_x = ui_scale(app, 6)
        self.configure(height=height)
        self.pack_propagate(False)
        self._title_label.configure(font=_ui_font(app, FONT_BASE))
        for btn in (self._btn_min, self._btn_max, self._btn_close):
            btn.configure(font=_ui_font(app, FONT_BASE), width=max(2, ctl // 8), padx=pad_x)
        self._left.pack_configure(padx=(ui_scale(app, 10), 0))
        self._controls.pack_configure(padx=(0, ui_scale(app, 4)))
        png = app._resource_path("assets", "app_icon.png")
        if Image is not None and ImageTk is not None and png.is_file():
            try:
                size = ui_scale(app, TITLE_ICON_SIZE)
                img = Image.open(png).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
                self._icon_photo = ImageTk.PhotoImage(img)
                self._icon_label.configure(image=self._icon_photo)
            except Exception:
                pass

    def _start_drag(self, event: tk.Event) -> None:
        if getattr(self._app, "_is_maximized", False):
            return
        self._drag = (event.x_root, event.y_root, self._app.winfo_x(), self._app.winfo_y())
        self._app._begin_chrome_interaction("move")

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag is None or getattr(self._app, "_is_maximized", False):
            return
        ox, oy, wx, wy = self._drag
        nx = wx + (event.x_root - ox)
        ny = wy + (event.y_root - oy)
        if not _win32_set_window_bounds(self._app, nx, ny, None, None):
            self._app.geometry(f"+{nx}+{ny}")

    def _stop_drag(self, _event: tk.Event) -> None:
        self._drag = None
        self._app._end_chrome_interaction()


# Tk/Windows 支持的缩放光标（size_ne / size_nw 等名称无效）
_RESIZE_CURSORS: dict[str, str] = {
    "n": "size_ns",
    "s": "size_ns",
    "e": "size_we",
    "w": "size_we",
    "nw": "top_left_corner",
    "ne": "top_right_corner",
    "sw": "bottom_left_corner",
    "se": "bottom_right_corner",
}


class WindowResizeGrips:
    """四周/四角透明拖拽条，置于最上层，专门负责缩放（不被内容区挡住）。"""

    def __init__(self, app: "RenameApp") -> None:
        self._app = app
        self._mode: str | None = None
        self._origin: tuple[int, int, int, int, int, int] | None = None
        self._grips: dict[str, tk.Frame] = {}
        specs = ("n", "s", "e", "w", "ne", "nw", "se", "sw")
        for mode in specs:
            cursor = _RESIZE_CURSORS.get(mode, "arrow")
            grip = tk.Frame(app, bg=COLOR_BG, highlightthickness=0, bd=0, cursor=cursor)
            grip.bind("<ButtonPress-1>", lambda e, m=mode: self._start(e, m))
            grip.bind("<B1-Motion>", self._drag)
            grip.bind("<ButtonRelease-1>", self._stop)
            self._grips[mode] = grip

    def refresh(
        self,
        app: "RenameApp",
        *,
        width: int | None = None,
        height: int | None = None,
        skip_lift: bool = False,
    ) -> None:
        if getattr(app, "_is_maximized", False):
            for grip in self._grips.values():
                grip.place_forget()
            return
        m = max(4, ui_scale(app, RESIZE_MARGIN))
        th = ui_scale(app, TITLE_BAR_HEIGHT)
        w = max(1, width if width is not None else app.winfo_width())
        h = max(1, height if height is not None else app.winfo_height())
        inner_h = max(m, h - th - m)

        self._grips["n"].place(x=m, y=0, width=max(m, w - 2 * m), height=m)
        self._grips["s"].place(x=m, y=h - m, width=max(m, w - 2 * m), height=m)
        self._grips["w"].place(x=0, y=th, width=m, height=inner_h)
        self._grips["e"].place(x=w - m, y=th, width=m, height=inner_h)
        self._grips["nw"].place(x=0, y=0, width=m, height=m)
        self._grips["ne"].place(x=w - m, y=0, width=m, height=m)
        self._grips["sw"].place(x=0, y=h - m, width=m, height=m)
        self._grips["se"].place(x=w - m, y=h - m, width=m, height=m)
        if not skip_lift:
            for grip in self._grips.values():
                grip.lift()
        if getattr(app, "_title_bar", None) is not None:
            app._title_bar.lift()

    def _start(self, event: tk.Event, mode: str) -> None:
        app = self._app
        if getattr(app, "_is_maximized", False):
            return
        self._mode = mode
        self._origin = (
            event.x_root,
            event.y_root,
            app.winfo_x(),
            app.winfo_y(),
            app.winfo_width(),
            app.winfo_height(),
        )
        app._begin_chrome_interaction("resize")

    def _drag(self, event: tk.Event) -> None:
        if not self._mode or not self._origin:
            return
        app = self._app
        ox, oy, wx, wy, ow, oh = self._origin
        dx = event.x_root - ox
        dy = event.y_root - oy
        min_w, min_h = app._scaled(MIN_WIDTH), app._scaled(MIN_HEIGHT)
        nw, nh, nx, ny = ow, oh, wx, wy
        mode = self._mode

        if "e" in mode:
            nw = max(min_w, ow + dx)
        if "w" in mode:
            nw = max(min_w, ow - dx)
            nx = wx + ow - nw
        if "s" in mode:
            nh = max(min_h, oh + dy)
        if "n" in mode:
            nh = max(min_h, oh - dy)
            ny = wy + oh - nh

        if not _win32_set_window_bounds(app, nx, ny, nw, nh):
            app.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self.refresh(app, width=nw, height=nh, skip_lift=True)
        app._schedule_rounded_corners(nw, nh)

    def _stop(self, _event: tk.Event) -> None:
        self._mode = None
        self._origin = None
        self._app._end_chrome_interaction()


class BatchPairItem:
    __slots__ = ("original", "new_image")

    def __init__(self, original: Path | None = None, new_image: Path | None = None) -> None:
        self.original = original
        self.new_image = new_image

    @property
    def complete(self) -> bool:
        return self.original is not None and self.new_image is not None


class RenameApp(tk.Tk):
    def __init__(self, initial_files: list[Path] | None = None) -> None:
        super().__init__()
        self._ui_dpi, self._dpi_scale = apply_ui_metrics(self)
        _init_ui_supersample(self)
        self.title("图片快速替换")
        self.geometry(f"{self._scaled(DEFAULT_WIDTH)}x{self._scaled(DEFAULT_HEIGHT)}")
        self.minsize(self._scaled(MIN_WIDTH), self._scaled(MIN_HEIGHT))

        self._use_custom_chrome = sys.platform == "win32"
        self._is_maximized = False
        self._restore_geometry: str | None = None
        self._taskbar_fixed = False
        self._resize_grips: WindowResizeGrips | None = None
        self._last_window_size: tuple[int, int] = (0, 0)
        self._chrome_busy: str | None = None
        self._pending_responsive = False
        self._last_layout_stack: bool | None = None
        self._configure_debounce_id: str | None = None
        self._corners_debounce_id: str | None = None
        self._dpi_debounce_id: str | None = None
        self._pending_corner_size: tuple[int, int] | None = None

        if self._use_custom_chrome:
            self.overrideredirect(True)
            self.configure(padx=0, pady=0, bg=COLOR_TITLE_BG)
            self._title_bar = AppTitleBar(self)
            self._title_bar.pack(fill="x", side="top")
            self._content = tk.Frame(
                self,
                bg=COLOR_BG,
                padx=self._scaled(12),
                pady=self._scaled(10),
                highlightthickness=0,
                bd=0,
            )
            self._content.pack(fill="both", expand=True)
        else:
            self.resizable(True, True)
            self.configure(padx=self._scaled(12), pady=self._scaled(10), bg=COLOR_BG)
            self._title_bar = None
            self._content = self

        self._mode = "single"
        self.status_var = tk.StringVar(value="单个模式：将图片拖到对应区域，或点击选择文件")
        self._dpi_debug_var = tk.StringVar(value="")

        self.ref_var = tk.StringVar()
        self.target_var = tk.StringVar()
        self.ref_name_var = tk.StringVar(value="未选择")
        self.target_name_var = tk.StringVar(value="未选择")
        self._ref_photo: Any = None
        self._target_photo: Any = None

        self._batch_pairs: list[BatchPairItem] = []
        self._pair_rows: list[tk.Frame] = []
        self._pair_photos: list[Any] = []
        self._pair_vars: list[tk.BooleanVar] = []
        self._hooked_ids: set[int] = set()
        self._drop_queue: list[tuple[str, bool, tuple[str, ...], int | None]] = []
        self._drop_lock = threading.Lock()
        self._drop_busy = False
        self._batch_refresh_scheduled = False
        self._batch_refresh_running = False
        self._pair_thumb_size = (
            self._scaled(PAIR_THUMB_SIZE[0]),
            self._scaled(PAIR_THUMB_SIZE[1]),
        )
        self._last_dpi = self._dpi_scale

        self._apply_theme()
        self._set_app_icon()

        self._build_ui()
        if self._use_custom_chrome:
            self._resize_grips = WindowResizeGrips(self)
            self.after_idle(lambda: self._resize_grips.refresh(self))
            self.after_idle(apply_rounded_window_corners, self)
        self.after_idle(self._setup_drop)
        self._bind_single_preview_updates()
        self.after(50, self._flush_drop_queue)
        self.bind("<Configure>", self._on_window_configure, add="+")
        self.bind("<Map>", self._on_window_map, add="+")
        self._dpi_layout_finalized = False

        if initial_files:
            self._assign_startup_files(initial_files)

    def _begin_chrome_interaction(self, kind: str) -> None:
        self._chrome_busy = kind
        for debounce_id in (self._configure_debounce_id, self._dpi_debounce_id):
            if debounce_id is not None:
                try:
                    self.after_cancel(debounce_id)
                except tk.TclError:
                    pass
        self._configure_debounce_id = None
        self._dpi_debounce_id = None

    def _end_chrome_interaction(self) -> None:
        self._chrome_busy = None
        self._schedule_dpi_sync(delay=0)
        if self._pending_responsive:
            self._schedule_responsive_layout(immediate=True)
        else:
            self._schedule_responsive_layout(delay=0)
        if self._resize_grips is not None:
            self._resize_grips.refresh(self)
        self._schedule_rounded_corners()

    def _schedule_dpi_sync(self, *, delay: int = 120) -> None:
        if self._dpi_debounce_id is not None:
            try:
                self.after_cancel(self._dpi_debounce_id)
            except tk.TclError:
                pass
        self._dpi_debounce_id = self.after(delay, self._sync_dpi_debounced)

    def _sync_dpi_debounced(self) -> None:
        self._dpi_debounce_id = None
        if self._chrome_busy:
            self._schedule_dpi_sync(delay=80)
            return
        self._sync_dpi()

    def _schedule_responsive_layout(self, *, delay: int = 48, immediate: bool = False) -> None:
        if self._chrome_busy and not immediate:
            self._pending_responsive = True
            return
        if self._configure_debounce_id is not None:
            try:
                self.after_cancel(self._configure_debounce_id)
            except tk.TclError:
                pass
        self._configure_debounce_id = self.after(0 if immediate else delay, self._apply_responsive_layout_debounced)

    def _apply_responsive_layout_debounced(self) -> None:
        self._configure_debounce_id = None
        if self._chrome_busy:
            self._pending_responsive = True
            return
        self._pending_responsive = False
        self._update_responsive_layout(refresh_previews=True)
        if self._resize_grips is not None and not self._is_maximized:
            self._resize_grips.refresh(self)
        if self._use_custom_chrome:
            self._schedule_rounded_corners()

    def _schedule_rounded_corners(self, width: int | None = None, height: int | None = None) -> None:
        if not self._use_custom_chrome or self._is_maximized:
            return
        if width is not None and height is not None:
            self._pending_corner_size = (width, height)
        if self._corners_debounce_id is not None:
            try:
                self.after_cancel(self._corners_debounce_id)
            except tk.TclError:
                pass
        delay = 24 if self._chrome_busy else 0
        self._corners_debounce_id = self.after(delay, self._apply_rounded_corners_debounced)

    def _apply_rounded_corners_debounced(self) -> None:
        self._corners_debounce_id = None
        if not self._use_custom_chrome or self._is_maximized:
            return
        size = self._pending_corner_size
        if size is None:
            w, h = self.winfo_width(), self.winfo_height()
        else:
            w, h = size
            self._pending_corner_size = None
        if w <= 1 or h <= 1:
            return
        if (w, h) != self._last_window_size:
            self._last_window_size = (w, h)
        apply_rounded_window_corners(self, w, h)

    def _apply_ui_metrics(self) -> tuple[float, float]:
        self._ui_dpi, self._dpi_scale = apply_ui_metrics(self)
        return self._ui_dpi, self._dpi_scale

    def _scaled(self, value: int) -> int:
        return ui_scale(self, value)

    def _update_dpi_status(self) -> None:
        dpi = getattr(self, "_ui_dpi", 96.0)
        scale = getattr(self, "_dpi_scale", 1.0)
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1:
            w, h = self._scaled(DEFAULT_WIDTH), self._scaled(DEFAULT_HEIGHT)
        screen_note = ""
        try:
            sw = self.winfo_screenwidth()
            if sw > 0:
                screen_note = f" · 占屏宽 {w * 100 // sw}%"
        except tk.TclError:
            pass
        win_pct = int(round(scale * 100))
        font_px = ui_scale(self, FONT_BASE)
        self._dpi_debug_var.set(
            f"DPI {dpi:.0f} · scale {scale:.2f}× · 字号 {font_px}px · {w}×{h}{screen_note}"
        )

    def _relayout_for_dpi(self, *, resize_defaults: bool = False) -> None:
        """跨屏 DPI 变化后，统一刷新布局、主题与自绘控件。"""
        self._last_layout_stack = None
        self.minsize(self._scaled(MIN_WIDTH), self._scaled(MIN_HEIGHT))
        if self._use_custom_chrome:
            self.configure(padx=0, pady=0, bg=COLOR_TITLE_BG)
            if hasattr(self, "_content") and self._content is not self:
                self._content.configure(padx=self._scaled(12), pady=self._scaled(10))
        else:
            self.configure(padx=self._scaled(12), pady=self._scaled(10), bg=COLOR_BG)
        self._pair_thumb_size = (
            self._scaled(PAIR_THUMB_SIZE[0]),
            self._scaled(PAIR_THUMB_SIZE[1]),
        )
        if resize_defaults:
            self.geometry(f"{self._scaled(DEFAULT_WIDTH)}x{self._scaled(DEFAULT_HEIGHT)}")
        self._apply_theme()
        self._refresh_scaled_widgets()
        self._schedule_batch_refresh()
        if self._mode == "single":
            self._update_single_preview("ref")
            self._update_single_preview("target")
        self._update_responsive_layout(refresh_previews=True)
        self._update_dpi_status()
        if self._resize_grips is not None:
            self._resize_grips.refresh(self)
        if self._use_custom_chrome:
            self._schedule_rounded_corners()

    def _sync_dpi(self) -> None:
        """跨屏拖动时刷新 DPI 与全部 UI。"""
        prev = getattr(self, "_last_dpi", self._dpi_scale)
        self._apply_ui_metrics()
        if abs(self._dpi_scale - prev) < 0.05:
            self._update_dpi_status()
            return
        self._last_dpi = self._dpi_scale
        self._relayout_for_dpi(resize_defaults=False)

    def _font(self, size: int, *, bold: bool = False) -> tuple[str, int] | tuple[str, int, str]:
        return _ui_font(self, size, bold=bold)

    def _body_font(self) -> tuple[str, int]:
        """单次/批量区域正文统一字号。"""
        return _ui_font(self, FONT_BASE)

    def _muted_font(self) -> tuple[str, int]:
        return _ui_font(self, FONT_BASE)

    def _refresh_single_zone_fonts(self) -> None:
        body = self._body_font()
        muted = self._muted_font()
        wrap = self._scaled(240)
        for thumb in (getattr(self, "ref_thumb", None), getattr(self, "target_thumb", None)):
            if thumb is not None:
                thumb.configure(font=muted)
        for label in (getattr(self, "ref_name_label", None), getattr(self, "target_name_label", None)):
            if label is not None:
                label.configure(font=body, wraplength=wrap)

    def _on_window_map(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._use_custom_chrome and not self._taskbar_fixed:
            self._taskbar_fixed = True
            self.after(10, self._ensure_app_on_taskbar)
        if self._dpi_layout_finalized:
            return
        self.after_idle(self._finalize_dpi_layout)

    def _finalize_dpi_layout(self) -> None:
        """窗口首次显示后按真实 DPI 校正尺寸（初始化时 fpixels 可能不准）。"""
        if self._dpi_layout_finalized:
            return
        prev = self._dpi_scale
        self._apply_ui_metrics()
        self._dpi_layout_finalized = True
        self._last_dpi = self._dpi_scale
        if abs(self._dpi_scale - prev) > 0.05:
            self._relayout_for_dpi(resize_defaults=True)
        else:
            self._apply_theme()
            self._refresh_scaled_widgets()
            self._update_responsive_layout()
            self._update_dpi_status()

    def _refresh_scaled_widgets(self) -> None:
        """DPI 变化后刷新全部自绘控件的像素字号、尺寸与边框。"""
        def walk(widget: tk.Misc) -> None:
            if isinstance(widget, RoundedButton):
                widget._font = _scaled_tkfont(self, FONT_BUTTON)
                widget._pad_x = ui_scale(self, BTN_PAD_X)
                widget._pad_y = ui_scale(self, BTN_PAD_Y)
                widget._redraw()
            elif isinstance(widget, RoundedLabelFrame):
                widget._title_label.configure(font=_ui_font(self, FONT_BASE))
                widget._on_frame_configure()
            elif isinstance(widget, RoundedEntry):
                widget.refresh_ui_metrics(self)
            for child in widget.winfo_children():
                walk(child)

        walk(self)

        if hasattr(self, "_toolbar"):
            self._toolbar.configure(height=ui_scale(self, TOOLBAR_HEIGHT))
        if hasattr(self, "_title_bar") and self._title_bar is not None:
            self._title_bar.refresh_ui_metrics(self)
            self._title_bar.lift()
        self._refresh_single_zone_fonts()
        if self._resize_grips is not None:
            self._resize_grips.refresh(self)

    def _ensure_app_on_taskbar(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            style = (style | 0x00040000) & ~0x00000080
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, style)
            self.withdraw()
            self.after(20, self.deiconify)
        except Exception:
            pass

    def _workarea_geometry(self) -> str:
        if sys.platform != "win32":
            return f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0"
        try:
            import ctypes

            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            rect = _RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
            return f"{rect.right - rect.left}x{rect.bottom - rect.top}+{rect.left}+{rect.top}"
        except Exception:
            return f"{self.winfo_screenwidth()}x{self.winfo_screenheight()}+0+0"

    def _window_minimize(self) -> None:
        if self._use_custom_chrome and sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.user32.ShowWindow(_window_hwnd(self), 6)  # SW_MINIMIZE
                return
            except Exception:
                pass
        self.iconify()

    def _window_toggle_maximize(self) -> None:
        if self._is_maximized:
            if self._restore_geometry:
                self.geometry(self._restore_geometry)
            self._is_maximized = False
        else:
            self._restore_geometry = self.geometry()
            self.geometry(self._workarea_geometry())
            self._is_maximized = True
        if self._resize_grips is not None:
            self._resize_grips.refresh(self)
        if self._use_custom_chrome:
            self.after_idle(apply_rounded_window_corners, self)

    def _window_close(self) -> None:
        self.destroy()

    def _on_window_configure(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        if self._chrome_busy:
            return
        self._schedule_dpi_sync()
        self._schedule_responsive_layout()

    def _update_responsive_layout(self, *, refresh_previews: bool = True) -> None:
        width = self.winfo_width()
        if width <= 1:
            return

        wrap = self._header_intro_wrap()
        if hasattr(self, "intro_label"):
            self.intro_label.configure(wraplength=wrap)
        if hasattr(self, "hint_label"):
            self.hint_label.configure(wraplength=wrap)
        if hasattr(self, "_status_label"):
            debug_reserve = self._scaled(240)
            self._status_label.configure(wraplength=max(120, width - debug_reserve - self._scaled(16)))
        if hasattr(self, "single_info_label"):
            self.single_info_label.configure(wraplength=wrap)

        if not self._chrome_busy:
            self._update_dpi_status()

        if not hasattr(self, "single_zones"):
            return

        stack = width < self._scaled(STACK_BREAK_WIDTH)
        if stack != self._last_layout_stack:
            self._last_layout_stack = stack
            if stack:
                self.ref_drop_zone.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, self._scaled(8)))
                self.target_drop_zone.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
            else:
                self.ref_drop_zone.grid(row=0, column=0, sticky="nsew", padx=(0, self._scaled(8)), pady=0)
                self.target_drop_zone.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
            if hasattr(self, "_batch_drop_bar"):
                self._update_batch_drop_layout(force=True)
            refresh_previews = True

        if hasattr(self, "_batch_drop_bar") and self._last_layout_stack is not None:
            self._update_batch_drop_layout()

        if refresh_previews and self._mode == "single":
            self._update_single_preview("ref")
            self._update_single_preview("target")

    def _header_intro_wrap(self) -> int:
        width = self.winfo_width()
        if width <= 1:
            return self._scaled(560)
        reserve = self._scaled(260)
        if hasattr(self, "_header_actions") and not self._chrome_busy:
            self.update_idletasks()
            actions_w = self._header_actions.winfo_width()
            if actions_w > 1:
                reserve = actions_w + self._scaled(56)
        return max(self._scaled(180), width - reserve)

    def _single_thumb_size(self) -> tuple[int, int]:
        base = self._scaled(SINGLE_THUMB_SIZE[0])
        if self.winfo_height() < self._scaled(400):
            base = max(self._scaled(72), int(base * 0.75))
        return base, base

    def _resource_path(self, *parts: str) -> Path:
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        return Path(base, *parts)

    def _set_app_icon(self) -> None:
        ico = self._resource_path("assets", "app_icon.ico")
        png = self._resource_path("assets", "app_icon.png")
        try:
            if ico.is_file():
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        if Image is not None and ImageTk is not None and png.is_file():
            try:
                self._app_icon_photo = ImageTk.PhotoImage(Image.open(png))
                self.iconphoto(True, self._app_icon_photo)
            except Exception:
                pass

    def _apply_theme(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", background=COLOR_BG, foreground=COLOR_TEXT, fieldbackground=COLOR_SURFACE)
        style.configure("TFrame", background=COLOR_BG)
        style.configure("TLabel", background=COLOR_BG, foreground=COLOR_TEXT, font=self._font(FONT_BASE))
        style.configure("Muted.TLabel", background=COLOR_BG, foreground=COLOR_MUTED, font=self._font(FONT_BASE))
        style.configure(
            "TLabelframe",
            background=COLOR_BG,
            foreground=COLOR_TEXT,
            bordercolor=COLOR_BORDER,
            relief="solid",
        )
        style.configure("TLabelframe.Label", background=COLOR_BG, foreground=COLOR_TEXT, font=self._font(FONT_BASE))
        pair_chk_font = self._font(FONT_BASE)
        pair_indicator = self._scaled(16)
        style.configure(
            "Pair.TCheckbutton",
            background=PLACEHOLDER_BG,
            foreground=COLOR_TEXT,
            font=pair_chk_font,
            indicatorcolor=COLOR_ACCENT,
            indicatormargin=self._scaled(4),
        )
        style.map(
            "Pair.TCheckbutton",
            background=[("active", PLACEHOLDER_BG), ("disabled", PLACEHOLDER_BG)],
            foreground=[("disabled", COLOR_MUTED)],
            indicatorcolor=[("selected", "#8BA08A"), ("!selected", COLOR_SURFACE)],
        )
        try:
            style.configure("Pair.TCheckbutton", indicatorsize=pair_indicator)
        except tk.TclError:
            pass
        style.configure(
            "PairComplete.TCheckbutton",
            background=COLOR_ACCENT,
            foreground=COLOR_TEXT,
            font=pair_chk_font,
            indicatorcolor=COLOR_ACCENT,
            indicatormargin=self._scaled(4),
        )
        style.map(
            "PairComplete.TCheckbutton",
            background=[("active", COLOR_ACCENT), ("disabled", COLOR_ACCENT)],
            foreground=[("disabled", COLOR_MUTED)],
            indicatorcolor=[("selected", "#8BA08A"), ("!selected", COLOR_SURFACE)],
        )
        try:
            style.configure("PairComplete.TCheckbutton", indicatorsize=pair_indicator)
        except tk.TclError:
            pass
        style.configure(
            "TCheckbutton",
            background=PLACEHOLDER_BG,
            foreground=COLOR_TEXT,
            indicatorcolor=COLOR_ACCENT,
            font=self._font(FONT_BASE),
        )
        style.map(
            "TCheckbutton",
            background=[("active", PLACEHOLDER_BG)],
            indicatorcolor=[("selected", "#8BA08A"), ("!selected", COLOR_SURFACE)],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=COLOR_ACCENT,
            troughcolor=PLACEHOLDER_BG,
            bordercolor=COLOR_BORDER,
            arrowcolor=COLOR_TEXT,
        )

    def _build_ui(self) -> None:
        shell = self._content

        self._toolbar = tk.Frame(shell, bg=COLOR_BG, highlightthickness=0, bd=0)
        self._toolbar.configure(height=ui_scale(self, TOOLBAR_HEIGHT))
        self._toolbar.pack(fill="x", pady=(0, self._scaled(4)))
        self._toolbar.pack_propagate(False)
        self._toolbar.columnconfigure(0, weight=1)

        self._header_actions = ttk.Frame(self._toolbar)
        self._header_actions.grid(row=0, column=1, sticky="e", padx=(self._scaled(8), 0))

        self.run_btn = RoundedButton(
            self._header_actions, text="执行替换", primary=True, command=self._run
        )
        self.run_btn.pack(side="right", padx=(self._scaled(6), 0))

        self.mode_btn = RoundedButton(
            self._header_actions, text="切换到批量", command=self._toggle_mode
        )
        self.mode_btn.pack(side="right")

        self.intro_label = ttk.Label(
            self._toolbar,
            text="用「新图片」替换「原图片」：新图内容覆盖原图，新图文件保留在原位置。",
            style="Muted.TLabel",
        )
        self.intro_label.grid(row=0, column=0, sticky="w")

        self._body_frame = ttk.Frame(shell)
        self._body_frame.pack(fill="both", expand=True, pady=(0, self._scaled(4)))

        # 单个模式：拖放区固定顶部；下方占位区与批量「配对列表」同结构，视觉一致
        self.single_panel = ttk.Frame(self._body_frame)
        self.single_panel.pack(fill="both", expand=True)

        self.single_zones = ttk.Frame(self.single_panel)
        self.single_zones.pack(fill="x", anchor="n", pady=self._scaled(4))
        self.single_zones.columnconfigure(0, weight=1)
        self.single_zones.columnconfigure(1, weight=1)

        self.ref_drop_zone, self.ref_thumb = self._build_single_zone(
            self.single_zones,
            "原图片（被替换）",
            self.ref_var,
            self.ref_name_var,
            self._pick_single_reference,
            column=0,
        )
        self.target_drop_zone, self.target_thumb = self._build_single_zone(
            self.single_zones,
            "新图片（替换用）",
            self.target_var,
            self.target_name_var,
            self._pick_single_target,
            column=1,
        )

        self.single_info = RoundedLabelFrame(
            self.single_panel, text="预览与说明", padding=self._scaled(12)
        )
        self.single_info.pack(fill="both", expand=True, pady=(0, 0))
        self.single_info_label = ttk.Label(
            self.single_info.content,
            text=(
                "将原图、新图拖到上方对应区域，或点击「选择…」挑选文件。\n"
                "确认缩略图无误后，点击右上角「执行替换」。"
            ),
            style="Muted.TLabel",
            justify="left",
            wraplength=self._scaled(760),
        )
        self.single_info_label.pack(anchor="nw")

        self.batch_panel = ttk.Frame(self._body_frame)

        drop_bar = ttk.Frame(self.batch_panel)
        drop_bar.pack(fill="x", pady=self._scaled(4))
        drop_bar.columnconfigure(0, weight=1)
        drop_bar.columnconfigure(1, weight=1)

        self._batch_drop_bar = drop_bar

        self.batch_ref_drop_zone = self._build_batch_drop_bar(
            drop_bar,
            "拖入原图片（追加到列表）",
            self._pick_batch_reference,
            column=0,
        )
        self.batch_target_drop_zone = self._build_batch_drop_bar(
            drop_bar,
            "拖入新图片（按顺序填入空位，可选）",
            self._pick_batch_target,
            column=1,
        )

        pairs_wrap = RoundedLabelFrame(
            self.batch_panel, text="配对列表（勾选后执行替换）", padding=self._scaled(6)
        )
        pairs_wrap.pack(fill="both", expand=True)

        self.pairs_canvas, self.pairs_host = self._create_scroll_area(pairs_wrap.content)
        self._pair_rows = []

        btns = ttk.Frame(shell)
        btns.pack(fill="x", pady=(self._scaled(6), self._scaled(8)))

        RoundedButton(btns, text="交换", command=self._swap).pack(side="left")
        RoundedButton(btns, text="清空", command=self._clear).pack(side="left", padx=self._scaled(8))

        self.hint_label = ttk.Label(
            shell,
            text="单个模式：拖到对应区域；误拖多张时仅使用第 1 张。",
            style="Muted.TLabel",
            wraplength=self._scaled(700),
        )
        self.hint_label.pack(anchor="w", pady=(0, self._scaled(4)))

        status_row = ttk.Frame(shell)
        status_row.pack(fill="x", pady=(0, self._scaled(2)))
        status_row.columnconfigure(0, weight=1)

        self._status_label = ttk.Label(status_row, textvariable=self.status_var)
        self._status_label.pack(side="left", fill="x", expand=True, anchor="w")

        self._dpi_debug_label = ttk.Label(
            status_row,
            textvariable=self._dpi_debug_var,
            style="Muted.TLabel",
            anchor="e",
        )
        self._dpi_debug_label.pack(side="right", anchor="e")

        self.after_idle(self._update_dpi_status)

        self.after_idle(self._update_responsive_layout)
        self.after_idle(self._update_batch_drop_layout)

    def _update_batch_drop_layout(self, *, force: bool = False) -> None:
        if not hasattr(self, "_batch_drop_bar"):
            return
        bar = self._batch_drop_bar
        width = self.winfo_width()
        stack = width < self._scaled(STACK_BREAK_WIDTH)
        if not force and stack == self._last_layout_stack:
            return
        if stack:
            self.batch_ref_drop_zone.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, self._scaled(8)))
            self.batch_target_drop_zone.grid(row=1, column=0, sticky="nsew", padx=0, pady=0)
        else:
            self.batch_ref_drop_zone.grid(row=0, column=0, sticky="nsew", padx=(0, self._scaled(8)), pady=0)
            self.batch_target_drop_zone.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
        bar.columnconfigure(0, weight=1)
        bar.columnconfigure(1, weight=1)

    def _build_single_zone(
        self,
        parent: ttk.Frame,
        label: str,
        var: tk.StringVar,
        name_var: tk.StringVar,
        pick_cmd,
        *,
        column: int,
    ) -> tuple[RoundedLabelFrame, tk.Label]:
        frame = RoundedLabelFrame(parent, text=label, padding=self._scaled(6))
        pad = self._scaled(8) if column == 0 else 0
        frame.grid(row=0, column=column, sticky="nsew", padx=(0, pad))

        thumb_w, thumb_h = self._single_thumb_size()
        thumb_frame = RoundedThumbFrame(
            frame.content, thumb_w, thumb_h, fill=PLACEHOLDER_BG
        )
        thumb_frame.pack(pady=(0, self._scaled(4)))

        thumb = tk.Label(
            thumb_frame.inner,
            text="无预览",
            bg=PLACEHOLDER_BG,
            fg=PLACEHOLDER_FG,
            relief="flat",
            font=_ui_font(self, FONT_BASE),
        )
        thumb.place(relx=0.5, rely=0.5, anchor="center")

        name_label = tk.Label(
            frame.content,
            textvariable=name_var,
            bg=COLOR_BG,
            fg=COLOR_TEXT,
            font=_ui_font(self, FONT_BASE),
            wraplength=self._scaled(240),
            anchor="center",
            justify="center",
        )
        name_label.pack(fill="x", pady=(0, self._scaled(8)))
        if column == 0:
            self.ref_name_label = name_label
        else:
            self.target_name_label = name_label

        row = ttk.Frame(frame.content)
        row.pack(fill="x")

        entry_wrap = RoundedEntry(row, textvariable=var)
        entry_wrap.pack(side="left", fill="x", expand=True)
        RoundedButton(row, text="选择...", command=pick_cmd).pack(side="left", padx=(self._scaled(8), 0))
        ttk.Label(frame.content, text="可将图片拖放到此区域", style="Muted.TLabel").pack(
            anchor="w", pady=(self._scaled(6), 0)
        )
        return frame, thumb

    def _create_scroll_area(
        self,
        parent: tk.Misc,
        *,
        height: int | None = None,
        expand: bool = True,
    ) -> tuple[tk.Canvas, tk.Frame]:
        wrap = ttk.Frame(parent)
        wrap.pack(fill="both", expand=expand)

        canvas_kwargs: dict[str, Any] = {"bg": PLACEHOLDER_BG, "highlightthickness": 0}
        if height is not None:
            canvas_kwargs["height"] = height
        canvas = tk.Canvas(wrap, **canvas_kwargs)
        scrollbar = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        host = tk.Frame(canvas, bg=PLACEHOLDER_BG)

        window_id = canvas.create_window((0, 0), window=host, anchor="nw")

        def _on_host_configure(_event: tk.Event) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _on_canvas_configure(event: tk.Event) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        host.bind("<Configure>", _on_host_configure)
        canvas.bind("<Configure>", _on_canvas_configure)
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._enable_mousewheel(canvas, canvas)
        self._enable_mousewheel(canvas, host)
        self._enable_mousewheel(canvas, wrap)
        return canvas, host

    def _enable_mousewheel(self, canvas: tk.Canvas, widget: tk.Misc) -> None:
        def _scroll(event: tk.Event) -> str:
            if event.delta:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            return "break"

        def _scroll_up(_event: tk.Event) -> str:
            canvas.yview_scroll(-1, "units")
            return "break"

        def _scroll_down(_event: tk.Event) -> str:
            canvas.yview_scroll(1, "units")
            return "break"

        widget.bind("<MouseWheel>", _scroll, add="+")
        widget.bind("<Button-4>", _scroll_up, add="+")
        widget.bind("<Button-5>", _scroll_down, add="+")

    def _bind_mousewheel_tree(self, canvas: tk.Canvas, widget: tk.Misc) -> None:
        self._enable_mousewheel(canvas, widget)
        for child in widget.winfo_children():
            self._bind_mousewheel_tree(canvas, child)

    def _build_batch_drop_bar(
        self,
        parent: ttk.Frame,
        label: str,
        pick_cmd,
        *,
        column: int,
    ) -> RoundedLabelFrame:
        frame = RoundedLabelFrame(parent, text=label, padding=self._scaled(6))
        pad = self._scaled(8) if column == 0 else 0
        frame.grid(row=0, column=column, sticky="nsew", padx=(0, pad))
        RoundedButton(frame.content, text="选择图片...", command=pick_cmd).pack(side="left")
        ttk.Label(frame.content, text="支持拖放，多次拖入会追加", style="Muted.TLabel").pack(
            side="left", padx=(self._scaled(10), 0)
        )
        return frame

    def _toggle_mode(self) -> None:
        if self._mode == "single":
            self._mode = "batch"
            self.single_panel.pack_forget()
            self.batch_panel.pack(fill="both", expand=True)
            self.mode_btn.configure(text="切换到单个")
            self.intro_label.configure(
                text=(
                    f"批量模式：原图可批量拖入；新图拖到每行「待拖入新图」逐一配对。"
                    f"单次最多 {MAX_BATCH_SIZE} 对。"
                )
            )
            self.hint_label.configure(
                text="批量模式：原图可批量拖入；新图建议拖到每行「待拖入新图」逐一配对。"
            )
            self.status_var.set(f"批量模式：拖入图片追加到列表；单次最多 {MAX_BATCH_SIZE} 对")
        else:
            self._mode = "single"
            self.batch_panel.pack_forget()
            self.single_panel.pack(fill="both", expand=True)
            self.mode_btn.configure(text="切换到批量")
            self.intro_label.configure(
                text="用「新图片」替换「原图片」：新图内容覆盖原图，新图文件保留在原位置。"
            )
            self.hint_label.configure(text="单个模式：拖到对应区域；误拖多张时仅使用第 1 张。")
            self.status_var.set("单个模式：将图片拖到对应区域，或点击选择文件")
        self.after_idle(self._update_responsive_layout)

    def _bind_single_preview_updates(self) -> None:
        self.ref_var.trace_add("write", lambda *_: self._update_single_preview("ref"))
        self.target_var.trace_add("write", lambda *_: self._update_single_preview("target"))
        self._update_single_preview("ref")
        self._update_single_preview("target")

    def _update_single_preview(self, role: str) -> None:
        if role == "ref":
            var, thumb, photo_attr, name_var = self.ref_var, self.ref_thumb, "_ref_photo", self.ref_name_var
        else:
            var, thumb, photo_attr, name_var = self.target_var, self.target_thumb, "_target_photo", self.target_name_var

        setattr(self, photo_attr, None)
        path_text = var.get().strip()
        if not path_text:
            thumb.configure(
                image="",
                text="无预览",
                bg=PLACEHOLDER_BG,
                fg=PLACEHOLDER_FG,
                font=self._muted_font(),
            )
            name_var.set("未选择")
            return

        path = Path(path_text)
        name_var.set(path.name)
        if not path.is_file() or not is_image(path):
            thumb.configure(
                image="",
                text="无法预览",
                bg=PLACEHOLDER_BG,
                fg=PLACEHOLDER_FG,
                font=self._muted_font(),
            )
            return

        if Image is None or ImageTk is None:
            thumb.configure(
                image="",
                text="请安装 Pillow",
                bg=PLACEHOLDER_BG,
                fg=PLACEHOLDER_FG,
                font=self._muted_font(),
            )
            return

        try:
            photo = ImageTk.PhotoImage(
                self._load_thumbnail(path, self._single_thumb_size())
            )
        except Exception:
            thumb.configure(
                image="",
                text="无法预览",
                bg=PLACEHOLDER_BG,
                fg=PLACEHOLDER_FG,
                font=self._muted_font(),
            )
            return

        setattr(self, photo_attr, photo)
        thumb.configure(image=photo, text="", bg=PLACEHOLDER_BG)

    def _filter_image_paths(self, paths: list[Path]) -> list[Path]:
        images: list[Path] = []
        for path in paths:
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if resolved.is_file() and is_image(resolved):
                images.append(resolved)
        return images

    def _enqueue_drop(
        self,
        role: str,
        single: bool,
        paths: list[Path] | tuple[str, ...],
        pair_index: int | None = None,
    ) -> None:
        normalized = tuple(str(p) for p in paths)
        if not normalized:
            return
        with self._drop_lock:
            self._drop_queue.append((role, single, normalized, pair_index))

    def _append_batch_images(self, role: str, paths: list[Path]) -> None:
        images = self._filter_image_paths(paths)
        if not images:
            self.status_var.set("未识别到有效图片文件，请检查路径或格式")
            return

        remaining = MAX_BATCH_SIZE - len(self._batch_pairs)
        if remaining <= 0:
            self.after(0, lambda: messagebox.showwarning("提示", f"已达上限 {MAX_BATCH_SIZE} 对"))
            return
        if len(images) > remaining:
            self.after(
                0,
                lambda n=remaining: messagebox.showwarning("提示", f"最多还能添加 {n} 对，已截断超出部分"),
            )
            images = images[:remaining]

        if role == "ref":
            for image in images:
                self._append_original(image)
        else:
            for image in images:
                self._append_new_image(image)

        self._schedule_batch_refresh()

    def _append_original(self, path: Path) -> None:
        for pair in self._batch_pairs:
            if pair.original is None:
                pair.original = path
                return
        self._batch_pairs.append(BatchPairItem(original=path))

    def _append_new_image(self, path: Path) -> None:
        for pair in self._batch_pairs:
            if pair.new_image is None:
                pair.new_image = path
                return
        self._batch_pairs.append(BatchPairItem(new_image=path))

    def _delete_pair(self, index: int) -> None:
        if 0 <= index < len(self._batch_pairs):
            del self._batch_pairs[index]
            self._schedule_batch_refresh()

    def _schedule_batch_refresh(self) -> None:
        if self._batch_refresh_scheduled:
            return
        self._batch_refresh_scheduled = True

        def _run() -> None:
            self._batch_refresh_scheduled = False
            if not self.winfo_exists() or self._batch_refresh_running:
                return
            self._batch_refresh_running = True
            try:
                self._refresh_batch_pairs()
                self._update_batch_status()
            except Exception as exc:
                self.status_var.set(f"刷新列表失败: {exc}")
            finally:
                self._batch_refresh_running = False

        self.after_idle(_run)

    def _refresh_batch_pairs(self) -> None:
        if not hasattr(self, "pairs_host"):
            return
        for child in self.pairs_host.winfo_children():
            child.destroy()
        self._pair_vars.clear()
        self._pair_photos.clear()
        self._pair_rows.clear()

        row_font = _ui_font(self, FONT_BASE)

        if not self._batch_pairs:
            tk.Label(
                self.pairs_host,
                text="请先批量拖入原图，再将新图拖到每行「待拖入新图」完成配对",
                bg=PLACEHOLDER_BG,
                fg=PLACEHOLDER_FG,
                font=row_font,
                wraplength=self._scaled(520),
                justify="left",
            ).pack(padx=self._scaled(8), pady=self._scaled(8), anchor="w")
            return

        for index, pair in enumerate(self._batch_pairs):
            row = tk.Frame(
                self.pairs_host,
                bg=COLOR_ACCENT if pair.complete else PLACEHOLDER_BG,
                padx=self._scaled(6),
                pady=self._scaled(6),
            )
            row.pack(fill="x", pady=self._scaled(3))
            self._pair_rows.append(row)
            self._tag_pair_drop(row, index, None)

            check_var = tk.BooleanVar(value=pair.complete)
            self._pair_vars.append(check_var)
            chk_style = "PairComplete.TCheckbutton" if pair.complete else "Pair.TCheckbutton"
            chk = ttk.Checkbutton(
                row, variable=check_var, command=self._update_batch_status, style=chk_style
            )
            chk.pack(side="left", padx=(0, self._scaled(8)))
            if not pair.complete:
                chk.state(["disabled"])

            row_bg = COLOR_ACCENT if pair.complete else PLACEHOLDER_BG
            row.configure(bg=row_bg)
            tk.Label(
                row, text=f"{index + 1}.", bg=row_bg, fg=COLOR_TEXT, font=row_font, width=3, anchor="e"
            ).pack(side="left")

            orig_cell = tk.Frame(row, bg=row_bg)
            orig_cell.pack(side="left", padx=self._scaled(4))
            self._tag_pair_drop(orig_cell, index, "ref")
            if pair.original is not None:
                self._add_pair_thumb(
                    orig_cell,
                    pair.original,
                    self._pair_thumb_size,
                )
                tk.Label(
                    orig_cell,
                    text=pair.original.name,
                    bg=row_bg,
                    fg=COLOR_TEXT,
                    font=row_font,
                    wraplength=self._scaled(120),
                    justify="center",
                ).pack(pady=(self._scaled(2), 0))
            else:
                self._add_pair_placeholder(orig_cell, "待拖入原图")
                RoundedButton(
                    orig_cell,
                    text="选择原图…",
                    command=lambda i=index: self._pick_pair_image(i, "ref"),
                ).pack(pady=(self._scaled(4), 0))

            target_zone = tk.Frame(row, bg=row_bg)
            target_zone.pack(side="left", fill="both", expand=True, padx=self._scaled(4))
            self._tag_pair_drop(target_zone, index, "target")

            tk.Label(target_zone, text="→", bg=row_bg, fg=COLOR_TEXT, font=row_font).pack(
                side="left", padx=(0, self._scaled(6))
            )

            new_cell = tk.Frame(target_zone, bg=row_bg)
            new_cell.pack(side="left", fill="both", expand=True, padx=self._scaled(4))
            self._tag_pair_drop(new_cell, index, "target")
            if pair.new_image is not None:
                self._add_pair_thumb(
                    new_cell,
                    pair.new_image,
                    self._pair_thumb_size,
                )
                tk.Label(
                    new_cell,
                    text=pair.new_image.name,
                    bg=row_bg,
                    fg=COLOR_TEXT,
                    font=row_font,
                    wraplength=self._scaled(160),
                    justify="center",
                ).pack(pady=(self._scaled(2), 0))
            else:
                self._add_pair_placeholder(new_cell, "待拖入新图")
                RoundedButton(
                    new_cell,
                    text="选择新图…",
                    command=lambda i=index: self._pick_pair_image(i, "target"),
                ).pack(pady=(self._scaled(4), 0))

            RoundedButton(row, text="删除", command=lambda i=index: self._delete_pair(i)).pack(
                side="right", padx=self._scaled(4)
            )

        self._bind_mousewheel_tree(self.pairs_canvas, self.pairs_host)

    def _add_pair_placeholder(self, parent: tk.Misc, text: str) -> None:
        frame = RoundedThumbFrame(
            parent,
            self._pair_thumb_size[0],
            self._pair_thumb_size[1],
            fill=PLACEHOLDER_BG,
        )
        frame.pack()
        tk.Label(
            frame.inner,
            text=text,
            bg=PLACEHOLDER_BG,
            fg=PLACEHOLDER_FG,
            font=_ui_font(self, FONT_BASE),
            wraplength=self._scaled(80),
        ).place(relx=0.5, rely=0.5, anchor="center")

    def _add_pair_thumb(self, parent: tk.Misc, path: Path, size: tuple[int, int]) -> tk.Label:
        frame = RoundedThumbFrame(parent, size[0], size[1], fill=PLACEHOLDER_BG)
        frame.pack()

        label = tk.Label(frame.inner, bg=PLACEHOLDER_BG, fg=PLACEHOLDER_FG, text="?", relief="flat")
        label.place(relx=0.5, rely=0.5, anchor="center")

        if Image is None or ImageTk is None:
            label.configure(text="无")
            return label
        try:
            photo = ImageTk.PhotoImage(self._load_thumbnail(path, size))
            self._pair_photos.append(photo)
            label.configure(image=photo, text="")
        except Exception:
            label.configure(text="!")
        return label

    def _assign_pair_image(self, index: int, role: str, paths: list[Path]) -> None:
        images = self._filter_image_paths(paths)
        if not images:
            self.status_var.set("未识别到有效图片文件，请检查路径或格式")
            return
        if not 0 <= index < len(self._batch_pairs):
            return

        image = images[0]
        ignored = len(images) - 1
        pair = self._batch_pairs[index]
        if role == "ref":
            pair.original = image
            msg = f"第 {index + 1} 条：已设置原图 {image.name}"
        else:
            pair.new_image = image
            msg = f"第 {index + 1} 条：已设置新图 {image.name}"
        if ignored > 0:
            msg += f"（仅使用第 1 张，忽略其余 {ignored} 张）"

        self._schedule_batch_refresh()
        self.status_var.set(msg)

    def _tag_pair_drop(self, widget: tk.Misc, index: int, role: str | None) -> None:
        widget._pair_index = index  # type: ignore[attr-defined]
        if role is not None:
            widget._pair_drop_role = role  # type: ignore[attr-defined]

    def _resolve_pair_drop_target(self) -> tuple[int | None, str | None]:
        if self._mode != "batch" or not self._pair_rows:
            return None, None
        try:
            x_root = self.winfo_pointerx()
            y_root = self.winfo_pointery()
            widget = self.winfo_containing(x_root, y_root)
        except tk.TclError:
            return None, None

        while widget is not None:
            index = getattr(widget, "_pair_index", None)
            role = getattr(widget, "_pair_drop_role", None)
            if index is not None and role is not None:
                return index, role
            if widget in (self.pairs_host, self.pairs_canvas):
                break
            widget = widget.master

        for index, row in enumerate(self._pair_rows):
            try:
                row_y = row.winfo_rooty()
                row_h = row.winfo_height()
                if row_y <= y_root < row_y + row_h:
                    row_x = row.winfo_rootx()
                    row_w = row.winfo_width()
                    role = "ref" if x_root < row_x + row_w // 2 else "target"
                    return index, role
            except tk.TclError:
                continue
        return None, None

    def _handle_pair_list_drop(self, paths: list[Path]) -> None:
        index, role = self._resolve_pair_drop_target()
        if index is not None and role is not None:
            self._assign_pair_image(index, role, paths)
            return
        if role == "ref":
            self._append_batch_images("ref", paths)
        else:
            self._append_batch_images("target", paths)

    def _make_pair_list_drop_handler(self):
        def handler(files) -> None:
            try:
                paths = self._normalize_drop_paths(files)
                if paths:
                    self._enqueue_drop("__pair_list__", False, paths, None)
            except Exception:
                pass

        return handler

    def _setup_pairs_list_drop(self) -> None:
        if windnd is None or not hasattr(self, "pairs_canvas"):
            return
        handler = self._make_pair_list_drop_handler()
        for widget in (self.pairs_canvas, self.pairs_host):
            try:
                widget_id = widget.winfo_id()
            except tk.TclError:
                continue
            if widget_id in self._hooked_ids:
                continue
            self._hooked_ids.add(widget_id)
            try:
                windnd.hook_dropfiles(widget, func=handler, force_unicode=True)
            except Exception:
                pass

    def _update_batch_status(self) -> None:
        total = len(self._batch_pairs)
        complete = sum(1 for p in self._batch_pairs if p.complete)
        checked = sum(
            1 for pair, var in zip(self._batch_pairs, self._pair_vars) if pair.complete and var.get()
        )
        if total == 0:
            self.status_var.set(f"批量模式：拖入图片追加到列表；单次最多 {MAX_BATCH_SIZE} 对")
        elif complete == 0:
            self.status_var.set(f"共 {total} 条，尚无完整配对")
        else:
            self.status_var.set(f"共 {total} 条，完整 {complete} 对，已勾选 {checked} 对")

    def _load_thumbnail(self, path: Path, size: tuple[int, int]) -> Image.Image:
        assert Image is not None

        with Image.open(path) as img:
            if getattr(img, "n_frames", 1) > 1:
                img.seek(0)
            if ImageOps is not None:
                try:
                    img = ImageOps.exif_transpose(img)
                except Exception:
                    pass
            img.load()
            if img.mode in ("RGBA", "LA", "P"):
                preview = img.convert("RGBA")
            else:
                preview = img.convert("RGB")
            preview.thumbnail(size, Image.Resampling.LANCZOS)
            return preview.copy()

    def _setup_drop(self) -> None:
        if windnd is None:
            return
        self._hook_drop_zone(self.ref_drop_zone, "ref", single=True)
        self._hook_drop_zone(self.target_drop_zone, "target", single=True)
        self._hook_drop_zone(self.batch_ref_drop_zone, "ref", single=False)
        self._hook_drop_zone(self.batch_target_drop_zone, "target", single=False)
        self._setup_pairs_list_drop()

    def _hook_drop_target(self, widget: tk.Misc, role: str, *, single: bool) -> None:
        """每个控件只注册一次拖放，回调仅入队。"""
        if windnd is None:
            return
        try:
            widget_id = widget.winfo_id()
        except tk.TclError:
            return
        if widget_id in self._hooked_ids:
            return
        self._hooked_ids.add(widget_id)
        try:
            windnd.hook_dropfiles(
                widget,
                func=self._make_drop_handler(role, single=single),
                force_unicode=True,
            )
        except Exception:
            pass

    def _hook_drop_zone(self, zone: tk.Misc, role: str, *, single: bool) -> None:
        if isinstance(zone, RoundedLabelFrame):
            self._hook_drop_target(zone.content, role, single=single)
        else:
            self._hook_drop_target(zone, role, single=single)

    def _make_drop_handler(self, role: str, *, single: bool, pair_index: int | None = None):
        def handler(files) -> None:
            try:
                paths = self._normalize_drop_paths(files)
                if paths:
                    self._enqueue_drop(role, single, paths, pair_index)
            except Exception:
                pass

        return handler

    def _consolidate_drops(
        self,
        pending: list[tuple[str, bool, tuple[str, ...], int | None]],
    ) -> list[tuple[str, bool, tuple[str, ...], int | None]]:
        singles: list[tuple[str, bool, tuple[str, ...], int | None]] = []
        pair_ops: dict[tuple[int, str], tuple[str, ...]] = {}
        batch_ref: list[str] = []
        batch_target: list[str] = []
        list_drop: tuple[str, ...] | None = None
        seen_ref: set[str] = set()
        seen_target: set[str] = set()

        for role, single, paths, pair_index in pending:
            if single:
                singles.append((role, single, paths, pair_index))
                continue
            if pair_index is not None:
                pair_ops[(pair_index, role)] = paths
                continue
            if role == "__pair_list__":
                list_drop = paths
                continue
            if role == "ref":
                for path in paths:
                    if path not in seen_ref:
                        seen_ref.add(path)
                        batch_ref.append(path)
            elif role == "target":
                for path in paths:
                    if path not in seen_target:
                        seen_target.add(path)
                        batch_target.append(path)

        result = singles[:]
        for (pair_index, role), paths in pair_ops.items():
            result.append((role, False, paths, pair_index))
        if batch_ref:
            result.append(("ref", False, tuple(batch_ref), None))
        if batch_target:
            result.append(("target", False, tuple(batch_target), None))
        if list_drop is not None and not pair_ops:
            result.append(("__pair_list__", False, list_drop, None))
        return result

    def _dedupe_drop_queue(
        self,
        pending: list[tuple[str, bool, tuple[str, ...], int | None]],
    ) -> list[tuple[str, bool, tuple[str, ...], int | None]]:
        return self._consolidate_drops(pending)

    def _flush_drop_queue(self) -> None:
        if self._drop_busy:
            self.after(50, self._flush_drop_queue)
            return
        if self._drop_queue:
            with self._drop_lock:
                pending = self._dedupe_drop_queue(list(self._drop_queue))
                self._drop_queue.clear()
            self._drop_busy = True
            try:
                for role, single, paths, pair_index in pending:
                    try:
                        if role == "__pair_list__":
                            self._handle_pair_list_drop([Path(p) for p in paths])
                        else:
                            self._handle_drop(role, [Path(p) for p in paths], single, pair_index)
                    except Exception as exc:
                        self.status_var.set(f"拖放失败: {exc}")
            finally:
                self._drop_busy = False

        self.after(50, self._flush_drop_queue)

    def _handle_drop(
        self,
        role: str,
        paths: list[Path],
        single: bool,
        pair_index: int | None = None,
    ) -> None:
        if single and self._mode != "single":
            return
        if not single and self._mode != "batch":
            return
        if single:
            self._assign_single(role, paths)
        elif pair_index is not None:
            self._assign_pair_image(pair_index, role, paths)
        else:
            self._append_batch_images(role, paths)

    def _normalize_drop_paths(self, files) -> list[Path]:
        if files is None:
            return []
        if isinstance(files, (str, bytes)):
            items = [files]
        else:
            items = list(files)

        paths: list[Path] = []
        for item in items:
            text = self._decode_drop_path(item)
            if not text:
                continue
            if "\0" in text:
                parts = text.split("\0")
            else:
                parts = [text]
            for part in parts:
                part = part.strip()
                if part:
                    paths.append(Path(part))
        return paths

    def _decode_drop_path(self, raw) -> str:
        if isinstance(raw, bytes):
            for encoding in ("gbk", "utf-8", "mbcs"):
                try:
                    return raw.decode(encoding).strip("\0 ")
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace").strip("\0 ")
        return str(raw).strip("\0 ")

    def _assign_single(self, role: str, paths: list[Path]) -> None:
        images = self._filter_image_paths(paths)
        if not images:
            self.status_var.set("未识别到有效图片文件，请检查路径或格式")
            return

        image = images[0]
        ignored = len(images) - 1
        if role == "ref":
            self.ref_var.set(str(image))
            if ignored > 0:
                self.status_var.set(
                    f"单个模式仅使用第 1 张（已忽略其余 {ignored} 张）：{image.name}"
                )
            else:
                self.status_var.set(f"原图片: {image.name}")
        else:
            self.target_var.set(str(image))
            ref_name = Path(self.ref_var.get()).name if self.ref_var.get().strip() else ""
            if ignored > 0:
                self.status_var.set(
                    f"单个模式仅使用第 1 张（已忽略其余 {ignored} 张）：{image.name}"
                )
            elif ref_name:
                self.status_var.set(f"将用 {image.name} 替换 {ref_name}")
            else:
                self.status_var.set(f"新图片: {image.name}")

    def _assign_startup_files(self, paths: list[Path]) -> None:
        images = [p for p in paths if p.is_file() and is_image(p)]
        if len(images) >= 2 and len(images) % 2 == 0 and len(images) > 2:
            self._toggle_mode()
            half = len(images) // 2
            self._append_batch_images("ref", images[:half])
            self._append_batch_images("target", images[half:])
            self.after(200, self._run)
        elif len(images) >= 2:
            self.ref_var.set(str(images[0]))
            self.target_var.set(str(images[1]))
            self.status_var.set(f"将用 {images[1].name} 替换 {images[0].name}")
            self.after(200, self._run)
        elif len(images) == 1:
            self.ref_var.set(str(images[0]))
            self.status_var.set(f"原图片: {images[0].name}")

    def _pick_single_reference(self) -> None:
        path = filedialog.askopenfilename(title="选择原图片", filetypes=IMAGE_TYPES)
        if path:
            self.ref_var.set(path)

    def _pick_single_target(self) -> None:
        path = filedialog.askopenfilename(title="选择新图片", filetypes=IMAGE_TYPES)
        if path:
            self.target_var.set(path)

    def _pick_batch_reference(self) -> None:
        paths = filedialog.askopenfilenames(title="选择原图片", filetypes=IMAGE_TYPES)
        if paths:
            self._append_batch_images("ref", [Path(path) for path in paths])

    def _pick_batch_target(self) -> None:
        paths = filedialog.askopenfilenames(title="选择新图片", filetypes=IMAGE_TYPES)
        if paths:
            self._append_batch_images("target", [Path(path) for path in paths])

    def _pick_pair_image(self, index: int, role: str) -> None:
        title = "选择原图片" if role == "ref" else "选择新图片"
        path = filedialog.askopenfilename(title=title, filetypes=IMAGE_TYPES)
        if path:
            self._assign_pair_image(index, role, [Path(path)])

    def _swap(self) -> None:
        if self._mode == "single":
            ref, target = self.ref_var.get(), self.target_var.get()
            self.ref_var.set(target)
            self.target_var.set(ref)
        else:
            for pair in self._batch_pairs:
                pair.original, pair.new_image = pair.new_image, pair.original
            self._schedule_batch_refresh()

    def _clear(self) -> None:
        if self._mode == "single":
            self.ref_var.set("")
            self.target_var.set("")
        else:
            self._batch_pairs = []
            self._schedule_batch_refresh()
        self.status_var.set("已清空")

    def _run(self) -> None:
        if self._mode == "single":
            self._run_single()
        else:
            self._run_batch()

    def _run_single(self) -> None:
        ref_text = self.ref_var.get().strip()
        target_text = self.target_var.get().strip()
        if not ref_text or not target_text:
            messagebox.showwarning("提示", "请先选择原图片和新图片")
            return

        try:
            plans = build_batch_replace_plans([Path(ref_text)], [Path(target_text)])
        except RenameError as exc:
            messagebox.showwarning("提示", str(exc))
            return

        result = apply_batch_replace(plans)
        if result.failures:
            _, name, reason = result.failures[0]
            messagebox.showerror("替换失败", f"{name}: {reason}")
            return

        self.ref_var.set("")
        self.target_var.set("")
        self.status_var.set(f"完成：已替换 {result.succeeded[0].name}")

    def _run_batch(self) -> None:
        selected_originals: list[Path] = []
        selected_news: list[Path] = []
        selected_indexes: list[int] = []
        for index, (pair, check_var) in enumerate(zip(self._batch_pairs, self._pair_vars)):
            if not pair.complete or not check_var.get():
                continue
            selected_originals.append(pair.original)
            selected_news.append(pair.new_image)
            selected_indexes.append(index)

        if not selected_originals:
            messagebox.showwarning("提示", "请至少勾选一条完整配对")
            return

        try:
            plans = build_batch_replace_plans(selected_originals, selected_news)
        except RenameError as exc:
            messagebox.showwarning("提示", str(exc))
            return

        result = apply_batch_replace(plans)
        failed_plan_indexes = {item[0] - 1 for item in result.failures}

        remaining_pairs: list[BatchPairItem] = []
        for list_index, (pair, check_var) in enumerate(zip(self._batch_pairs, self._pair_vars)):
            if not pair.complete or not check_var.get():
                remaining_pairs.append(pair)
                continue
            plan_index = selected_indexes.index(list_index)
            if plan_index in failed_plan_indexes:
                remaining_pairs.append(pair)

        self._batch_pairs = remaining_pairs
        self._refresh_batch_pairs()
        self._update_batch_status()

        if result.failures:
            lines = [f"成功 {len(result.succeeded)} 对，失败 {len(result.failures)} 对："]
            for index, name, reason in result.failures[:8]:
                lines.append(f"{index}. {name}: {reason}")
            if len(result.failures) > 8:
                lines.append("...")
            self.status_var.set(f"完成 {len(result.succeeded)} 对，失败 {len(result.failures)} 对")
            messagebox.showerror("部分替换失败", "\n".join(lines))
            return

        self.status_var.set(f"完成：已替换 {len(result.succeeded)} 对图片")


def parse_startup_files(argv: list[str]) -> list[Path]:
    files = [Path(arg) for arg in argv if not arg.startswith("-")]
    return [p for p in files if p.is_file()]


def main() -> None:
    _enable_dpi_awareness()
    startup_files = parse_startup_files(sys.argv[1:])
    app = RenameApp(initial_files=startup_files or None)
    app.mainloop()


if __name__ == "__main__":
    main()
