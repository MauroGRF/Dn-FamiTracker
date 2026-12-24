"""Windows-only checks of the private key folder and of opening the tracker."""
import concurrent.futures
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
EVERYONE = '*S-1-1-0'
WINE = os.name == 'nt' and hasattr(ctypes.WinDLL('ntdll'), 'wine_get_version')

if os.name == 'nt':
    import dnft_bridge_config as config
    import dnft_open
    import dnft_windows as windows
    import dnft_windows_private as private


@unittest.skipUnless(os.name == 'nt', 'Windows only')
class PrivateKeyTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'private/bridge.json'

    def grant(self, path):
        subprocess.run(['icacls', str(path), '/grant', f'{EVERYONE}:R'], check=True, capture_output=True)
        if WINE:  # Its icacls does nothing; it reports these permissions as access for everyone.
            unix = subprocess.run(['winepath', '-u', str(path)], capture_output=True, text=True).stdout.strip()
            subprocess.run(['cmd', '/c', 'start', '/wait', '/unix', '/usr/bin/chmod', 'o+rx', unix])
            if 'S-1-1-0' not in private.access(path)[1]:
                self.skipTest('Wine did not share the file')

    def rejected(self):
        with self.assertRaises(config.ConfigError) as caught:
            config.load_config(self.path)
        self.assertEqual(str(caught.exception), config.SETUP_ERROR)

    def test_created_once_and_only_for_this_user(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            values = list(pool.map(lambda _: config.load_config(self.path, create=True), range(8)))
        self.assertTrue(all(value == values[0] for value in values))
        self.assertEqual(len(values[0]['token']), 64)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        for path in (self.path.parent, self.path):
            allowed = private.access(path)[1]
            self.assertIn(private.current_user(), allowed)
            self.assertLessEqual(allowed, {private.current_user(), private.SYSTEM, private.ADMINISTRATORS})

    def test_missing_configuration_is_not_created_by_reading(self):
        self.rejected()
        self.assertFalse(self.path.parent.exists())

    def test_rejects_a_file_or_folder_others_can_open(self):
        for name in ('file', 'folder'):
            with self.subTest(shared=name):
                self.path = self.path.parents[1] / name / 'bridge.json'
                config.load_config(self.path, create=True)
                self.grant(self.path if name == 'file' else self.path.parent)
                self.rejected()

    def test_rejects_an_existing_shared_folder_without_writing_the_key(self):
        self.path.parent.mkdir()
        self.grant(self.path.parent)
        with self.assertRaises(config.ConfigError):
            config.load_config(self.path, create=True)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_rejects_a_linked_folder(self):
        config.load_config(self.path, create=True)
        link = self.path.parent.with_name('link')
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(self.path.parent)], check=True, capture_output=True)
        with self.assertRaises(config.ConfigError):
            config.load_config(link / 'bridge.json')
        os.rmdir(link)

    def test_rejects_damaged_content_and_keeps_it(self):
        config.load_config(self.path, create=True)
        self.path.write_text('{"port": 1}')
        self.rejected()
        with self.assertRaises(config.ConfigError):
            config.load_config(self.path, create=True)
        self.assertEqual(self.path.read_text(), '{"port": 1}')


@unittest.skipUnless(os.name == 'nt', 'Windows only')
class OpenTests(unittest.TestCase):
    def test_modules_cannot_leave_the_folder(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            (root / 'songs').mkdir()
            (root / 'songs/a song.ftm').write_bytes(b'')
            (root / 'outside.ftm').write_bytes(b'')
            with mock.patch.dict(os.environ, DNFT_MODULES_DIR=str(root / 'songs')):
                self.assertEqual(dnft_open.module_path('a song.ftm'), root / 'songs/a song.ftm')
                for value in ('../outside.ftm', '..\\outside.ftm', str(root / 'outside.ftm'), 'C:outside.ftm',
                              '/outside.ftm', 'a song.ftm:hidden.ftm', '//server/share/x.ftm'):
                    with self.subTest(value=value), self.assertRaises((ValueError, FileNotFoundError)):
                        dnft_open.module_path(value)

    def test_environment_never_inherits_the_editing_permission(self):
        key = {'port': 5000, 'token': 'ab' * 32}
        with mock.patch.dict(os.environ, DNFT_BRIDGE_ALLOW_WRITE='1', DNFT_BRIDGE_TOKEN='old'):
            reading, editing = windows.tracker_environment(key), windows.tracker_environment(key, allow_write=True)
        self.assertNotIn('DNFT_BRIDGE_ALLOW_WRITE', reading)
        self.assertEqual(reading['DNFT_BRIDGE_TOKEN'], key['token'])
        self.assertEqual(editing['DNFT_BRIDGE_ALLOW_WRITE'], '1')

    @unittest.skipIf(WINE, 'Wine does not report the limits of a job')
    def test_refuses_inside_nested_jobs_that_would_close_the_tracker(self):
        # The inner job lets programs leave; the outer one does not and ends them.
        code = '''if True:
            import os, sys, win32api, win32job
            sys.path.insert(0, sys.argv[1])
            import dnft_windows
            jobs = []
            for flags in (0x2000, 0x2000 | 0x800):
                job = win32job.CreateJobObject(None, '')
                info = win32job.QueryInformationJobObject(job, 9)
                info['BasicLimitInformation']['LimitFlags'] = flags
                win32job.SetInformationJobObject(job, 9, info)
                win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
                jobs.append(job)
            print(dnft_windows._run_starter(None, False, dict(os.environ)) == dnft_windows.TIED, flush=True)
        '''
        done = subprocess.run([sys.executable, '-c', code, str(Path(windows.__file__).parent)],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout, 'True\n', done.stderr)

    def test_missing_tracker_is_reported(self):
        with mock.patch.object(windows, 'EXE', Path('absent.exe')), self.assertRaises(FileNotFoundError):
            windows.open_tracker({'port': 5000, 'token': 'ab' * 32})


if __name__ == '__main__':
    unittest.main()
