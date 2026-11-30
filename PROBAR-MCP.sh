#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT/artifacts/mcp-venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
    printf '%s\n' 'Missing project MCP virtualenv; see docs/mcp-access.md.' >&2
    exit 2
fi
exec "$PYTHON" "$ROOT/tools/launch_dnft_mcp.py" "$@"
