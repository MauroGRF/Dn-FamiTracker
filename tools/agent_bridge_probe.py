#!/usr/bin/env python3
"""Query the opt-in local Dn-FamiTracker bridge (not an MCP client)."""
import argparse
import json
import os
import re
import socket
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("ping", "status"), default="status",
                        help="read-only query (default: status)")
    parser.add_argument("--port", type=int, default=None,
                        help="local port; defaults to DNFT_BRIDGE_PORT")
    args = parser.parse_args()
    try:
        port = args.port if args.port is not None else int(os.environ.get("DNFT_BRIDGE_PORT", ""))
    except ValueError:
        parser.error("set DNFT_BRIDGE_PORT or provide --port")
    if not 1024 <= port <= 65535:
        parser.error("port must be between 1024 and 65535")
    token = os.environ.get("DNFT_BRIDGE_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{32,128}", token):
        parser.error("DNFT_BRIDGE_TOKEN must contain 32-128 lowercase hexadecimal characters")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
            connection.sendall(f"{token}\t{args.command}\n".encode("ascii"))
            response = b""
            while True:
                chunk = connection.recv(2049 - len(response))
                if not chunk:
                    break
                response += chunk
                if len(response) > 2048:
                    raise ValueError("bridge reply exceeds 2048 bytes")
        if not response.endswith(b"\n") or response.count(b"\n") != 1:
            raise ValueError("incomplete or malformed bridge reply")
        result = json.loads(response)
        if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
            raise ValueError("invalid bridge reply")
        sys.stdout.write(response.decode("ascii"))
        return 0 if result["ok"] else 1
    except (OSError, ValueError, UnicodeError) as error:
        print(f"Local agent bridge: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
