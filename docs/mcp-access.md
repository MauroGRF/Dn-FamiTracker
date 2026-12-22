# Connect an MCP agent to Dn-FamiTracker

The Python adapter exposes eleven **read-only MCP tools over stdio**: ping/status plus nine musical inspection tools. It connects to the existing authenticated tracker bridge on `127.0.0.1`. It does not start Wine, open a network listener, edit a song, or execute commands supplied by the agent.

| Tool | Result |
|---|---|
| `dnft_ping` | Checks the tracker bridge and returns `pong` |
| `dnft_status` | Reads the current document's basic status |

Ping/status take no arguments and retain their original responses. The inspection tools below require a **rebuilt native executable** containing the new queries; updating Python alone does not upgrade the existing tracker binary. Windows CI for commit `54d8c73e` passed all nine jobs ([run 46494116430](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/46494116430)); actual Pi → MCP → Wine checks now cover 2A03, VRC6, FDS, N163, assigned DPCM maps, nonempty notes/effects/names/macros and pagination. Manual VRC7/S5B checks were omitted by user decision because demos were unavailable; their implementations and automated tests remain. Non-ASCII name conversion and comprehensive UI/undo invariants were not established by this live smoke. Composition, editing, playback control, audio generation/export and an embedded chat panel are not included.

## Inspect music and instruments

All arguments are required integers (not booleans or numeric strings), and all indices are **zero-based**. Unknown arguments are rejected before the probe runs. Counts and applicability are checked again against the current document by the native bridge.

| Tool | Arguments in positional probe order | Maximum page |
|---|---|---|
| `dnft_track_context` | `track`, `channel_start` | 4 channel identities plus raw track settings |
| `dnft_frame_order` | `track`, `channel`, `frame_start` | 16 frame-order pattern numbers |
| `dnft_pattern_rows` | `track`, `channel`, `pattern`, `row_start` | 4 rows, including all 4 stored effects |
| `dnft_instruments` | `slot_start` | 1 occupied slot and complete name |
| `dnft_macro` | `slot`, `sequence_type`, `item_start` | 16 signed macro items plus metadata |
| `dnft_dpcm_map` | `slot`, `key_start` | 8 key assignments, no sample audio |
| `dnft_vrc7_patch` | `slot` | All 8 stored custom registers, even for presets |
| `dnft_wave` | `slot`, `wave_index`, `item_start` | 16 entries of one FDS/N163 wave |
| `dnft_fds_modulation` | `slot`, `item_start` | 16 entries plus FDS modulation settings |

Public bounds: track/slot/slot_start/wave_index 0–63; channel/channel_start 0–27; pattern/frame_start/row_start 0–255; sequence_type 0–4; macro item_start 0–251; wave item_start 0–239; modulation item_start 0–31; key_start 0–95. These are absolute ceilings, not promises that the current document contains those indices. FDS supports macro types 0–2 and only wave 0. Instrument numeric types are 1=2A03, 2=VRC6, 3=VRC7, 4=FDS, 5=N163, 6=S5B. Macros exclude VRC7; DPCM requires 2A03; modulation requires FDS.

For example, call `dnft_pattern_rows` with `{"track":0,"channel":1,"pattern":255,"row_start":0}`. It reads that pattern whether or not a frame references it. Follow the returned `next` as the corresponding start argument, retaining the other arguments; JSON `null` ends paging. Starts need not be aligned. Catalogue scans sparse slots through slot 63 and may end with an empty page. Empty macros accept only start 0. Other starts must be below the current count. Each page is a separate snapshot; edits between calls can change counts or data.

### Raw values, names and privacy

- Notes are native bytes: 0=empty, 1–12=C–B, 13=release, 14=halt, 15=echo; echo octave is its buffer position. No noise/pitch conversion or byte normalization occurs. Instrument 64=none, 255=hold; volume 16=none. All four effects retain numeric `id`, raw byte `param`, and native `letter` or null (including unknown IDs); repeated letters are not unique effect IDs.
- Macro items are signed -128–127. Disabled macros still expose referenced storage. `present` distinguishes absent from empty storage; absent storage has count/setting 0 and loop/release **4294967295**, the raw unsigned unset sentinel. `index` is null for local FDS macros, otherwise the shared sequence index. Loop/release/setting remain raw unsigned metadata, not normalized playback instructions.
- DPCM key = octave × 12 + note (0–95). `sample_index` 0 means unassigned; otherwise `sample_slot` is exactly index minus one, not proof a sample is loaded. Pitch includes raw loop flags; delta 255 means unset. No sample names, bytes or export are read.
- FDS wave size is 64; N163 uses its actual wave_size/wave_count and reports wave_position. Modulation count is 32. Settings/table values are raw native values, not synthesized audio or interpreted hardware behavior.
- Instrument names are complete native ANSI names converted using Windows **CP_ACP**, matching the editor; no Unicode normalization or truncation is performed. Replies remain ASCII JSON (escaped Unicode). Only instrument names are authorized: song titles, comments and paths remain excluded.

The exact native response fields, wire verbs and special values are in the [bridge protocol reference](local-agent-bridge.md#wire-protocol-v1). Replies are validated recursively against the requested operation, identities and page progression. Unknown fields at every level are stripped, not passed through as metadata.

## Prepare the adapter

From the repository root, with Python 3.10+:

```sh
python3 -m venv artifacts/mcp-venv
artifacts/mcp-venv/bin/python -m pip install -r tools/requirements-mcp.txt
artifacts/mcp-venv/bin/python tools/dnft_mcp.py --help
```

Use an existing environment rather than recreating it if this installation has already been prepared. The official SDK is pinned to `mcp==2.3.0`; the adapter uses its `MCPServer` API. The project-local environment has been installed with Python 3.14; Wine and the tracker do not need this SDK.

## Let the agent open the tracker

`dnft_open` starts the pinned tracker build through Wine on your desktop, so you do not need to open it first. It always opens **read-only**: to allow song edits, open the tracker yourself with `python3 tools/open_tracker_readonly.py --allow-write` or the editing shortcut.

- `module` (optional) is a `.dnm`, `.0cc` or `.ftm` path relative to the modules folder, `artifacts/agent-modules/` by default. Set `DNFT_MODULES_DIR` in the MCP server's environment to use another folder. Paths and links that leave the folder are rejected.
- It returns at once. `starting` means Wine was launched; poll `dnft_ping` and then `dnft_status`. `already_running` means a tracker process exists or the bridge port is in use, and nothing was opened or loaded.
- It never closes the tracker, replaces the open module, or accepts an executable from the agent.
- The MCP server needs access to your desktop session (`DISPLAY` or `WAYLAND_DISPLAY`).

## Start the tracker and connect your agent

### Current musical-inspection build

The verified x64 Release artifact has been extracted locally. Save your work and close the current tracker normally, then run from a desktop terminal at the repository root:

```sh
./PROBAR-MCP.sh
```

The launcher defaults to `artifacts/musical-inspection/54d8c73e/app/Dn-FamiTracker.exe`, including the musical queries, without replacing the old executable or changing credentials. Use `--tracker PATH` to select another bridge-enabled build explicitly; there is no automatic detection, fallback or download. Reload Pi's MCP tools with `/reload`, inspect `/mcp`, then request context, pattern rows and the instrument catalogue. The launcher's automatic self-check still tests only ping/status; it does not establish musical-query acceptance. The separate live checks recorded in `odd/tasks/musical-inspection-mcp.md` establish the bounded coverage described above.

### General connection workflow

1. With the tracker closed, run `./PROBAR-MCP.sh` from a desktop terminal.
2. The launcher creates `.dnft-private/bridge.json` once, then reuses its port and token. The directory is mode `0700`, the file `0600`, owned by your user and excluded from Git. No token is printed.
3. Start Pi/Gentle Shell from the repository root. Its project MCP configuration reads the same file; no environment exports or credential interpolation are needed.

For clients using an `mcpServers` configuration, this is the process definition (replace both absolute paths):

```json
{
  "mcpServers": {
    "dn-famitracker": {
      "command": "/absolute/path/to/Dn-FamiTracker/artifacts/mcp-venv/bin/python",
      "args": ["/absolute/path/to/Dn-FamiTracker/tools/dnft_mcp.py", "--config", "/absolute/path/to/Dn-FamiTracker/.dnft-private/bridge.json"]
    }
  }
}
```

`--config PATH` selects a private configuration, read anew on every tool call, overriding inherited bridge variables. Without `--config`, the adapter retains its original direct-environment mode using `DNFT_BRIDGE_PORT` and `DNFT_BRIDGE_TOKEN` as described in [the bridge guide](local-agent-bridge.md). No user-level MCP client configuration is changed. Never put credentials in prompts, tool arguments, command-line arguments or committed files.

Once connected, ask the agent to call `dnft_ping`, then `dnft_status`. Example request: “Read the configuration of the module currently open in Dn-FamiTracker.” The status exposes loaded/modified state, zero-based selected track, track/channel counts, raw tempo/speed, pattern length and frame count. It does not expose song paths or titles.

Running `tools/dnft_mcp.py` by itself normally waits silently for an MCP client's JSON-RPC input on stdin; it is not an interactive chat command. Diagnostics use stderr, while stdout is reserved for the MCP protocol.

## One-command desktop launcher

With the tracker closed, run from your desktop terminal:

```sh
./PROBAR-MCP.sh
```

The executable wrapper locates the project virtualenv even when invoked from another directory. Its coordinator creates/reuses the private configuration (free loopback port and OS-random token on first creation), starts the downloaded tracker in the project Wine prefix, waits up to 60 seconds for the bridge, then calls both tools through a real MCP stdio session. On success it opens an interactive `$SHELL` at the repository root with the same environment. Start your usual Pi/Gentle Shell command there, or pass a client explicitly:

```sh
./PROBAR-MCP.sh -- pi
./PROBAR-MCP.sh --help
```

No command string is evaluated. Wine runs in a separate process group so Ctrl+C in the client does not kill the editor. The launcher never kills existing instances or the tracker it starts; on exit/failure, close that editor normally before another launch. Configured MCP does not require inheriting that shell's variables. An already running Pi session may need `/reload` to load the updated project configuration.

`--tracker PATH` selects another bridge-enabled build, `--wine PATH` selects the Wine executable, and `--startup-timeout SECONDS` accepts 1–300 seconds. `--config PATH` selects the same private file for the launcher and its MCP self-check. No binaries/dependencies are installed automatically; no global settings or trust override is created. The local account can inspect the private file and process environments; this is not isolation from that account.

Configuration schema is exactly `port` (integer 1024–65535) and `token` (32–128 lowercase hexadecimal characters; generated tokens have 64). Existing files are never overwritten or rotated, including invalid/insecure files. Symlinks, wrong owner/modes, nonregular files, duplicate/extra keys, malformed or oversized JSON fail closed with a fixed error. Publication is exclusive and atomic; concurrent launches reuse the winner. A stored port can become occupied: close the tracker normally and investigate, rather than expecting automatic credential rotation. Do not share or commit this file. If setup fails, inspect ownership/permissions locally without pasting contents; the launcher does not repair or replace files automatically.

Launcher tests use a fake Wine process running the real portable bridge, the real MCP SDK and a fixture client. They prove process/environment handoff and failure behavior, not real desktop/Wine rendering. Actual launcher-to-Pi use remains a desktop integration check.

## Pi / Gentle Shell project setup

This project includes `.pi/mcp.json` using the local virtualenv, `codemode` exposure and `--config .dnft-private/bridge.json`, with no credential environment references. Start Pi from the **repository root** so relative paths resolve correctly. Initialization and tool listing work before the private file exists; a tool call safely asks you to run the launcher. Later calls reread the file without restarting MCP.

Review and answer any native project-trust prompt yourself. Use `/reload` for updated project configuration, then `/mcp` to inspect `dn-famitracker`. Plain-text instructions are in [ACCESO-MCP.txt](../ACCESO-MCP.txt). Registration is not proof of a live editor connection.

## Failure behavior and safety

- The server can initialize and list its tools even when the tracker is closed. Each tool call makes a fresh query; after opening the tracker a later call can succeed without restarting MCP.
- Missing/invalid environment, rejected credentials, unavailable bridge, busy document and malformed/oversized replies return MCP tool errors (`isError: true`). Inspect that flag before using returned data. Inspection errors are explicit: `not_loaded` → “No tracker module is loaded.”; `out_of_range` → “Inspection index is out of range.”; `missing_instrument` → “Tracker instrument slot is empty.”; `inapplicable` → “Inspection is not applicable to this instrument type.”
- Only a fixed local probe executable, an allowlisted read-only command and validated bounded decimal indices are invoked; no shell is used. The probe's existing loopback restriction, three-second socket timeout and reply-size limit still apply. The adapter also bounds the child process runtime.
- Raw probe diagnostics and unknown bridge data are not forwarded to the model. Successful replies contain only expected typed scalar and nested fields, and errors are fixed messages without credentials.
- Read-only annotations describe tool behavior; they are not a replacement for the implementation's fixed command allowlist.
- No additional port is opened. This adapter is not an HTTP/SSE MCP service, a proxy for remote hosts, or an arbitrary tracker-command endpoint.

## Checks

Using the prepared virtualenv:

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp_inspection.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -v
```

The MCP tests use the official SDK client over real stdio and the production bridge transport compiled into the portable C++ test host; they require `g++` with C++17. Its status snapshot is synthetic (`loaded:false`), not a live song. Inspection tests compile synthetic musical/instrument providers with the production transport/parser/serializers and compare public SDK tool results to their native replies. They cover pagination, sparse complete names, raw values, rejection counters and nested filtering; additional local reply fixtures cover malformed/oversized data and identity mismatches. These are not live tracker snapshots or proof of native CP_ACP conversion/MFC locks. Existing probe tests remain independent of the SDK; system Python skips MCP tests if the optional dependency is absent. Use the virtualenv for full verification and check the test summary for skipped cases.

A successful automated MCP test does not prove that a particular IDE/agent has been configured or queried the actual Wine editor. The native bridge's basic Wine functionality was separately confirmed by the user. Connecting your chosen client to the live editor is the final integration step.
