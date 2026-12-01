"""Public bridge tests: synthetic document, production parser and serializer (not MFC)."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_local_agent_bridge as transport

TOKEN = transport.TOKEN


class MusicalTests(unittest.TestCase):
    start = transport.BridgeTests.start
    stop = staticmethod(transport.BridgeTests.stop)
    connect = transport.BridgeTests.connect
    exchange = transport.BridgeTests.exchange

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'musical-host')
        subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-ISource', 'Source/LocalAgentBridge.cpp',
                        'tests/musical_inspection_host.cpp', '-o', cls.host],
                       cwd=transport.ROOT, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def request(self, port, command, token=TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 2048)
        self.assertTrue(raw.endswith(b'\n'))
        self.assertEqual(raw.count(b'\n'), 1)
        return json.loads(raw)

    def open_host(self):
        process, port, line = self.start()
        self.assertEqual(line, 'ready')
        self.assertIsNone(process.poll())
        return port

    def test_context_pages_and_track_identity(self):
        port = self.open_host()
        result = self.request(port, 'context 1 4')
        self.assertEqual(result, dict(ok=True, protocol=1, track=1, track_count=2,
            channel_count=5, pattern_length=7, frame_count=19, tempo=151,
            speed=6, groove=True, start=4, next=None,
            channels=[dict(channel=4, id=14, chip=16, effect_columns=1)]))
        first = self.request(port, 'context 0 0')
        self.assertEqual((len(first['channels']), first['next']), (4, 4))
        self.assertEqual([c['effect_columns'] for c in first['channels']], [1, 2, 3, 4])

    def test_order_pages_distinguish_track_channel_pattern(self):
        port = self.open_host()
        for track, channel in [(0, 0), (1, 4)]:
            result = self.request(port, f'order {track} {channel} 16')
            self.assertEqual(result, dict(ok=True, protocol=1, track=track,
                channel=channel, frame_count=19, start=16, next=None,
                patterns=[(track * 50 + channel * 20 + f) % 256 for f in range(16, 19)]))
        self.assertEqual(self.request(port, 'order 0 0 0')['next'], 16)

    def test_notes_raw_special_empty_echo_and_effects(self):
        port = self.open_host()
        result = self.request(port, 'notes 1 4 255 0')
        self.assertEqual({k: v for k, v in result.items() if k != 'rows'},
                         dict(ok=True, protocol=1, track=1, channel=4, pattern=255,
                              pattern_length=7, start=0, next=4))
        self.assertEqual([r['note'] for r in result['rows']], [0, 13, 14, 15])
        for row, note in enumerate(result['rows']):
            self.assertEqual(note, dict(row=row, note=[0, 13, 14, 15][row],
                octave=row, instrument=255, volume=16,
                effects=[dict(id=0, letter=None, param=0),
                         dict(id=1, letter='F', param=255),
                         dict(id=26, letter='H', param=128),
                         dict(id=255, letter=None, param=255)]))
        tail = self.request(port, 'notes 1 0 255 4')
        self.assertEqual((len(tail['rows']), tail['next']), (3, None))

    def test_empty_reads_do_not_allocate_or_modify(self):
        port = self.open_host()
        before = self.request(port, 'status')
        for _ in range(2):
            page = self.request(port, 'notes 0 0 254 0')
            self.assertEqual(page['rows'][0], dict(row=0, note=0, octave=0,
                instrument=64, volume=16,
                effects=[dict(id=0, letter=None, param=0)] * 4))
        after = self.request(port, 'status')
        self.assertEqual((after['allocations'], after['modified']),
                         (before['allocations'], before['modified']))

    def test_rejections_leave_counters_and_data_unchanged(self):
        port = self.open_host()
        cases = [('context', 'malformed'), ('context 0', 'malformed'),
                 ('context 00 0', 'malformed'), ('context -1 0', 'malformed'),
                 ('context +1 0', 'malformed'), ('context 0  0', 'malformed'),
                 ('context 0 0 ', 'malformed'), ('context 0 0 extra', 'malformed'),
                 ('context 65536 0', 'malformed'), ('context 0 0\r', 'malformed'),
                 ('notes 0 0 0 0\x00', 'malformed'),
                 ('notes 0 0 0 0 0000000', 'malformed'),
                 ('notes 0 0 0 0000000', 'malformed'),
                 ('context 2 0', 'out_of_range'), ('context 0 5', 'out_of_range'),
                 ('order 0 5 0', 'out_of_range'), ('order 0 0 19', 'out_of_range'),
                 ('notes 2 0 0 0', 'out_of_range'), ('notes 0 5 0 0', 'out_of_range'),
                 ('notes 0 0 256 0', 'out_of_range'), ('notes 1 0 0 7', 'out_of_range'),
                 ('notes 0 0 0 256', 'out_of_range'),
                 ('save', 'unknown_command')]
        before = self.request(port, 'status')
        for command, code in cases:
            with self.subTest(command=command):
                self.assertEqual(self.request(port, command), dict(ok=False, error=code))
                self.assertEqual(self.request(port, 'status'), before)
        self.assertEqual(self.request(port, 'notes 0 0 0 0', 'b' * 64),
                         dict(ok=False, error='unauthorized'))
        self.assertEqual(self.request(port, 'status'), before)
        self.assertEqual(self.request(port, 'ping'), dict(ok=True, protocol=1, reply='pong'))

    def test_worst_case_page_and_final_row(self):
        port = self.open_host()
        page = self.request(port, 'notes 0 0 253 252')
        self.assertEqual(len(page['rows']), 4)
        self.assertEqual(page['rows'][0]['note'], 255)
        self.assertEqual([r['row'] for r in page['rows']], [252, 253, 254, 255])
        self.assertIsNone(page['next'])
        page = self.request(port, 'notes 0 0 253 255')
        self.assertEqual(([r['row'] for r in page['rows']], page['next']), ([255], None))


if __name__ == '__main__':
    unittest.main()
