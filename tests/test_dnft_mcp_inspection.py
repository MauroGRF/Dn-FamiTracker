"""Official SDK stdio + production C++ inspection hosts; no native/Wine claim."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import test_dnft_mcp as base

TOOLS = {
    'dnft_track_context': ('context', dict(track=1, channel_start=4)),
    'dnft_frame_order': ('order', dict(track=1, channel=4, frame_start=16)),
    'dnft_pattern_rows': ('notes', dict(track=1, channel=4, pattern=255, row_start=0)),
    'dnft_instruments': ('instruments', dict(slot_start=0)),
    'dnft_macro': ('macro', dict(slot=0, sequence_type=0, item_start=240)),
    'dnft_dpcm_map': ('dpcm', dict(slot=0, key_start=95)),
    'dnft_vrc7_patch': ('patch', dict(slot=7)),
    'dnft_wave': ('wave', dict(slot=31, wave_index=63, item_start=224)),
    'dnft_fds_modulation': ('modulation', dict(slot=11, item_start=30)),
}


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class InspectionTests(unittest.IsolatedAsyncioTestCase):
    available_port = base.MCPTests.available_port
    start_bridge = base.MCPTests.start_bridge
    stop_bridge = staticmethod(base.MCPTests.stop_bridge)
    session = base.MCPTests.session
    reply_fixture = base.MCPTests.reply_fixture

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.hosts = {}
        for kind in ('musical', 'instrument', 'local_bridge'):
            source = kind + ('_inspection_host' if kind != 'local_bridge' else '_host')
            target = str(Path(cls.scratch.name) / source)
            subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                            '-ISource', 'Source/LocalAgentBridge.cpp',
                            f'tests/{source}.cpp', '-o', target], cwd=base.ROOT,
                           check=True, timeout=30)
            cls.hosts[kind] = target

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def host_port(self, kind):
        self.host = self.hosts[kind]
        port = self.available_port()
        self.start_bridge(port)
        return port

    async def call(self, client, name, args):
        result = await client.call_tool(name, args)
        self.assertFalse(result.is_error, result.model_dump_json())
        self.assertEqual(json.loads(result.content[0].text), result.structured_content)
        return result.structured_content

    def raw(self, port, command):
        import socket
        with socket.create_connection(('127.0.0.1', port), timeout=3) as connection:
            connection.sendall(f'{base.TOKEN}\t{command}\n'.encode())
            response = b''
            while chunk := connection.recv(4096):
                response += chunk
        return json.loads(response)

    async def test_discovery_preserves_original_inspection_schemas(self):
        async with self.session(None, None) as client:
            tools = {t.name: t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertEqual(set(tools), set(TOOLS) | {'dnft_ping', 'dnft_status', 'dnft_edit_context', 'dnft_set_pitch', 'dnft_set_cell', 'dnft_frame_matrix', 'dnft_set_frame_pattern', 'dnft_insert_frame', 'dnft_set_cells', 'dnft_frame_context', 'dnft_edit_frames', 'dnft_media_jobs', 'dnft_oscilloscope_start', 'dnft_oscilloscope_status', 'dnft_audio_analysis_start', 'dnft_audio_analysis_status', 'dnft_audio_analysis_report', 'dnft_render_wav', 'dnft_render_status', 'dnft_open'})
            for name, (_, args) in TOOLS.items():
                schema = tools[name]['inputSchema']
                self.assertEqual(set(schema['properties']), set(args))
                self.assertEqual(set(schema['required']), set(args))
                for field in schema['properties'].values():
                    self.assertEqual(field['type'], 'integer')
                    self.assertEqual(field['minimum'], 0)
                    self.assertLessEqual(field['maximum'], 255)
                self.assertEqual(tools[name]['annotations'], tools['dnft_ping']['annotations'])

    async def test_context_order_and_notes_pages(self):
        port = self.host_port('musical')
        async with self.session(port) as client:
            for name in list(TOOLS)[:3]:
                command, args = TOOLS[name]
                for start in (0, list(args.values())[-1]):
                    page_args = {**args, list(args)[-1]: start}
                    expected = self.raw(port, command + ' ' + ' '.join(map(str, page_args.values())))
                    self.assertEqual(await self.call(client, name, page_args), expected)
            notes = await self.call(client, 'dnft_pattern_rows', TOOLS['dnft_pattern_rows'][1])
            self.assertEqual([r['note'] for r in notes['rows']], [0, 13, 14, 15])
            self.assertEqual(notes['rows'][3]['effects'][-1], dict(id=255, letter=None, param=255))
            for pattern, row in ((253, 255), (254, 0)):
                args = dict(track=0, channel=0, pattern=pattern, row_start=row)
                self.assertEqual(await self.call(client, 'dnft_pattern_rows', args),
                                 self.raw(port, f'notes 0 0 {pattern} {row}'))

    async def test_catalogue_complete_sparse_names(self):
        port = self.host_port('instrument')
        async with self.session(port) as client:
            start, found = 0, []
            while start is not None:
                page = await self.call(client, 'dnft_instruments', dict(slot_start=start))
                self.assertEqual(page, self.raw(port, f'instruments {start}'))
                found.extend(page['instruments'])
                start = page['next']
            self.assertEqual([i['slot'] for i in found], [0, 3, 7, 11, 31, 63])
            self.assertEqual(found[0]['name'], 'café "\\\n🎵')
            self.assertEqual(found[-1]['name'], '\uffff' * 127)

    async def test_internal_pages_all_types_and_empty_macros(self):
        port = self.host_port('instrument')
        async with self.session(port) as client:
            for name in list(TOOLS)[4:]:
                command, args = TOOLS[name]
                variants = [args]
                if len(args) > 1:
                    variants.append({**args, list(args)[-1]: 0})
                if name == 'dnft_macro':
                    variants += [dict(slot=s, sequence_type=t, item_start=0)
                                 for s in (0, 3, 11, 31, 63) for t in (0, 1, 2)]
                if name == 'dnft_wave':
                    variants += [dict(slot=11, wave_index=0, item_start=i) for i in (0, 63)]
                for arguments in variants:
                    expected = self.raw(port, command + ' ' + ' '.join(map(str, arguments.values())))
                    self.assertEqual(await self.call(client, name, arguments), expected)

    async def test_rejected_arguments_do_not_reach_payload_or_change_state(self):
        port = self.host_port('instrument')
        async with self.session(port) as client:
            stored = self.raw(port, 'patch 7')
            before = self.raw(port, 'status')
            for name, (_, args) in TOOLS.items():
                bad = [{}, {**args, 'unexpected': 0}]
                for key in args:
                    bad += [{**args, key: value} for value in (True, '0', 0.5, None, -1, 65536)]
                if name == 'dnft_pattern_rows':
                    bad.append({**args, 'pattern': 256})
                if 'slot' in args:
                    bad.append({**args, 'slot': 64})
                for arguments in bad:
                    with self.subTest(name=name, args=arguments):
                        result = await client.call_tool(name, arguments)
                        self.assertTrue(result.is_error)
                        self.assertEqual(result.content[0].text,
                                         "Invalid inspection arguments; use the tool's bounded integer parameters.")
                        self.assertIsNone(result.structured_content)
                        self.assertNotIn(base.TOKEN, result.model_dump_json())
                        self.assertEqual(self.raw(port, 'status'), before)
            self.assertEqual(self.raw(port, 'patch 7'), stored)
            for name in ('dnft_ping', 'dnft_status'):
                for arguments in ({'slot': 0}, {'sequence_type': 0, 'item_start': 0}, {'wave_index': 0},
                                  {'document_id': 'a'*32, 'expected_cell': '00'*12, 'note': 1, 'octave': 0}):
                    result = await client.call_tool(name, arguments)
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text,
                                     'This read-only tool accepts no arguments.')

    async def test_native_errors_are_explicit_and_safe(self):
        port = self.host_port('instrument')
        async with self.session(port) as client:
            before = self.raw(port, 'status')
            for args, message in [(dict(slot=1), 'Tracker instrument slot is empty.'),
                                  (dict(slot=0), 'Inspection is not applicable to this instrument type.')]:
                result = await client.call_tool('dnft_vrc7_patch', args)
                self.assertEqual(result.content[0].text, 'Error executing tool dnft_vrc7_patch: ' + message)
                self.assertEqual(self.raw(port, 'status'), before)
            result = await client.call_tool('dnft_macro', dict(slot=0, sequence_type=1, item_start=1))
            self.assertEqual(result.content[0].text, 'Error executing tool dnft_macro: Inspection index is out of range.')
            self.assertEqual(self.raw(port, 'status'), before)
        port = self.host_port('local_bridge')
        async with self.session(port) as client:
            result = await client.call_tool('dnft_instruments', dict(slot_start=0))
            self.assertEqual(result.content[0].text, 'Error executing tool dnft_instruments: No tracker module is loaded.')

    async def test_nested_filtering_identity_and_malformed_replies(self):
        for name, (command, args) in TOOLS.items():
            kind = 'musical' if name in list(TOOLS)[:3] else 'instrument'
            port = self.host_port(kind)
            expected = self.raw(port, command + ' ' + ' '.join(map(str, args.values())))
            payload = copy.deepcopy(expected)
            payload['private'] = base.TOKEN
            # Add unknown fields to every nested object, then require exact filtering.
            for value in payload.values():
                if isinstance(value, list):
                    for entry in value:
                        if isinstance(entry, dict):
                            entry['private'] = 'x'
                            for nested in entry.values():
                                if isinstance(nested, list):
                                    for item in nested:
                                        item['private'] = 'x'
            async with self.reply_fixture(payload) as reply_port, self.session(reply_port) as client:
                self.assertEqual(await self.call(client, name, args), expected)
                cases = []
                for key, value in expected.items():
                    if type(value) is int:
                        cases += [{**expected, key: True}, {**expected, key: -1}, {**expected, key: 2**40}]
                    elif isinstance(value, list):
                        cases.append({**expected, key: [base.TOKEN]})
                        if value and isinstance(value[0], dict):
                            for nested_key in value[0]:
                                malformed = copy.deepcopy(expected)
                                del malformed[key][0][nested_key]
                                cases.append(malformed)
                                if type(value[0][nested_key]) is int:
                                    malformed = copy.deepcopy(expected)
                                    malformed[key][0][nested_key] = 2**40
                                    cases.append(malformed)
                        elif value:
                            cases.append({**expected, key: [True] + value[1:]})
                for key in ('track', 'channel', 'pattern', 'slot', 'wave', 'sequence_type', 'start'):
                    if key in expected:
                        cases.append({**expected, key: expected[key] + 1})
                if 'rows' in expected:
                    for key, value in (('id', True), ('id', 256), ('param', -1), ('letter', 'FF')):
                        malformed = copy.deepcopy(expected)
                        malformed['rows'][0]['effects'][0][key] = value
                        cases.append(malformed)
                if 'next' in expected:
                    cases.append({**expected, 'next': 0})
                for malformed in cases:
                    payload.clear()
                    payload.update(malformed)
                    result = await client.call_tool(name, args)
                    self.assertTrue(result.is_error, (name, malformed))
                    self.assertEqual(result.content[0].text, f'Error executing tool {name}: {base_error()}')
                    self.assertNotIn(base.TOKEN, result.model_dump_json())

    async def test_empty_catalogue_page(self):
        expected = dict(ok=True, protocol=1, start=63, next=None, instruments=[])
        async with self.reply_fixture(expected) as port, self.session(port) as client:
            self.assertEqual(await self.call(client, 'dnft_instruments', dict(slot_start=63)), expected)

    async def test_oversize_and_unknown_errors(self):
        for payload in ({'ok': False, 'error': base.TOKEN},
                        {'ok': True, 'protocol': 1, 'private': 'x' * 2100}):
            async with self.reply_fixture(payload) as port, self.session(port) as client:
                result = await client.call_tool('dnft_instruments', dict(slot_start=0))
                self.assertEqual(result.content[0].text, 'Error executing tool dnft_instruments: ' + base_error())
                self.assertNotIn(base.TOKEN, result.model_dump_json())

    def test_probe_positional_commands_and_help(self):
        port = self.host_port('instrument')
        import os
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(port), DNFT_BRIDGE_TOKEN=base.TOKEN)
        probe = base.ROOT / 'tools/agent_bridge_probe.py'
        before = self.raw(port, 'status')
        for arguments, expected in (([], dict(ok=True, protocol=1, modified=False, allocations=0, reads=0)),
                                    (['ping', '--port', str(port)], dict(ok=True, protocol=1, reply='pong'))):
            result = subprocess.run([sys.executable, str(probe), *arguments], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(json.loads(result.stdout), expected)
        musical_port = self.host_port('musical')
        for command, args in list(TOOLS.values())[:3]:
            result = subprocess.run([sys.executable, str(probe), command, *map(str, args.values()), '--port', str(musical_port)],
                                    env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(json.loads(result.stdout), self.raw(musical_port, command + ' ' + ' '.join(map(str, args.values()))))
        for command, args in list(TOOLS.values())[3:]:
            result = subprocess.run([sys.executable, str(probe), command, *map(str, args.values()), '--port', str(port)],
                                    env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(json.loads(result.stdout), self.raw(port, command + ' ' + ' '.join(map(str, args.values()))))
        before = self.raw(port, 'status')
        for argv in (['patch'], ['patch', '-1'], ['patch', '64'], ['patch', 'True'],
                     ['macro', '0', '5', '0'], ['status', '0'], ['wave', '11', '0', '65536']):
            result = subprocess.run([sys.executable, str(probe), *argv], env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stdout), (2, ''))
            self.assertNotIn(base.TOKEN, result.stderr)
            self.assertEqual(self.raw(port, 'status'), before)
        result = subprocess.run([sys.executable, str(probe), '--help'], capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        for command, _ in TOOLS.values():
            self.assertIn(command, result.stdout)


def base_error():
    return 'Tracker bridge unavailable or returned an invalid reply.'


if __name__ == '__main__':
    unittest.main()
