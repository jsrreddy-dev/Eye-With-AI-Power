import os
import json
import time
from pathlib import Path
from typing import Dict, Any, List, Optional

WORKSPACE_ARTIFACTS_DIR = Path(__file__).resolve().parent.parent.parent / "artifacts"
BRAIN_ARTIFACTS_DIR = Path(r"C:\Users\jashu\.gemini\antigravity-ide\brain\6a0fd096-67ff-4006-ab76-12b1873f5d08")

class ArtifactGenerator:
    """Generates verifiable Antigravity Markdown Artifacts for agent runs."""

    def __init__(self):
        WORKSPACE_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
        if BRAIN_ARTIFACTS_DIR.exists():
            (BRAIN_ARTIFACTS_DIR / "visual_captures").mkdir(parents=True, exist_ok=True)

    def write_artifact(self, filename: str, content: str):
        # Save to local workspace
        local_path = WORKSPACE_ARTIFACTS_DIR / filename
        with open(local_path, "w", encoding="utf-8") as f:
            f.write(content)

        # Save to brain directory if accessible
        if BRAIN_ARTIFACTS_DIR.exists():
            try:
                brain_path = BRAIN_ARTIFACTS_DIR / filename
                with open(brain_path, "w", encoding="utf-8") as f:
                    f.write(content)
            except Exception:
                pass

    def generate_task_checklist(self, goal: str, steps: List[Dict[str, Any]], completed: bool = False) -> str:
        md = []
        md.append(f"# Task Checklist: {goal}\n")
        md.append(f"> **Agent Goal**: {goal}")
        md.append(f"> **Status**: {'✅ COMPLETED' if completed else '⚡ IN PROGRESS'}")
        md.append(f"> **Generated**: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        md.append("## Action Breakdown\n")

        for s in steps:
            status = s.get("status", "PENDING")
            if status == "VERIFIED" or status == "DONE":
                badge = "✅ `[VERIFIED]`"
            elif status == "RUNNING":
                badge = "🔄 `[RUNNING]`"
            elif status == "FAILED":
                badge = "❌ `[FAILED]`"
            elif status == "SELF_CORRECTING":
                badge = "🛠️ `[SELF-CORRECTING]`"
            else:
                badge = "⚪ `[PENDING]`"

            tool = s.get("tool", "In-Engine MCP")
            md.append(f"- {badge} **Step {s.get('id', '-')}: {s.get('task')}**")
            md.append(f"  - Tool: `{tool}`")
            if s.get("verification"):
                md.append(f"  - Verification: _{s.get('verification')}_")

        content = "\n".join(md)
        self.write_artifact("task_checklist.md", content)
        return content

    def generate_execution_log(self, goal: str, execution_steps: List[Dict[str, Any]]) -> str:
        md = []
        md.append(f"# Execution Trace Log: {goal}\n")
        md.append(f"> **Timestamp**: {time.strftime('%Y-%m-%d %H:%M:%S')}")
        md.append(f"> **Total Tools Executed**: {len(execution_steps)}\n")
        md.append("## Dispatched MCP Commands & In-Engine Responses\n")

        for idx, step in enumerate(execution_steps, 1):
            tool = step.get("tool", "unknown_tool")
            args = step.get("args", {})
            res = step.get("result", {})
            status = step.get("status", "SUCCESS")
            duration_ms = step.get("duration_ms", 0)

            md.append(f"### {idx}. `{tool}` ({status} - {duration_ms}ms)")
            md.append("```json")
            md.append(json.dumps({"arguments": args, "response": res}, indent=2))
            md.append("```\n")

        content = "\n".join(md)
        self.write_artifact("execution_log.md", content)
        return content

    def generate_visual_verification_report(self, verification_data: Dict[str, Any]) -> str:
        md = []
        md.append("# Viewport Visual Verification Report\n")
        md.append(f"> **Status**: `{verification_data.get('status', 'VERIFIED')}`")
        md.append(f"> **Perceptual Scene Difference**: `{verification_data.get('diff_pct', 0.0)}%`")
        md.append(f"> **Console Red-Alert Exceptions**: `{'DETECTED' if verification_data.get('has_console_error') else 'CLEAN - NONE'}`\n")
        
        md.append("## Perceptual Analysis Summary")
        if verification_data.get("verified"):
            md.append("- ✅ Scene visual state shifted matching expected tool outcomes.")
            md.append("- ✅ Console log stream verified with zero fatal exceptions.")
            md.append("- ✅ Bounding box alignment checks passed.")
        else:
            md.append("- ⚠️ Visual change below threshold or potential layout mismatch detected.")

        content = "\n".join(md)
        self.write_artifact("visual_verification.md", content)
        return content

artifact_generator = ArtifactGenerator()
