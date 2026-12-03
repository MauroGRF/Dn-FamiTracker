"""Compile actual native storage/collections; only CString and MFC PCH shimmed."""
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT = Path(__file__).resolve().parents[1]

class StorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix='dnft-frame-storage-')
        cls.host = str(Path(cls.scratch.name) / 'storage')
        shim = Path(cls.scratch.name) / 'portable.h'
        shim.write_text('#include <string>\n#include <cstring>\n#include <cassert>\n'
                        'using CString=std::string;\n#define _T(x) x\n#define ASSERT(x) assert(x)\n'
                        '#define SAFE_RELEASE_ARRAY(x) do { delete[] (x); (x)=nullptr; } while (false)\n')
        sources = []
        for name in ('PatternData.cpp', 'Bookmark.cpp', 'BookmarkCollection.cpp'):
            source = Path(cls.scratch.name) / name
            source.write_text((ROOT / 'Source' / name).read_text().replace('#include "stdafx.h"', ''))
            sources.append(str(source))
        try:
            result = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
                '-Wno-reorder', '-Wno-parentheses', '-Wno-catch-value', '-include', str(shim),
                '-ISource', *sources, 'tests/frame_batch_storage_host.cpp', '-o', cls.host],
                cwd=ROOT, capture_output=True, text=True, timeout=20)
        except BaseException:
            cls.scratch.cleanup()
            raise
        if result.returncode:
            cls.scratch.cleanup()
            raise AssertionError((result.returncode, result.stdout, result.stderr))

    @classmethod
    def tearDownClass(cls): cls.scratch.cleanup()

    def case(self, name):
        result = subprocess.run([self.host, name], capture_output=True, text=True, timeout=3)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'ok\n', ''))

    def test_raw_exchange_without_allocations_preserves_hidden_notes(self): self.case('raw_exchange')
    def test_every_bookmark_clone_allocation_failure_is_detached(self): self.case('bookmark_clone_failures')
    def test_revalidation_hidden_table_and_bookmark_row(self): self.case('revalidation')
    def test_native_bookmark_delete_parity(self): self.case('native_parity')
    def test_modeled_selection_boundaries(self): self.case('selection')

if __name__ == '__main__': unittest.main()
