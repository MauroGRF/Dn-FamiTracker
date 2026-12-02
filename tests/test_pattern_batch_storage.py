"""Production transaction, stChanNote and CPatternData adapters; CString stub, no MFC."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PatternBatchStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('g++')
        if not compiler:
            raise unittest.SkipTest('g++ unavailable')
        cls.directory = tempfile.TemporaryDirectory(prefix='dnft-batch-storage-')
        cls.binary = pathlib.Path(cls.directory.name) / 'storage'
        result = subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror',
            '-I', str(ROOT / 'Source'), str(ROOT / 'tests/pattern_batch_storage_host.cpp'),
            '-o', str(cls.binary)], capture_output=True, text=True, timeout=20)
        if result.returncode:
            cls.directory.cleanup()
            raise AssertionError((result.returncode, result.stdout, result.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def run_case(self, name):
        result = subprocess.run([str(self.binary), name], capture_output=True,
                                text=True, timeout=3)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'ok\n', ''))

    def test_each_pattern_allocation_failure_leaves_bytes_and_topology(self):
        self.run_case('fail_each_allocation')

    def test_commit_undo_redo_allocate_nothing_restore_missing_slots_hidden_rows(self):
        self.run_case('commit_undo_redo_no_allocation')

    def test_reentrant_untouched_row_or_allocation_change_rejects(self):
        self.run_case('revalidate_full_storage')

    def test_interleaving_existing_cell_edits_and_overlapping_batches(self):
        self.run_case('legacy_interleaving')

    def test_conflict_duplicates_and_bounds_reject_before_staging(self):
        self.run_case('reject_before_allocation')

    def test_empty_and_512_cell_storage_bound(self):
        self.run_case('empty_and_bound')


if __name__ == '__main__':
    unittest.main()
