#!/usr/bin/env python3
"""Dn-FamiTracker MCP server over stdio: inspection plus opt-in single-cell/pitch edits.

Use --config PATH, or DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in its environment.
Start the bridge-enabled tracker yourself or, read-only, with dnft_open; this
adapter opens no listening port.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, with_config
from typing_extensions import NotRequired, TypedDict

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, ToolAnnotations

from dnft_bridge_config import ConfigError, bridge_environment, load_config
from dnft_mcp_inspection import TOOL_OPERATIONS, arguments as validate_arguments, clean_reply
import dnft_mcp_pitch as pitch
import dnft_mcp_cell as cell
import dnft_mcp_matrix as matrix
import dnft_mcp_frame as frame
import dnft_mcp_insertion as insertion
import dnft_mcp_batch as batch
import dnft_mcp_frame_batch as frame_batch
import dnft_mcp_render as render
import dnft_media as media
import dnft_open as opener
if os.name != 'nt':
    import dnft_oscilloscope as oscilloscope
    import dnft_audio_analysis as analysis

CONFIG = None
PROBE = Path(__file__).resolve().with_name("agent_bridge_probe.py")
UNAVAILABLE = "Tracker bridge unavailable or returned an invalid reply."
ERRORS = {
    "unauthorized": "Tracker bridge rejected the session credential.",
    "busy": "Tracker document is busy; try again after the editor is ready.",
    "snapshot_failed": "Tracker could not provide a document snapshot.",
    "not_loaded": "No tracker module is loaded.",
    "out_of_range": "Inspection index is out of range.",
    "missing_instrument": "Tracker instrument slot is empty.",
    "inapplicable": "Inspection is not applicable to this instrument type.",
}
class ReadOnlyMCPServer(MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        # The SDK otherwise ignores extra arguments on zero-parameter functions.
        if name in ("dnft_ping", "dnft_status", "dnft_render_status") and arguments:
            raise ToolError("This read-only tool accepts no arguments.")
        if name == 'dnft_open' and (set(arguments) - {'module'}
                                    or type(arguments.get('module')) not in (str, type(None))):
            raise ToolError('dnft_open accepts only an optional module path; nothing opened.')
        if name in TOOL_OPERATIONS:
            try:
                validate_arguments(TOOL_OPERATIONS[name], arguments)
            except ValueError:
                raise ToolError("Invalid inspection arguments; use the tool's bounded integer parameters.") from None
        if name in pitch.TOOL_OPERATIONS:
            try:
                pitch.arguments(pitch.TOOL_OPERATIONS[name], arguments)
            except ValueError:
                raise ToolError(pitch.INVALID) from None
        if name == 'dnft_insert_frame':
            try:
                insertion.arguments('insert_frame', arguments)
            except ValueError:
                raise ToolError(insertion.INVALID) from None
        if name == 'dnft_set_frame_pattern':
            try:
                frame.arguments('set_frame_pattern', arguments)
            except ValueError:
                raise ToolError(frame.INVALID) from None
        if name == 'dnft_frame_matrix':
            try:
                matrix.arguments(arguments)
            except ValueError:
                raise ToolError(matrix.INVALID) from None
        if name == 'dnft_set_cell':
            try:
                cell.arguments('set_cell', arguments)
            except (ValueError, KeyError, TypeError, OverflowError):
                raise ToolError(cell.INVALID) from None
        if name == 'dnft_set_cells':
            try:
                batch.arguments('set_cells', arguments)
            except (ValueError, KeyError, TypeError, OverflowError):
                raise ToolError(batch.INVALID) from None
        if name in ('dnft_render_wav', 'dnft_render_status'):
            try:
                # Defaults are filled the way the tool signature does before strict checks.
                render.arguments('render_wav', {'mode': 'loops', 'amount': 1, **arguments}) \
                    if name == 'dnft_render_wav' else render.arguments('render_status', arguments)
            except (ValueError, KeyError, TypeError):
                raise ToolError(render.INVALID) from None
        if name in ('dnft_frame_context', 'dnft_edit_frames'):
            try:
                frame_batch.arguments('frame_context' if name == 'dnft_frame_context' else 'edit_frames', arguments)
            except (ValueError, KeyError, TypeError, OverflowError):
                raise ToolError(frame_batch.INVALID) from None
        return await super().call_tool(name, arguments, context)


server = ReadOnlyMCPServer("Dn-FamiTracker", instructions=cell.CHANNEL_GUIDE, log_level="ERROR")
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)
# A console window would flash on every call when the agent has none.
NO_WINDOW = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}


def media_tool(annotations):
    """Register audio tools only where they work: they depend on the Linux setup."""
    return (lambda function: function) if os.name == 'nt' else server.tool(annotations=annotations)


def query_bridge(command: str, **parameters: Any) -> dict[str, object]:
    """Use the existing bounded probe; never expose raw diagnostics or extra fields."""
    if command in ('frame_context', 'edit_frames'):
        return query_frame_batch(command, parameters)
    positional = []
    is_pitch = command in pitch.TOOL_OPERATIONS.values()
    is_batch = command == 'set_cells'
    is_cell = command == 'set_cell'
    is_matrix = command == 'frame_matrix'
    is_frame = command == 'set_frame_pattern'
    is_insertion = command == 'insert_frame'
    is_write = command in ('set_pitch', 'set_cell', 'set_frame_pattern', 'insert_frame', 'set_cells')
    boundary = batch if is_batch else insertion if is_insertion else frame if is_frame else cell if is_cell else pitch
    unavailable = boundary.UNKNOWN if is_write else UNAVAILABLE
    not_sent = ('Cell batch not sent. ' if is_batch else 'Frame insertion not sent. ' if is_insertion else
                'Frame pattern assignment not sent. ' if is_frame else
                'Cell edit not sent. ' if is_cell else 'Pitch edit not sent. ') if is_write else ''
    body = None
    if is_batch:
        try:
            body = batch.arguments(command, parameters)
            wire_parameters = batch.positional(command, body)
        except (ValueError, KeyError, TypeError, OverflowError):
            raise ToolError(batch.INVALID) from None
    elif is_insertion:
        try:
            positional = [str(value) for value in insertion.arguments(command, parameters)]
        except ValueError:
            raise ToolError(insertion.INVALID) from None
    elif is_frame:
        try:
            positional = [str(value) for value in frame.arguments(command, parameters)]
        except ValueError:
            raise ToolError(frame.INVALID) from None
    elif is_matrix:
        try:
            positional = [str(value) for value in matrix.arguments(parameters)]
        except ValueError:
            raise ToolError(matrix.INVALID) from None
    elif is_cell:
        try:
            positional = [str(value) for value in cell.arguments(command, parameters)]
            wire_parameters = cell.positional(command, positional)
        except (ValueError, KeyError, TypeError, OverflowError):
            raise ToolError(cell.INVALID) from None
    elif is_pitch:
        try:
            positional = [str(value) for value in pitch.arguments(command, parameters)]
        except ValueError:
            raise ToolError(pitch.INVALID) from None
    elif command in TOOL_OPERATIONS.values():
        try:
            positional = [str(value) for value in validate_arguments(command, parameters)]
        except ValueError:
            raise ToolError("Invalid inspection arguments; use the tool's bounded integer parameters.") from None
    elif command not in ("ping", "status") or parameters:
        raise ToolError("Unsupported read-only operation.")
    env = None
    if CONFIG is not None:
        try:
            env = bridge_environment(load_config(CONFIG), os.environ)
        except ConfigError as error:
            raise ToolError(not_sent + str(error)) from None
    try:
        result = subprocess.run([sys.executable, str(PROBE), command, *positional],
                                capture_output=True, text=True, timeout=4, check=False, env=env, **NO_WINDOW,
                                **({'input': body} if is_batch else {}))
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise ToolError(unavailable) from None
    if result.returncode == 2:
        raise ToolError(not_sent +
                        "Set a valid DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in the MCP server environment.")
    try:
        if is_batch and (len(result.stdout) > batch.LIMIT or '\r' in result.stdout or
                         not result.stdout.endswith('\n') or result.stdout.count('\n') != 1):
            raise ValueError('invalid batch framing')
        data = (matrix.decode_reply(result.stdout) if is_matrix else
                pitch.decode_reply(result.stdout) if is_write else json.loads(result.stdout))
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ToolError(unavailable) from None
    if not isinstance(data, dict):
        raise ToolError(unavailable)
    if is_write and (result.returncode != 0 or data.get('ok') is not True):
        raise ToolError(boundary.rejection(data))
    if result.returncode != 0 or data.get("ok") is not True:
        code = data.get("error")
        if is_matrix:
            if data.keys() != {'ok', 'error'} or data.get('ok') is not False or type(code) is not str:
                raise ToolError(UNAVAILABLE)
            if code == 'unknown_command':
                raise ToolError(matrix.UPDATED)
        raise ToolError(ERRORS.get(code, UNAVAILABLE) if isinstance(code, str) else UNAVAILABLE)
    if is_batch:
        try:
            return batch.clean_reply(command, wire_parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(unavailable) from None
    if is_insertion:
        try:
            return insertion.clean_reply(command, parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(unavailable) from None
    if is_frame:
        try:
            return frame.clean_reply(command, parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(unavailable) from None
    if is_matrix:
        try:
            return matrix.result(parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(UNAVAILABLE) from None
    if is_cell:
        try:
            return cell.clean_reply(command, wire_parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(unavailable) from None
    if is_pitch:
        try:
            return pitch.clean_reply(command, parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(unavailable) from None
    if command in TOOL_OPERATIONS.values():
        try:
            return clean_reply(command, parameters, data)
        except (ValueError, TypeError, RecursionError):
            raise ToolError(UNAVAILABLE) from None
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


def query_frame_batch(command, parameters):
    """One probe invocation, no implicit reads and no recovery writes."""
    writing = command == 'edit_frames'
    unavailable = frame_batch.UNKNOWN if writing else UNAVAILABLE
    try:
        validated = frame_batch.arguments(command, parameters)
    except (ValueError, KeyError, TypeError, OverflowError):
        raise ToolError(frame_batch.INVALID) from None
    env = None
    if CONFIG is not None:
        try:
            env = bridge_environment(load_config(CONFIG), os.environ)
        except ConfigError as error:
            raise ToolError(('Frame batch not sent. ' if writing else '') + str(error)) from None
    try:
        result = subprocess.run([sys.executable, str(PROBE), command,
                                 *([] if writing else map(str, validated))],
                                capture_output=True, text=True, timeout=4, check=False, env=env, **NO_WINDOW,
                                **({'input': validated} if writing else {}))
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise ToolError(unavailable) from None
    if result.returncode == 2:
        raise ToolError(('Frame batch not sent. ' if writing else '') +
                        'Set a valid DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in the MCP server environment.')
    try:
        raw = result.stdout
        if len(raw.encode('ascii')) > frame_batch.LIMIT or '\r' in raw or not raw.endswith('\n') or raw.count('\n') != 1:
            raise ValueError('framing')
        data = pitch.decode_reply(raw)
        if type(data) is not dict:
            raise ValueError('root object')
        if result.returncode != 0 or data.get('ok') is not True:
            if writing:
                raise ToolError(frame_batch.rejection(data))
            if data.keys() != {'ok','error'} or data['ok'] is not False or type(data['error']) is not str:
                raise ValueError('error envelope')
            if data['error'] == 'unknown_command':
                raise ToolError('Frame context requires an updated tracker; no legacy fallback.')
            raise ToolError(ERRORS.get(data['error'], UNAVAILABLE))
        return frame_batch.clean_reply(command, parameters, data)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise ToolError(unavailable) from None


def query_render(command, parameters):
    """One probe invocation; native renders asynchronously and replies at once."""
    try:
        positional = [str(value) for value in render.arguments(command, parameters)]
    except (ValueError, KeyError, TypeError):
        raise ToolError(render.INVALID) from None
    env = None
    if CONFIG is not None:
        try:
            env = bridge_environment(load_config(CONFIG), os.environ)
        except ConfigError as error:
            raise ToolError(str(error)) from None
    try:
        result = subprocess.run([sys.executable, str(PROBE), command, *positional],
                                capture_output=True, text=True, timeout=4, check=False, env=env, **NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise ToolError(render.UNKNOWN if command == 'render_wav' else UNAVAILABLE) from None
    if result.returncode == 2:
        raise ToolError('Set a valid DNFT_BRIDGE_PORT and DNFT_BRIDGE_TOKEN in the MCP server environment.')
    try:
        data = pitch.decode_reply(result.stdout)
        if type(data) is not dict:
            raise ValueError('root object')
        if result.returncode != 0 or data.get('ok') is not True:
            raise ToolError(render.rejection(data))
        clean = render.clean_reply(command, parameters, data)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise ToolError(render.UNKNOWN if command == 'render_wav' else UNAVAILABLE) from None
    if clean['job'] is not None:
        try:
            clean['wav_dir'] = str(media.job_dir(clean['job']) / 'wav')
        except ValueError:
            pass
    return clean


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True,
                                       idempotent_hint=False, open_world_hint=False))
def dnft_insert_frame(track: Annotated[int, Field(ge=0, le=63)],
                      frame: Annotated[int, Field(ge=0, le=255)],
                      document_id: Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')],
                      expected_frame_count: Annotated[int, Field(ge=1, le=256)],
                      expected_patterns: Annotated[list[Annotated[int, Field(ge=0, le=255)]],
                                                   Field(min_length=1, max_length=28)]) -> dict[str, object]:
    """Insert AFTER an existing anchor with one fresh empty pattern per active channel.

    Read document_id, frame_count and ALL anchor channel patterns from a separate
    matrix snapshot (one row suffices). Startup write permission and exact
    identity/count/full-vector guards are mandatory. Lowest unused+empty slot in
    current pattern length per channel; reject ALL if any is missing, never
    fallback00. A genuinely free/empty00 is legal; hidden rows stay untouched.
    Capacity256 rejects. No copying, erasing or allocating note storage.
    Native undo restores prior order/bookmarks; redo uses saved slots, independent
    of selection, never merges. Other available columns follow native zero-row
    initialization. No implicit reads, batch, clone, retry or legacy fallback.
    Unknown outcome: re-read order/inspect native history, never retry automatically.
    Requires a future updated tracker build; application compilation is deferred.
    """
    return query_bridge('insert_frame', track=track, frame=frame, document_id=document_id,
                        expected_frame_count=expected_frame_count, expected_patterns=expected_patterns)


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True,
                                       idempotent_hint=False, open_world_hint=False))
def dnft_set_frame_pattern(track: Annotated[int, Field(ge=0, le=63)],
                           frame: Annotated[int, Field(ge=0, le=255)],
                           channel: Annotated[int, Field(ge=0, le=27)],
                           document_id: Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')],
                           expected_pattern: Annotated[int, Field(ge=0, le=255)],
                           pattern: Annotated[int, Field(ge=0, le=255)]) -> dict[str, object]:
    """Assign one frame/channel reference; no note copying, deletion or allocation.

    Use matrix metadata for document_id and expected_pattern. All pattern slots
    0..255 are valid, including empty/unallocated ones, scoped by track+channel.
    Requires native startup editing opt-in and matching document/reference even
    for a no-op; no-op preserves redo and modified state. Effective changes have
    one non-merging native undo action, independent of selection. Inspect a
    separate matrix afterward. No retry, force, batch or implicit read. Unknown
    outcome: re-read reference/inspect history, never automatically retry.
    Requires a future updated tracker build; application compilation is deferred.
    """
    return query_bridge('set_frame_pattern', track=track, frame=frame, channel=channel,
                        document_id=document_id, expected_pattern=expected_pattern, pattern=pattern)


@server.tool(annotations=READ_ONLY)
def dnft_frame_matrix(track: Annotated[int, Field(ge=0, le=63)],
                      frame: Annotated[int, Field(ge=0, le=255)],
                      row_start: Annotated[int, Field(ge=0, le=255)] = 0,
                      row_end: Annotated[int, Field(ge=0, le=255)] | None = None,
                      channels: Annotated[list[Annotated[int, Field(ge=0, le=27)]],
                                          Field(min_length=1, max_length=28)] | None = None,
                      format: Literal['matrix', 'raw'] = 'matrix') -> dict[str, object]:
    """Read one row-aligned frame page (max 512 cells), one native request, no writes.

    Zero-based inclusive rows: omit both endpoints for whole frame; supply only
    row_end for beginning-to-endpoint; supply only row_start for start-to-end;
    supply both for a range.
    row_end null means last; channels omitted/null means all, otherwise nonempty
    unique indices sorted ascending. No clamping or coercion. Matrix default
    retains hidden effects and uses full-cell escapes for otherwise lossy bytes;
    raw returns encoding/data instead. Follow next_row explicitly: no aggregation,
    catalogs, fallback or retries. Pages independently captured, document_id is
    not a revision or write reservation. Requires updated tracker (build deferred).
    """
    return query_bridge('frame_matrix', track=track, frame=frame, row_start=row_start,
                        row_end=row_end, channels=channels, format=format)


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


Slot = Annotated[int, Field(ge=0, le=63)]
Channel = Annotated[int, Field(ge=0, le=27)]
ByteIndex = Annotated[int, Field(ge=0, le=255)]
MacroStart = Annotated[int, Field(ge=0, le=251)]
WaveStart = Annotated[int, Field(ge=0, le=239)]
Key = Annotated[int, Field(ge=0, le=95)]
ModStart = Annotated[int, Field(ge=0, le=31)]
SequenceType = Annotated[int, Field(ge=0, le=4)]


@server.tool(annotations=READ_ONLY)
def dnft_track_context(track: Slot, channel_start: Channel) -> dict[str, object]:
    """Read explicit track context and four channel identities. Zero-based; next is channel_start."""
    return query_bridge('context', track=track, channel_start=channel_start)


@server.tool(annotations=READ_ONLY)
def dnft_frame_order(track: Slot, channel: Channel, frame_start: ByteIndex) -> dict[str, object]:
    """Read 16 frame-order pattern numbers. Zero-based; next is frame_start."""
    return query_bridge('order', track=track, channel=channel, frame_start=frame_start)


@server.tool(annotations=READ_ONLY)
def dnft_pattern_rows(track: Slot, channel: Channel, pattern: ByteIndex, row_start: ByteIndex) -> dict[str, object]:
    """Read four raw rows and all four effects, including hidden slots. Zero-based; next is row_start. No pitch normalization."""
    return query_bridge('notes', track=track, channel=channel, pattern=pattern, row_start=row_start)


@server.tool(annotations=READ_ONLY)
def dnft_instruments(slot_start: Slot) -> dict[str, object]:
    """Scan slots 0–63 for one occupied instrument with its complete native name. Next is slot_start."""
    return query_bridge('instruments', slot_start=slot_start)


@server.tool(annotations=READ_ONLY)
def dnft_macro(slot: Slot, sequence_type: SequenceType, item_start: MacroStart) -> dict[str, object]:
    """Read 16 signed macro items and raw metadata; sequence_type 0–4 (FDS 0–2). Next is item_start; unset loop/release is 4294967295."""
    return query_bridge('macro', slot=slot, sequence_type=sequence_type, item_start=item_start)


@server.tool(annotations=READ_ONLY)
def dnft_dpcm_map(slot: Slot, key_start: Key) -> dict[str, object]:
    """Read eight 2A03 key assignments, not sample audio. Keys 0–95; next is key_start. Raw sample_index 0 is unassigned."""
    return query_bridge('dpcm', slot=slot, key_start=key_start)


@server.tool(annotations=READ_ONLY)
def dnft_vrc7_patch(slot: Slot) -> dict[str, object]:
    """Read VRC7 patch number and eight stored custom registers, even for presets. Slots 0–63; no pagination."""
    return query_bridge('patch', slot=slot)


@server.tool(annotations=READ_ONLY)
def dnft_wave(slot: Slot, wave_index: Slot, item_start: WaveStart) -> dict[str, object]:
    """Read 16 raw FDS/N163 waveform entries. FDS wave_index is 0; N163 uses actual wave_count/size. Next is item_start."""
    return query_bridge('wave', slot=slot, wave_index=wave_index, item_start=item_start)


@server.tool(annotations=READ_ONLY)
def dnft_fds_modulation(slot: Slot, item_start: ModStart) -> dict[str, object]:
    """Read 16 of 32 raw FDS modulation entries and settings. Next is item_start; never plays audio."""
    return query_bridge('modulation', slot=slot, item_start=item_start)


DocumentID = Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')]
ExpectedCell = Annotated[str, Field(pattern=r'^[0-9a-f]{24}$')]
Note = Annotated[int, Field(ge=1, le=12)]
Octave = Annotated[int, Field(ge=0, le=7)]
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                        idempotent_hint=False, open_world_hint=False)


@server.tool(annotations=READ_ONLY)
def dnft_edit_context(track: Slot, channel: Channel, pattern: ByteIndex, row: ByteIndex) -> dict[str, object]:
    """Read explicit cell, opaque expected_cell, document identity, all frame references and native write capability.

    Snapshot only, not a reservation. Does not select, allocate or modify a cell.
    """
    return query_bridge('edit_context', track=track, channel=channel, pattern=pattern, row=row)


@server.tool(annotations=WRITE)
def dnft_set_pitch(track: Slot, channel: Channel, pattern: ByteIndex, row: ByteIndex,
                   document_id: DocumentID, expected_cell: ExpectedCell, note: Note, octave: Octave) -> dict[str, object]:
    """Change one existing tonal pitch with native startup opt-in and full-cell conflict check.

    Preserve instrument, volume and all effects; affects all shared frame references.
    Reversible in finite native Ctrl+Z history. No automatic preview or retry.
    Unknown outcome: re-read/inspect native history, never automatically retry.
    """
    return query_bridge('set_pitch', track=track, channel=channel, pattern=pattern, row=row,
                        document_id=document_id, expected_cell=expected_cell, note=note, octave=octave)


@with_config(ConfigDict(extra='forbid', strict=True))
class CellNote(TypedDict):
    note: Annotated[int, Field(ge=0, le=15)]
    octave: Octave


@with_config(ConfigDict(extra='forbid', strict=True))
class CellEffect(TypedDict):
    slot: Annotated[int, Field(ge=0, le=3)]
    id: NotRequired[Annotated[int, Field(ge=0, le=cell.EF_COUNT-1)]]
    param: NotRequired[Annotated[int, Field(ge=0, le=255)]]


@with_config(ConfigDict(extra='forbid', strict=True, json_schema_extra={'minProperties': 1}))
class CellChanges(TypedDict):
    note: NotRequired[CellNote]
    noise: NotRequired[Annotated[int, Field(ge=0, le=15)]]
    instrument: NotRequired[Annotated[int, Field(ge=0, le=64)]]
    volume: NotRequired[Annotated[int, Field(ge=0, le=16)]]
    effects: NotRequired[Annotated[list[CellEffect], Field(min_length=1, max_length=4)]]


CELL_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True,
                             idempotent_hint=False, open_world_hint=False)


def cell_tool(function):
    """Publish the shared Noise/Triangle guide in a cell-writing tool description."""
    function.__doc__ = function.__doc__.rstrip() + '\n    ' + cell.CELL_GUIDE + '\n    '
    return server.tool(annotations=CELL_WRITE)(function)


@cell_tool
def dnft_set_cell(track: Slot, channel: Channel, pattern: ByteIndex, row: ByteIndex,
                  document_id: DocumentID, expected_cell: ExpectedCell, changes: CellChanges) -> dict[str, object]:
    """Edit only one addressed cell; omitted fields and hidden effects are preserved.

    Requires native startup write opt-in, explicit identity and complete before-cell.
    Affects shared frame references; one native undo action per effective change.
    changes: atomic note {note,octave} or noise 0..15, instrument 0..64 (64 clears), volume 0..16
    (16 clears), effects [{slot:0..3,id?:0..44,param?:0..255}] with unique slots.
    Notes: 0/0 empty, 13/0 release, 14/0 halt, 15/0..3 echo; 1..12/0..7 pitched.
    Native validates noise/DPCM, occupied instruments and merged effect compatibility.
    Noise and Triangle value rules are listed at the end.
    Null, coercion, empty entries and extra fields rejected locally.
    No side effects outside this cell. No preview, force or automatic retry.
    Unknown outcome: re-read and inspect native history, never automatically retry.
    """
    return query_bridge('set_cell', track=track, channel=channel, pattern=pattern, row=row,
                        document_id=document_id, expected_cell=expected_cell, changes=changes)


@with_config(ConfigDict(extra='forbid', strict=True))
class BatchCell(TypedDict):
    channel: Channel
    pattern: ByteIndex
    row: ByteIndex
    expected_cell: ExpectedCell
    changes: CellChanges


@cell_tool
def dnft_set_cells(track: Slot, document_id: DocumentID,
                   cells: Annotated[list[BatchCell], Field(min_length=1, max_length=512)]) -> dict[str, object]:
    """Edit 1..512 unique physical cells in one native transaction and one Undo.

    Explicit expected full cells and strict CellChanges, one track/document; no
    implicit reads. Shared pattern references all observe the same edited cell.
    Validate all before applying any; no-op entries remain in request-order results.
    Startup permission required even for all-no-op (preserves history/redo/modified).
    Unknown outcome: re-read cells and inspect history; never automatically retry.
    Requires an updated tracker, no loop/fallback. Windows runtime proof deferred.
    """
    return query_bridge('set_cells', track=track, document_id=document_id, cells=cells)


@with_config(ConfigDict(extra='forbid', strict=True))
class SetReference(TypedDict):
    op: Literal['set_reference']
    frame: ByteIndex
    channel: Channel
    pattern: ByteIndex


@with_config(ConfigDict(extra='forbid', strict=True))
class InsertAfter(TypedDict):
    op: Literal['insert_after']
    frame: ByteIndex


@with_config(ConfigDict(extra='forbid', strict=True))
class DeleteFrame(TypedDict):
    op: Literal['delete']
    frame: ByteIndex


# Functional TypedDict preserves the public Python-keyword field "from".
MoveFrame = with_config(ConfigDict(extra='forbid', strict=True))(
    TypedDict('MoveFrame', {'op': Literal['move'], 'from': ByteIndex, 'to': ByteIndex}))


@with_config(ConfigDict(extra='forbid', strict=True))
class ReorderFrames(TypedDict):
    op: Literal['reorder']
    order: Annotated[list[ByteIndex], Field(min_length=1, max_length=256)]


FrameOperation = Annotated[SetReference | InsertAfter | DeleteFrame | MoveFrame | ReorderFrames,
                           Field(discriminator='op')]


@server.tool(annotations=READ_ONLY)
def dnft_frame_context(track: Slot) -> dict[str, object]:
    """Read complete structural context, physical table, empty-pattern bitmaps and lossless bookmarks.

    Explicit track; no notes or implicit paging. Snapshot is not a reservation.
    Raw order plus decoded patterns; startup write capability is informational.
    Requires updated tracker; no fallback or retry. Application runtime proof deferred.
    """
    return query_bridge('frame_context', track=track)


@server.tool(annotations=CELL_WRITE)
def dnft_edit_frames(track: Slot, document_id: DocumentID,
                     expected_order: Annotated[list[Annotated[list[ByteIndex], Field(min_length=1, max_length=28)]],
                                               Field(min_length=1, max_length=256)],
                     operations: Annotated[list[FrameOperation], Field(min_length=1, max_length=256)]) -> dict[str, object]:
    """Apply 1..256 sequential structural operations atomically with one native Undo.

    Supply complete active-channel before-order from explicit frame context.
    set_reference changes one reference; insert_after chooses lowest unused empty
    pattern per active channel without touching notes; delete removes one frame;
    move uses FINAL destination index; reorder is a complete current-index bijection.
    All intermediate counts 1..256. Strict exact tagged objects; no coercion.
    Startup permission and full before guard required even for no-op. Preserves
    hidden physical columns/bookmarks. SDK independently verifies full native reply.
    No implicit reads, cloning, scalar fallback or resend. Unknown outcome: re-read
    context and inspect native history, never retry automatically. Updated tracker required.
    """
    return query_bridge('edit_frames', track=track, document_id=document_id,
                        expected_order=expected_order, operations=operations)


@media_tool(ToolAnnotations(read_only_hint=False, destructive_hint=False,
                            idempotent_hint=False, open_world_hint=False))
def dnft_render_wav(track: Annotated[int, Field(ge=0, le=63)],
                    document_id: Annotated[str, Field(pattern=r'^[0-9a-f]{32}$')],
                    job: Annotated[str, Field(pattern=r'^[a-z0-9][a-z0-9-]{0,47}$')],
                    mode: Literal['loops', 'seconds'] = 'loops',
                    amount: Annotated[int, Field(ge=1, le=600)] = 1) -> dict[str, object]:
    """Render the open module to WAV in the background: master.wav plus one file per channel.

    Starts and returns at once; poll dnft_render_status until state is done or
    failed. Files go to <media root>/<job>/wav/ as master.wav and "NN - Channel.wav"
    (NN = zero-based channel index); an earlier render of the same job is
    replaced. Then call dnft_oscilloscope_start / dnft_audio_analysis_start with
    the same job. mode loops renders the song `amount` times (1..16); mode
    seconds renders `amount` seconds (1..600). Explicit track; the selected track
    is not changed. document_id comes from dnft_frame_context, dnft_frame_matrix
    or dnft_edit_context. Rejected (busy) while the tracker plays or a dialog is
    open; it never stops playback. The song is not modified and the user's mutes
    are restored afterwards; the editor ignores input while it renders and
    document edits reply busy. Needs the launcher's media folder and an
    updated tracker build (native runtime proof pending).
    """
    return query_render('render_wav', dict(track=track, mode=mode, amount=amount, document_id=document_id, job=job))


@media_tool(READ_ONLY)
def dnft_render_status() -> dict[str, object]:
    """Read the background WAV render: state idle|rendering|done|failed, job, file_index/file_count, current file, error.

    Poll every second or so while rendering. When done, the WAVs are in wav_dir;
    continue with dnft_oscilloscope_start or dnft_audio_analysis_start using the
    same job. error is io_failed (file could not be written) or cancelled (the
    module was closed or replaced).
    """
    return query_render('render_status', {})


@server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False,
                                       idempotent_hint=False, open_world_hint=False))
def dnft_open(module: str | None = None) -> dict[str, object]:
    """Open the tracker on the user's desktop, always read-only; one instance at most.

    Use it when dnft_ping reports the bridge unavailable. module is an optional
    .dnm, .0cc or .ftm path relative to the authorized modules folder; without it
    the tracker opens an empty module. Returns at once: state starting (poll
    dnft_ping, then dnft_status, for up to about 30 seconds) or already_running
    (nothing was opened or loaded; the user may have opened it without the bridge).
    Song edits stay disabled: only the user can open the tracker with editing
    enabled. Never closes the tracker or replaces the module already open.
    """
    try:
        if CONFIG is not None:
            config = load_config(CONFIG)
        else:
            config = {'port': int(os.environ['DNFT_BRIDGE_PORT']), 'token': os.environ['DNFT_BRIDGE_TOKEN']}
    except ConfigError as error:
        raise ToolError(f'{error} (nothing opened)') from None
    except (KeyError, ValueError):
        raise ToolError('Bridge port or credential not configured; nothing opened.') from None
    try:
        return opener.start(config, module)
    except (ValueError, OSError, RuntimeError) as error:
        raise ToolError(f'Tracker not opened: {error}; nothing opened.') from None


# Media tools work on rendered WAVs under the fixed media root, never the live song.
JobID = Annotated[str, Field(pattern=r'^[a-z0-9][a-z0-9-]{0,47}$', description='Media job id (folder under the media root).')]
MEDIA_START = ToolAnnotations(read_only_hint=False, destructive_hint=False,
                              idempotent_hint=False, open_world_hint=False)


def media_call(function, *args, **kwargs):
    """Map module validation/lookup failures to concise tool errors without tracebacks."""
    try:
        return function(*args, **kwargs)
    except (ValueError, FileNotFoundError, RuntimeError, KeyError, TypeError) as exc:
        raise ToolError(f'{type(exc).__name__}: {exc}') from None


@media_tool(READ_ONLY)
def dnft_media_jobs() -> dict[str, object]:
    """List media jobs that hold rendered WAVs: job id, master present, channel labels.

    A job is a folder <media root>/<job>/wav/ with master.wav and "NN - Name.wav"
    channel files (the tracker's separate-channel WAV export naming).
    """
    def collect():
        base = media.root()
        jobs = []
        for folder in sorted(base.iterdir()) if base.is_dir() else []:
            try:
                inventory = media.wav_inventory(folder.name)
            except (ValueError, FileNotFoundError):
                continue
            jobs.append(dict(job=folder.name, master=inventory['master'] is not None,
                             channels=[media.channel_label(p) for p in inventory['channels']]))
        return {'media_root': str(base), 'jobs': jobs}
    return media_call(collect)


@media_tool(MEDIA_START)
def dnft_oscilloscope_start(job: JobID, options: dict[str, Any] | None = None) -> dict[str, object]:
    """Start a corrscope oscilloscope video render of a job's WAVs in the background.

    Returns immediately; poll dnft_oscilloscope_status. Writes only under the job's
    video/ folder. options (all optional, strict): name, width 320..3840, height
    240..2160, fps 30|60, layout {orientation v|h, ncols or nrows 1..8} (default
    adapts to channel count), line_width 0.5..6,
    amplification 'auto' (default, fills each cell) | number | [per channel], palette nes|mono or colors
    ['#rrggbb' per channel], labels [per channel], channels [zero-based subset],
    begin_time/end_time seconds, label_size 8..72, include_master_audio bool,
    background '#rrggbb' | {gradient: [c1, c2], direction: vertical|horizontal} |
    {image: file name inside <job>/assets/}. See docs/mcp-oscilloscope.md.
    Runs the bundled corrscope under Wine; expect roughly real time or slower.
    """
    return media_call(oscilloscope.start, job, options or {})


@media_tool(READ_ONLY)
def dnft_oscilloscope_status(job: JobID) -> dict[str, object]:
    """Read the oscilloscope task state; when done, the video path and size."""
    return media_call(oscilloscope.status, job)


@media_tool(MEDIA_START)
def dnft_audio_analysis_start(job: JobID, options: dict[str, Any] | None = None) -> dict[str, object]:
    """Start background signal analysis of a job's WAVs so an agent can "listen".

    This is signal analysis, not hearing: levels (peak/RMS dBFS), clipping,
    silence ranges, loudness over time and detected note events (tracker note
    names with start/end seconds and cents) per pitched channel; Noise, DPCM and
    the master mix get no pitch track. Triangle sounds one octave below its
    written note. Row time = 2.5 * speed / tempo seconds. Poll
    dnft_audio_analysis_status, page events with dnft_audio_analysis_report.
    options (strict): channels [zero-based], start/end seconds, bucket seconds
    0.1..5, min_event_ms 10..1000, max_events 1..2000, silence_db -90..-20.
    See docs/mcp-audio-analysis.md.
    """
    return media_call(analysis.start, job, options or {})


@media_tool(READ_ONLY)
def dnft_audio_analysis_status(job: JobID) -> dict[str, object]:
    """Read the analysis task state; when done, a short per-file summary."""
    return media_call(analysis.status, job)


@media_tool(READ_ONLY)
def dnft_audio_analysis_report(job: JobID, channel: int | Literal['master'] | None = None,
                               start: float | None = None, end: float | None = None,
                               max_events: Annotated[int, Field(ge=1, le=2000)] = 100) -> dict[str, object]:
    """Read a bounded slice of a finished analysis report; follow next_start to page."""
    return media_call(analysis.report, job, channel=channel, start=start, end=end, max_events=max_events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, help='private project JSON; read on each tool call')
    CONFIG = parser.parse_args().config
    server.run(transport="stdio")
