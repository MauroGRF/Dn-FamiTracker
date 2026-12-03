"""Production native TCP/parser/planner/action/history with a modeled document."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_native_pitch_edit as pitch
import test_local_agent_bridge as transport

def receive_frame_reply(connection):
    """Stop at protocol LF: closing with unread oversized input can send RST."""
    reply = b''
    while b'\n' not in reply:
        piece = connection.recv(4096)
        if not piece:
            raise EOFError('Native reply ended before LF')
        reply += piece
        if len(reply) > 262144:
            raise AssertionError('Native frame reply exceeded its cap')
    return reply


class FrameReplyReaderTests(unittest.TestCase):
    def test_complete_fragmented_line_does_not_read_later_reset(self):
        from unittest.mock import Mock
        connection = Mock()
        connection.recv.side_effect = [b'{"ok":', b'false}\n', ConnectionResetError(104, 'reset')]
        self.assertEqual(receive_frame_reply(connection), b'{"ok":false}\n')
        self.assertEqual(connection.recv.call_count, 2)

    def test_reset_before_complete_line_is_not_swallowed(self):
        from unittest.mock import Mock
        connection = Mock()
        connection.recv.side_effect = [b'{', ConnectionResetError(104, 'reset')]
        with self.assertRaises(ConnectionResetError):
            receive_frame_reply(connection)
        self.assertEqual(connection.recv.call_count, 2)

    def test_eof_before_lf_is_rejected(self):
        from unittest.mock import Mock
        connection = Mock()
        connection.recv.side_effect = [b'{}', b'']
        with self.assertRaisesRegex(EOFError, '^Native reply ended before LF$'):
            receive_frame_reply(connection)
        self.assertEqual(connection.recv.call_count, 2)

    def test_exact_reply_cap_including_lf_is_accepted(self):
        from unittest.mock import Mock
        connection = Mock()
        connection.recv.side_effect = [b'x' * 4096] * 63 + [
            b'x' * 4095 + b'\n', ConnectionResetError(104, 'reset')]
        self.assertEqual(len(receive_frame_reply(connection)), 262144)
        self.assertEqual(connection.recv.call_count, 64)

    def test_reply_over_cap_is_rejected(self):
        from unittest.mock import Mock
        connection = Mock()
        connection.recv.side_effect = [b'x' * 4096] * 64 + [b'\n']
        with self.assertRaisesRegex(AssertionError, '^Native frame reply exceeded its cap$'):
            receive_frame_reply(connection)
        self.assertEqual(connection.recv.call_count, 65)


class FrameTests(unittest.TestCase):
    start = pitch.PitchTests.start
    stop = staticmethod(pitch.PitchTests.stop)
    connect = pitch.PitchTests.connect
    control = pitch.PitchTests.control

    def exchange(self, port, payload):
        with self.connect(port) as connection:
            connection.sendall(payload)
            return receive_frame_reply(connection)

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'frame-batch-host')
        action = Path(cls.scratch.name) / 'Action.cpp'
        action.write_text((transport.ROOT / 'Source/Action.cpp').read_text().replace('#include "stdafx.h"', ''))
        shim = Path(cls.scratch.name) / 'portable.h'
        shim.write_text('#include <string>\n#include <cstring>\n#include <cassert>\n'
                        'using CString=std::string;\n#define _T(x) x\n#define ASSERT(x) assert(x)\n'
                        '#define SAFE_RELEASE_ARRAY(x) do { delete[] (x); (x)=nullptr; } while (false)\n')
        sources = []
        for name in ('PatternData.cpp', 'Bookmark.cpp', 'BookmarkCollection.cpp'):
            source = Path(cls.scratch.name) / name
            source.write_text((transport.ROOT / 'Source' / name).read_text().replace('#include "stdafx.h"', ''))
            sources.append(str(source))
        try:
            build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                '-Wno-unused-parameter', '-Wno-reorder', '-Wno-parentheses', '-Wno-catch-value',
                '-include', str(shim), '-ISource', 'Source/LocalAgentBridge.cpp',
                'Source/LocalAgentEdit.cpp', str(action), *sources, 'tests/frame_batch_host.cpp', '-o', cls.host],
                # Fresh GitHub fixture-build budget; not a protocol/runtime deadline.
                cwd=transport.ROOT, capture_output=True, text=True, timeout=90)
        except BaseException:
            cls.scratch.cleanup()
            raise
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode, build.stdout, build.stderr))
    tearDownClass = classmethod(pitch.PitchTests.tearDownClass.__func__)

    def request(self, port, command, token=transport.TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 262144 if command.startswith(('edit_frames ', 'frame_context ')) else 2048)
        self.assertEqual(raw.count(b'\n'), 1)
        return json.loads(raw)

    def command(self, port, ops, *, context=None, track=0):
        if context is None:
            identity = self.request(port, 'status')['document_id']
            frames, channels, order = 3, 2, '000001010202'
        else:
            identity = context['document_id']
            frames, channels, order = context['state']['frame_count'], context['channel_count'], context['state']['order']
        return f'edit_frames {track} {identity} {frames} {channels} {order} {len(ops)} ' + ' '.join(ops)

    def check_operation(self, operation):
        port = self.start()
        result = self.request(port, self.command(port, [operation]))
        self.assertTrue(result['ok'], result)
        self.assertTrue(result['changed'], result)
        self.assertEqual(self.request(port, 'status')['history'], 1)
        self.control(port, 1)
        self.assertEqual(self.request(port, 'frame_context 0')['state'], result['before'])
        self.control(port, 2)
        self.assertEqual(self.request(port, 'frame_context 0')['state'], result['after'])

    def test_official_sdk_mixed_batch_native_history(self):
        import asyncio
        import test_dnft_mcp as sdk
        import test_dnft_mcp_frame_batch_native as integration
        if sdk.ClientSession is None:
            self.skipTest('Official MCP SDK required (installed by GitHub verification)')
        asyncio.run(integration.mixed_batch_native_history(self, sdk))

    def test_set_reference(self): self.check_operation('S 0 0 255')
    def test_insert_after(self): self.check_operation('I 0')
    def test_delete(self): self.check_operation('D 1')
    def test_move(self): self.check_operation('M 0 2')
    def test_reorder(self): self.check_operation('R 3 2 0 1')

    def context(self, port, track=0):
        reply = self.request(port, f'frame_context {track}')
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(set(reply), {'ok', 'protocol', 'document_id', 'track', 'track_count',
            'channel_count', 'physical_channel_count', 'pattern_length', 'write_enabled', 'state'})
        state = reply['state']
        self.assertEqual(set(state), {'frame_count', 'order', 'physical_order', 'empty_patterns', 'bookmarks'})
        self.assertEqual(len(state['physical_order']), 256 * 28 * 2)
        return reply

    def reject(self, port, command, error, token=transport.TOKEN):
        before = self.request(port, 'status')
        context = self.context(port)['state'] if error not in ('busy', 'not_loaded') else None
        self.assertEqual(self.request(port, command, token), dict(ok=False, error=error))
        self.assertEqual(self.request(port, 'status'), before)
        if context is not None: self.assertEqual(self.context(port)['state'], context)

    def apply(self, port, ops, track=0):
        before = self.context(port, track)
        arrays = self.request(port, 'status')['note_arrays']
        result = self.request(port, self.command(port, ops, context=before, track=track))
        self.assertTrue(result['ok'], result)
        self.assertEqual(set(result), {'ok', 'protocol', 'document_id', 'track', 'track_count',
            'channel_count', 'physical_channel_count', 'pattern_length', 'changed', 'before', 'after'})
        self.assertEqual(result['before'], before['state'])
        self.assertEqual(self.context(port, track)['state'], result['after'])
        self.assertEqual(result['before']['empty_patterns'], result['after']['empty_patterns'])
        self.assertEqual(result['changed'], result['before'] != result['after'])
        self.assertEqual(self.request(port, 'status')['note_arrays'], arrays)
        return result

    def test_bookmarks_hidden_rows_raw_names_duplicates_and_deleted_undo(self):
        port = self.start()
        before = self.context(port)['state']
        marks = before['bookmarks']
        self.assertEqual([b['frame'] for b in marks], [0, 1, 1, 2, 1000])
        self.assertEqual(marks[3]['row'], 400)
        self.assertEqual(marks[4]['row'], 4294967295)
        self.assertEqual([b['name_hex'] for b in marks], ['', 'ff0078', 'ff0078', 'ff0078', 'ff0078'])
        result = self.apply(port, ['D 1'])
        self.assertEqual([b['frame'] for b in result['after']['bookmarks']], [0, 1, 999])
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], before)
        self.control(port, 2)
        self.assertEqual(self.context(port)['state'], result['after'])

    def test_hidden_bookmarks_shift_but_not_permute_and_overflow_is_atomic(self):
        port = self.start()
        result = self.apply(port, ['M 0 2', 'R 3 2 0 1'])
        self.assertFalse(result['changed'])
        self.assertEqual(self.request(port, 'status')['history'], 0)
        result = self.apply(port, ['I 0'])
        self.assertEqual(result['after']['bookmarks'][-1]['frame'], 1001)
        self.assertEqual(result['after']['bookmarks'][3]['row'], 400)
        self.control(port, 1)
        self.control(port, 33)
        self.reject(port, self.command(port, ['I 0']), 'out_of_range')

    def test_all_physical_columns_and_tail_are_audited(self):
        port = self.start()
        before = self.context(port)['state']
        physical = bytes.fromhex(before['physical_order'])
        rows = [physical[i:i+28] for i in range(0, len(physical), 28)]
        moved = self.apply(port, ['M 2 0'])['after']
        self.assertEqual(bytes.fromhex(moved['physical_order']), b''.join([rows[2], rows[0], rows[1], *rows[3:]]))
        self.control(port, 1)
        inserted = self.apply(port, ['I 0'])['after']
        self.assertEqual(bytes.fromhex(inserted['physical_order']), b''.join([rows[0], bytes([3,3])+bytes(26), rows[1], rows[2], *rows[4:]]))
        self.control(port, 1)
        deleted = self.apply(port, ['D 1'])['after']
        self.assertEqual(bytes.fromhex(deleted['physical_order']), b''.join([rows[0], rows[2], bytes(28), *rows[3:]]))

    def test_final_invalid_conflict_bad_permutation_and_strict_scalars_preserve_everything(self):
        port = self.start()
        good = self.command(port, ['S 0 0 255'])
        cases = [(self.command(port, ['S 0 0 255', 'D 3']), 'out_of_range'),
            (self.command(port, ['R 3 0 0 2']), 'malformed'),
            (self.command(port, ['R 2 0 1']), 'malformed'),
            (good.replace('000001010202', 'ff0001010202'), 'conflict'),
            (good.replace('11111111111111111111111111111111', 'f'*32), 'conflict'),
            (good.replace('S 0 0 255', 'S 0 2 255'), 'out_of_range'),
            (good.replace('S 0 0 255', 'S 0 0 256'), 'out_of_range')]
        for bad in (good+' extra', good+' ', good+'\r', good.replace('edit_frames 0', 'edit_frames 00'),
                    good.replace('S 0 0 255', 'S true 0 0'), good.replace('S 0 0 255', 'X 0'),
                    good.replace('11111111111111111111111111111111', 'A'*32)):
            cases.append((bad, 'malformed'))
        for command, error in cases:
            with self.subTest(command=command): self.reject(port, command, error)

    def test_minimum_maximum_and_empty_slot_exhaustion(self):
        for mode, op in [(32, 'D 0'), (31, 'I 0'), (30, 'I 0')]:
            port = self.start(); self.control(port, mode)
            before = self.context(port)
            self.reject(port, self.command(port, [op], context=before), 'no_free_pattern' if mode==30 else 'frame_limit')
        port = self.start()
        self.reject(port, self.command(port, ['D 0', 'D 0', 'D 0']), 'frame_limit')
        self.assertEqual(self.apply(port, ['D 0', 'D 0'])['after']['frame_count'], 1)

    def test_insert_reservations_release_and_visible_empty_hidden_notes(self):
        port = self.start()
        notes = self.request(port, 'status')
        reply = self.apply(port, ['I 0', 'I 1', 'D 1', 'I 0'])
        self.assertEqual(reply['after']['order'], '00000303040401010202')
        state = self.request(port, 'status')
        for key in ('note_fingerprint', 'hidden_cell', 'note_arrays'): self.assertEqual(state[key], notes[key])
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], reply['before'])

    def test_all_noop_preserves_redo_and_hidden_only_change_is_real(self):
        port = self.start()
        self.apply(port, ['S 0 0 255']); self.control(port, 1)
        baseline = self.request(port, 'status')
        result = self.apply(port, ['S 0 0 0', 'M 1 1', 'R 3 0 1 2'])
        self.assertFalse(result['changed'])
        self.assertEqual(self.request(port, 'status'), baseline)
        # Active order returns to its baseline but overwritten hidden tail does not.
        result = self.apply(port, ['I 2', 'D 3'])
        self.assertEqual(result['before']['order'], result['after']['order'])
        self.assertTrue(result['changed'])
        self.assertEqual(self.request(port, 'status')['redo'], 0)

    def test_permission_noop_busy_notloaded_and_preparation_failure(self):
        port = self.start(None)
        self.assertFalse(self.context(port)['write_enabled'])
        self.reject(port, self.command(port, ['M 0 0']), 'write_disabled')
        port = self.start()
        for mode, error in [(9, 'busy'), (10, 'not_loaded'), (12, 'allocation_failed')]:
            self.control(port, mode)
            self.reject(port, self.command(port, ['S 0 0 255']), error)
        self.control(port, 0)
        self.assertTrue(self.apply(port, ['S 0 0 255'])['changed'])

    def test_no_allocations_during_record_commit_undo_redo_and_readback(self):
        port = self.start(); self.control(port, 25)
        result = self.apply(port, ['I 0', 'D 2', 'M 0 2'])
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], result['before'])
        self.control(port, 2)
        self.assertEqual(self.context(port)['state'], result['after'])

    def test_postrecord_notification_and_readback_failures_are_unknown(self):
        for mode in (17, 19, 20):
            with self.subTest(mode=mode):
                port = self.start()
                before = self.context(port)['state']
                command = self.command(port, ['D 1'])
                self.control(port, mode)
                self.assertEqual(self.request(port, command), dict(ok=False, error='outcome_unknown'))
                state = self.request(port, 'status')
                self.assertEqual((state['history'], state['actions']), (1, 1))
                self.assertEqual(state['writes'], 0 if mode==17 else 1)
                self.control(port, 0); self.control(port, 1)
                self.assertEqual(self.context(port)['state'], before)

    def test_later_bookmark_edits_veto_history_without_losing_state_or_stacks(self):
        for redo in (False, True):
            with self.subTest(redo=redo):
                port = self.start()
                batch = self.apply(port, ['D 1'])
                if redo:
                    self.control(port, 1)
                self.control(port, 41)  # Nonundoable GUI-style bookmark edit.
                self.control(port, 25)  # History preflight/exchange must not allocate.
                state = self.context(port)
                other = self.context(port, 1)
                status = self.request(port, 'status')
                enabled = self.request(port, 'macro 63 44 0')
                self.assertEqual(enabled, dict(ok=True, can_undo=False, can_redo=False))
                self.assertEqual(self.control(port, 2 if redo else 1), dict(ok=True))
                self.assertEqual(self.context(port), state)
                self.assertEqual(self.context(port, 1), other)
                self.assertEqual(self.request(port, 'status'), status)
                self.control(port, 42)  # Exact expected bookmark contents restore eligibility.
                self.assertEqual(self.request(port, 'macro 63 44 0'),
                    dict(ok=True, can_undo=not redo, can_redo=redo))
                self.control(port, 2 if redo else 1)
                self.assertEqual(self.context(port)['state'], batch['after' if redo else 'before'])
                after = self.request(port, 'status')
                self.assertEqual((after['history'], after['redo']), (1, 0) if redo else (0, 1))
                for key in ('note_arrays', 'note_fingerprint', 'hidden_cell', 'actions'):
                    self.assertEqual(after[key], status[key])
                self.assertEqual(after['writes'], status['writes']+1)
                self.assertEqual(after['updates'], status['updates']+2)  # Restore edit + exchange.
                self.assertTrue(after['modified']); self.assertTrue(after['exceeded'])

    def test_bookmark_guard_preserves_other_tracks_and_legacy_actions(self):
        port = self.start()
        batch = self.apply(port, ['D 1'])
        self.control(port, 43)  # Only the other track's bookmarks change.
        other = self.context(port, 1)
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], batch['before'])
        self.assertEqual(self.context(port, 1), other)
        self.control(port, 2)
        self.assertEqual(self.context(port)['state'], batch['after'])
        self.control(port, 41)  # Now the batch itself is vetoed, but not newer scalar actions.
        blocked = self.context(port)
        identity = blocked['document_id']
        reply = self.request(port, f'set_frame_pattern 0 0 0 {identity} 0 254')
        self.assertEqual(reply, dict(ok=True, protocol=1, document_id=identity, track=0,
            frame=0, channel=0, changed=True, before=0, after=254))
        scalar_state = self.context(port)
        self.control(port, 1)
        self.assertEqual(self.context(port), blocked)
        self.assertEqual(self.request(port, 'macro 63 44 0'),
            dict(ok=True, can_undo=False, can_redo=True))
        state = self.request(port, 'status')
        self.control(port, 1)
        self.assertEqual(self.context(port), blocked)
        self.assertEqual(self.request(port, 'status'), state)
        self.control(port, 2)
        self.assertEqual(self.context(port), scalar_state)
        self.assertEqual(self.context(port, 1), other)
        final = self.request(port, 'status')
        self.assertEqual(final, dict(state, history=2, redo=0,
            writes=state['writes']+1, updates=state['updates']+1))

    def test_history_capacity_interleaving_and_stale_document_lifetime(self):
        port = self.start()
        for i in range(65): self.apply(port, [f'S 0 0 {10+i}'])
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['actions'], state['exceeded']), (64, 64, True))
        for _ in range(64): self.control(port, 1)
        self.assertEqual(self.context(port)['state']['order'][:2], '0a')
        self.assertTrue(self.request(port, 'status')['modified'])
        self.control(port, 2)
        self.control(port, 34)
        self.control(port, 1)
        self.assertEqual(self.request(port, 'status')['actions'], 0)
        self.assertEqual(self.request(port, 'status')['history'], 0)

    def test_selected_last_cursor_spanning_selection_and_nonselected_track(self):
        port = self.start(); self.control(port, 35)
        self.apply(port, ['D 2'])
        state = self.request(port, 'status')
        self.assertEqual((state['cursor'], state['selecting']), (1, False))
        self.control(port, 1)
        self.assertEqual(self.request(port, 'status')['cursor'], 1)
        port = self.start(); self.control(port, 36)
        state = self.request(port, 'status')
        self.apply(port, ['D 2'])
        after = self.request(port, 'status')
        for key in ('selected', 'cursor', 'selecting'): self.assertEqual(after[key], state[key])

    def test_preserve_ping_and_legacy_parser_error(self):
        port = self.start()
        self.assertEqual(self.request(port, 'ping'), dict(ok=True, protocol=1, reply='pong'))
        self.reject(port, 'set_cells 0', 'malformed')
        self.reject(port, 'frame_matrix 00 0', 'malformed')
        self.reject(port, 'insert_frame 0', 'malformed')
        self.reject(port, 'set_frame_pattern 0', 'malformed')
        self.reject(port, 'context 00 0', 'malformed')

    def test_maximum_frame_and_operation_boundaries(self):
        port = self.start()
        result = self.apply(port, ['I 0']*253)
        self.assertEqual(result['after']['frame_count'], 256)
        self.assertEqual(len(result['after']['order']), 1024)
        before = self.context(port)
        self.reject(port, self.command(port, ['I 0'], context=before), 'frame_limit')
        self.assertFalse(self.apply(port, ['M 255 255']*256)['changed'])
        self.reject(port, self.command(port, ['M 0 0']*257, context=before), 'out_of_range')
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], result['before'])

    def test_scalar_reference_history_interleaves_and_preserves_old_reply(self):
        port = self.start()
        identity = self.context(port)['document_id']
        command = f'set_frame_pattern 0 0 0 {identity} 0 254'
        self.assertEqual(self.request(port, command), dict(ok=True, protocol=1, document_id=identity,
            track=0, frame=0, channel=0, changed=True, before=0, after=254))
        self.apply(port, ['I 0', 'S 0 0 253'])
        self.control(port, 1)
        self.assertEqual(self.context(port)['state']['order'][:2], 'fe')
        self.control(port, 1)
        self.assertEqual(self.context(port)['state']['order'][:2], '00')
        self.control(port, 2); self.control(port, 2)
        self.assertEqual(self.context(port)['state']['order'][:2], 'fd')

    def test_request_exact_cap_and_reply_overflow_do_not_mutate(self):
        port = self.start()
        baseline = self.request(port, 'status')
        prefix = transport.TOKEN+'\tedit_frames '
        exact = prefix+' '*(524288-len(prefix)-1)+'\n'
        for wire, error in [(exact, 'malformed'), (exact[:-1]+' \n', 'too_large')]:
            with self.connect(port) as connection:
                connection.sendall(wire.encode())
                response = b''
                while b'\n' not in response:
                    piece = connection.recv(4096)
                    self.assertTrue(piece)
                    response += piece
            self.assertEqual(json.loads(response), dict(ok=False, error=error))
            self.assertEqual(self.request(port, 'status'), baseline)
        command = self.command(port, ['S 0 0 255'])
        self.control(port, 40)
        baseline = self.request(port, 'status')
        self.assertEqual(self.request(port, 'frame_context 0'), dict(ok=False, error='too_large'))
        self.assertEqual(self.request(port, command), dict(ok=False, error='too_large'))
        self.assertEqual(self.request(port, 'status'), baseline)

    def test_seeded_move_and_permutation_sequences_keep_logical_bookmark_order(self):
        import random
        rng = random.Random(901)
        port = self.start()
        before = self.context(port)['state']
        raw = bytes.fromhex(before['physical_order'])
        rows = [raw[i:i+28] for i in range(0, len(raw), 28)]
        logical = [0, 1, 2]
        ops = []
        for _ in range(32):
            if rng.randrange(2):
                source, target = rng.randrange(3), rng.randrange(3)
                ops.append(f'M {source} {target}')
                logical.insert(target, logical.pop(source))
            else:
                permutation = rng.sample(range(3), 3)
                ops.append('R 3 '+' '.join(map(str, permutation)))
                logical = [logical[i] for i in permutation]
        after = self.apply(port, ops)['after']
        self.assertEqual(bytes.fromhex(after['physical_order']), b''.join([*(rows[i] for i in logical), *rows[3:]]))
        expected = [dict(b, frame=logical.index(b['frame'])) if b['frame']<3 else b for b in before['bookmarks']]
        self.assertEqual(after['bookmarks'], expected)
        self.control(port, 1)
        self.assertEqual(self.context(port)['state'], before)

    def test_exact_prefix_auth_caps_and_fragmentation(self):
        import socket
        port = self.start()
        command = self.command(port, ['S 0 0 255'])
        self.reject(port, command, 'unauthorized', 'b'*64)
        for prefix in (transport.TOKEN+'\tedit_framesx ', 'g'*64+'\tedit_frames '):
            raw = self.exchange(port, (prefix+'0'*300+'\n').encode())
            self.assertEqual(json.loads(raw), dict(ok=False, error='too_large'))
        wire = f'{transport.TOKEN}\t{command}\n'.encode()
        with self.connect(port) as connection:
            connection.sendall(wire[:len(transport.TOKEN)+7])
            connection.settimeout(.03)
            with self.assertRaises(socket.timeout): connection.recv(1)
            connection.sendall(wire[len(transport.TOKEN)+7:])
            connection.settimeout(2)
            response = b''
            while b'\n' not in response:
                piece = connection.recv(32768)
                self.assertTrue(piece)
                response += piece
        self.assertTrue(json.loads(response)['changed'])

if __name__ == '__main__': unittest.main()
