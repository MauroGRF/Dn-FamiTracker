"""Start tracker and MCP with a persistent private DNFT_BRIDGE_TOKEN.

Without a command after --, opens an interactive shell for your usual Pi/Gentle
Shell command. Closing that shell/client does not close or kill the tracker.
"""
import argparse
import asyncio
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from dnft_bridge_config import DEFAULT_CONFIG, ConfigError, bridge_environment, load_config
import dnft_media

ROOT = Path(__file__).resolve().parents[1]
MEDIA_FLAG = "DNFT_AGENT_MEDIA_DIR"


def wine_path(path):
    """Wine maps the POSIX root to drive Z:."""
    return "Z:" + str(path).replace("/", "\\")


async def check_mcp(env, config):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "tools/dnft_mcp.py"), '--config', str(config)],
                                   env=env, cwd=str(ROOT))
    async with asyncio.timeout(20):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=8) as client:
                await client.initialize()
                for name in ("dnft_ping", "dnft_status"):
                    result = await client.call_tool(name, {})
                    data = result.structured_content
                    if result.is_error or not isinstance(data, dict) or data.get("ok") is not True:
                        raise RuntimeError("MCP tool check failed")
                    if name == "dnft_ping" and data != {"ok": True, "protocol": 1, "reply": "pong"}:
                        raise RuntimeError("Unexpected MCP ping reply")
                    print(f"MCP {name}: {json.dumps(data)}", flush=True)


def wait_for_bridge(process, env, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            print(f"Tracker exited before its bridge was ready (exit {process.returncode}). "
                  "If another instance is open, close it normally before retrying.", file=sys.stderr)
            return False
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            result = subprocess.run([sys.executable, str(ROOT / "tools/agent_bridge_probe.py"), "ping"],
                                    env=env, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=min(3, remaining), check=False)
            if result.returncode == 0 and json.loads(result.stdout) == {"ok": True, "protocol": 1, "reply": "pong"}:
                return True
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass  # First Wine startup/dialogs can delay the local bridge.
        time.sleep(min(0.15, max(0, deadline - time.monotonic())))
    print(f"Tracker bridge was not ready within {timeout:g} seconds. "
          "Close this tracker normally before trying again.", file=sys.stderr)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracker", type=Path, default=ROOT / "artifacts/musical-inspection/54d8c73e/app/Dn-FamiTracker.exe",
                        help="bridge-enabled Windows executable (default: musical-inspection 54d8c73e x64 Release)")
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG,
                        help='private JSON to create once/reuse (default: project .dnft-private/bridge.json)')
    parser.add_argument("--wine", default="wine", help="Wine executable (default: wine on PATH)")
    parser.add_argument("--startup-timeout", type=float, default=60,
                        help="seconds to wait for the tracker bridge, 1-300 (default: 60)")
    parser.add_argument("--allow-write", action="store_true",
                        help="opt in to native tracker writes at startup (read-only by default); "
                             "all bridge credential holders can write while enabled; "
                             "requires a write-capable tracker build")
    parser.add_argument("agent", nargs=argparse.REMAINDER,
                        help="optional command after --; default: interactive $SHELL")
    args = parser.parse_args()
    if not math.isfinite(args.startup_timeout) or not 1 <= args.startup_timeout <= 300:
        parser.error("--startup-timeout must be between 1 and 300 seconds")
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("Run this launcher from a desktop terminal with DISPLAY or WAYLAND_DISPLAY.", file=sys.stderr)
        return 2
    tracker = args.tracker.resolve()
    wine = shutil.which(args.wine)
    command = args.agent[1:] if args.agent[:1] == ["--"] else args.agent
    if not command:
        command = [os.environ.get("SHELL") or "/bin/bash", "-i"]
    client = shutil.which(command[0])
    if not tracker.is_file() or wine is None or client is None:
        print("Tracker, Wine or client/shell executable is unavailable; see --help.", file=sys.stderr)
        return 2
    # Freeze caller-relative lookup before cwd changes; preserve virtualenv symlinks.
    wine = os.path.abspath(wine)
    command[0] = os.path.abspath(client)

    config = Path(os.path.abspath(args.config))
    try:
        env = bridge_environment(load_config(config, create=True), os.environ)
    except ConfigError as error:
        print(str(error), file=sys.stderr)
        return 2
    # Permission is startup-only and tracker-only, never inherited by probes,
    # the MCP self-check, or the selected client/shell (nor saved in config).
    env.pop("DNFT_BRIDGE_ALLOW_WRITE", None)
    env.pop(MEDIA_FLAG, None)
    env.update(WINEARCH="win64", WINEPREFIX=str(ROOT / "artifacts/local-agent-bridge/8e778b46/wine-prefix"))
    tracker_env = env.copy()
    if args.allow_write:
        tracker_env["DNFT_BRIDGE_ALLOW_WRITE"] = "1"
    # WAV renders (dnft_render_wav) land in the same fixed media root the media
    # tools read; the tracker gets only this folder, never a per-request path.
    try:
        media_root = dnft_media.root()
        media_root.mkdir(parents=True, exist_ok=True)
        tracker_env[MEDIA_FLAG] = wine_path(media_root)
    except OSError:
        print("Media folder unavailable; WAV rendering stays disabled for this session.", file=sys.stderr)
    print("Starting tracker with private local configuration.", flush=True)
    try:
        # Detach its process group: Ctrl+C in the agent must not kill the editor.
        process = subprocess.Popen([wine, str(tracker)], cwd=ROOT, env=tracker_env,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        print("Could not start the tracker with Wine.", file=sys.stderr)
        return 1
    if not wait_for_bridge(process, env, args.startup_timeout):
        return 1  # Leave the editor untouched; never kill potentially unsaved work.
    try:
        asyncio.run(check_mcp(env, config))
    except Exception:
        print("MCP self-check failed. Close the tracker normally before trying again; no client was started.",
              file=sys.stderr)
        return 1
    print("Session ready. Private configuration reused on future launches.", flush=True)
    print("Tracker stays open when this client/shell exits; close it normally.", flush=True)
    # A user-selected argv, not a shell string supplied through an MCP tool.
    os.chdir(ROOT)
    try:
        os.execvpe(command[0], command, env)
    except OSError:
        print("Could not start the selected client/shell; tracker was left open.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Launcher interrupted; any started tracker was left open. Close it normally.", file=sys.stderr)
        raise SystemExit(130)
