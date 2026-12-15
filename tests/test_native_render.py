"""Agent WAV render core (Source/LocalAgentRender.h) driven by a portable fake host.

Covers request grammar, validation order, file naming, master-then-channel
sequencing, exact mute save/restore on success/failure/cancel, the write gate
while rendering, status replies and the media directory read from the
environment. The MFC host (CSoundGen, view mutes, Win32 folders) needs the
native Windows build.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ID = 'a' * 32
OTHER = 'b' * 32
TOKEN = '0123456789abcdef' * 2


def wav(track=0, mode='loops', amount=1, identity=ID, job='song-1'):
    return f'cmd render_wav {track} {mode} {amount} {identity} {job}'


def error(code):
    return json.dumps(dict(ok=False, error=code), separators=(',', ':'))


def status(state='idle', job=None, index=0, count=0, current=None, err=None):
    return dict(ok=True, protocol=1, state=state, job=job, file_index=index,
                file_count=count, current=current, error=err)


FILES = ['master.wav', '00 - Pulse 1.wav', '01 - Pulse 2.wav', '02 - Triangle.wav']


class NativeRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'render-host')
        build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                                '-ISource', 'Source/LocalAgentBridge.cpp', 'tests/render_host.cpp', '-o', cls.host],
                               cwd=ROOT, capture_output=True, text=True, timeout=60)
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode, build.stdout, build.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def run_host(self, *lines, env=None):
        result = subprocess.run([self.host], input='\n'.join(lines) + '\n', capture_output=True,
                                text=True, timeout=10, env=env)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        out = result.stdout.splitlines()
        self.assertEqual(len(out), len(lines), out)
        return out

    def json_lines(self, out):
        return [json.loads(line) for line in out]

    def test_initial_status_is_idle(self):
        self.assertEqual(json.loads(self.run_host('cmd render_status')[0]), status())

    def test_grammar_rejections(self):
        bad = [
            'cmd render_wav', 'cmd render_wav 0 loops 1 ' + ID, wav() + ' extra', wav() + ' ',
            wav().replace(' 0 ', ' 00 ', 1), wav().replace(' 0 ', ' -1 ', 1), wav().replace(' 0 ', '  0 ', 1),
            wav(mode='LOOPS'), wav(mode='frames'), wav(amount='01'), wav(amount='1.5'), wav(amount=65536),
            wav(identity='A' * 32), wav(identity='a' * 31), wav(identity='g' * 32),
            wav(job='-song'), wav(job='Song'), wav(job='a_b'), wav(job='a/b'), wav(job='..'),
            wav(job='a' * 49), 'cmd render_status now', 'cmd render_status ',
        ]
        out = self.run_host(*bad, 'log', 'cmd render_status')
        for line, text in zip(out, bad):
            with self.subTest(text=text):
                self.assertEqual(line, error('malformed'))
        self.assertEqual(out[-2], '')
        self.assertEqual(json.loads(out[-1]), status())

    def test_validation_order_and_no_side_effects(self):
        cases = [
            (['set loaded 0'], wav(), 'not_loaded'),
            (['set media 0'], wav(), 'media_unavailable'),
            ([], wav(track=2), 'out_of_range'),
            ([], wav(amount=0), 'out_of_range'),
            ([], wav(amount=17), 'out_of_range'),
            ([], wav(mode='seconds', amount=0), 'out_of_range'),
            ([], wav(mode='seconds', amount=601), 'out_of_range'),
            (['set identity short'], wav(), 'identity_failed'),
            ([], wav(identity=OTHER), 'conflict'),
            (['set busy 1'], wav(), 'busy'),
            (['set mutes '], wav(), 'snapshot_failed'),
            (['set fail_prepare 1'], wav(), 'io_failed'),
        ]
        for setup, command, code in cases:
            with self.subTest(code=code, command=command):
                out = self.run_host('set mutes 010', *setup, command, 'mutes', 'log', 'cmd render_status')
                n = len(setup) + 1
                self.assertEqual(out[n], error(code))
                if setup != ['set mutes ']:
                    self.assertEqual(out[n + 1], '010')
                self.assertNotIn('begin', out[n + 2])
                self.assertNotIn('start', out[n + 2])
                self.assertEqual(json.loads(out[n + 3]), status())

    def test_master_then_each_channel_and_exact_mute_restore(self):
        out = self.run_host('set mutes 010', 'set name 0 Pulse 1', 'set name 1 Pulse 2', 'set name 2 Triangle',
                            wav(track=1, mode='seconds', amount=600), 'mutes', 'log', 'cmd render_status',
                            'tick', 'log', 'cmd render_status', 'mutes',
                            'tick', 'log', 'tick', 'log', 'cmd render_status',
                            'tick', 'log', 'cmd render_status', 'mutes', 'tick', 'log')
        started = json.loads(out[4])
        self.assertEqual(started, dict(ok=True, protocol=1, job='song-1', state='rendering', track=1,
                                       mode='seconds', amount=600, file_count=4, files=FILES))
        self.assertEqual(out[5], '000')
        self.assertEqual(out[6], 'prepare:song-1:4|begin|start:0/4:master.wav:000:t1:seconds600')
        self.assertEqual(json.loads(out[7]), status('rendering', 'song-1', 0, 4, 'master.wav'))
        self.assertEqual(out[9], 'start:1/4:00 - Pulse 1.wav:011:t1:seconds600')
        self.assertEqual(json.loads(out[10]), status('rendering', 'song-1', 1, 4, '00 - Pulse 1.wav'))
        self.assertEqual(out[11], '011')
        self.assertEqual(out[13], 'start:2/4:01 - Pulse 2.wav:101:t1:seconds600')
        self.assertEqual(out[15], 'start:3/4:02 - Triangle.wav:110:t1:seconds600')
        self.assertEqual(json.loads(out[16]), status('rendering', 'song-1', 3, 4, '02 - Triangle.wav'))
        self.assertEqual(out[18], 'end')
        self.assertEqual(json.loads(out[19]), status('done', 'song-1', 4, 4))
        self.assertEqual(out[20], '010')
        self.assertEqual(out[22], '')  # Done is terminal: further ticks do nothing.

    def test_waits_while_the_file_is_still_rendering(self):
        out = self.run_host('set ticks 3', wav(), 'log', 'tick', 'tick', 'log', 'cmd render_status', 'tick', 'log')
        self.assertEqual(out[5], '')
        self.assertEqual(json.loads(out[6])['file_index'], 0)
        self.assertEqual(out[8], 'start:1/4:00 - Pulse 1.wav:011:t0:loops1')

    def test_busy_while_rendering_and_write_gate(self):
        writes = ['cmd set_pitch 0 0 0 0 ' + ID + ' ' + '0' * 24 + ' 1 3',
                  'cmd insert_frame 0 0 ' + ID + ' 6 0000000000',
                  'cmd set_frame_pattern 0 0 0 ' + ID + ' 0 1']
        reads = ['cmd notes 0 0 0 0', 'cmd edit_context 0 0 0 0', 'cmd instruments 0']
        out = self.run_host(*writes, *reads, wav(), wav(job='other'), *writes, *reads,
                            'tick', 'tick', 'tick', 'tick', *writes)
        self.assertEqual(out[:6], ['dispatch'] * 6)
        self.assertTrue(json.loads(out[6])['ok'])
        self.assertEqual(out[7], error('busy'))
        self.assertEqual(out[8:11], [error('busy')] * 3)
        self.assertEqual(out[11:14], ['dispatch'] * 3)
        self.assertEqual(out[-3:], ['dispatch'] * 3)

    def test_first_file_failure_restores_mutes_and_reports_io_failed(self):
        out = self.run_host('set mutes 101', 'set fail_start 0', wav(), 'mutes', 'log', 'cmd render_status',
                            'cmd render_status')
        self.assertEqual(out[2], error('io_failed'))
        self.assertEqual(out[3], '101')
        self.assertEqual(out[4], 'prepare:song-1:4|begin|start:0/4:master.wav:000:t0:loops1|end')
        self.assertEqual(json.loads(out[5]), status('failed', 'song-1', 0, 4, 'master.wav', 'io_failed'))

    def test_mid_run_failure_restores_mutes(self):
        out = self.run_host('set mutes 100', 'set fail_start 2', wav(), 'tick', 'tick', 'mutes', 'log',
                            'cmd render_status')
        self.assertTrue(json.loads(out[2])['ok'])
        self.assertEqual(out[5], '100')
        self.assertTrue(out[6].endswith('start:2/4:01 - Pulse 2.wav:101:t0:loops1|end'), out[6])
        self.assertEqual(json.loads(out[7]), status('failed', 'song-1', 2, 4, '01 - Pulse 2.wav', 'io_failed'))

    def test_document_change_cancels_after_stopping_the_render(self):
        out = self.run_host('set mutes 001', 'set ticks 5', wav(), 'tick', 'log', 'set identity ' + OTHER,
                            'tick', 'log', 'mutes', 'tick', 'log', 'mutes', 'cmd render_status')
        self.assertEqual(out[7], 'stop')
        self.assertEqual(out[8], '000')  # Still rendering: mutes untouched until it stops.
        self.assertEqual(out[10], 'end')
        self.assertEqual(out[11], '001')
        self.assertEqual(json.loads(out[12]), status('failed', 'song-1', 0, 4, 'master.wav', 'cancelled'))

    def test_unloaded_document_cancels(self):
        out = self.run_host('set mutes 011', wav(), 'tick', 'set loaded 0', 'tick', 'log', 'cmd render_status')
        self.assertEqual(out[5].split('|')[-1], 'end')
        self.assertEqual(json.loads(out[6])['error'], 'cancelled')

    def test_abort_stops_and_restores_immediately(self):
        out = self.run_host('set mutes 110', wav(), 'tick', 'abort', 'log', 'mutes', 'cmd render_status', 'abort',
                            'log')
        self.assertTrue(out[4].endswith('stop|end'), out[4])
        self.assertEqual(out[5], '110')
        self.assertEqual(json.loads(out[6]), status('failed', 'song-1', 1, 4, '00 - Pulse 1.wav', 'cancelled'))
        self.assertEqual(out[8], '')

    def test_new_job_after_done(self):
        out = self.run_host(wav(), 'tick', 'tick', 'tick', 'tick', wav(job='take-2', mode='loops', amount=16),
                            'cmd render_status')
        self.assertEqual(json.loads(out[5])['job'], 'take-2')
        self.assertEqual(json.loads(out[6]), status('rendering', 'take-2', 0, 4, 'master.wav'))

    def test_file_names_are_safe_ascii(self):
        out = self.run_host('file 0 ignored', 'file 1 Pulse 1', 'file 28 VRC6 Sawtooth',
                            'file 3 a/b\\c:d*e?f"g<h>i|j', 'file 2 \u00e9t\u00e9', 'file 2 trail. ',
                            'file 2 ', 'file 2 ' + 'x' * 40)
        self.assertEqual(out, ['master.wav', '00 - Pulse 1.wav', '27 - VRC6 Sawtooth.wav',
                               '02 - a_b_c_d_e_f_g_h_i_j.wav', '01 - __t__.wav', '01 - trail__.wav',
                               '01 - Channel.wav', '01 - ' + 'x' * 32 + '.wav'])

    def test_stale_output_matcher(self):
        names = {'master.wav': 1, '00 - Pulse 1.wav': 1, '27 - x.wav': 1, '0 - x.wav': 0, '00 - .wav': 0,
                 '00 - x.wavx': 0, 'notes.wav': 0, '100 - x.wav': 0, 'master.wav.bak': 0, 'Master.wav': 0,
                 'a0 - x.wav': 0, '00 -x.wav': 0, 'master.WAV': 0}
        out = self.run_host(*(f'outname {name}' for name in names))
        self.assertEqual(dict(zip(names, map(int, out))), names)

    def free_port(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            return probe.getsockname()[1]

    def test_media_directory_from_environment(self):
        cases = {
            'Z:\\home\\user\\repo\\artifacts\\agent-media': 'Z:\\home\\user\\repo\\artifacts\\agent-media',
            'c:\\media\\': 'c:\\media',
            'relative\\media': '', 'Z:\\a\\..\\b': '', 'Z:/a/b': '', '': '', 'Z:': '', '\\\\server\\share': '',
            'Z:\\' + 'a' * 1100: '', 'Z:\\a\tb': '',
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                env = dict(os.environ, DNFT_BRIDGE_PORT=str(self.free_port()), DNFT_BRIDGE_TOKEN=TOKEN,
                           DNFT_AGENT_MEDIA_DIR=value)
                self.assertEqual(self.run_host('env', env=env), ['started:' + expected])
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(self.free_port()), DNFT_BRIDGE_TOKEN=TOKEN)
        env.pop('DNFT_AGENT_MEDIA_DIR', None)
        self.assertEqual(self.run_host('env', env=env), ['started:'])
        env = dict(os.environ, DNFT_AGENT_MEDIA_DIR='Z:\\media')
        env.pop('DNFT_BRIDGE_PORT', None)
        env.pop('DNFT_BRIDGE_TOKEN', None)
        self.assertEqual(self.run_host('env', env=env), ['not_started:'])


if __name__ == '__main__':
    unittest.main()
