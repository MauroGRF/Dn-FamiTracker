"""Portable preprocessor regression; not a substitute for a Windows/MSVC build."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InspectionHeaderTests(unittest.TestCase):
    maxDiff = None

    def test_windows_style_min_macro_does_not_expand_in_headers(self):
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / 'header-smoke.cpp'
            executable = Path(scratch) / 'header-smoke'
            source.write_text('''#include <algorithm>
#include <memory>
#include <string>
#include "FamiTrackerTypes.h"
// Simulate Winsock/Windows exposing min before the inspection headers.
#define min(a, b) DNFT_UNEXPECTED_WINDOWS_MIN_MACRO(a, b)
#include "LocalAgentInspection.h"
#include "LocalAgentInstrumentInspection.h"
#include "LocalAgentEdit.h"
int main() {
    LocalAgentInspection::Request request;
    return LocalAgentInspection::Parse("notes 0 0 0 0", request) ||
           LocalAgentInspection::Parse("instruments 0", request) ||
           LocalAgentInspection::Parse("frame_matrix 0 0 0 256 0000000", request) ? 1 : 0;
}
''', encoding='utf-8')
            build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                                    '-ISource', str(source), '-o', str(executable)],
                                   cwd=ROOT, capture_output=True, text=True, timeout=15)
            self.assertEqual((build.returncode, build.stdout, build.stderr), (0, '', ''))
            result = subprocess.run([str(executable)], capture_output=True, text=True, timeout=3)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))


if __name__ == '__main__':
    unittest.main()
