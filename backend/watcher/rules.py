import asyncio
import time
import logging
from typing import Dict, Any, Optional, Callable
from PIL import Image, ImageChops, ImageStat
from .capture import capture_engine

logger = logging.getLogger("watcher_rules")

class DirectedWatchRule:
    def __init__(self, rule_id: str, roi: Dict[str, int], condition: str, timeout_seconds: float = 10.0):
        self.rule_id = rule_id
        self.roi = roi
        self.condition = condition  # "pixel_change", "red_alert", "stability"
        self.timeout_seconds = timeout_seconds
        self.start_time = time.time()
        self.future = asyncio.get_event_loop().create_future()
        self.baseline_thumb = None

class DirectedRuleManager:
    """Manages active watch rules commanded by the Central Planner Agent."""

    def __init__(self):
        self.active_rules: Dict[str, DirectedWatchRule] = {}

    def set_watch_rule(self, roi: Dict[str, int], condition: str = "pixel_change", timeout_seconds: float = 10.0) -> DirectedWatchRule:
        rule_id = f"rule_{int(time.time() * 1000)}"
        rule = DirectedWatchRule(rule_id, roi, condition, timeout_seconds)
        self.active_rules[rule_id] = rule
        return rule

    async def verify_viewport_change(self, roi: Optional[Dict[str, int]] = None, timeout: float = 3.0) -> Dict[str, Any]:
        """
        Direct verification method for the Planner Agent.
        Captures baseline viewport, waits for rendering/MCP execution to settle,
        captures verified viewport, and analyzes visual diff.
        """
        # 1. Baseline capture
        baseline = capture_engine.capture_frame(roi=roi, max_dimension=640, quality=75)
        base_img: Image.Image = baseline.get("raw_image")

        # Allow in-engine action to settle
        await asyncio.sleep(min(1.0, timeout * 0.5))

        # 2. Result capture
        after = capture_engine.capture_frame(roi=roi, max_dimension=640, quality=75)
        after_img: Image.Image = after.get("raw_image")

        # 3. Compute difference
        diff_pct = 0.0
        if base_img and after_img:
            # Resize to equal dimensions if needed
            if base_img.size != after_img.size:
                after_img = after_img.resize(base_img.size)
            diff = ImageChops.difference(base_img.convert("RGB"), after_img.convert("RGB"))
            stat = ImageStat.Stat(diff)
            mean_val = sum(stat.mean[:3]) / 3.0
            diff_pct = round((mean_val / 255.0) * 100, 2)

        # 4. Check console error
        has_error = False
        if after_img:
            w, h = after_img.size
            bottom_region = after_img.crop((0, int(h * 0.70), w, h)).resize((80, 24))
            pixels = list(bottom_region.getdata())
            reds = sum(1 for r, g, b in pixels if r > 180 and g < 70 and b < 70)
            has_error = reds > (len(pixels) * 0.02)

        verified = (diff_pct > 0.5 or not roi) and not has_error
        
        return {
            "verified": verified,
            "diff_pct": diff_pct,
            "has_console_error": has_error,
            "baseline_base64": baseline.get("base64"),
            "after_base64": after.get("base64"),
            "status": "VERIFIED" if verified else ("FAILED_CONSOLE_ERROR" if has_error else "INCONCLUSIVE_LOW_CHANGE")
        }

    def check_frame_against_rules(self, current_img: Image.Image):
        """Called by background watcher loop on each frame."""
        now = time.time()
        expired = []

        for rule_id, rule in list(self.active_rules.items()):
            if rule.future.done():
                expired.append(rule_id)
                continue

            # Check timeout
            if (now - rule.start_time) > rule.timeout_seconds:
                rule.future.set_result({"rule_id": rule_id, "status": "TIMEOUT", "met": False})
                expired.append(rule_id)
                continue

            # Crop to rule's ROI
            roi = rule.roi
            try:
                w, h = current_img.size
                left = max(0, min(roi.get("left", 0), w - 10))
                top = max(0, min(roi.get("top", 0), h - 10))
                width = min(roi.get("width", w), w - left)
                height = min(roi.get("height", h), h - top)

                cropped = current_img.crop((left, top, left + width, top + height))
                thumb = cropped.resize((80, 45)).convert("L")

                if rule.baseline_thumb is None:
                    rule.baseline_thumb = thumb
                    continue

                diff = ImageChops.difference(thumb, rule.baseline_thumb)
                stat = ImageStat.Stat(diff)
                diff_pct = (stat.mean[0] / 255.0) * 100

                if rule.condition == "pixel_change" and diff_pct > 3.0:
                    rule.future.set_result({"rule_id": rule_id, "status": "MET", "diff_pct": diff_pct, "met": True})
                    expired.append(rule_id)
            except Exception as e:
                logger.warning(f"Error checking rule {rule_id}: {e}")

        for rid in expired:
            if rid in self.active_rules:
                del self.active_rules[rid]

rule_manager = DirectedRuleManager()
