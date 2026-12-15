"""Media root confinement and background task lifecycle; no tracker or corrscope needed."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import dnft_media as media


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name) / 'agent-media'
        self.old = os.environ.get('DNFT_MEDIA_ROOT')
        os.environ['DNFT_MEDIA_ROOT'] = str(self.root)

    def tearDown(self):
        if self.old is None:
            os.environ.pop('DNFT_MEDIA_ROOT', None)
        else:
            os.environ['DNFT_MEDIA_ROOT'] = self.old
        self.scratch.cleanup()

    def wav(self, job, name):
        path = media.job_dir(job, create=True) / 'wav' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'RIFF')
        return path

    def test_job_ids_are_strict(self):
        for good in ('a', 'song-01', 'x' * 48):
            self.assertEqual(media.job_id(good), good)
        for bad in ('', 'A', '-a', 'a/b', '..', 'a.b', 'x' * 49, ' a', 'a\n', None, 3):
            with self.assertRaises(ValueError):
                media.job_id(bad)

    def test_job_dir_confined_and_symlinks_rejected(self):
        self.assertEqual(media.job_dir('song', create=True), self.root.resolve() / 'song')
        outside = Path(self.scratch.name) / 'outside'
        outside.mkdir()
        (self.root / 'link').symlink_to(outside)
        with self.assertRaises(ValueError):
            media.job_dir('link')

    def test_wav_inventory_orders_channels_and_separates_master(self):
        self.wav('song', 'master.wav')
        self.wav('song', '01 - Pulse 2.wav')
        self.wav('song', '00 - Pulse 1.wav')
        self.wav('song', 'notes.txt')
        inventory = media.wav_inventory('song')
        self.assertEqual(inventory['master'].name, 'master.wav')
        self.assertEqual([p.name for p in inventory['channels']], ['00 - Pulse 1.wav', '01 - Pulse 2.wav'])
        self.assertEqual(media.channel_label(inventory['channels'][1]), 'Pulse 2')

    def test_missing_job_or_wavs_raise(self):
        with self.assertRaises(FileNotFoundError):
            media.wav_inventory('nothing')
        media.job_dir('empty', create=True)
        with self.assertRaises(FileNotFoundError):
            media.wav_inventory('empty')

    def wait(self, job, kind):
        for _ in range(100):
            state = media.task_status(job, kind)
            if state['status'] != 'running':
                return state
            time.sleep(0.05)
        self.fail('task did not finish')

    def test_background_task_success_failure_and_single_flight(self):
        media.job_dir('song', create=True)
        state = media.start_task('song', 'probe', [sys.executable, '-c', 'import time; time.sleep(0.3); print("hi")'])
        self.assertEqual(state['status'], 'running')
        with self.assertRaises(RuntimeError):
            media.start_task('song', 'probe', [sys.executable, '-c', 'pass'])
        done = self.wait('song', 'probe')
        self.assertEqual((done['status'], done['exit_code']), ('done', 0))
        self.assertIn('hi', done['log_tail'])
        media.start_task('song', 'probe', [sys.executable, '-c', 'import sys; print("boom"); sys.exit(3)'])
        failed = self.wait('song', 'probe')
        self.assertEqual((failed['status'], failed['exit_code']), ('failed', 3))
        self.assertIn('boom', failed['log_tail'])

    def test_unknown_task_status(self):
        media.job_dir('song', create=True)
        self.assertEqual(media.task_status('song', 'probe')['status'], 'none')


if __name__ == '__main__':
    unittest.main()
