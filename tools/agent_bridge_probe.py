#!/usr/bin/env python3
"""Query the opt-in local Dn-FamiTracker bridge (not an MCP client)."""
import argparse
import json
import os
import re
import socket
import sys

from dnft_mcp_inspection import OPERATIONS, arguments
import dnft_mcp_pitch as pitch
import dnft_mcp_cell as cell
import dnft_mcp_matrix as matrix
import dnft_mcp_frame as frame
import dnft_mcp_insertion as insertion
import dnft_mcp_batch as batch
import dnft_mcp_frame_batch as frame_batch
import dnft_mcp_render as render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    grammar = '; '.join(command + ' ' + ' '.join(f'{key}[0-{maximum}]' for key, maximum in fields)
                        for command, fields in OPERATIONS.items())
    parser.epilog = ('Inspection positional arguments (zero-based): ' + grammar +
        '. Follow reply next; null ends paging. Read-only edit_context: track[0-63] channel[0-27] '
        'pattern[0-255] row[0-255]. Writing set_pitch: same address, document_id[32 lowercase hex], '
        'expected_cell[24 lowercase hex], note[1-12], octave[0-7]. Requires independent native startup '
        'opt-in; stale identity/full cell produces conflict. Writing set_cell: same address, '
        'document_id[32 lowercase hex], expected_cell[24 lowercase hex], mask[3 lowercase hex], '
        'patch[24 lowercase hex]. Nonzero 12-bit mask; bit0 selects first byte; note bits paired; '
        'unselected patch bytes zero. Never automatically retry a write; '
        'lost/invalid reply means outcome unknown: re-read and inspect native history. '
        'Read-only frame_matrix TRACK[0-63] FRAME[0-255] ROW_START[0-255] '
        'ROW_END[0-256] CHANNEL_MASK[7 lowercase hex]: inclusive rows, end 256 means '
        'last row, zero mask means all channels. No clamping, aggregation or legacy '
        'fallback; follow next_row explicitly. Only frame_matrix uses a 32768-byte '
        'reply budget; all old commands remain 2048 bytes. Requires updated tracker. '
        'Writing set_frame_pattern TRACK[0-63] FRAME[0-255] CHANNEL[0-27] '
        'DOCUMENT_ID[32 lowercase hex] EXPECTED_PATTERN[0-255] PATTERN[0-255]: '
        'assign one reference only, no note copying/allocation/deletion. Requires '
        'startup editing opt-in, exact identity/reference even for no-op, and updated tracker. '
        'One native undo action; no automatic retry after uncertain results. '
        'Writing insert_frame TRACK[0-63] AFTER_FRAME[0-255] DOCUMENT_ID[32 lowercase hex] '
        'EXPECTED_FRAME_COUNT[1-256] EXPECTED_PATTERNS[2-56 lowercase hex, two per active channel]: '
        'insert after an existing anchor, guard count/full anchor vector. Reject all if any '
        'channel lacks an unused empty pattern in current-length rows; no fallback00, note '
        'copying/clearing/allocation. Genuinely free00 allowed; hidden rows untouched. '
        'Count256 rejects frame_limit; no candidate rejects no_free_pattern. Saved-slot '
        'native undo/redo shifts/restores prior bookmarks. Same startup permission and '
        '256 request/2048 reply caps; no implicit queries/retries/batches/clones. '
        'Writing set_cells takes NO positional arguments: bounded ASCII stdin contains '
        'TRACK DOCUMENT_ID COUNT (CHANNEL PATTERN ROW BEFORE MASK PATCH)*COUNT, '
        '1..512 unique cells. No terminal newline. One transaction/Undo, no retry; '
        'batch-only request 65536/reply 131072 bytes including credential and LF. '
        'Read-only frame_context TRACK[0-63] returns complete structural state (no notes). '
        'Writing edit_frames takes NO positional arguments: bounded ASCII stdin contains '
        'TRACK DOCUMENT_ID BEFORE_FRAME_COUNT CHANNEL_COUNT BEFORE_ORDER_HEX OP_COUNT OPS... . '
        'Ops: S FRAME CHANNEL PATTERN; I FRAME; D FRAME; M FROM TO (final index); '
        'R COUNT INDEX... (complete bijection). 1..256 sequential ops and frames, complete '
        'active before-order guard. Lowest unused empty insertion slots; no note edits/cloning. '
        'edit_frames-only request 524288; edit_frames/frame_context replies 262144 including LF. '
        'One native Undo; startup opt-in required; no implicit reads/fallback/resend. '
        'Asynchronous render_wav TRACK[0-63] loops|seconds AMOUNT[1-16 loops, 1-600 seconds] '
        'DOCUMENT_ID[32 lowercase hex] JOB[a-z0-9-, 1-48] renders master.wav plus "NN - Channel.wav" '
        'into the tracker\'s fixed media folder (DNFT_AGENT_MEDIA_DIR from the launcher, never a '
        'request path) and replies at once; read-only render_status polls it. The song is not '
        'modified; allowed without write opt-in.')
    parser.add_argument("command", nargs="?", choices=("ping", "status", *OPERATIONS, *pitch.TOOL_OPERATIONS.values(), 'set_cell', 'frame_matrix', 'set_frame_pattern', 'insert_frame', 'set_cells', 'frame_context', 'edit_frames', 'render_wav', 'render_status'), default="status",
                        help="read-only query (default: status), or opt-in writing set_pitch/set_cell/set_frame_pattern/insert_frame")
    parser.add_argument('parameters', nargs='*', help='bounded decimal indices in command order (see below)')
    parser.add_argument("--port", type=int, default=None,
                        help="local port; defaults to DNFT_BRIDGE_PORT")
    args = parser.parse_args()
    is_structural = args.command in ('frame_context', 'edit_frames')
    is_frame_batch = args.command == 'edit_frames'
    is_batch = args.command == 'set_cells'
    is_cell = args.command == 'set_cell'
    is_matrix = args.command == 'frame_matrix'
    is_frame = args.command == 'set_frame_pattern'
    is_insertion = args.command == 'insert_frame'
    is_render = args.command in ('render_wav', 'render_status')
    is_write = args.command in ('set_pitch', 'set_cell', 'set_frame_pattern', 'insert_frame', 'set_cells', 'edit_frames')
    boundary = frame_batch if is_frame_batch else batch if is_batch else insertion if is_insertion else frame if is_frame else cell if is_cell else pitch
    if is_structural:
        try:
            if is_frame_batch:
                if args.parameters:
                    raise ValueError('extra arguments')
                body = sys.stdin.buffer.read(frame_batch.BODY_LIMIT + 1).decode('ascii')
                structural_parameters = frame_batch.positional(args.command, body)
            else:
                structural_parameters = frame_batch.positional(args.command, args.parameters)
        except (ValueError, UnicodeError, TypeError, KeyError, OverflowError):
            parser.error('invalid structural frame arguments; see --help for strict bounded input')
    elif is_render:
        try:
            render_parameters = render.positional(args.command, args.parameters)
        except ValueError:
            parser.error('invalid render arguments; see --help for strict positional parameters')
    elif is_batch:
        try:
            if args.parameters:
                raise ValueError('extra arguments')
            body = sys.stdin.buffer.read(batch.BODY_LIMIT + 1).decode('ascii')
            pitch_parameters = batch.positional(args.command, body)
        except (ValueError, UnicodeError):
            parser.error('invalid cell batch stdin; see --help for strict bounded input')
    elif is_insertion:
        try:
            pitch_parameters = insertion.positional(args.command, args.parameters)
        except ValueError:
            parser.error('invalid frame insertion arguments; see --help for strict positional parameters')
    elif is_frame:
        try:
            pitch_parameters = frame.positional(args.command, args.parameters)
        except ValueError:
            parser.error('invalid frame pattern arguments; see --help for strict positional parameters')
    elif is_matrix:
        try:
            matrix_parameters = matrix.positional(args.parameters)
        except ValueError:
            parser.error('invalid frame matrix arguments; see --help for strict positional parameters')
    elif is_cell:
        try:
            pitch_parameters = cell.positional(args.command, args.parameters)
        except ValueError:
            parser.error('invalid cell arguments; see --help for strict positional parameters')
    elif args.command in pitch.TOOL_OPERATIONS.values():
        try:
            pitch_parameters = pitch.positional(args.command, args.parameters)
        except ValueError:
            parser.error('invalid pitch arguments; see --help for strict positional parameters')
    elif args.command in OPERATIONS:
        fields = OPERATIONS[args.command]
        try:
            if len(args.parameters) != len(fields) or any(not re.fullmatch(r'0|[1-9][0-9]{0,4}', value) for value in args.parameters):
                raise ValueError()
            arguments(args.command, {key: int(value) for (key, _), value in zip(fields, args.parameters)})
        except ValueError:
            parser.error('invalid inspection arguments; see --help for bounded decimal indices')
    elif args.parameters:
        parser.error('ping/status accept no positional parameters')
    command = args.command + ' ' + body if is_batch or is_frame_batch else ' '.join([args.command, *args.parameters])
    try:
        port = args.port if args.port is not None else int(os.environ.get("DNFT_BRIDGE_PORT", ""))
    except ValueError:
        parser.error("set DNFT_BRIDGE_PORT or provide --port")
    if not 1024 <= port <= 65535:
        parser.error("port must be between 1024 and 65535")
    token = os.environ.get("DNFT_BRIDGE_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{32,128}", token):
        parser.error("DNFT_BRIDGE_TOKEN must contain 32-128 lowercase hexadecimal characters")
    if is_frame_batch and len(f'{token}\t{command}\n') > frame_batch.REQUEST_LIMIT:
        parser.error('invalid structural frame arguments; see --help for strict bounded input')
    if is_batch and len(f'{token}\t{command}\n') > batch.REQUEST_LIMIT:
        parser.error('invalid cell batch stdin; see --help for strict bounded input')
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
            request = f"{token}\t{command}\n".encode("ascii")
            if len(request) > (frame_batch.REQUEST_LIMIT if is_frame_batch else batch.REQUEST_LIMIT if is_batch else 256):
                raise ValueError('bridge request exceeds 256 bytes')
            connection.sendall(request)
            response = b""
            limit = frame_batch.LIMIT if is_structural else batch.LIMIT if is_batch else matrix.LIMIT if is_matrix else 2048
            while True:
                chunk = connection.recv(limit + 1 - len(response))
                if not chunk:
                    break
                response += chunk
                if len(response) > limit:
                    raise ValueError(f"bridge reply exceeds {limit} bytes")
        if not response.endswith(b"\n") or response.count(b"\n") != 1:
            raise ValueError("incomplete or malformed bridge reply")
        raw = response.decode('ascii')
        if (is_structural or is_batch or is_frame or is_insertion) and '\r' in raw:
            raise ValueError('invalid frame pattern reply framing')
        result = (matrix.decode_reply(raw) if is_matrix else
                  pitch.decode_reply(raw) if is_structural or is_batch or is_insertion or is_frame or is_cell or args.command in pitch.TOOL_OPERATIONS.values() else json.loads(raw))
        if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
            raise ValueError("invalid bridge reply")
        if is_structural:
            if result['ok'] is True:
                frame_batch.clean_reply(args.command, structural_parameters, result)
            elif not is_write:
                frame_batch.fields(result, ('ok','error'))
                if type(result['error']) is not str:
                    raise ValueError('error code')
                if result['error'] == 'unknown_command':
                    print('Frame context requires an updated tracker; no legacy fallback.', file=sys.stderr)
        if is_matrix:
            if result['ok'] is True:
                matrix.clean_reply(matrix_parameters, result)
            else:
                matrix.fields(result, 'ok error')
                if type(result['error']) is not str:
                    raise ValueError('invalid bridge error')
                if result['error'] == 'unknown_command':
                    print(matrix.UPDATED, file=sys.stderr)
        if is_render and result['ok'] is True:
            render.clean_reply(args.command, render_parameters, result)
        if (is_batch or is_insertion or is_frame or is_cell or args.command in pitch.TOOL_OPERATIONS.values()) and result['ok'] is True:
            boundary.clean_reply(args.command, pitch_parameters, result)
        if is_write and result['ok'] is False:
            # Keep well-formed native errors on stdout; diagnostics stay fixed/safe.
            if boundary.rejection(result) == boundary.UNKNOWN:
                print(boundary.UNKNOWN, file=sys.stderr)
                return 1
        sys.stdout.write(response.decode("ascii"))
        return 0 if result["ok"] else 1
    except (OSError, ValueError, UnicodeError, RecursionError) as error:
        print(boundary.UNKNOWN if is_write else f"Local agent bridge: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
