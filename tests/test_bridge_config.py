"""Private config consumer checks, using only temporary fixture projects."""
import concurrent.futures
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from dnft_bridge_config import ConfigError, SETUP_ERROR, load_config


class ConfigTests(unittest.TestCase):
    def test_atomic_creation_and_reuse(self):
        with tempfile.TemporaryDirectory() as project:
            path = Path(project) / 'private/bridge.json'
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                values = list(pool.map(lambda _: load_config(path, create=True), range(8)))
            self.assertTrue(all(value == values[0] for value in values))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_uid, os.getuid())
            self.assertEqual(len(values[0]['token']), 64)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_rejected_files_unchanged(self):
        with tempfile.TemporaryDirectory() as project:
            private = Path(project) / 'private'
            private.mkdir(mode=0o700)
            path = private / 'bridge.json'
            good = {'port': 1024, 'token': 'ab' * 16}
            for port, token in [(1024, 'ab'*16), (65535, 'ab'*64)]:
                path.write_text(json.dumps({'port': port, 'token': token}))
                path.chmod(0o600)
                self.assertEqual(load_config(path), {'port': port, 'token': token})
            for data in [b'{', b'x'*4097, b'[]', b'{"port":1024,"port":1025,"token":"hidden"}',
                         *[json.dumps({**good, **change}).encode() for change in
                           ({'port': True}, {'port': 1023}, {'port': 65536}, {'extra': 1},
                            {'token': 'AB'*32}, {'token': 'a'*31}, {'token': 'a'*129})]]:
                path.write_bytes(data)
                self.assert_rejected(path)
                self.assertEqual(path.read_bytes(), data)
            path.write_text(json.dumps(good))
            for mode in (0o644, 0o400, 0o660):
                path.chmod(mode)
                self.assert_rejected(path)
                self.assertEqual(path.stat().st_mode & 0o777, mode)
            path.chmod(0o600)
            private.chmod(0o755)
            self.assert_rejected(path)
            self.assertEqual(private.stat().st_mode & 0o777, 0o755)
            private.chmod(0o700)
            link = private / 'link.json'
            link.symlink_to(path)
            self.assert_rejected(link)
            self.assertTrue(link.is_symlink())
            linked_dir = Path(project) / 'linked'
            linked_dir.symlink_to(private, target_is_directory=True)
            self.assert_rejected(linked_dir / 'bridge.json')
            self.assert_rejected(private / 'missing.json', create=False)
            self.assertFalse((private / 'missing.json').exists())

    def assert_rejected(self, path, create=True):
        with self.assertRaises(ConfigError) as caught:
            load_config(path, create=create)
        self.assertEqual(str(caught.exception), SETUP_ERROR)


if __name__ == '__main__':
    unittest.main()
