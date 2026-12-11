"""Window capture for Windows.

Uses PrintWindow(PW_RENDERFULLCONTENT), which captures a window even when other windows cover it,
and falls back to a screen grab of the window's area (mss) when an app draws nothing that way.
Coordinates are physical pixels: the process opts into per-monitor DPI awareness on import."""
import base64
import ctypes
import io
import logging
import sys
import threading
import time
from ctypes import wintypes
from typing import Any, Dict, List, Optional

from PIL import Image

logger = logging.getLogger("watcher_capture")

try:
    import mss
except ImportError:  # optional; PrintWindow covers most apps
    mss = None

IS_WINDOWS = sys.platform == "win32"
PW_RENDERFULLCONTENT = 0x2
DWMWA_EXTENDED_FRAME_BOUNDS = 9


class CaptureError(RuntimeError):
    pass


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32")
    try:
        dwmapi = ctypes.WinDLL("dwmapi")
    except OSError:
        dwmapi = None

    # Without DPI awareness, window rectangles are scaled and screen grabs come out cropped on 125%+ displays.
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

    # Explicit signatures: handles are 64-bit and the default int return type truncates them.
    HANDLE = ctypes.c_void_p
    user32.GetWindowDC.restype = HANDLE
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, HANDLE]
    user32.PrintWindow.argtypes = [wintypes.HWND, HANDLE, wintypes.UINT]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = HANDLE
    gdi32.CreateCompatibleDC.argtypes = [HANDLE]
    gdi32.CreateCompatibleBitmap.restype = HANDLE
    gdi32.CreateCompatibleBitmap.argtypes = [HANDLE, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = HANDLE
    gdi32.SelectObject.argtypes = [HANDLE, HANDLE]
    gdi32.DeleteObject.argtypes = [HANDLE]
    gdi32.DeleteDC.argtypes = [HANDLE]
    gdi32.GetDIBits.argtypes = [HANDLE, HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


_IGNORED_TITLES = {"Program Manager", "Default IME", "MSCTFIME UI", "Windows Input Experience", "Settings"}
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80


def _process_name(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return ""


class ScreenCaptureEngine:
    def __init__(self):
        self._local = threading.local()  # mss handles are per-thread

    # ---------- windows ----------

    def get_open_windows(self) -> List[Dict[str, Any]]:
        """Visible top-level app windows, Unity and Blender first."""
        if not IS_WINDOWS:
            return []
        windows = []

        def enum_cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            rect = self.get_window_rect(hwnd)
            if not title or title in _IGNORED_TITLES or not rect or rect["width"] < 120 or rect["height"] < 100:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc = _process_name(pid.value).lower()
            windows.append({
                "hwnd": int(hwnd), "title": title, "process": proc,
                "is_unity": proc == "unity.exe", "is_blender": proc == "blender.exe",
                "minimized": bool(user32.IsIconic(hwnd)), "rect": rect,
            })
            return True

        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        windows.sort(key=lambda w: (not w["is_unity"], not w["is_blender"], w["minimized"], w["title"].lower()))
        return windows

    def find_window(self, title_part: str) -> Optional[Dict[str, Any]]:
        part = title_part.lower().strip()
        matches = [w for w in self.get_open_windows() if part in w["title"].lower() or part == w["process"].replace(".exe", "")]
        return matches[0] if matches else None

    def get_window_rect(self, hwnd: int) -> Optional[Dict[str, int]]:
        """Visible bounds (without the invisible resize borders Windows 10+ adds)."""
        if not IS_WINDOWS or not hwnd:
            return None
        rect = wintypes.RECT()
        ok = False
        if dwmapi is not None:
            ok = dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                              ctypes.byref(rect), ctypes.sizeof(rect)) == 0
        if not ok and not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        w, h = rect.right - rect.left, rect.bottom - rect.top
        return {"left": rect.left, "top": rect.top, "width": w, "height": h} if w > 10 and h > 10 else None

    # ---------- capture ----------

    def _print_window(self, hwnd: int) -> Optional[Image.Image]:
        outer = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(outer)):
            return None
        w, h = outer.right - outer.left, outer.bottom - outer.top
        if w <= 0 or h <= 0:
            return None
        hwnd_dc = user32.GetWindowDC(hwnd)
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
        old = gdi32.SelectObject(mem_dc, bmp)
        try:
            if not user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT):
                return None
            header = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                      biPlanes=1, biBitCount=32, biCompression=0)
            pixels = ctypes.create_string_buffer(w * h * 4)
            if not gdi32.GetDIBits(mem_dc, bmp, 0, h, pixels, ctypes.byref(header), 0):
                return None
            img = Image.frombuffer("RGB", (w, h), pixels, "raw", "BGRX", 0, 1).copy()
        finally:
            gdi32.SelectObject(mem_dc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(hwnd, hwnd_dc)
        visible = self.get_window_rect(hwnd)  # crop off the invisible border
        if visible:
            dx, dy = visible["left"] - outer.left, visible["top"] - outer.top
            img = img.crop((dx, dy, dx + visible["width"], dy + visible["height"]))
        return img

    def _grab_screen(self, area: Dict[str, int]) -> Optional[Image.Image]:
        if mss is None:
            return None
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = self._local.sct = mss.mss()
        shot = sct.grab(area)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def capture_image(self, target_hwnd: Optional[int] = None) -> Image.Image:
        """Full-resolution image of a window (or the primary monitor). Raises CaptureError."""
        if not IS_WINDOWS:
            raise CaptureError("Window capture is only supported on Windows")
        if target_hwnd:
            if not user32.IsWindow(target_hwnd):
                raise CaptureError("That window was closed")
            if user32.IsIconic(target_hwnd):
                raise CaptureError("The window is minimized; restore it to watch it")
            img = self._print_window(target_hwnd)
            if img is not None and max(hi for _, hi in img.getextrema()) > 12:
                return img
            rect = self.get_window_rect(target_hwnd)  # some apps render nothing via PrintWindow
            img = self._grab_screen(rect) if rect else None
            if img is None:
                raise CaptureError("Couldn't capture that window")
            return img
        if mss is None:
            raise CaptureError("Install the 'mss' package to capture the desktop")
        sct = getattr(self._local, "sct", None) or mss.mss()
        self._local.sct = sct
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        return self._grab_screen({k: mon[k] for k in ("left", "top", "width", "height")})

    def capture_frame(self, target_hwnd: Optional[int] = None, roi: Optional[Dict[str, int]] = None,
                      max_dimension: int = 1280, quality: int = 75) -> Dict[str, Any]:
        """JPEG frame for the UI/agent. `roi` is in the window's own pixels (source_width x source_height)."""
        img = self.capture_image(target_hwnd)
        source_w, source_h = img.size
        if roi and all(k in roi for k in ("left", "top", "width", "height")):
            left = max(0, min(int(roi["left"]), source_w - 1))
            top = max(0, min(int(roi["top"]), source_h - 1))
            img = img.crop((left, top, min(source_w, left + max(4, int(roi["width"]))), min(source_h, top + max(4, int(roi["height"])))))
        if max(img.size) > max_dimension:
            ratio = max_dimension / max(img.size)
            img = img.resize((max(1, int(img.width * ratio)), max(1, int(img.height * ratio))), Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return {
            "width": img.width, "height": img.height,
            "source_width": source_w, "source_height": source_h,
            "base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "raw_image": img, "target_hwnd": target_hwnd,
            "timestamp_ms": int(time.time() * 1000),
        }


capture_engine = ScreenCaptureEngine()
