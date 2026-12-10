"""Markdown reports of the latest agent run, written to <repo>/artifacts and shown in the UI."""
import json
import time
from pathlib import Path
from typing import Any, Dict, List

WORKSPACE_ARTIFACTS_DIR = Path(__file__).resolve().parent.parent.parent / "artifacts"
ARTIFACT_FILES = ("run_summary.md", "task_checklist.md", "execution_log.md")
_BADGES = {"DONE": "✅", "VERIFIED": "✅", "IN_PROGRESS": "🔄", "FAILED": "❌", "SKIPPED": "⏭️", "PENDING": "⚪"}


class ArtifactGenerator:
    def _write(self, filename: str, content: str):
        WORKSPACE_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
        (WORKSPACE_ARTIFACTS_DIR / filename).write_text(content, encoding="utf-8")

    def write_checklist(self, goal: str, steps: List[Dict[str, Any]]):
        lines = [f"# Checklist: {goal}", ""]
        lines += [f"- {_BADGES.get(s.get('status', 'PENDING'), '⚪')} {s.get('task')}" for s in steps] or ["_The agent didn't make a checklist for this run._"]
        self._write("task_checklist.md", "\n".join(lines) + "\n")

    def write_run(self, goal: str, steps: List[Dict[str, Any]], log: List[Dict[str, Any]], summary: Dict[str, Any]):
        self.write_checklist(goal, steps)

        out = [f"# Tool calls: {goal}", "", f"{len(log)} calls, {summary.get('failed_calls', 0)} failed.", ""]
        for i, e in enumerate(log, 1):
            out += [f"### {i}. `{e['tool']}` · {e['status']} · {e['duration_ms']} ms", "",
                    f"{e['summary']}", "", "```json", json.dumps(e["args"], indent=2, default=str)[:4000], "```", ""]
        self._write("execution_log.md", "\n".join(out))

        status = {"completed": "Finished", "step_limit": "Stopped at the step limit", "cancelled": "Stopped by you",
                  "error": "Failed"}.get(summary["outcome"], summary["outcome"])
        s = [f"# {goal}", "",
             f"**{status}** in {summary['seconds']} s with {summary.get('provider')} ({summary.get('model')}), "
             f"{time.strftime('%Y-%m-%d %H:%M')}.", "", summary.get("summary") or "", ""]
        if summary.get("failed_calls"):
            s.append(f"⚠️ {summary['failed_calls']} of {summary['tool_calls']} tool calls failed; see the tool log.")
        errors = summary.get("new_console_errors") or []
        if errors:
            s += ["", f"## New Unity console errors ({len(errors)})", ""]
            s += [f"- `{e.get('type', 'Error')}` {str(e.get('message', e))[:300]}" for e in errors]
        elif summary["outcome"] == "completed":
            s.append("No new Unity console errors.")
        self._write("run_summary.md", "\n".join(s) + "\n")

    def read_all(self) -> Dict[str, str]:
        out = {}
        for name in ARTIFACT_FILES:
            path = WORKSPACE_ARTIFACTS_DIR / name
            out[name] = path.read_text(encoding="utf-8") if path.exists() else ""
        return out


artifact_generator = ArtifactGenerator()
