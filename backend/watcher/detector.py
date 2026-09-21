import io
import time
import base64
import logging
from typing import Dict, Any, List, Optional, Tuple
from PIL import Image, ImageChops, ImageStat

logger = logging.getLogger("watcher_detector")

class VisualEventDetector:
    """Computes zero-lag perceptual frame diffs, red-alert console errors, and play mode toggles."""

    def __init__(self, diff_threshold: float = 4.0):
        self.diff_threshold = diff_threshold
        self.last_thumbnail: Optional[Image.Image] = None
        self.last_play_mode_state: bool = False
        self.event_history: List[Dict[str, Any]] = []
        self.max_history = 50

    def compute_diff(self, current_img: Image.Image) -> float:
        """Computes perceptual difference % between consecutive frames using ultra-fast 160x90 thumbnails."""
        thumb = current_img.resize((160, 90), Image.BILINEAR).convert("L")
        if self.last_thumbnail is None:
            self.last_thumbnail = thumb
            return 0.0

        diff = ImageChops.difference(thumb, self.last_thumbnail)
        stat = ImageStat.Stat(diff)
        mean_diff = stat.mean[0]  # Value from 0.0 to 255.0
        diff_pct = round((mean_diff / 255.0) * 100, 2)
        
        self.last_thumbnail = thumb
        return diff_pct

    def detect_red_alert_console(self, img: Image.Image) -> bool:
        """
        Scans for high-intensity red pixel clusters (indicating Unity/Blender console exceptions).
        Focuses especially on bottom 25% (status bar) or general console areas.
        """
        w, h = img.size
        # Crop to bottom third where status bar/console error flashes occur
        bottom_region = img.crop((0, int(h * 0.70), w, h))
        # Downsample for microsecond evaluation
        small = bottom_region.resize((80, 24), Image.BILINEAR)
        pixels = list(small.getdata())

        red_count = 0
        for r, g, b in pixels:
            # Unity console error red color: high red, low green and blue
            if r > 180 and g < 70 and b < 70:
                red_count += 1

        # If more than 1.5% of bottom bar contains error red
        return red_count > (len(pixels) * 0.015)

    def detect_play_mode_tint(self, img: Image.Image) -> bool:
        """Checks if Unity play mode tint or button highlight is active."""
        w, h = img.size
        top_bar = img.crop((int(w * 0.4), 0, int(w * 0.6), min(50, h)))
        stat = ImageStat.Stat(top_bar)
        mean_color = stat.mean
        # In Unity, play mode active often has dark cyan/blue or custom tint
        return len(mean_color) >= 3 and mean_color[2] > (mean_color[0] + 15)

    def process_frame(self, frame_data: Dict[str, Any], roi: Optional[Dict[str, int]] = None) -> Optional[Dict[str, Any]]:
        """Evaluates incoming frame, calculates diff, and records events if threshold met."""
        img: Image.Image = frame_data.get("raw_image")
        if not img:
            return None

        diff_pct = self.compute_diff(img)
        has_red_alert = self.detect_red_alert_console(img)
        is_play_tint = self.detect_play_mode_tint(img)

        event = None
        event_type = None

        if has_red_alert:
            event_type = "CONSOLE_RED_ALERT"
            desc = "Unity Console Exception / Compiler Error detected in status bar"
        elif is_play_tint != self.last_play_mode_state:
            self.last_play_mode_state = is_play_tint
            event_type = "PLAY_MODE_TOGGLED"
            desc = f"Unity Editor Play Mode {'Entered' if is_play_tint else 'Exited'}"
        elif diff_pct >= self.diff_threshold:
            event_type = "SCENE_VISUAL_SHIFT"
            desc = f"Substantial scene visual difference detected ({diff_pct}% change)"

        if event_type:
            # Generate small cropped visual artifact for timeline
            thumb_w = min(img.width, 320)
            thumb_h = int(img.height * (thumb_w / img.width))
            thumb = img.resize((thumb_w, thumb_h), Image.BILINEAR)

            buf = io.BytesIO()
            thumb.save(buf, format="JPEG", quality=65)
            thumb_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
            buf.close()

            event = {
                "id": f"evt_{int(time.time() * 1000)}",
                "timestamp": time.strftime("%H:%M:%S"),
                "timestamp_ms": int(time.time() * 1000),
                "type": event_type,
                "description": desc,
                "diff_pct": diff_pct,
                "thumbnail_b64": thumb_b64,
                "roi": roi
            }

            self.event_history.insert(0, event)
            if len(self.event_history) > self.max_history:
                self.event_history.pop()

        return event

event_detector = VisualEventDetector()
