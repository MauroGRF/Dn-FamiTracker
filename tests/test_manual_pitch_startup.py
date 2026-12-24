"""Check the manual script's real registry-generation commands without Wine."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'tools/manual_pitch_startup.sh'


class ManualStartupRegistryTests(unittest.TestCase):
    def test_registry_does_not_disable_audio_or_copy_legacy_settings(self):
        source = SCRIPT.read_text()
        commands = source.split('cp "$src/fixtureA.ftm" "$root/fixtureA.ftm"\n', 1)[1]
        commands = commands.split('winroot=', 1)[0]
        legacy = (
            'REGEDIT4\n\n'
            '[HKEY_CURRENT_USER\\Software\\Dn-FamiTracker\\General]\n'
            '"Check for new versions"=dword:00000000\n'
            '"Single instance"=dword:00000000\n'
            '"Wave preview"=dword:00000000\n'
            '[HKEY_CURRENT_USER\\Software\\Dn-FamiTracker\\Sound]\n'
            '"Volume"=dword:00000000\n'
            '[HKEY_CURRENT_USER\\Software\\Wine\\Drivers]\n'
            '"Audio"=""\n'
        ).encode('ascii')
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            src, root = base / 'source', base / 'output'
            src.mkdir()
            root.mkdir()
            original = src / 'startup.reg'
            original.write_bytes(legacy)
            before = (original.read_bytes(), original.stat().st_mtime_ns)
            result = subprocess.run(
                ['bash', '-eu', '-c', commands], stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
                env={'PATH': os.defpath, 'src': str(src), 'root': str(root)},
            )
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))
            registry = (root / 'startup.reg').read_text(encoding='ascii')
            self.assertNotIn('\\Wine\\Drivers', registry)
            self.assertNotIn('"Audio"', registry)
            self.assertTrue(registry.startswith('REGEDIT4\n'))
            for setting in ('Check for new versions', 'Single instance', 'Wave preview', 'Volume'):
                self.assertIn(f'"{setting}"=dword:00000000', registry)
            self.assertEqual((original.read_bytes(), original.stat().st_mtime_ns), before)
            self.assertEqual(sorted(path.name for path in root.iterdir()), ['startup.reg'])


if __name__ == '__main__':
    unittest.main()
