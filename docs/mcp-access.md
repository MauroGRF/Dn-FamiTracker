# Connect an MCP agent to Dn-FamiTracker

The Python adapter exposes two **read-only MCP tools over stdio**. It connects to the existing authenticated tracker bridge on `127.0.0.1`. It does not start Wine, open a network listener, edit a song, or execute commands supplied by the agent.

| Tool | Result |
|---|---|
| `dnft_ping` | Checks the tracker bridge and returns `pong` |
| `dnft_status` | Reads the current document's basic status |

Neither tool takes arguments. Notes, instruments, composition, playback control and an embedded chat panel are not included.

## Prepare the adapter

From the repository root, with Python 3.10+:

```sh
python3 -m venv artifacts/mcp-venv
artifacts/mcp-venv/bin/python -m pip install -r tools/requirements-mcp.txt
artifacts/mcp-venv/bin/python tools/dnft_mcp.py --help
```

Use an existing environment rather than recreating it if this installation has already been prepared. The official SDK is pinned to `mcp==2.3.0`; the adapter uses its `MCPServer` API. The project-local environment has been installed with Python 3.14; Wine and the tracker do not need this SDK.

## Start the tracker and connect your agent

1. Start the bridge-enabled Windows executable under Wine, as described in [the bridge guide](local-agent-bridge.md).
2. Keep `DNFT_BRIDGE_PORT` and `DNFT_BRIDGE_TOKEN` available in the terminal environment. The token must be the same one used to start the tracker. Do not put it in a prompt, a tool argument, a command-line argument, or a committed configuration file.
3. Configure your MCP client to launch the adapter using the virtualenv interpreter and to pass those two environment variables to its server subprocess.

For clients using an `mcpServers` configuration, this is the process definition (replace both absolute paths):

```json
{
  "mcpServers": {
    "dn-famitracker": {
      "command": "/absolute/path/to/Dn-FamiTracker/artifacts/mcp-venv/bin/python",
      "args": ["/absolute/path/to/Dn-FamiTracker/tools/dnft_mcp.py"]
    }
  }
}
```

**Environment forwarding is client-specific.** Some clients inherit the launching terminal's environment; others deliberately filter it and need explicit secure environment configuration. The JSON above does not inject the two variables by itself. Use your client's environment/secret mechanism; do not assume `${env:...}` interpolation is supported universally. No user-level MCP client configuration is changed by this project.

Once connected, ask the agent to call `dnft_ping`, then `dnft_status`. Example request: “Read the configuration of the module currently open in Dn-FamiTracker.” The status exposes loaded/modified state, zero-based selected track, track/channel counts, raw tempo/speed, pattern length and frame count. It does not expose song paths or titles.

Running `tools/dnft_mcp.py` by itself normally waits silently for an MCP client's JSON-RPC input on stdin; it is not an interactive chat command. Diagnostics use stderr, while stdout is reserved for the MCP protocol.

## One-command desktop launcher

With the tracker closed, run from your desktop terminal:

```sh
./PROBAR-MCP.sh
```

The executable wrapper locates the project virtualenv even when invoked from another directory. Its coordinator chooses a free loopback port and fresh in-memory token, starts the downloaded tracker in the project Wine prefix, waits up to 60 seconds for the bridge, then calls both tools through a real MCP stdio session. On success it opens an interactive `$SHELL` at the repository root with the same environment. Start your usual Pi/Gentle Shell command there, or pass a client explicitly:

```sh
./PROBAR-MCP.sh -- pi
./PROBAR-MCP.sh --help
```

No command string is evaluated. Wine runs in a separate process group so Ctrl+C in the client does not kill the editor. The launcher never kills existing instances or the tracker it starts; on exit/failure, close that editor normally before another launch. The original parent terminal cannot receive exported variables from a child process: use the prepared shell, not an older Pi window.

`--tracker PATH` selects another bridge-enabled build, `--wine PATH` selects the Wine executable, and `--startup-timeout SECONDS` accepts 1–300 seconds. No binaries/dependencies are installed automatically. No token file, global settings or trust override is created. The local account can still inspect process environments; this is not isolation from that account.

Launcher tests use a fake Wine process running the real portable bridge, the real MCP SDK and a fixture client. They prove process/environment handoff and failure behavior, not real desktop/Wine rendering. Actual launcher-to-Pi use remains a desktop integration check.

## Pi / Gentle Shell project setup

This project includes `.pi/mcp.json` for Pi's built-in MCP support. It uses the local virtualenv, `codemode` exposure and `${DNFT_BRIDGE_PORT}` / `${DNFT_BRIDGE_TOKEN}` environment references, not credential values. Start Pi from the **repository root** so the relative command/argument paths resolve correctly.

Launch Pi/Gentle Shell from the terminal that has the tracker session's variables. A running Pi process cannot inherit variables exported later in another terminal; `/reload` reloads files, not that other terminal's environment. Review and answer any native project-trust prompt yourself. Inside the correctly initialized session, use `/mcp` to inspect `dn-famitracker`; `/reload` applies subsequent configuration changes.

Plain-text desktop instructions are also available in [ACCESO-MCP.txt](../ACCESO-MCP.txt). Project registration does not prove an active connection to your live editor; the client must be started with the right environment first.

## Failure behavior and safety

- The server can initialize and list its tools even when the tracker is closed. Each tool call makes a fresh query; after opening the tracker a later call can succeed without restarting MCP.
- Missing/invalid environment, rejected credentials, unavailable bridge, busy document and malformed replies return MCP tool errors (`isError: true`). Inspect that flag before using returned data.
- Only a fixed local probe executable and one of the two fixed commands are invoked; no shell is used. The probe's existing loopback restriction, three-second socket timeout and reply-size limit still apply. The adapter also bounds the child process runtime.
- Raw probe diagnostics and unknown bridge data are not forwarded to the model. Successful replies contain only expected typed scalar fields, and errors are fixed messages without credentials.
- Read-only annotations describe tool behavior; they are not a replacement for the implementation's fixed command allowlist.
- No additional port is opened. This adapter is not an HTTP/SSE MCP service, a proxy for remote hosts, or an arbitrary tracker-command endpoint.

## Checks

Using the prepared virtualenv:

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -v
```

The MCP tests use the official SDK client over real stdio and the production bridge transport compiled into the portable C++ test host; they require `g++` with C++17. Its status snapshot is synthetic (`loaded:false`), not a live song. Additional local reply fixtures cover loaded-module field filtering and malformed data; these are not live tracker snapshots. Existing probe tests remain independent of the SDK; system Python skips MCP tests if the optional dependency is absent. Use the virtualenv for full verification and check the test summary for skipped cases.

A successful automated MCP test does not prove that a particular IDE/agent has been configured or queried the actual Wine editor. The native bridge's basic Wine functionality was separately confirmed by the user. Connecting your chosen client to the live editor is the final integration step.
