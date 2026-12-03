"""Compile the production frame-batch header under the Windows max macro.
This portable preprocessing check is not a Windows/MFC build.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FrameBatchMacroSafety(unittest.TestCase):
    def test_header_accepts_windows_max_macro(self):
        source = r'''
#include <algorithm>
#include <limits>
#include "LocalAgentEdit.h"
#include "FrameBatchStorage.h"
#define max(a,b) (((a) > (b)) ? (a) : (b))
#include "LocalAgentFrameBatch.h"
int main() { return 0; }
'''
        with tempfile.TemporaryDirectory(prefix="dnft-frame-max-macro-") as directory:
            unit = Path(directory) / "macro.cpp"
            unit.write_text(source)
            result = subprocess.run(
                ["g++", "-std=c++17", "-fsyntax-only", "-I", str(ROOT / "Source"), str(unit)],
                capture_output=True, text=True, timeout=10,
            )
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))


if __name__ == "__main__":
    unittest.main()
