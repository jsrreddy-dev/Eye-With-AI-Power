"""Timeline events for the watcher: visual changes in any window, plus real engine events.

Console errors and play-mode changes come from the Unity bridge (exact messages), not from guessing at
pixel colors, so they only appear when Unity is connected."""
import base64
import io
import time
from typing import Any, Dict, List, Optional

from PIL import Image, ImageChops, ImageStat

MAX_HISTORY = 50


def _thumb(img: Image.Image, width: int = 320) -> str:
    w = min(img.width, width)
    small = img.resize((w, max(1, int(img.height * w / img.width))), Image.BILINEAR)
    buf = io.BytesIO()
    small.save(buf, format="JPEG", quality=65)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class VisualEventDetector:
    def __init__(self, diff_threshold: float = 4.0):
        self.diff_threshold = diff_threshold
        self.last_thumbnail: Optional[Image.Image] = None
        self.event_history: List[Dict[str, Any]] = []

    def reset(self):
        """Call when the watched window changes, so the first frame isn't reported as a change."""
        self.last_thumbnail = None

    def compute_diff(self, img: Image.Image) -> float:
        """Mean per-pixel difference from the previous frame, in percent, on a small grayscale copy."""
        thumb = img.resize((160, 90), Image.BILINEAR).convert("L")
        prev, self.last_thumbnail = self.last_thumbnail, thumb
        if prev is None:
            return 0.0
        return round(ImageStat.Stat(ImageChops.difference(thumb, prev)).mean[0] / 255.0 * 100, 2)

    def add_event(self, kind: str, description: str, img: Optional[Image.Image] = None, **extra) -> Dict[str, Any]:
        event = {
            "id": f"evt_{time.time_ns()}", "timestamp": time.strftime("%H:%M:%S"), "timestamp_ms": int(time.time() * 1000),
            "type": kind, "description": description, "thumbnail_b64": _thumb(img) if img is not None else None, **extra,
        }
        self.event_history.insert(0, event)
        del self.event_history[MAX_HISTORY:]
        return event

    def process_frame(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        """Returns {"diff_pct", "event"}; event is set when the view changed noticeably."""
        img = frame.get("raw_image")
        if img is None:
            return {"diff_pct": 0.0, "event": None}
        diff = self.compute_diff(img)
        event = None
        if diff >= self.diff_threshold:
            event = self.add_event("VISUAL_CHANGE", f"The view changed ({diff}%)", img, diff_pct=diff)
        return {"diff_pct": diff, "event": event}


event_detector = VisualEventDetector()
