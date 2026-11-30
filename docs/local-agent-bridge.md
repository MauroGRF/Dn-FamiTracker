# Query the running tracker through a local bridge

The experimental bridge exposes **read-only `ping`, `status`, and paginated musical inspection** on IPv4 loopback, plus a separately gated native single-cell pitch operation. It is disabled by default, and writes remain disabled unless explicitly enabled at native startup. See [controlled pitch editing](mcp-pitch-editing.md) for the protocol, implemented probe/MCP tools, tracker-only launcher opt-in and pending native Windows/disposable-module acceptance. The current `54d8c73e` binary does not contain writes: explicitly select a future write-capable binary with `--tracker` and `--allow-write`; normal launches remain read-only. Basic Linux-to-Wine queries, normal editor use, audio and exit have been confirmed in the user's environment. This is the communication layer, **not an MCP server or an agent runtime**; a separate [MCP stdio adapter](mcp-access.md) preserves ping/status plus nine typed inspection tools and adds [read-only `dnft_edit_context` and writing `dnft_set_pitch`](mcp-pitch-editing.md#mcp-tools-and-bounded-probe-t3-implemented). New queries require a rebuilt native executable; native build and fresh Wine acceptance remain pending.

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

`status` returns `loaded:false` if no module is loaded. For a loaded module it also returns `modified`, zero-based `selected_track`, `track_count`, `channel_count`, `tempo`, `speed`, `pattern_length`, and `frame_count`. Tempo/speed are raw tracker values; groove mode and playback timing are not interpreted. No path, song title, comment, instrument internals, or playback state is exposed by these operations. The native musical queries below expose notes and effects without interpreting playback. Queries do not change the document, undo history, or settings.

On native Windows, set the same environment variables before launching the rebuilt executable, then use the probe with Python 3.

## Configuration and failure behavior

| Variable | Accepted value |
|---|---|
| `DNFT_BRIDGE_PORT` | Decimal integer from 1024 to 65535 |
| `DNFT_BRIDGE_TOKEN` | 32–128 lowercase hexadecimal characters; use the generated 64-character token above |
| `DNFT_BRIDGE_ALLOW_WRITE` | Optional native startup flag: exact `1` enables pitch writes; absent/any other value leaves reads available and writes disabled |

Both variables are required to enable the bridge. Missing both leaves it disabled without a timer or listener. Partial/invalid configuration, an occupied port, or socket/timer initialization failure leaves it disabled and displays a warning; the editor can still be used. Credentials are not logged or stored in settings. To disable it, close the application normally, unset both variables, and relaunch.

The probe accepts `ping`, `status`, any inspection verb below, or the separate `edit_context` / `set_pitch` fixed positional verbs in the [pitch guide](mcp-pitch-editing.md#wire-contract-protocol-1), plus optional `--port`; `--help` lists the argument names and absolute bounds. Omitting the command defaults to `status`, as before. Examples: `python3 tools/agent_bridge_probe.py context 0 0`, `python3 tools/agent_bridge_probe.py notes 0 1 255 0 --port 32123`, and `python3 tools/agent_bridge_probe.py macro 0 0 0`. Follow reply `next` using the same verb and other indices; null ends paging. Invalid arity, syntax or public bounds fail before connecting. It reads the token only from the environment, not command-line arguments. Exit codes: `0` for a successful reply, `1` for a bridge/transport error, `2` for invalid probe arguments or credentials. Bridge replies go to stdout; connection/protocol errors go to stderr.

## Wire protocol v1

One request per TCP connection to `127.0.0.1:<port>`:

```text
<session-token>\tping\n
<session-token>\tstatus\n
<session-token>\tcontext <track> <channel-start>\n
<session-token>\torder <track> <channel> <frame-start>\n
<session-token>\tnotes <track> <channel> <pattern> <row-start>\n
<session-token>\tinstruments <slot-start>\n
<session-token>\tmacro <slot> <sequence-type> <item-start>\n
<session-token>\tdpcm <slot> <key-start>\n
<session-token>\tpatch <slot>\n
<session-token>\twave <slot> <wave-index> <item-start>\n
<session-token>\tmodulation <slot> <item-start>\n
<session-token>\tedit_context <track> <channel> <pattern> <row>\n
<session-token>\tset_pitch <track> <channel> <pattern> <row> <document-id> <expected-cell> <note> <octave>\n
```

The last two verbs are exposed by the bounded probe and separate typed MCP tools; their exact hex encoding,
response shapes, opt-in and error/unknown-result semantics are specified in
[native pitch editing](mcp-pitch-editing.md#wire-contract-protocol-1).
Old ping/status/inspection response fields are unchanged. Write capability is
reported only by `edit_context`, not by `status`.

Here `\t` and `\n` denote an actual tab and LF. Requests are at most 256 bytes including LF. The bridge replies with one JSON line, at most 2048 bytes, then closes the connection. Only the first request is serviced; trailing data already received with that request is rejected. Do not pipeline requests.

Errors use `{"ok":false,"error":"CODE"}`. Codes are `malformed`, `too_large`, `unauthorized`, `unknown_command`, `busy`, `snapshot_failed`, `not_loaded`, `out_of_range`, `missing_instrument`, and `inapplicable`. `not_loaded` applies to musical queries without a loaded module. `out_of_range` means an index is outside the current track/channel/frame/row counts or pattern range 0–255; no note/order/channel payload is read. `malformed` includes invalid musical-command arity or numeric syntax. `busy` means the UI could not acquire the document immediately or has no valid track selection; read queries may be retried later. For writes, only a well-formed known native error proves rejection; lost/invalid replies or `outcome_unknown` mean **outcome unknown: re-read/inspect native history, never retry automatically**. Pitch-specific codes are documented in the pitch guide. An incomplete/idle connection is closed without a reply after two seconds, evaluated when the UI next services the timer. A busy or modal UI can delay responses; clients must also impose their own timeout (the probe uses three seconds).

### Musical command reference

Use literal single ASCII spaces between positional arguments. All indices are **zero-based**; numbers are canonical ASCII decimal 0–65535, with no signs, leading zeroes (except `0`), trailing whitespace or extra arguments. Authenticate and validate syntax before entering the document callback. Valid syntax is then checked against current counts while holding the UI-thread document lock. Unknown verbs retain `unknown_command`.

| Command | Fixed maximum page | Meaning |
|---|---|---|
| `context 0 0` | 4 channels | Explicit track context and channel identities; does not select a track |
| `order 0 1 0` | 16 frames | Pattern numbers for channel 1 of track 0, indexed by frame |
| `notes 0 1 255 0` | 4 rows | Pattern 255 of channel 1 of track 0, whether or not referenced by a frame |

Successful objects have `ok:true`, `protocol:1`, `track`, `start`, and `next`. `next` is the next start index or JSON `null` at the end. Starts need not be page-aligned, but must be below the current count. Pages shorten at the end; requesting the count itself is an error. Separate requests are separate snapshots; editing between pages may change counts/data.

**Response shapes** (all numeric fields are integers):

- `context`: also `track_count`, `channel_count`, `pattern_length`, `frame_count`, `tempo`, `speed`, `groove` (boolean), and `channels:[{channel,id,chip,effect_columns}]`. `channel` is the current document channel index, `id` the native channel type/ID, `chip` the native sound-chip numeric ID, and `effect_columns` the visible count (stored additional columns **plus one**, 1–4). IDs/chips, not user-authored names, identify channels. Tempo, speed and groove are raw settings.
- `order`: also `channel`, `frame_count`, and `patterns:[integer,...]`. Array element `i` is the pattern at frame `start+i` for that exact track/channel. Pattern numbers are not global IDs.
- `notes`: also `channel`, `pattern`, `pattern_length`, and `rows:[{row,note,octave,instrument,volume,effects:[{id,letter,param},...]}]`. Every row contains **all four** stored effect slots, even hidden ones. `id` is the numeric effect enum and `param` the raw byte (0–255); `letter` is the native effect character or `null` for empty, unused or unknown IDs. Repeated letters can identify different chip-specific effects, so retain the numeric ID and channel context.

Notes retain raw byte values: `note` 0 = empty, 1–12 = C through B, 13 = release, 14 = halt, 15 = echo (whose octave is the echo-buffer position). No pitch conversion or note normalization is performed, including noise and echo. `instrument` 64 = none, 255 = hold; `volume` 16 = none. Empty unallocated patterns return default rows (note/octave 0, instrument 64, volume 16, four effects `{id:0,letter:null,param:0}`) **without allocating pattern storage**. Existing editor allocating getters remain unchanged.

For example, `order 0 1 0` may return:

```json
{"ok":true,"protocol":1,"track":0,"channel":1,"frame_count":1,"start":0,"next":null,"patterns":[0]}
```

### Instrument command reference

Instrument commands do not take a track or change selection. All use the same strict decimal syntax and authentication as musical commands above. Slots are 0–63; sparse occupancy is scanned across the whole slot array, not just the instrument count. Numeric types are 1=2A03, 2=VRC6, 3=VRC7, 4=FDS, 5=N163, 6=S5B.

| Command example | Fixed maximum page | Applicable types |
|---|---|---|
| `instruments 0` | 1 occupied slot, complete name | All six |
| `macro 0 0 0` | 16 signed items | All except VRC7 |
| `dpcm 0 0` | 8 keys | 2A03 |
| `patch 7` | 8 registers, no pagination | VRC7 |
| `wave 11 0 0` | 16 samples of one wave | FDS, N163 |
| `modulation 11 0` | 16 modulation entries | FDS |

All successful responses contain `ok:true` and `protocol:1`. Except the catalogue, they contain `slot` and numeric `type`. Paginated responses contain `start` and integer/null `next`; starts need not be aligned. Follow `next` as the next start argument, retaining all other arguments. Different requests are different snapshots: edits between pages can change data.

- **Catalogue:** `instruments:[{slot,type,name}]`. Scans from `slot-start` to the first occupied slot and returns it without truncation. `next` is the following slot or null after slot 63; a final empty page is possible when the remaining slots are empty. Names are the native ANSI bytes decoded using Windows `CP_ACP`, matching the editor's CString conversion, then JSON-escaped into ASCII (including UTF-16 surrogate pairs). Maximum native name length is 127 bytes. Invalid encoding/unterminated names fail with `snapshot_failed`, not silent truncation. A complete maximally escaped name is bounded to 762 bytes plus envelope, well below the 2048-byte reply limit.
- **Macro:** `sequence_type`, `enabled` (boolean), `index` (shared sequence index, or null for instrument-local FDS), `present` (whether storage exists), `count`, `loop`, `release`, `setting`, `items:[signed integer,...]`. Sequence types: 0=volume, 1=arpeggio, 2=pitch, 3=high pitch, 4=duty/noise/wave; FDS supports only 0–2 and reports native enabled state (always true). Disabled macros still expose their referenced sequence, including shared data. Missing storage reports `present:false,count:0,setting:0,loop:4294967295,release:4294967295`, without creating a sequence. Empty sequences accept **only start 0**, with empty items and null next. Existing empty storage remains distinguishable via `present:true`; settings/loop/release remain raw. Native unset loop/release is unsigned 4294967295; do not reinterpret it as an item index. Maximum count is 252.
- **DPCM:** `count:96`, `keys:[{key,sample_index,sample_slot,pitch,loop,loop_offset,delta}]`. Key 0 is octave 0/C; key 95 is octave 7/B (key = octave × 12 + note). `sample_index` is the raw native assignment byte: 0 means unassigned, 1–64 reference slots 0–63. `sample_slot` is null for 0, otherwise exactly `sample_index-1`, not evidence the referenced sample is loaded. Pitch is the complete stored byte including loop flags; `loop` is the native boolean. Loop offset and delta are raw unsigned bytes, including delta 255 (unset). No sample names, audio bytes, sample export or playback are accessed.
- **Patch:** `patch` is the VRC7 patch number and `registers` are all eight stored custom register bytes, even when a preset patch is selected. These are not synthesized preset registers or audio.
- **Wave:** `wave`, `wave_size`, `wave_count`, `items:[integer,...]`. FDS has one 64-entry waveform, wave index 0. N163 adds `wave_position`; its actual size (up to 240) and count (up to 64) determine bounds, never FDS constants. Each page stays within a single wave.
- **Modulation:** `enabled`, `speed`, `depth`, `delay`, `count:32`, `items:[integer,...]` expose the FDS settings and raw modulation table.

Invalid slots/sequence types/wave indices/page starts return `out_of_range`; empty slots return `missing_instrument`; a valid instrument of an unsupported command type returns `inapplicable`. Validation occurs before item/table/name payload reads. `busy` also covers failure to immediately acquire the internal instrument critical section (using the Windows try primitive, not MFC's timeout-ignoring critical-section Lock). Sequence collection reads explicitly use existing const overloads, which never allocate missing sequence storage. No editing/export getter semantics changed.

The Python probe accepts these positional commands and the MCP adapter exposes their typed equivalents, with tighter absolute public bounds documented in the [MCP guide](mcp-access.md#inspect-music-and-instruments). Native wire syntax still permits 0–65535 before document validation. Ping/status and `--port`/default behavior remain unchanged. Song names/comments/paths stay excluded; only instrument names are authorized.

## Safety and implementation

- IPv4 `127.0.0.1` only: no wildcard or remote listener. Localhost TCP still uses a port, but does not require Internet.
- Mandatory token checked before reading document state. Other local processes can connect; processes with access to your user environment can obtain the token. This is not isolation from a compromised local account or encryption for remote use.
- One active connection, bounded input/output, nonblocking socket calls. Each 50 ms UI tick attempts at most one accept, receive and send. A slow client can occupy the slot until its deadline, but cannot make a blocking network call on the UI thread.
- The snapshot executes on the UI thread and uses a nonblocking document lock. No agent/model work, worker threads, saving, importing, or arbitrary command execution happens here. Only the separately opted-in native `set_pitch` can edit a cell, under the same lock; read-only operations remain nonmutating.
- Frame teardown kills the timer and closes sockets; application exit repeats cleanup safely. CLI export/help paths do not start the bridge.

The transport is isolated from MFC and can be tested on Linux using the same production C++ implementation. Its POSIX branch is a test/transport portability path; it does not make the tracker itself a Linux application.

## Verification

```sh
python3 -m unittest discover -s tests -p 'test_local_agent_bridge.py' -v
python3 -m unittest discover -s tests -p 'test_musical_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_instrument_inspection.py' -v
```

Requires Python 3 and `g++` with C++17. Tests build a temporary host and exercise the public TCP protocol and Python probe. Musical tests use a synthetic document with production parsing, bounds checking and JSON serialization, including rejection read counters and maximum-byte note values. Instrument tests likewise use a synthetic provider, covering sparse/highest slots, all six types, escaped/non-ASCII names, sequence metadata and empty/disabled/shared references, DPCM endpoints, VRC7 registers, FDS tables, N163 non-FDS sizes, final pages, errors and the JSON byte limit. Rejection counters count item/name payload reads, not bounds metadata. Synthetic allocation counters are not proof of the real MFC storage path or native encoding/locking: those paths require native validation. These tests do **not** prove MFC compilation, actual document snapshots, audio behavior, or Winsock/Wine compatibility. The existing read-inspection helpers are header-only. The new native pitch helper and dedicated MFC Action have their own compilation units and project wiring; see the [pitch verification limits](mcp-pitch-editing.md#verification-evidence-and-limits).

Before treating the host integration as verified, build the modified Windows executable and check: normal launch with no bridge variables; invalid configuration; ping/status while editing, opening and closing modules; editor responsiveness with an incomplete request; and normal application exit with a pending connection. Compare status fields with the visible editor and confirm that modified state/undo history are unchanged. Existing CLI export must still work with bridge variables set and must not create a listener.

Next: connect your chosen agent through the [MCP adapter](mcp-access.md). The [separate pitch tools](mcp-pitch-editing.md) require native startup opt-in for writing; context is a nonreserving snapshot and document identity is not a global revision (ABA changes are not detected). Whole-pattern editing, creating instruments, and an embedded prompt panel remain outside this bridge.
