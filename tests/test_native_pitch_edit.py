"""Public production TCP + edit core, synthetic history/document (NOT native MFC)."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
import test_local_agent_bridge as transport

TOKEN = transport.TOKEN
RAW = '0103fffe00ff01fe02fdfffc'  # note, octave, instrument, volume, four id/param pairs


class PitchTests(unittest.TestCase):
    stop = staticmethod(transport.BridgeTests.stop)
    connect = transport.BridgeTests.connect
    exchange = transport.BridgeTests.exchange

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'edit-host')
        # Compile production History verbatim except its MFC-only PCH include.
        action = Path(cls.scratch.name) / 'Action.cpp'
        action.write_text((transport.ROOT / 'Source/Action.cpp').read_text().replace(
            '#include "stdafx.h"', ''), encoding='utf-8')
        build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-parameter', '-ISource', 'Source/LocalAgentBridge.cpp',
            'Source/LocalAgentEdit.cpp', str(action), 'tests/local_bridge_edit_host.cpp',
            '-o', cls.host], cwd=transport.ROOT, capture_output=True, text=True, timeout=15)
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode, build.stdout, build.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def start(self, flag='1', token=TOKEN, config=True):
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            port = reserve.getsockname()[1]
        env = dict(os.environ)
        for key in ('DNFT_BRIDGE_PORT', 'DNFT_BRIDGE_TOKEN', 'DNFT_BRIDGE_ALLOW_WRITE'):
            env.pop(key, None)
        if config:
            env.update(DNFT_BRIDGE_PORT=str(port), DNFT_BRIDGE_TOKEN=token)
        if flag is not None:
            env['DNFT_BRIDGE_ALLOW_WRITE'] = flag
        process = subprocess.Popen([self.host], env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, process)
        self.assertEqual(process.stdout.readline().strip(), 'ready' if config else 'disabled')
        return port

    def request(self, port, command, token=TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 2048)
        self.assertEqual(raw.count(b'\n'), 1)
        return json.loads(raw)

    def context(self, port, address='0 0 0 0', token=TOKEN):
        result = self.request(port, 'edit_context ' + address, token)
        self.assertTrue(result['ok'], result)
        return result

    def command(self, context, pitch='12 7', raw=None, identity=None):
        return 'set_pitch {track} {channel} {pattern} {row} {identity} {raw} {pitch}'.format(
            **{k: context[k] for k in ('track', 'channel', 'pattern', 'row')},
            identity=identity or context['document_id'], raw=raw or context['cell'], pitch=pitch)

    def reject(self, port, command, error, token=TOKEN):
        before = self.request(port, 'status')
        self.assertEqual(self.request(port, command, token), dict(ok=False, error=error))
        self.assertEqual(self.request(port, 'status'), before)

    def control(self, port, operation):
        return self.request(port, f'macro 63 {operation} 0')

    def test_native_opt_in_missing_invalid_and_disabled(self):
        for flag in (None, '', '0', 'true', '01', '1 ', '2', 'x' * 200):
            with self.subTest(flag=flag):
                port = self.start(flag)
                ctx = self.context(port)
                self.assertFalse(ctx['write_enabled'])
                self.reject(port, self.command(ctx), 'write_disabled')
                self.assertEqual(self.request(port, 'ping'), dict(ok=True, protocol=1, reply='pong'))
        self.start('1', config=False)

    def test_changed_pitch_preserves_all_other_raw_bytes_and_readback(self):
        port = self.start()
        ctx = self.context(port)
        self.assertTrue(ctx['write_enabled'])
        self.assertEqual(ctx['cell'], RAW)
        result = self.request(port, self.command(ctx))
        self.assertEqual(result, dict(ok=True, protocol=1, changed=True,
            document_id=ctx['document_id'], track=0, channel=0, pattern=0, row=0,
            before=RAW, after='0c07' + RAW[4:]))
        self.assertEqual(self.context(port)['cell'], result['after'])
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['writes'], state['modified']), (1, 0, 1, True))

    def test_wrong_auth_precedes_parse_and_no_callback(self):
        port = self.start()
        self.reject(port, 'set_pitch nonsense', 'unauthorized', 'b' * 64)

    def test_strict_syntax_arity_overflow_hex_types(self):
        port = self.start()
        ctx = self.context(port)
        valid = self.command(ctx)
        cases = ['edit_context', 'edit_context 0 0 0', 'edit_context 0 0 0 0 extra',
            'edit_context 00 0 0 0', 'edit_context -1 0 0 0', 'edit_context +1 0 0 0',
            'edit_context 65536 0 0 0', 'edit_context 999999999999999999999 0 0 0',
            'edit_context 0  0 0 0', 'edit_context 0 0 0 0\r', 'edit_context true 0 0 0',
            valid + ' extra', valid[:-1], valid.replace(ctx['document_id'], 'F' * 32),
            valid.replace(RAW, 'g' * 24), valid.replace(RAW, RAW[:-1]),
            valid.replace('set_pitch ', 'set_pitch  '), valid + '\x00']
        for command in cases:
            with self.subTest(command=command):
                self.reject(port, command, 'malformed')

    def test_full_before_conflicts_including_hidden_effects(self):
        port = self.start()
        ctx = self.context(port)
        for byte in range(12):
            raw = bytearray.fromhex(RAW)
            raw[byte] ^= 1
            self.reject(port, self.command(ctx, raw=raw.hex()), 'conflict')
        self.reject(port, self.command(ctx, identity='0' * 32), 'conflict')

    def test_noop_preserves_redo_history_modified_and_allocation(self):
        port = self.start()
        ctx = self.context(port)
        self.request(port, self.command(ctx))
        self.control(port, 1)  # undo
        before = self.request(port, 'status')
        result = self.request(port, self.command(ctx, pitch='1 3'))
        self.assertEqual(result, dict(ok=True, protocol=1, changed=False,
            document_id=ctx['document_id'], track=0, channel=0, pattern=0, row=0, before=RAW, after=RAW))
        self.assertEqual(self.request(port, 'status'), before)
        self.assertEqual((before['history'], before['redo'], before['modified']), (0, 1, False))

    def test_target_whitelist_old_special_notes_and_pitch_bounds(self):
        port = self.start()
        for address in ('0 3 0 0', '0 4 0 0', '0 0 1 0', '0 0 1 1',
                        '0 0 1 2', '0 0 1 3', '0 0 1 4', '0 0 254 0'):
            ctx = self.context(port, address)
            self.reject(port, self.command(ctx), 'inapplicable')
        ctx = self.context(port)
        for pitch in ('0 0', '13 0', '1 8', '65535 65535'):
            self.reject(port, self.command(ctx, pitch=pitch), 'out_of_range')
        for address in ('64 0 0 0', '0 28 0 0', '0 0 256 0', '0 0 0 256'):
            self.reject(port, 'edit_context ' + address, 'out_of_range')
            self.reject(port, 'set_pitch ' + address + ' ' + ctx['document_id'] + ' ' + RAW + ' 1 0', 'out_of_range')

    def test_references_shared_unreferenced_and_maximum_reply(self):
        port = self.start()
        self.assertEqual(self.context(port)['frames'], list(range(256)))
        ctx = self.context(port, '1 0 255 255')
        self.assertEqual(ctx['frames'], [])
        self.assertTrue(self.request(port, self.command(ctx))['changed'])
        self.assertEqual(self.context(port)['cell'], RAW)

    def test_fixed_address_navigation_undo_redo_and_truncation(self):
        port = self.start()
        ctx = self.context(port, '1 1 255 255')
        changed = self.request(port, self.command(ctx))
        self.control(port, 3)  # synthetic cursor/frame navigation, not native SelectTrack
        self.control(port, 1)
        self.assertEqual(self.context(port, '1 1 255 255')['cell'], RAW)
        self.control(port, 2)
        self.assertEqual(self.context(port, '1 1 255 255')['cell'], changed['after'])
        self.assertEqual(self.context(port)['cell'], RAW)
        self.control(port, 1)
        self.request(port, self.command(ctx, pitch='2 0'))
        self.assertEqual(self.request(port, 'status')['redo'], 0)

    def test_document_process_and_structural_identity_invalidation(self):
        port = self.start()
        ctx = self.context(port)
        self.assertRegex(ctx['document_id'], '^[0-9a-f]{32}$')
        self.assertNotEqual(ctx['document_id'], self.context(self.start())['document_id'])
        for operation in (4, 5, 6, 7, 8):  # replacement/reorder/remove/channel/length
            old = self.context(port)
            pitch = '1 3' if old['cell'].startswith('0200') else '2 0'
            self.request(port, self.command(old, pitch=pitch))
            self.control(port, operation)
            current = self.context(port)
            self.assertNotEqual(old['document_id'], current['document_id'])
            self.reject(port, self.command(old), 'conflict')
            before = self.request(port, 'status')
            self.control(port, 1)
            after = self.request(port, 'status')
            self.assertEqual((after['history'], after['redo']), (0, 0))
            self.assertEqual((after['cell'], after['modified'], after['writes']),
                             (before['cell'], before['modified'], before['writes']))

    def test_prepare_failure_busy_unloaded_and_identity_failure(self):
        port = self.start()
        ctx = self.context(port)
        for operation, error in ((9, 'busy'), (10, 'not_loaded'), (11, 'identity_failed'), (12, 'allocation_failed')):
            self.control(port, operation)
            self.reject(port, self.command(ctx), error)
            self.control(port, 0)
        self.assertEqual(self.context(port)['document_id'], ctx['document_id'])

    def test_capacity_failure_preserves_existing_entries_and_redo(self):
        for mode in (12, 15):  # failure in first reserve, then failure in second reserve
            with self.subTest(mode=mode):
                port = self.start()
                ctx = self.context(port)
                self.control(port, 14)  # two non-agent markers; one on each history stack
                self.control(port, mode)
                before = self.request(port, 'status')
                self.assertEqual((before['history'], before['redo']), (1, 1))
                self.reject(port, self.command(ctx), 'allocation_failed')
                self.control(port, 0)
                self.assertEqual(self.context(port)['cell'], RAW)
                self.control(port, 2)
                self.assertEqual(self.request(port, 'status')['marker'], 2)
                self.control(port, 1)
                self.assertEqual(self.request(port, 'status')['marker'], -2)
                self.control(port, 1)
                self.assertEqual(self.request(port, 'status')['marker'], -1)

    def test_prepared_history_push_pop_do_not_allocate(self):
        port = self.start()
        self.control(port, 14)
        self.control(port, 16)  # allocator would throw if production Push/Pop allocated
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['marker'], state['writes']), (2, 0, 3, 0))

    def test_no_agent_structural_changes_do_not_clear_existing_history(self):
        port = self.start()
        self.control(port, 14)
        self.control(port, 5)
        self.control(port, 2)
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['writes']), (2, 0, 0))

    def test_global_64_entry_limit_and_ordinary_new_edit_truncation(self):
        port = self.start()
        for i in range(65):
            ctx = self.context(port)
            self.request(port, self.command(ctx, pitch='2 0' if i % 2 == 0 else '1 3'))
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['writes']), (64, 0, 65))
        for _ in range(64):
            self.control(port, 1)
        self.assertEqual(self.context(port)['cell'], '0200' + RAW[4:])
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo']), (0, 64))

    def test_aba_is_not_detected_and_reads_do_not_rotate_identity(self):
        port = self.start()
        ctx = self.context(port)
        self.request(port, self.command(ctx))
        self.control(port, 1)
        self.assertEqual(self.context(port)['document_id'], ctx['document_id'])
        self.assertTrue(self.request(port, self.command(ctx))['changed'])

    def test_long_token_request_256_boundary_and_old_commands(self):
        token = 'f' * 128
        port = self.start(token=token)
        ctx = self.context(port, '63 27 255 255', token)
        command = self.command(ctx, pitch='12 7')
        payload = f'{token}\t{command}\n'.encode()
        self.assertEqual(len(payload), 216)  # exact grammar maximum at valid document bounds
        self.assertLessEqual(len(payload), 249)
        syntactic_max = f'{token}\tset_pitch 65535 65535 65535 65535 ' + ctx['document_id'] + ' ' + RAW + ' 65535 65535\n'
        self.assertEqual(len(syntactic_max.encode()), 233)
        self.reject(port, syntactic_max.split('\t', 1)[1][:-1], 'out_of_range', token)
        self.assertTrue(self.request(port, command, token)['changed'])
        self.assertEqual(self.request(port, 'ping', token), dict(ok=True, protocol=1, reply='pong'))
        for command in ('context 0 0', 'order 0 0 0', 'notes 0 0 0 0'):
            self.assertTrue(self.request(port, command, token)['ok'])
        self.assertEqual(self.exchange(port, token.encode() + b'\t' + b'x' * 126 + b'\n'),
                         b'{"ok":false,"error":"unknown_command"}\n')
        self.assertEqual(self.exchange(port, token.encode() + b'\t' + b'x' * 127 + b'\n'),
                         b'{"ok":false,"error":"too_large"}\n')

    def test_transport_close_after_apply_is_unknown_not_retry(self):
        port = self.start()
        ctx = self.context(port)
        connection = self.connect(port)
        connection.sendall(f'{TOKEN}\t{self.command(ctx)}\n'.encode())
        # A separate public oracle confirms application before the caller abandons
        # the unread response. This is not a network-fault injector or client retry.
        state = self.request(port, 'status')
        self.assertEqual((state['writes'], state['history']), (1, 1))
        connection.close()
        self.assertEqual(self.context(port)['cell'], '0c07' + RAW[4:])


if __name__ == '__main__':
    unittest.main()
