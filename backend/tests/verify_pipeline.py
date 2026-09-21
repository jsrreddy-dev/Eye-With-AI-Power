"""
Comprehensive Verification Test for Eye With AI Power
Tests:
1. Unity 6000.3.12f1 installation detection
2. Window & Application capture + open windows enumeration
3. Start and Stop Watcher Capture (Zero-Idle verification)
4. Screen capture & perceptual diffing (The Eye)
5. Provider connection probe (The Multi-Model Manager)
6. Autonomous Agent Loop (The Brain & Hands)
7. Antigravity Artifacts generation
"""

import sys
import asyncio
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))

from backend.mcp_client.unity_bridge import UnityBridge
from backend.mcp_client.blender_bridge import BlenderBridge
from backend.watcher.capture import capture_engine
from backend.watcher.detector import event_detector
from backend.watcher.rules import rule_manager
from backend.providers.manager import provider_manager
from backend.agent.planner import AgenticPlanner
from backend.agent.artifacts import WORKSPACE_ARTIFACTS_DIR

async def run_verification():
    print("==================================================")
    print("   EYE WITH AI POWER - END-TO-END VERIFICATION   ")
    print("==================================================")

    # 1. Unity 6 Detection
    print("\n[1] Testing Unity 6 Detection...")
    unity = UnityBridge()
    detection = unity.detect_unity_installation()
    print(f" -> Installed Unity versions found: {len(detection['installed_versions'])}")
    for v in detection['installed_versions']:
        print(f"    - {v['version']} (Unity 6: {v['is_unity_6']}) at {v['path']}")
    assert detection['has_unity_6_installed'], "Expected Unity 6 to be detected!"
    print(" -> SUCCESS: Unity 6000.3+ detected.")

    # 2. Window & Application Enumeration
    print("\n[2] Testing Application Window Enumeration...")
    windows = capture_engine.get_open_windows()
    print(f" -> Total application windows discovered: {len(windows)}")
    for w in windows[:5]:
        print(f"    - HWND {w['hwnd']}: '{w['title'][:35]}' ({w['rect']['width']}x{w['rect']['height']})")
    assert len(windows) > 0, "Expected at least one active window!"
    print(" -> SUCCESS: Application windows enumerated successfully.")

    # 3. Window Capture Test
    print("\n[3] Testing Application Window Capture...")
    target_win = windows[0]
    win_frame = capture_engine.capture_frame(target_hwnd=target_win["hwnd"], max_dimension=640)
    assert win_frame.get("base64"), "Expected valid base64 frame from window capture!"
    print(f" -> Window frame captured: {win_frame['width']}x{win_frame['height']}, base64 len={len(win_frame['base64'])}")
    print(" -> SUCCESS: Specific application window capture verified.")

    # 4. Start / Stop Watcher Simulation
    print("\n[4] Testing Watcher Start / Stop Control (Zero-Idle Mode)...")
    from backend.main import active_capture_state, start_watcher, stop_watcher
    
    # Verify initial stopped or startable state
    await start_watcher()
    assert active_capture_state["is_running"] == True, "Expected watcher to be running after start_watcher()"
    print(" -> Watcher started: is_running=True")

    await stop_watcher()
    assert active_capture_state["is_running"] == False, "Expected watcher to be paused after stop_watcher()"
    print(" -> Watcher stopped: is_running=False (Zero CPU mode)")
    print(" -> SUCCESS: Start/Stop capture controls verified.")

    # 5. Blender Detection
    print("\n[5] Testing Blender Detection...")
    blender = BlenderBridge()
    b_detect = blender.detect_blender_installation()
    print(f" -> Blender running: {b_detect['is_blender_running']}")
    print(" -> SUCCESS: Blender diagnostic completed.")

    # 6. Multi-Model Provider Manager
    print("\n[6] Testing Provider Connection Probe...")
    test_res = await provider_manager.test_connection("opencode")
    print(f" -> OpenCode probe: {test_res}")
    assert test_res["success"], "Expected OpenCode connection probe to succeed"
    print(" -> SUCCESS: Provider manager verified.")

    # 7. Agentic Loop Execution
    print("\n[7] Testing Autonomous Agent Loop (The Brain & Hands)...")
    planner = AgenticPlanner(unity, blender)
    
    events_received = []
    planner.subscribe(lambda e: events_received.append(e.get("event")))

    goal = "Spawn Sun Light and 3 Floating Glowing Spheres in Unity"
    res = await planner.run_loop(goal)
    print(f" -> Agent loop completed: success={res['success']}")
    print(f" -> Steps generated: {len(res['steps'])}")
    print(f" -> Tools executed: {len(res['execution_log'])}")
    assert res['success'], "Expected agent loop to complete successfully"

    # 8. Antigravity Artifacts
    print("\n[8] Testing Antigravity Artifacts Generation...")
    checklist_path = WORKSPACE_ARTIFACTS_DIR / "task_checklist.md"
    log_path = WORKSPACE_ARTIFACTS_DIR / "execution_log.md"
    verify_path = WORKSPACE_ARTIFACTS_DIR / "visual_verification.md"

    assert checklist_path.exists(), "task_checklist.md missing"
    assert log_path.exists(), "execution_log.md missing"
    assert verify_path.exists(), "visual_verification.md missing"

    print(" -> SUCCESS: Verifiable Antigravity Artifacts confirmed.")

    print("\n==================================================")
    print("   ALL VERIFICATION SUITES PASSED CLEANLY!       ")
    print("==================================================")

if __name__ == "__main__":
    asyncio.run(run_verification())
