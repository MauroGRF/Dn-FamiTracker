"""corrscope oscilloscope jobs: option validation, YAML, backgrounds and the async runner.

A fake corrscope command (DNFT_CORRSCOPE_CMD) stands in for Wine; nothing here runs Wine.
"""
import json
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import dnft_media as media
import dnft_oscilloscope as osc

FAKE_CORRSCOPE = r'''
import sys
from pathlib import Path
args = sys.argv[1:]
assert len(args) == 3 and args[1] == '-r', args
config = Path(args[0]).read_text(encoding='utf-8')
assert config.startswith('!Config\n'), config[:40]
for line in config.splitlines():
    if 'wav_path:' in line:
        wav = line.split('wav_path:', 1)[1].strip().strip('"')
        assert Path(wav).is_file(), wav
print('fake corrscope rendering', args[2])
Path(args[2]).write_bytes(b'\x00\x00\x00\x18ftypmp42 fake video')
'''


class OscilloscopeTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name) / 'agent-media'
        self.saved = {k: os.environ.get(k) for k in ('DNFT_MEDIA_ROOT', 'DNFT_CORRSCOPE_CMD')}
        os.environ['DNFT_MEDIA_ROOT'] = str(self.root)
        fake = Path(self.scratch.name) / 'fake_corrscope.py'
        fake.write_text(FAKE_CORRSCOPE)
        self.use_cmd([sys.executable, str(fake)])

    def tearDown(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.scratch.cleanup()

    def use_cmd(self, argv):
        os.environ['DNFT_CORRSCOPE_CMD'] = json.dumps(argv)

    def job(self, names, master=True, job='song'):
        folder = media.job_dir(job, create=True) / 'wav'
        folder.mkdir(parents=True, exist_ok=True)
        for index, name in enumerate(names):
            (folder / f'{index:02d} - {name}.wav').write_bytes(b'RIFF')
        if master:
            (folder / 'master.wav').write_bytes(b'RIFF')
        return job

    def wait(self, job):
        for _ in range(200):
            state = osc.status(job)
            if state['status'] != 'running':
                return state
            time.sleep(0.05)
        self.fail('oscilloscope task did not finish')

    def pcm(self, name, sections, job='song'):
        """16-bit mono square wave; sections are (seconds, amplitude 0..1)."""
        folder = media.job_dir(job, create=True) / 'wav'
        folder.mkdir(parents=True, exist_ok=True)
        with wave.open(str(folder / name), 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            for seconds, amplitude in sections:
                level = int(amplitude * 32767)
                out.writeframes(struct.pack('<40h', *[level] * 20, *[-level] * 20) * int(seconds * 200))

    # amplification --------------------------------------------------------

    def gains(self, options):
        result = osc.start('song', options)
        self.assertEqual(self.wait('song')['status'], 'done')
        text = (media.job_dir('song') / 'video' / 'video.yaml').read_text()
        lines = [float(l.split(':')[1]) for l in text.splitlines() if l.startswith('  amplification:')]
        self.assertEqual(lines, result['amplification'])
        return lines

    def test_auto_amplification_fills_cells_and_explicit_values_win(self):
        self.pcm('00 - Pulse 1.wav', [(1, 0.1)])
        self.pcm('01 - Triangle.wav', [(1, 0.3), (3, 0)])  # Silence does not inflate the gain.
        self.pcm('02 - DPCM.wav', [(1, 0)])
        quiet, triangle, silent = self.gains({})
        self.assertAlmostEqual(quiet * 0.1, 0.9, places=1)
        self.assertAlmostEqual(triangle * 0.3, 0.9, places=1)
        self.assertEqual(silent, 1.0)
        self.assertEqual(self.gains({'amplification': 2.5}), [2.5] * 3)
        self.assertEqual(self.gains({'amplification': [1, 2, 3]}), [1, 2, 3])

    def test_auto_amplification_measures_the_selected_range_and_is_capped(self):
        self.pcm('00 - Pulse 1.wav', [(1, 0.9), (1, 0.3), (1, 0.001)])
        self.assertAlmostEqual(self.gains({'begin_time': 1, 'end_time': 2})[0], 3, places=1)
        self.assertEqual(self.gains({'begin_time': 2}), [osc.MAX_AUTO_GAIN])

    # validation -----------------------------------------------------------

    def test_defaults_and_adaptive_layout(self):
        opts = osc.validate({}, channel_count=3, has_master=True)
        self.assertEqual((opts['name'], opts['width'], opts['height'], opts['fps']), ('video', 1280, 720, 60))
        self.assertEqual(opts['layout'], {'orientation': 'v', 'ncols': 1})
        self.assertEqual(opts['channels'], [0, 1, 2])
        self.assertTrue(opts['include_master_audio'])
        self.assertEqual(len(opts['colors']), 3)
        self.assertEqual(len(set(opts['colors'])), 3)
        self.assertEqual(osc.validate({}, channel_count=4)['layout'], {'orientation': 'v', 'ncols': 1})
        self.assertEqual(osc.validate({}, channel_count=5)['layout'], {'orientation': 'v', 'ncols': 2})
        self.assertEqual(osc.validate({'channels': [0, 4]}, channel_count=8)['layout']['ncols'], 1)
        self.assertFalse(osc.validate({}, channel_count=2, has_master=False)['include_master_audio'])
        mono = osc.validate({'palette': 'mono'}, channel_count=3)['colors']
        self.assertEqual(len(set(mono)), 1)

    def test_validation_rejections(self):
        bad = [
            {'bogus': 1},
            {'name': 'Bad Name'}, {'name': ''}, {'name': 3},
            {'width': 100}, {'width': 4000}, {'width': True}, {'width': 1280.0}, {'width': '1280'},
            {'height': 100}, {'height': 3000},
            {'fps': 24}, {'fps': True},
            {'layout': {'orientation': 'd', 'ncols': 1}},
            {'layout': {'ncols': 1, 'nrows': 1}}, {'layout': {'orientation': 'v'}},
            {'layout': {'ncols': 0}}, {'layout': {'nrows': 9}}, {'layout': {'ncols': True}},
            {'layout': {'ncols': 1, 'extra': 1}}, {'layout': 'v'},
            {'line_width': 0.1}, {'line_width': 7}, {'line_width': True},
            {'background': 'red'}, {'background': '#12345'}, {'background': '#gggggg'},
            {'background': {'gradient': ['#000000']}},
            {'background': {'gradient': ['#000000', '#ffffff'], 'direction': 'diagonal'}},
            {'background': {'gradient': ['#000000', '#ffffff'], 'image': 'a.png'}},
            {'background': {'image': '../x.png'}}, {'background': {'image': 'sub/x.png'}},
            {'background': {'image': 'x\\y.png'}}, {'background': {'image': 'x.gif'}},
            {'background': {'image': '.png'}}, {'background': 5},
            {'grid_color': 'blue'}, {'midline_color': '#fff'},
            {'palette': 'rainbow'}, {'colors': ['#ffffff']}, {'colors': ['#ffffff', 'x', '#000000']},
            {'labels': ['a', 'b']}, {'labels': ['a', 'b', 3]}, {'labels': ['a', 'b', 'x' * 65]},
            {'labels': ['a', 'b', 'c\nd']},
            {'channels': []}, {'channels': [0, 0]}, {'channels': [3]}, {'channels': [-1]},
            {'channels': [True]}, {'channels': 0},
            {'begin_time': -1}, {'begin_time': True}, {'begin_time': 2, 'end_time': 2},
            {'end_time': 0}, {'end_time': '5'},
            {'amplification': 0}, {'amplification': 101}, {'amplification': True}, {'amplification': 'loud'},
            {'amplification': [1, 2]}, {'amplification': [1, 2, 'auto']}, {'amplification': None},
            {'label_size': 7}, {'label_size': 73}, {'label_size': 20.5},
            {'include_master_audio': 1},
        ]
        for options in bad:
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    osc.validate(options, channel_count=3, has_master=True)
        with self.assertRaises(ValueError):
            osc.validate({'include_master_audio': True}, channel_count=3, has_master=False)
        with self.assertRaises(ValueError):
            osc.validate([], channel_count=3)

    def test_valid_customization_is_normalized(self):
        opts = osc.validate({
            'name': 'clip-2', 'width': 1920, 'height': 1080, 'fps': 30,
            'layout': {'orientation': 'h', 'nrows': 2}, 'line_width': 2,
            'channels': [2, 0], 'colors': ['#AABBCC', '#000000'], 'labels': ['Tri', 'Lead'],
            'begin_time': 1.5, 'end_time': 4, 'label_size': 32, 'include_master_audio': False,
            'background': {'gradient': ['#000000', '#203040']},
        }, channel_count=3, has_master=True)
        self.assertEqual(opts['layout'], {'orientation': 'h', 'nrows': 2})
        self.assertEqual(opts['channels'], [2, 0])
        self.assertEqual(opts['colors'], ['#aabbcc', '#000000'])
        self.assertEqual(opts['background'], {'gradient': ['#000000', '#203040'], 'direction': 'vertical'})

    # YAML -----------------------------------------------------------------

    def test_yaml_content_order_labels_colors_and_quoting(self):
        self.job(['Pulse 1', 'Triangle', 'Noise'])
        result = osc.start('song', {'channels': [2, 0], 'colors': ['#112233', '#445566'],
                                    'labels': ['Noise: "hat" ñ', "It's pulse"],
                                    'background': '#10131c', 'end_time': 3})
        self.assertEqual(result['channels'], ['Noise: "hat" ñ', "It's pulse"])
        self.assertEqual(result['config'], 'song/video/video.yaml')
        text = (self.root / 'song' / 'video' / 'video.yaml').read_text(encoding='utf-8')
        for tag in ('!Config', '!Flatten SumAvg', '!CorrelationTriggerConfig', '!SpectrumConfig {}',
                    '!ChannelConfig', '!LayoutConfig', '!RendererConfig', '!Font', '!LabelPosition LeftTop'):
            self.assertIn(tag, text)
        self.assertIn('master_audio: "../wav/master.wav"', text)
        self.assertIn('end_time: 3', text)
        noise = text.index('wav_path: "../wav/02 - Noise.wav"')
        pulse = text.index('wav_path: "../wav/00 - Pulse 1.wav"')
        self.assertLess(noise, pulse)
        self.assertNotIn('01 - Triangle', text)
        self.assertIn('label: "Noise: \\"hat\\" \\u00f1"', text)
        self.assertIn('label: "It\'s pulse"', text)
        self.assertIn('line_color: "#112233"', text)
        self.assertIn('bg_color: "#10131c"', text)
        self.assertIn('bg_image: ""', text)
        self.assertIn('  ncols: 1\n', text)
        self.assertNotIn('nrows', text)
        self.assertEqual(len(text.split('pitch_colors:')[1].split('grid_color')[0].split('\n  - ')), 13)
        self.wait('song')

    def test_yaml_nrows_without_master_and_label_size(self):
        self.job(['A', 'B'], master=False)
        osc.start('song', {'layout': {'orientation': 'h', 'nrows': 2}, 'label_size': 30})
        text = (self.root / 'song' / 'video' / 'video.yaml').read_text(encoding='utf-8')
        self.assertIn('  orientation: h\n  nrows: 2\n', text)
        self.assertNotIn('ncols', text)
        self.assertIn('master_audio:\n', text)
        self.assertIn('    size: 30\n', text)
        self.wait('song')

    # backgrounds ----------------------------------------------------------

    def read_png(self, path):
        data = path.read_bytes()
        self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
        chunks, pos = {}, 8
        while pos < len(data):
            length, kind = struct.unpack('>I4s', data[pos:pos + 8])
            body = data[pos + 8:pos + 8 + length]
            self.assertEqual(struct.unpack('>I', data[pos + 8 + length:pos + 12 + length])[0],
                             zlib.crc32(kind + body))
            chunks.setdefault(kind, b'')
            chunks[kind] += body
            pos += 12 + length
        width, height, depth, color = struct.unpack('>IIBB', chunks[b'IHDR'][:10])
        raw = zlib.decompress(chunks[b'IDAT'])
        self.assertIn(b'IEND', chunks)
        return width, height, depth, color, raw

    def test_gradient_png_written_and_referenced(self):
        self.job(['A', 'B'])
        osc.start('song', {'name': 'grad', 'width': 320, 'height': 240,
                           'background': {'gradient': ['#000000', '#ff8000'], 'direction': 'vertical'}})
        png = self.root / 'song' / 'video' / 'grad-bg.png'
        width, height, depth, color, raw = self.read_png(png)
        self.assertEqual((width, height, depth, color), (320, 240, 8, 2))
        stride = 1 + width * 3
        self.assertEqual(len(raw), stride * height)
        self.assertEqual(raw[1:4], b'\x00\x00\x00')
        self.assertEqual(raw[(height - 1) * stride + 1:(height - 1) * stride + 4], b'\xff\x80\x00')
        text = (self.root / 'song' / 'video' / 'grad.yaml').read_text(encoding='utf-8')
        self.assertIn('bg_image: "grad-bg.png"', text)
        self.wait('song')
        osc.start('song', {'name': 'grad', 'width': 320, 'height': 240,
                           'background': {'gradient': ['#000000', '#ffffff'], 'direction': 'horizontal'}})
        _, _, _, _, raw = self.read_png(png)
        self.assertEqual(raw[1:4], b'\x00\x00\x00')
        self.assertEqual(raw[stride - 3:stride], b'\xff\xff\xff')
        self.assertEqual(raw[stride + 1:stride * 2], raw[1:stride])
        self.wait('song')

    def test_asset_image_confined(self):
        self.job(['A'])
        assets = self.root / 'song' / 'assets'
        assets.mkdir()
        (assets / 'cover art.jpg').write_bytes(b'\xff\xd8')
        (assets / 'notes.txt').write_bytes(b'x')
        outside = Path(self.scratch.name) / 'outside.png'
        outside.write_bytes(b'png')
        (assets / 'link.png').symlink_to(outside)
        (assets / 'dir.png').mkdir()
        for name in ('link.png', 'dir.png'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                osc.start('song', {'background': {'image': name}})
        with self.assertRaises(FileNotFoundError):
            osc.start('song', {'background': {'image': 'missing.png'}})
        for name in ('../outside.png', 'a/b.png', 'notes.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                osc.start('song', {'background': {'image': name}})
        self.assertEqual(osc.status('song')['status'], 'none')
        osc.start('song', {'background': {'image': 'cover art.jpg'}})
        text = (self.root / 'song' / 'video' / 'video.yaml').read_text(encoding='utf-8')
        self.assertIn('bg_image: "../assets/cover art.jpg"', text)
        self.wait('song')

    def test_assets_dir_symlink_rejected(self):
        self.job(['A'])
        real = Path(self.scratch.name) / 'real-assets'
        real.mkdir()
        (real / 'x.png').write_bytes(b'png')
        (self.root / 'song' / 'assets').symlink_to(real)
        with self.assertRaises(ValueError):
            osc.start('song', {'background': {'image': 'x.png'}})

    # runner ---------------------------------------------------------------

    def test_start_then_status_done_with_video(self):
        self.job(['Pulse 1', 'Triangle'])
        started = osc.start('song', {'name': 'take-1'})
        self.assertEqual(started['status'], 'running')
        self.assertEqual((started['job'], started['video']), ('song', 'take-1'))
        self.assertEqual(started['channels'], ['Pulse 1', 'Triangle'])
        done = self.wait('song')
        self.assertEqual(done['status'], 'done')
        mp4 = self.root / 'song' / 'video' / 'take-1.mp4'
        self.assertEqual(done['video'], {'path': 'song/video/take-1.mp4', 'bytes': mp4.stat().st_size})
        self.assertNotIn('log_tail', done)

    def test_failure_reports_exit_code_and_log_tail(self):
        self.job(['A'])
        self.use_cmd([sys.executable, '-c', 'import sys; print("FFmpeg+FFplay must be in PATH"); sys.exit(4)'])
        osc.start('song', {})
        failed = self.wait('song')
        self.assertEqual((failed['status'], failed['exit_code']), ('failed', 4))
        self.assertIn('FFmpeg+FFplay', failed['log_tail'])
        self.assertNotIn('video', failed)

    def test_exit_zero_without_video_is_failure(self):
        self.job(['A'])
        self.use_cmd([sys.executable, '-c', 'pass'])
        osc.start('song', {})
        state = self.wait('song')
        self.assertEqual(state['status'], 'failed')
        self.assertIn('no video', state['error'])

    def test_single_flight_refusal_keeps_config(self):
        self.job(['A'])
        self.use_cmd([sys.executable, '-c', 'import time; time.sleep(1)'])
        osc.start('song', {'name': 'first'})
        with self.assertRaises(RuntimeError):
            osc.start('song', {'name': 'second'})
        self.assertFalse((self.root / 'song' / 'video' / 'second.yaml').exists())
        self.wait('song')

    def test_status_without_task_and_bad_inputs(self):
        self.job(['A'])
        self.assertEqual(osc.status('song')['status'], 'none')
        with self.assertRaises(ValueError):
            osc.status('../x')
        with self.assertRaises(FileNotFoundError):
            osc.start('nothing', {})

    def test_command_and_env(self):
        os.environ.pop('DNFT_CORRSCOPE_CMD')
        argv = osc.corrscope_command()
        self.assertEqual(argv[0], 'wine')
        self.assertEqual(argv[1], str(ROOT / 'corrscope-0.8.1-win64' / 'corrscope.exe'))
        env = osc.corrscope_env({'PATH': '/usr/bin'})
        self.assertEqual(env['PATH'], '/usr/bin')
        self.assertEqual(env['WINEPREFIX'], str(ROOT / 'artifacts' / 'corrscope' / 'wine-prefix'))
        self.assertEqual((env['WINEARCH'], env['WINEDEBUG']), ('win64', '-all'))
        expected = 'Z:' + str(ROOT).replace('/', '\\') + (
            '\\corrscope-0.8.1-win64\\ffmpeg-6.0-essentials_build\\ffmpeg-6.0-essentials_build\\bin')
        self.assertEqual(env['WINEPATH'], expected)
        self.use_cmd(['python3', 'fake.py'])
        self.assertEqual(osc.corrscope_command(), ['python3', 'fake.py'])
        for bad in ('not json', '[]', '["a", 1]', '"x"'):
            os.environ['DNFT_CORRSCOPE_CMD'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                osc.corrscope_command()


if __name__ == '__main__':
    unittest.main()
