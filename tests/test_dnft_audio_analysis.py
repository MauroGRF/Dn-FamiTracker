"""Signal analysis of rendered WAVs: levels, clipping, silence, loudness, pitch events, async task."""
import json
import os
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import dnft_audio_analysis as analysis
import dnft_media as media

SR = 44100


def tone(freq, seconds, amp=0.5, sr=SR, square=False):
    t = np.arange(int(round(seconds * sr))) / sr
    wave_ = np.sin(2 * np.pi * freq * t)
    return amp * (np.sign(wave_) if square else wave_)


def silence(seconds, sr=SR):
    return np.zeros(int(round(seconds * sr)))


def write_wav(path, samples, sr=SR, width=2, nch=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(samples, dtype=np.float64)
    if nch == 2:
        data = np.stack([data, data], axis=1).reshape(-1)
    data = np.clip(data, -1.0, 1.0)
    if width == 1:
        raw = np.round(data * 127 + 128).astype(np.uint8).tobytes()
    elif width == 2:
        raw = np.clip(np.round(data * 32768), -32768, 32767).astype('<i2').tobytes()
    else:
        ints = np.clip(np.round(data * 8388608), -8388608, 8388607).astype('<i4')
        raw = ints.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(nch)
        out.setsampwidth(width)
        out.setframerate(sr)
        out.writeframes(raw)


class AnalysisTestCase(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.old = os.environ.get('DNFT_MEDIA_ROOT')
        os.environ['DNFT_MEDIA_ROOT'] = str(Path(self.scratch.name) / 'agent-media')

    def tearDown(self):
        if self.old is None:
            os.environ.pop('DNFT_MEDIA_ROOT', None)
        else:
            os.environ['DNFT_MEDIA_ROOT'] = self.old
        self.scratch.cleanup()

    def job(self, name, files, master=None, **kw):
        folder = media.job_dir(name, create=True) / 'wav'
        for filename, samples in files.items():
            write_wav(folder / filename, samples, **kw)
        if master is not None:
            write_wav(folder / 'master.wav', master, **kw)
        return name

    def analyze(self, name, **options):
        return analysis.analyze_job(name, analysis.validate_options(options))

    def channel(self, report, index):
        return next(f for f in report['files'] if f['id'] == index)


class PitchTests(AnalysisTestCase):
    def test_sine_a4_is_a4_with_small_cents(self):
        self.job('sine', {'00 - Pulse 1.wav': tone(440, 1.0)})
        ch = self.channel(self.analyze('sine'), 0)
        events = ch['pitch']['events']
        self.assertEqual(len(events), 1, events)
        self.assertEqual(events[0]['note'], 'A-4')
        self.assertEqual(events[0]['midi'], 69)
        self.assertLess(abs(events[0]['cents']), 15)
        self.assertAlmostEqual(events[0]['start'], 0.0, delta=0.02)
        self.assertAlmostEqual(events[0]['end'], 1.0, delta=0.02)

    def test_two_notes_with_gap_give_two_events_and_a_silence_range(self):
        samples = np.concatenate([tone(261.63, 0.5), silence(0.3), tone(329.63, 0.5), silence(0.3)])
        self.job('seq', {'00 - Pulse 1.wav': samples})
        ch = self.channel(self.analyze('seq'), 0)
        events = ch['pitch']['events']
        self.assertEqual([e['note'] for e in events], ['C-4', 'E-4'], events)
        for event, (start, end) in zip(events, [(0.0, 0.5), (0.8, 1.3)]):
            self.assertAlmostEqual(event['start'], start, delta=0.02)
            self.assertAlmostEqual(event['end'], end, delta=0.02)
        ranges = ch['silence']['ranges']
        self.assertTrue(any(abs(s - 0.5) < 0.03 and abs(e - 0.8) < 0.03 for s, e in ranges), ranges)

    def test_square_220_is_a3_without_octave_error(self):
        self.job('square', {'01 - Pulse 2.wav': tone(220, 1.0, square=True, amp=0.4)})
        events = self.channel(self.analyze('square'), 0)['pitch']['events']
        self.assertEqual([e['note'] for e in events], ['A-3'], events)

    def test_noise_channel_has_no_pitch(self):
        rng = np.random.default_rng(1)
        self.job('noise', {'03 - Noise.wav': rng.uniform(-0.3, 0.3, SR)})
        ch = self.channel(self.analyze('noise'), 0)
        self.assertIsNone(ch['pitch'])
        self.assertIn('noise', ch['pitch_skipped'].lower())

    def test_dpcm_channel_and_master_have_no_pitch(self):
        self.job('dpcm', {'04 - DPCM.wav': tone(440, 0.5)}, master=tone(440, 0.5))
        report = self.analyze('dpcm')
        self.assertIsNone(self.channel(report, 0)['pitch'])
        master = self.channel(report, 'master')
        self.assertIsNone(master['pitch'])
        self.assertIn('onsets', master)

    def test_short_events_are_dropped(self):
        samples = np.concatenate([tone(440, 0.02), silence(0.3), tone(440, 0.3)])
        self.job('short', {'00 - Pulse 1.wav': samples})
        events = self.channel(self.analyze('short', min_event_ms=60), 0)['pitch']['events']
        self.assertEqual(len(events), 1, events)
        self.assertAlmostEqual(events[0]['start'], 0.32, delta=0.02)

    def test_note_names_are_tracker_style(self):
        self.assertEqual(analysis.note_name(69), 'A-4')
        self.assertEqual(analysis.note_name(61), 'C#4')
        self.assertEqual(analysis.note_name(60), 'C-4')
        self.assertEqual(analysis.note_name(107), 'B-7')


class LevelTests(AnalysisTestCase):
    def test_levels_of_a_sine(self):
        self.job('lvl', {'00 - Pulse 1.wav': tone(440, 1.0, amp=0.5)})
        levels = self.channel(self.analyze('lvl'), 0)['levels']
        self.assertAlmostEqual(levels['peak_dbfs'], -6.0, delta=0.2)
        self.assertAlmostEqual(levels['rms_dbfs'], -9.0, delta=0.2)
        self.assertAlmostEqual(levels['crest_db'], 3.0, delta=0.2)

    def test_clipping_count_and_merged_ranges(self):
        samples = np.concatenate([tone(100, 0.5, amp=0.5), tone(100, 0.5, amp=2.0), tone(100, 0.5, amp=0.5)])
        self.job('clip', {'00 - Pulse 1.wav': samples})
        clip = self.channel(self.analyze('clip'), 0)['clipping']
        self.assertGreater(clip['count'], 1000)
        self.assertEqual(len(clip['ranges']), 1, clip['ranges'])
        start, end = clip['ranges'][0]
        self.assertAlmostEqual(start, 0.5, delta=0.02)
        self.assertAlmostEqual(end, 1.0, delta=0.02)

    def test_clean_signal_has_no_clipping(self):
        self.job('clean', {'00 - Pulse 1.wav': tone(440, 0.5)})
        self.assertEqual(self.channel(self.analyze('clean'), 0)['clipping'], {'count': 0, 'ranges': [], 'truncated': False})

    def test_silent_file(self):
        self.job('quiet', {'00 - Pulse 1.wav': silence(1.0)})
        ch = self.channel(self.analyze('quiet'), 0)
        self.assertEqual(ch['levels']['peak_dbfs'], analysis.FLOOR_DB)
        self.assertIsNone(ch['levels']['crest_db'])
        self.assertEqual(ch['silence']['percent'], 100.0)
        self.assertEqual(ch['pitch']['events'], [])
        json.dumps(ch)

    def test_loudness_buckets(self):
        samples = np.concatenate([tone(440, 1.0, amp=0.5), silence(1.0)])
        self.job('loud', {'00 - Pulse 1.wav': samples})
        loud = self.channel(self.analyze('loud', bucket=0.5), 0)['loudness']
        self.assertEqual(loud['bucket'], 0.5)
        self.assertEqual(len(loud['rms_dbfs']), 4)
        self.assertAlmostEqual(loud['rms_dbfs'][0], -9.0, delta=0.3)
        self.assertEqual(loud['rms_dbfs'][3], analysis.FLOOR_DB)


class FormatTests(AnalysisTestCase):
    def test_stereo_16_bit_is_mixed_down(self):
        self.job('stereo', {'00 - Pulse 1.wav': tone(440, 0.5)}, nch=2)
        ch = self.channel(self.analyze('stereo'), 0)
        self.assertEqual(ch['format']['channels'], 2)
        self.assertEqual(ch['pitch']['events'][0]['note'], 'A-4')

    def test_8_bit_is_accepted(self):
        self.job('eight', {'00 - Pulse 1.wav': tone(440, 0.5)}, width=1)
        ch = self.channel(self.analyze('eight'), 0)
        self.assertEqual(ch['format']['sample_width'], 1)
        self.assertEqual(ch['pitch']['events'][0]['note'], 'A-4')

    def test_24_bit_is_a_clear_error_not_a_crash(self):
        self.job('deep', {'00 - Pulse 1.wav': tone(440, 0.5)}, width=3)
        ch = self.channel(self.analyze('deep'), 0)
        self.assertIn('24-bit', ch['error'])
        self.assertNotIn('levels', ch)

    def test_format_and_48k(self):
        self.job('rate', {'00 - Pulse 1.wav': tone(440, 0.5, sr=48000)}, sr=48000)
        ch = self.channel(self.analyze('rate'), 0)
        self.assertEqual(ch['format'], {'sample_rate': 48000, 'channels': 1, 'sample_width': 2, 'duration': 0.5})
        self.assertEqual(ch['pitch']['events'][0]['note'], 'A-4')


class OptionTests(AnalysisTestCase):
    def test_defaults(self):
        self.assertEqual(analysis.validate_options({}), {
            'channels': None, 'start': 0.0, 'end': None, 'bucket': 0.5,
            'min_event_ms': 40, 'max_events': 300, 'silence_db': -50.0})

    def test_rejections(self):
        bad = [{'loud': 1}, {'channels': 0}, {'channels': [True]}, {'channels': [-1]}, {'channels': [1, 1]},
               {'start': -1}, {'start': 2, 'end': 1}, {'end': 'x'}, {'bucket': 0.05}, {'bucket': 6},
               {'min_event_ms': 5}, {'min_event_ms': 1001}, {'min_event_ms': True}, {'max_events': 0},
               {'max_events': 2001}, {'max_events': 1.5}, {'silence_db': -10}, {'silence_db': -95}]
        for options in bad:
            with self.subTest(options=options), self.assertRaises(ValueError):
                analysis.validate_options(options)
        with self.assertRaises(ValueError):
            analysis.validate_options([])

    def test_channel_subset_and_out_of_range(self):
        self.job('subset', {'00 - Pulse 1.wav': tone(440, 0.3), '01 - Pulse 2.wav': tone(220, 0.3)})
        report = self.analyze('subset', channels=[1])
        self.assertEqual([f['id'] for f in report['files']], [1])
        self.assertEqual(report['files'][0]['label'], 'Pulse 2')
        with self.assertRaises(ValueError):
            self.analyze('subset', channels=[2])


class PagingTests(AnalysisTestCase):
    def setUp(self):
        super().setUp()
        notes = [440.0, 493.88] * 10  # A-4 / B-4, 0.1 s on + 0.1 s off -> 20 events over 4 s.
        self.job('many', {'00 - Pulse 1.wav': np.concatenate([np.concatenate([tone(f, 0.1), silence(0.1)])
                                                              for f in notes])})

    def test_events_cap_sets_truncated(self):
        pitch = self.channel(self.analyze('many', max_events=5), 0)['pitch']
        self.assertEqual(len(pitch['events']), 5)
        self.assertTrue(pitch['truncated'])

    def test_start_end_window_pages_the_analysis(self):
        pitch = self.channel(self.analyze('many', start=1.0, end=2.0), 0)['pitch']
        self.assertEqual(len(pitch['events']), 5)
        self.assertAlmostEqual(pitch['events'][0]['start'], 1.0, delta=0.02)
        self.assertFalse(pitch['truncated'])

    def test_report_slices_events(self):
        self.analyze('many')
        page = analysis.report('many', channel=0, max_events=4)
        self.assertEqual(len(page['events']), 4)
        self.assertTrue(page['truncated'])
        nxt = analysis.report('many', channel=0, start=page['next_start'], max_events=4)
        self.assertAlmostEqual(nxt['events'][0]['start'], 0.8, delta=0.02)
        window = analysis.report('many', channel=0, start=3.0, end=4.0)
        self.assertEqual(len(window['events']), 5)
        self.assertFalse(window['truncated'])
        self.assertTrue(all(s >= 2.9 for s, _ in window['silence_ranges']))
        summary = analysis.report('many')
        self.assertEqual(summary['files'][0]['events'], 20)
        with self.assertRaises(ValueError):
            analysis.report('many', channel=7)
        with self.assertRaises(ValueError):
            analysis.report('many', channel=0, max_events=0)

    def test_report_without_analysis(self):
        with self.assertRaises(FileNotFoundError):
            analysis.report('many')


class AsyncTests(AnalysisTestCase):
    def test_start_status_end_to_end_single_flight(self):
        self.job('async', {'00 - Pulse 1.wav': tone(440, 2.0), '03 - Noise.wav': silence(2.0)},
                 master=tone(440, 2.0))
        state = analysis.start('async', {'max_events': 10})
        self.assertEqual(state['status'], 'running')
        with self.assertRaises(RuntimeError):
            analysis.start('async', {})
        deadline = time.time() + 60
        while time.time() < deadline:
            current = analysis.status('async')
            if current['status'] != 'running':
                break
            time.sleep(0.2)
        self.assertEqual(current['status'], 'done', current)
        summary = {f['id']: f for f in current['summary']}
        self.assertEqual(summary[0]['label'], 'Pulse 1')
        self.assertEqual(summary[0]['first_events'][0]['note'], 'A-4')
        self.assertEqual(summary[1]['pitch_skipped'][:5], 'Noise')
        self.assertIn('master', summary)
        self.assertTrue((media.job_dir('async') / 'analysis' / 'report.json').is_file())

    def test_start_validates_before_launching(self):
        self.job('early', {'00 - Pulse 1.wav': tone(440, 0.2)})
        with self.assertRaises(ValueError):
            analysis.start('early', {'bogus': 1})
        with self.assertRaises(ValueError):
            analysis.start('early', {'channels': [3]})
        with self.assertRaises(FileNotFoundError):
            analysis.start('nowav', {})
        self.assertEqual(analysis.status('early')['status'], 'none')


if __name__ == '__main__':
    unittest.main()
