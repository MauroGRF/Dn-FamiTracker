"""Public TCP contract; synthetic data does not prove native execution/allocation safety."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_local_agent_bridge as transport


class InstrumentTests(unittest.TestCase):
    start = transport.BridgeTests.start
    stop = staticmethod(transport.BridgeTests.stop)
    connect = transport.BridgeTests.connect
    exchange = transport.BridgeTests.exchange

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'instrument-host')
        subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                        '-ISource', 'Source/LocalAgentBridge.cpp',
                        'tests/instrument_inspection_host.cpp', '-o', cls.host],
                       cwd=transport.ROOT, check=True, timeout=15)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def open_host(self):
        process, port, line = self.start()
        self.assertEqual(line, 'ready')
        self.assertIsNone(process.poll())
        return port

    def request(self, port, command, token=transport.TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 2048)
        self.assertEqual(raw.count(b'\n'), 1)
        self.assertTrue(raw.endswith(b'\n'))
        raw.decode('ascii')
        return json.loads(raw)

    def test_catalogue_sparse_names_and_byte_budget(self):
        port = self.open_host()
        start, found = 0, []
        while start is not None:
            page = self.request(port, f'instruments {start}')
            self.assertEqual((page['ok'], page['protocol'], page['start']), (True, 1, start))
            self.assertEqual(len(page['instruments']), 1)
            found.extend(page['instruments'])
            start = page['next']
        self.assertEqual([(i['slot'], i['type']) for i in found],
                         [(0, 1), (3, 2), (7, 3), (11, 4), (31, 5), (63, 6)])
        self.assertEqual(found[0]['name'], 'café "\\\n🎵')
        self.assertEqual(found[-1]['name'], '\uffff' * 127)
        self.assertEqual(self.request(port, 'instruments 62')['instruments'], [found[-1]])

    def test_macros_all_applicable_types_shared_disabled_and_empty(self):
        port = self.open_host()
        before = self.request(port, 'status')
        for slot, kind in [(0, 1), (3, 2), (11, 4), (31, 5), (63, 6)]:
            for repeat in range(2):
                with self.subTest(slot=slot, repeat=repeat):
                    page = self.request(port, f'macro {slot} 0 240')
                    self.assertEqual(page, dict(ok=True, protocol=1, slot=slot, type=kind,
                        sequence_type=0, enabled=True, index=None if kind == 4 else 127,
                        present=True, count=252, loop=251, release=250, setting=3,
                        start=240, next=None, items=[-128, 127] * 6))
            empty = self.request(port, f'macro {slot} 1 0')
            self.assertEqual((empty['enabled'], empty['count'], empty['items'], empty['next']),
                             (False, 0, [], None))
            self.assertEqual(self.request(port, f'macro {slot} 0 0')['next'], 16)
            absent = self.request(port, f'macro {slot} 2 0')
            self.assertEqual((absent['present'], absent['count'], absent['loop'],
                              absent['release'], absent['items'], absent['next']),
                             (False, 0, 4294967295, 4294967295, [], None))
            if kind != 4:
                disabled = self.request(port, f'macro {slot} 3 240')
                self.assertFalse(disabled['enabled'])
                self.assertEqual(disabled['items'], [-128, 127] * 6)
                self.assertEqual(disabled['index'], 127)
        after = self.request(port, 'status')
        self.assertEqual((after['allocations'], after['modified']),
                         (before['allocations'], before['modified']))

    def test_dpcm_endpoints_raw_metadata_and_off_by_one(self):
        port = self.open_host()
        first = self.request(port, 'dpcm 0 0')
        self.assertEqual((first['count'], first['next']), (96, 8))
        self.assertEqual(first['keys'][0], dict(key=0, sample_index=1, sample_slot=0,
            pitch=255, loop=True, loop_offset=255, delta=255))
        self.assertIsNone(first['keys'][1]['sample_slot'])
        tail = self.request(port, 'dpcm 0 95')
        self.assertEqual(tail['keys'], [dict(key=95, sample_index=64, sample_slot=63,
            pitch=255, loop=True, loop_offset=255, delta=255)])
        self.assertIsNone(tail['next'])

    def test_patch_fds_and_non_fds_wave_sizes(self):
        port = self.open_host()
        self.assertEqual(self.request(port, 'patch 7'), dict(ok=True, protocol=1,
            slot=7, type=3, patch=15, registers=list(range(255, 247, -1))))
        fds = self.request(port, 'wave 11 0 60')
        self.assertEqual(fds, dict(ok=True, protocol=1, slot=11, type=4, wave=0,
            wave_size=64, wave_count=1, start=60, next=None, items=[60, 61, 62, 63]))
        mod = self.request(port, 'modulation 11 30')
        self.assertEqual(mod, dict(ok=True, protocol=1, slot=11, type=4, enabled=True,
            speed=4095, depth=63, delay=255, count=32, start=30, next=None, items=[6, 7]))
        wave = self.request(port, 'wave 31 63 224')
        self.assertEqual(wave, dict(ok=True, protocol=1, slot=31, type=5, wave=63,
            wave_size=236, wave_count=64, wave_position=17, start=224, next=None,
            items=[(63 + i) % 16 for i in range(224, 236)]))
        self.assertEqual(self.request(port, 'wave 31 0 0')['next'], 16)
        self.assertEqual(self.request(port, 'modulation 11 0')['next'], 16)

    def test_rejections_leave_payload_counters_and_state_unchanged(self):
        port = self.open_host()
        baseline = self.request(port, 'patch 7')
        before = self.request(port, 'status')
        cases = [('instruments 64', 'out_of_range'), ('macro 64 0 0', 'out_of_range'),
                 ('patch 1', 'missing_instrument'), ('patch 0', 'inapplicable'),
                 ('macro 7 0 0', 'inapplicable'), ('macro 11 3 0', 'out_of_range'),
                 ('macro 0 5 0', 'out_of_range'), ('macro 0 0 252', 'out_of_range'),
                 ('macro 0 1 1', 'out_of_range'), ('dpcm 3 0', 'inapplicable'),
                 ('dpcm 0 96', 'out_of_range'), ('wave 0 0 0', 'inapplicable'),
                 ('wave 11 1 0', 'out_of_range'), ('wave 11 0 64', 'out_of_range'),
                 ('wave 31 64 0', 'out_of_range'), ('wave 31 0 236', 'out_of_range'),
                 ('modulation 31 0', 'inapplicable'), ('modulation 11 32', 'out_of_range')]
        for verb, args in [('instruments', '0'), ('patch', '7'), ('macro', '0 0 0'),
                           ('dpcm', '0 0'), ('wave', '11 0 0'), ('modulation', '11 0')]:
            for bad in ['', args + ' ', args + ' 0', '0' + args, '-' + args,
                        '+' + args, '65536' + args[1:]]:
                cases.append((f'{verb} {bad}', 'malformed'))
        # Header inspection is not item payload access; rejected requests read no items.
        for command, error in cases:
            with self.subTest(command=command):
                self.assertEqual(self.request(port, command), dict(ok=False, error=error))
                after = self.request(port, 'status')
                self.assertEqual(after, before)
        self.assertEqual(self.request(port, 'patch 7', 'b' * 64),
                         dict(ok=False, error='unauthorized'))
        self.assertEqual(self.request(port, 'status'), before)
        self.assertEqual(self.request(port, 'patch 7'), baseline)
        self.assertEqual(self.request(port, 'ping'), dict(ok=True, protocol=1, reply='pong'))


if __name__ == '__main__':
    unittest.main()
