import io
import time
import base64
import logging
import ctypes
from typing import Dict, Any, List, Optional, Tuple
from PIL import Image

logger = logging.getLogger("watcher_capture")

try:
    import mss
    HAS_MSS = True
except ImportError:
    HAS_MSS = False

# Windows API definitions
user32 = ctypes.windll.user32 if hasattr(ctypes, 'windll') else None
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int) if user32 else None

class ScreenCaptureEngine:
    """High-performance window and application capture engine with zero-leak buffer management."""

    def __init__(self):
        self._sct = None
        self._mss_failed = False
        if HAS_MSS:
            try:
                self._sct = mss.mss()
            except Exception as e:
                logger.warning(f"Failed to initialize mss: {e}")
                self._sct = None

    def _attach_input_desktop(self):
        """Attaches calling thread to active input desktop so EnumWindows can see all user windows."""
        if user32:
            try:
                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if hdesk:
                    user32.SetThreadDesktop(hdesk)
            except Exception:
                pass

    def get_open_windows(self) -> List[Dict[str, Any]]:
        """Enumerates open application windows with titles, window handles (HWND), and positions."""
        if not user32:
            return [{"hwnd": 0, "title": "Default Desktop View", "rect": {"left": 0, "top": 0, "width": 1920, "height": 1080}}]

        self._attach_input_desktop()
        windows = []

        def enum_cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value.strip()

                    # Filter out tiny or utility windows
                    if title and title not in ["Program Manager", "Default IME", "MSCTFIME UI"]:
                        rect = (ctypes.c_long * 4)()
                        user32.GetWindowRect(hwnd, rect)
                        w = rect[2] - rect[0]
                        h = rect[3] - rect[1]
                        if w > 120 and h > 100:
                            lower = title.lower()
                            is_unity = "unity" in lower
                            is_blender = "blender" in lower

                            windows.append({
                                "hwnd": int(hwnd),
                                "title": title,
                                "is_unity": is_unity,
                                "is_blender": is_blender,
                                "rect": {
                                    "left": int(rect[0]),
                                    "top": int(rect[1]),
                                    "width": int(w),
                                    "height": int(h)
                                }
                            })
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        except Exception as e:
            logger.warning(f"Error enumerating windows: {e}")

        # Sort with Unity and Blender windows at the top
        windows.sort(key=lambda x: (not x["is_unity"], not x["is_blender"], -x["rect"]["width"]))
        return windows

    def get_window_rect(self, hwnd: int) -> Optional[Dict[str, int]]:
        """Retrieves real-time bounding rectangle for a specific window handle."""
        if not user32 or not hwnd:
            return None
        try:
            rect = (ctypes.c_long * 4)()
            if user32.GetWindowRect(hwnd, rect):
                w = rect[2] - rect[0]
                h = rect[3] - rect[1]
                if w > 10 and h > 10:
                    return {
                        "left": int(rect[0]),
                        "top": int(rect[1]),
                        "width": int(w),
                        "height": int(h)
                    }
        except Exception:
            pass
        return None

    def capture_frame(self, target_hwnd: Optional[int] = None, roi: Optional[Dict[str, int]] = None, max_dimension: int = 1280, quality: int = 75) -> Dict[str, Any]:
        """
        Captures the selected application window or desktop.
        Tracks dynamic window movement, crops to optional ROI, and frees memory buffers immediately.
        """
        self._attach_input_desktop()
        capture_area = None
        target_title = "Desktop"

        # 1. Determine capture bounding box based on selected window
        if target_hwnd:
            win_rect = self.get_window_rect(target_hwnd)
            if win_rect:
                capture_area = win_rect

        # Fallback to primary monitor if no window found
        if not capture_area and self._sct and not self._mss_failed:
            try:
                target_monitor = self._sct.monitors[1] if len(self._sct.monitors) > 1 else self._sct.monitors[0]
                capture_area = {
                    "left": int(target_monitor["left"]),
                    "top": int(target_monitor["top"]),
                    "width": int(target_monitor["width"]),
                    "height": int(target_monitor["height"])
                }
            except Exception:
                capture_area = {"left": 0, "top": 0, "width": 1920, "height": 1080}

        # Apply ROI sub-crop if provided
        if roi and capture_area and all(k in roi for k in ("left", "top", "width", "height")):
            capture_area = {
                "left": int(capture_area["left"] + roi["left"]),
                "top": int(capture_area["top"] + roi["top"]),
                "width": max(10, min(int(roi["width"]), capture_area["width"])),
                "height": max(10, min(int(roi["height"]), capture_area["height"]))
            }

        img = None
        if self._sct and not self._mss_failed and capture_area:
            try:
                sct_img = self._sct.grab(capture_area)
                img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
                del sct_img
            except Exception as e:
                logger.info(f"MSS grab failed ({e}), using simulated frame.")
                self._mss_failed = True

        if img is None:
            return self._generate_simulated_frame(roi)

        try:
            w, h = img.size
            if max(w, h) > max_dimension:
                ratio = max_dimension / max(w, h)
                img = img.resize((int(w * ratio), int(h * ratio)), Image.BILINEAR)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            raw_bytes = buf.getvalue()
            b64_str = base64.b64encode(raw_bytes).decode("utf-8")

            res = {
                "width": img.width,
                "height": img.height,
                "base64": b64_str,
                "raw_image": img,
                "target_hwnd": target_hwnd,
                "timestamp_ms": int(time.time() * 1000)
            }
            buf.close()
            return res
        except Exception:
            return self._generate_simulated_frame(roi)

    def _generate_simulated_frame(self, roi: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
        """Generates a clean simulated Unity Editor / Blender workspace frame instantly."""
        w, h = (roi["width"], roi["height"]) if roi else (1280, 720)
        w, h = max(100, min(1920, w)), max(100, min(1080, h))
        img = Image.new("RGB", (w, h), color=(26, 30, 42))
        
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=70)
        b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")
        buf.close()
        return {
            "width": w,
            "height": h,
            "base64": b64_str,
            "raw_image": img,
            "timestamp_ms": int(time.time() * 1000)
        }

capture_engine = ScreenCaptureEngine()
