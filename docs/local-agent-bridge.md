# Query the running tracker through a local bridge

The experimental bridge exposes **read-only `ping` and `status` queries** on IPv4 loopback. It is disabled by default. Basic Linux-to-Wine queries, normal editor use, audio and exit have been confirmed in the user's environment. This is the communication layer, **not an MCP server or an agent runtime**; a separate [MCP stdio adapter](mcp-access.md) exposes its two read-only operations.

## Quick path: Linux and Wine

First build the modified tracker on Windows using the existing MSVC/MFC build instructions in [CONTRIBUTING.md](../CONTRIBUTING.md). An upstream executable does not contain this bridge. Wine cannot replace the Windows build toolchain.

In a terminal, set a port and a fresh session token, then start that executable:

```sh
export DNFT_BRIDGE_PORT=32123
export DNFT_BRIDGE_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
wine /path/to/rebuilt/Dn-FamiTracker.exe &
python3 tools/agent_bridge_probe.py ping
python3 tools/agent_bridge_probe.py status
```

Keep the same environment for the probe. Wait until the editor has finished opening before querying it. The probe does not launch the editor or retry connections. If another tracker instance is already running, close it normally first: the application's single-instance behavior may forward file opening to the old instance, which will not acquire the new environment.

Expected ping response:

```json
{"ok":true,"protocol":1,"reply":"pong"}
```

`status` returns `loaded:false` if no module is loaded. For a loaded module it also returns `modified`, zero-based `selected_track`, `track_count`, `channel_count`, `tempo`, `speed`, `pattern_length`, and `frame_count`. Tempo/speed are raw tracker values; groove mode and playback timing are not interpreted. No path, title, notes, instruments, or playback state are exposed yet. Queries do not change the document, undo history, or settings.

On native Windows, set the same environment variables before launching the rebuilt executable, then use the probe with Python 3.

## Configuration and failure behavior

| Variable | Accepted value |
|---|---|
| `DNFT_BRIDGE_PORT` | Decimal integer from 1024 to 65535 |
| `DNFT_BRIDGE_TOKEN` | 32–128 lowercase hexadecimal characters; use the generated 64-character token above |

Both variables are required to enable the bridge. Missing both leaves it disabled without a timer or listener. Partial/invalid configuration, an occupied port, or socket/timer initialization failure leaves it disabled and displays a warning; the editor can still be used. Credentials are not logged or stored in settings. To disable it, close the application normally, unset both variables, and relaunch.

The probe accepts `ping` or `status`, plus optional `--port`; `--help` describes the options. It reads the token only from the environment, not command-line arguments. Exit codes: `0` for a successful reply, `1` for a bridge/transport error, `2` for invalid probe arguments or credentials. Bridge replies go to stdout; connection/protocol errors go to stderr.

## Wire protocol v1

One request per TCP connection to `127.0.0.1:<port>`:

```text
<session-token>\tping\n
<session-token>\tstatus\n
```

Here `\t` and `\n` denote an actual tab and LF. Requests are at most 256 bytes including LF. The bridge replies with one JSON line, at most 2048 bytes, then closes the connection. Only the first request is serviced; trailing data already received with that request is rejected. Do not pipeline requests.

Errors use `{"ok":false,"error":"CODE"}`. Codes are `malformed`, `too_large`, `unauthorized`, `unknown_command`, `busy`, and `snapshot_failed`. `busy` means the UI could not acquire the document immediately or has no valid track selection; retry later. An incomplete/idle connection is closed without a reply after two seconds, evaluated when the UI next services the timer. A busy or modal UI can delay responses; clients must also impose their own timeout (the probe uses three seconds).

## Safety and implementation

- IPv4 `127.0.0.1` only: no wildcard or remote listener. Localhost TCP still uses a port, but does not require Internet.
- Mandatory token checked before reading document state. Other local processes can connect; processes with access to your user environment can obtain the token. This is not isolation from a compromised local account or encryption for remote use.
- One active connection, bounded input/output, nonblocking socket calls. Each 50 ms UI tick attempts at most one accept, receive and send. A slow client can occupy the slot until its deadline, but cannot make a blocking network call on the UI thread.
- The snapshot executes on the UI thread and uses a nonblocking document lock. No agent/model work, worker threads, saving, importing, editing, or arbitrary command execution happens here.
- Frame teardown kills the timer and closes sockets; application exit repeats cleanup safely. CLI export/help paths do not start the bridge.

The transport is isolated from MFC and can be tested on Linux using the same production C++ implementation. Its POSIX branch is a test/transport portability path; it does not make the tracker itself a Linux application.

## Verification

```sh
python3 -m unittest discover -s tests -p 'test_local_agent_bridge.py' -v
```

Requires Python 3 and `g++` with C++17. Tests build a temporary host and exercise the public TCP protocol and Python probe. They do **not** prove MFC compilation, actual document snapshots, audio behavior, or Winsock/Wine compatibility.

Before treating the host integration as verified, build the modified Windows executable and check: normal launch with no bridge variables; invalid configuration; ping/status while editing, opening and closing modules; editor responsiveness with an incomplete request; and normal application exit with a pending connection. Compare status fields with the visible editor and confirm that modified state/undo history are unchanged. Existing CLI export must still work with bridge variables set and must not create a listener.

Next: connect your chosen agent through the [read-only MCP adapter](mcp-access.md). Editing patterns, creating instruments, and an embedded prompt panel remain outside this bridge.
