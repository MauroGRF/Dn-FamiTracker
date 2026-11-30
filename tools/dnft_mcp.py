#!/usr/bin/env python3
"""Read-only Dn-FamiTracker MCP server over stdio.

Use --config PATH, or DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in its environment.
Start the bridge-enabled tracker separately; this adapter opens no listening port.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, ToolAnnotations

from dnft_bridge_config import ConfigError, bridge_environment, load_config

CONFIG = None
PROBE = Path(__file__).resolve().with_name("agent_bridge_probe.py")
UNAVAILABLE = "Tracker bridge unavailable or returned an invalid reply."
ERRORS = {
    "unauthorized": "Tracker bridge rejected the session credential.",
    "busy": "Tracker document is busy; try again after the editor is ready.",
    "snapshot_failed": "Tracker could not provide a document snapshot.",
}
class ReadOnlyMCPServer(MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        # The SDK otherwise ignores extra arguments on zero-parameter functions.
        if name in ("dnft_ping", "dnft_status") and arguments:
            raise ToolError("This read-only tool accepts no arguments.")
        return await super().call_tool(name, arguments, context)


server = ReadOnlyMCPServer("Dn-FamiTracker", log_level="ERROR")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)


def query_bridge(command: str) -> dict[str, object]:
    """Use the existing bounded probe; never expose raw diagnostics or extra fields."""
    if command not in ("ping", "status"):
        raise ToolError("Unsupported read-only operation.")
    env = None
    if CONFIG is not None:
        try:
            env = bridge_environment(load_config(CONFIG), os.environ)
        except ConfigError as error:
            raise ToolError(str(error)) from None
    try:
        result = subprocess.run([sys.executable, str(PROBE), command],
                                capture_output=True, text=True, timeout=4, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise ToolError(UNAVAILABLE) from None
    if result.returncode == 2:
        raise ToolError("Set a valid DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in the MCP server environment.")
    try:
        data = json.loads(result.stdout)
    except (ValueError, TypeError):
        raise ToolError(UNAVAILABLE) from None
    if not isinstance(data, dict):
        raise ToolError(UNAVAILABLE)
    if result.returncode != 0 or data.get("ok") is not True:
        code = data.get("error")
        raise ToolError(ERRORS.get(code, UNAVAILABLE) if isinstance(code, str) else UNAVAILABLE)
    if type(data.get("protocol")) is not int or data["protocol"] != 1:
        raise ToolError(UNAVAILABLE)
    clean: dict[str, object] = {"ok": True, "protocol": 1}
    if command == "ping":
        if data.get("reply") != "pong":
            raise ToolError(UNAVAILABLE)
        return {**clean, "reply": "pong"}
    if type(data.get("loaded")) is not bool:
        raise ToolError(UNAVAILABLE)
    clean["loaded"] = data["loaded"]
    if not data["loaded"]:
        return clean
    if type(data.get("modified")) is not bool:
        raise ToolError(UNAVAILABLE)
    clean["modified"] = data["modified"]
    for field in ("selected_track", "track_count", "channel_count", "tempo", "speed",
                  "pattern_length", "frame_count"):
        if type(data.get(field)) is not int or data[field] < 0:
            raise ToolError(UNAVAILABLE)
        clean[field] = data[field]
    if data["selected_track"] >= data["track_count"] or data["channel_count"] < 1:
        raise ToolError(UNAVAILABLE)
    return clean


@server.tool(annotations=READ_ONLY)
def dnft_ping() -> dict[str, object]:
    """Check whether the configured tracker bridge is reachable; never modifies the song."""
    return query_bridge("ping")


@server.tool(annotations=READ_ONLY)
def dnft_status() -> dict[str, object]:
    """Read the running tracker's basic document status without modifying it.

    Returns loaded/modified state, selected track, counts, raw tempo/speed and
    pattern/frame sizes. Does not read notes, instruments, song names or paths.
    """
    return query_bridge("status")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, help='private project JSON; read on each tool call')
    CONFIG = parser.parse_args().config
    server.run(transport="stdio")
