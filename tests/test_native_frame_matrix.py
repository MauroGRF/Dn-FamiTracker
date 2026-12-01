"""Production public TCP with synthetic, nonallocating backing storage (not MFC)."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_local_agent_bridge as transport


class FrameMatrixTests(unittest.TestCase):
    start = transport.BridgeTests.start
    stop = staticmethod(transport.BridgeTests.stop)
    connect = transport.BridgeTests.connect
    exchange = transport.BridgeTests.exchange

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'frame-host')
        # Compile the exact production resolver, excluding unrelated constexpr Effects()
        # which relies on native compiler/PCH behavior. No modeled effect mapping.
        resolver = Path(cls.scratch.name) / 'resolver.cpp'
        source = (transport.ROOT / 'Source/FamiTrackerTypes.cpp').read_text()
        resolver.write_text('#include "FamiTrackerTypes.h"\n' +
                            source[source.index('effect_t GetEffectFromChar('):])
        subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-ISource', 'Source/LocalAgentBridge.cpp',
                        str(resolver), 'tests/frame_matrix_host.cpp',
                        '-o', cls.host], cwd=transport.ROOT, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def open(self, token=transport.TOKEN):
        process, port, line = self.start(token=token)
        self.assertEqual(line, 'ready')
        self.assertIsNone(process.poll())
        return port

    def request(self, port, command, token=transport.TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 32768)
        self.assertEqual(raw.count(b'\n'), 1)
        self.assertTrue(raw.endswith(b'\n'))
        return json.loads(raw)

    def test_dispatch_out_of_range(self):
        port = self.open()
        self.assertEqual(self.request(port, 'frame_matrix 20 0 0 256 0000000'),
                         dict(ok=False, error='out_of_range'))

    def command(self, track=0, frame=0, start=0, end=256, mask='000001f'):
        return f'frame_matrix {track} {frame} {start} {end} {mask}'

    def test_endpoints_metadata_and_exact_bytes(self):
        port = self.open()
        for start, end, last in [(0, 256, 63), (0, 9, 9), (50, 256, 63), (13, 17, 17)]:
            with self.subTest(start=start, end=end):
                before = self.request(port, 'status')
                page = self.request(port, self.command(start=start, end=end))
                self.assertTrue(page['ok'])
                self.assertEqual({k: page[k] for k in ('protocol', 'document_id', 'track', 'frame',
                    'track_count', 'frame_count', 'channel_count', 'pattern_length',
                    'requested_start', 'requested_end', 'row_start', 'row_end', 'next_row', 'encoding')},
                    dict(protocol=1, document_id='a'*32, track=0, frame=0, track_count=20,
                         frame_count=3, channel_count=28, pattern_length=64, requested_start=start,
                         requested_end=last, row_start=start, row_end=last, next_row=None,
                         encoding='cell12hex-row-major'))
                self.assertEqual(page['channels'], [dict(channel=c, id=c, chip=0,
                    pattern=c, effect_columns=c % 4 + 1) for c in range(5)])
                expected = bytearray()
                for row in range(start, last + 1):
                    for c in range(5):
                        i = (row + 2*c) % 256
                        expected.extend(x % 256 for x in [i, i+1, i+2, i+3,
                            i, 255-i, i+1, 254-i, i+2, 253-i, i+3, 252-i])
                self.assertEqual(page['data'], expected.hex())
                after = self.request(port, 'status')
                self.assertEqual(after.pop('reads') - before.pop('reads'), (last-start+1)*5)
                self.assertEqual(after, before)

    def test_all_mask_sorted_and_paging_no_gaps(self):
        port = self.open()
        zero = self.request(port, self.command(track=1, end=0, mask='0000000'))
        explicit = self.request(port, self.command(track=1, end=0, mask='fffffff'))
        self.assertEqual(zero, explicit)
        sparse = self.request(port, self.command(end=0, mask='0000015'))
        self.assertEqual([c['channel'] for c in sparse['channels']], [0, 2, 4])
        row, pages, total = 0, 0, 0
        before = self.request(port, 'status')
        while row is not None:
            page = self.request(port, self.command(track=1, start=row, mask='0000000'))
            self.assertTrue(page['ok'])
            self.assertEqual(page['row_start'], total)
            count = min(18, 256-total)
            self.assertEqual(page['row_end'], total+count-1)
            self.assertEqual(len(page['data']), count*28*24)
            total += count
            self.assertEqual(page['next_row'], total if total < 256 else None)
            row = page['next_row']
            pages += 1
        self.assertEqual((pages, total), (15, 256))
        after = self.request(port, 'status')
        self.assertEqual(after.pop('reads') - before.pop('reads'), 256*28)
        self.assertEqual(after, before)

    def test_strict_syntax_and_bounds_leave_storage_unchanged(self):
        port = self.open()
        malformed = ['frame_matrix', 'frame_matrix 0 0 0 256',
            'frame_matrix 0 0 0 256 0000000 extra', 'frame_matrix 00 0 0 256 0000000',
            'frame_matrix +0 0 0 256 0000000', 'frame_matrix 0  0 0 256 0000000',
            'frame_matrix 0 0 0 256 FFFFFFF', 'frame_matrix 0 0 0 256 000000',
            'frame_matrix 0 0 0 256 00000000', 'frame_matrix 65536 0 0 256 0000000',
            'frame_matrix 999999999999999999999 0 0 256 0000000',
            'frame_matrix 0 0 0 256 0000000\r', 'frame_matrix 0 0 0 256 0000000\0']
        bounds = [self.command(track=20), self.command(frame=3), self.command(start=64),
                  self.command(end=64), self.command(start=10, end=9), self.command(end=257),
                  self.command(track=2, mask='0000020')]
        metadata = [self.command(track=t) for t in (3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 17, 18, 19)]
        for commands, error in [(malformed, 'malformed'), (bounds, 'out_of_range'),
                                (metadata, 'snapshot_failed')]:
            for command in commands:
                with self.subTest(command=repr(command)):
                    before = self.request(port, 'status')
                    self.assertEqual(self.request(port, command), dict(ok=False, error=error))
                    self.assertEqual(self.request(port, 'status'), before)
        for track, error in [(14, 'identity_failed'), (15, 'busy'), (65534, 'not_loaded')]:
            before = self.request(port, 'status')
            self.assertEqual(self.request(port, self.command(track=track)), dict(ok=False, error=error))
            self.assertEqual(self.request(port, 'status'), before)
        before = self.request(port, 'status')
        self.assertEqual(self.request(port, self.command(), token='b'*64),
                         dict(ok=False, error='unauthorized'))
        self.assertEqual(self.request(port, 'status'), before)

    def test_unallocated_mapping_and_failed_read_whole_page(self):
        port = self.open()
        before = self.request(port, 'status')
        page = self.request(port, self.command(frame=2, start=0, end=63))
        self.assertEqual(page['data'], '000040100000000000000000' * 320)
        self.assertEqual([c['pattern'] for c in page['channels']], [254]*5)
        self.assertEqual(page['effect_legend'], [])
        mapped = self.request(port, self.command(track=1, frame=1, end=0))
        self.assertEqual([c['pattern'] for c in mapped['channels']], [1, 2, 3, 4, 5])
        self.assertEqual(mapped['data'][:24], '0102030401fe02fd03fc04fb')
        self.assertEqual(self.request(port, self.command(track=11, end=3)),
                         dict(ok=False, error='snapshot_failed'))
        after = self.request(port, 'status')
        self.assertGreater(after.pop('reads'), before.pop('reads'))
        self.assertEqual(after, before)

    def test_native_roundtrip_effect_legend_all_bytes(self):
        port = self.open()
        # One channel covers all 256 byte IDs and parameters, including NONE+FF.
        for channel, chip, accepted, rejected in [(0, 0, 8, 26), (19, 4, 26, 8),
                (20, 2, 34, 8), (26, 32, 30, 8), (11, 16, 39, 15)]:
            page = self.request(port, self.command(track=1, mask=f'{1<<channel:07x}'))
            legend = page['effect_legend']
            self.assertEqual(len(legend), 1)
            self.assertEqual(legend[0]['chip'], chip)
            entries = {e['id']: e['letter'] for e in legend[0]['effects']}
            self.assertIn(accepted, entries)
            self.assertNotIn(rejected, entries)
            self.assertNotIn(0, entries)
            self.assertNotIn(7, entries)
            self.assertNotIn(255, entries)
            self.assertEqual(len(page['data']), 256*24)
            expected = bytearray()
            for row in range(256):
                i = (row + 2*channel) % 256
                expected.extend(x % 256 for x in [i, i+1, i+2, i+3,
                    i, 255-i, i+1, 254-i, i+2, 253-i, i+3, 252-i])
            self.assertEqual(page['data'], expected.hex())

    def test_transport_caps_framing_and_partial_receive(self):
        port = self.open(token='f'*128)
        command = self.command(track=1, mask='0000000')
        connection = self.connect(port)
        connection.sendall(('f'*128 + '\t' + command[:10]).encode())
        connection.sendall((command[10:] + '\n').encode())
        raw = bytearray()
        while True:
            chunk = connection.recv(17)
            if not chunk:
                break
            raw.extend(chunk)
        self.assertGreater(len(raw), 2048)
        self.assertLessEqual(len(raw), 32768)
        self.assertTrue(json.loads(raw)['ok'])
        self.assertEqual(self.request(port, 'notes 0 0 0 0', token='f'*128)['ok'], True)
        for payload, error in [(('f'*128+'\t'+command+'\r\n').encode(), 'malformed'),
                               (('f'*128+'\t'+command+'\nextra').encode(), 'malformed'),
                               (b'x'*257, 'too_large')]:
            self.assertEqual(self.exchange(port, payload),
                             f'{{"ok":false,"error":"{error}"}}\n'.encode())

    def test_exact_reply_limits_and_invalid_callback_newline(self):
        port = self.open()
        for verb, limit in [('notes', 2048), ('frame_matrix', 32768)]:
            for size in (limit-1, limit):
                command = (f'notes 60 0 0 {size}' if verb == 'notes' else
                           self.command(track=60, start=size))
                raw = self.exchange(port, f'{transport.TOKEN}\t{command}\n'.encode())
                if size < limit:
                    self.assertEqual(len(raw), limit)
                    self.assertEqual(json.loads(raw), dict(pad='x'*(size-10)))
                else:
                    self.assertEqual(raw, b'{"ok":false,"error":"snapshot_failed"}\n')
        self.assertEqual(self.request(port, self.command(track=61)),
                         dict(ok=False, error='snapshot_failed'))


if __name__ == '__main__':
    unittest.main()
