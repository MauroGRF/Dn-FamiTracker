"""Public native batch behavior; document/UI state remains a portable fixture."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_native_cell_edit as cell
import test_local_agent_bridge as transport


class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'cell-batch-host')
        action = Path(cls.scratch.name) / 'Action.cpp'
        action.write_text((transport.ROOT / 'Source/Action.cpp').read_text().replace('#include "stdafx.h"', ''))
        build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-parameter', '-ISource', 'Source/LocalAgentBridge.cpp',
            'Source/LocalAgentEdit.cpp', str(action), 'tests/cell_batch_host.cpp', '-o', cls.host],
            cwd=transport.ROOT, capture_output=True, text=True, timeout=15)
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode, build.stdout, build.stderr))
    tearDownClass = classmethod(cell.CellTests.tearDownClass.__func__)
    stop = staticmethod(cell.CellTests.stop)
    connect = cell.CellTests.connect
    exchange = cell.CellTests.exchange
    start = cell.CellTests.start
    def request(self, port, command, token=transport.TOKEN):
        raw = self.exchange(port, f'{token}\t{command}\n'.encode())
        self.assertLessEqual(len(raw), 131072 if command.startswith('set_cells ') else 2048)
        self.assertEqual(raw.count(b'\n'), 1)
        return json.loads(raw)
    context = cell.CellTests.context
    reject = cell.CellTests.reject
    control = cell.CellTests.control

    def test_batch_changes_two_cells_with_one_native_undo(self):
        port = self.start()
        before = [self.context(port, f'0 0 0 {row}') for row in (0, 1)]
        records = [f'0 0 {row} {ctx["cell"]} 008 000000{volume:02x}0000000000000000'
                   for row, ctx, volume in zip((0, 1), before, (15, 14))]
        reply = self.request(port, f'set_cells 0 {before[0]["document_id"]} 2 ' + ' '.join(records))
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['changed_count'], 2)
        for row, ctx, volume in zip((0, 1), before, (15, 14)):
            self.assertEqual(self.context(port, f'0 0 0 {row}')['cell'],
                             ctx['cell'][:6] + f'{volume:02x}' + ctx['cell'][8:])
        self.control(port, 1)
        self.assertEqual([self.context(port, f'0 0 0 {row}') for row in (0, 1)], before)


if __name__ == '__main__':
    unittest.main()
