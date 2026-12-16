"""Long playback must not push the Namco 163 output into the 16-bit limit."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('g++'), 'g++ is required')
class N163DriftTests(unittest.TestCase):
    def test_four_minutes_keep_the_same_range(self):
        source = (ROOT / 'Source/APU/N163.cpp').read_text(encoding='utf-8', errors='replace')
        bass = re.findall(r'm_BlipN163\.bass_freq\((\d+)\)', source)
        self.assertEqual(len(bass), 1)
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            for name in ('Blip_Buffer.h', 'Blip_Buffer.cpp'):
                shutil.copy(ROOT / 'Source/Blip_Buffer' / name, work)
            # The tracker headers need Windows; only the chip class is used here.
            chip = (ROOT / 'Source/APU/mesen/Namco163Audio.h').read_text(encoding='utf-8', errors='replace')
            chip = chip.replace('#include "stdafx.h"', '#include <cstdint>').replace('#include "../APU.h"', '')
            (work / 'Namco163Audio.h').write_text(chip, encoding='utf-8')
            (work / 'config.h').write_text('', encoding='utf-8')
            program = work / 'n163_drift'
            subprocess.run(['g++', '-std=c++17', '-O2', '-w', '-fpermissive', '-I', str(work),
                            str(ROOT / 'tests/n163_drift_host.cpp'), str(work / 'Blip_Buffer.cpp'), '-o', str(program)],
                           check=True, capture_output=True, text=True)
            output = subprocess.run([str(program), bass[0], '240'], check=True, capture_output=True, text=True, timeout=120).stdout
        low, high, last_low, last_high = map(int, output.split())
        self.assertGreater(high - low, 1000)
        self.assertAlmostEqual(last_low, low, delta=400)
        self.assertAlmostEqual(last_high, high, delta=400)


if __name__ == '__main__':
    unittest.main()
