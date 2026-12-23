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

    def batch(self, port, addresses, volumes, *, identity=None, track=0):
        contexts = [self.context(port, f'{track} {c} {p} {r}') for c,p,r in addresses]
        records = [f'{c} {p} {r} {ctx["cell"]} 008 000000{v:02x}0000000000000000'
                   for (c,p,r),ctx,v in zip(addresses,contexts,volumes)]
        return f'set_cells {track} {identity or contexts[0]["document_id"]} {len(records)} '+ ' '.join(records)

    def test_cross_pattern_undo_redo_and_hidden_storage(self):
        port = self.start()
        baseline = self.request(port, 'status')
        command = self.batch(port, [(0,0,0),(1,255,1),(3,2,2)], [1,2,3])
        result = self.request(port, command)
        self.assertEqual((result['changed'],result['changed_count']), (True,3))
        applied = self.request(port, 'status')
        self.assertEqual((applied['history'],applied['redo'],applied['writes'],applied['updates'],applied['allocations'],applied['actions']), (1,0,1,1,3,1))
        self.assertEqual(applied['hidden_cell'],baseline['hidden_cell'])
        self.control(port,1)
        undone = self.request(port,'status')
        for key in ('note_fingerprint','modified','allocations','hidden_cell'):
            self.assertEqual(undone[key],baseline[key],key)
        self.assertEqual((undone['history'],undone['redo']), (0,1))
        self.control(port,2)
        redone = self.request(port,'status')
        for key in ('note_fingerprint','allocations','hidden_cell','modified'):
            self.assertEqual(redone[key],applied[key],key)
        self.assertEqual((redone['history'],redone['redo'],redone['writes']), (1,0,3))

    def test_final_entry_conflicts_invalidity_duplicates_and_identity_reject_all(self):
        port = self.start()
        command = self.batch(port, [(0,0,0),(1,255,1)], [1,2])
        fields = command.split()
        cases = []
        for index,value,error in [(13,'ff'*12,'conflict'), (14,'000','malformed'),
                (15,'000000110000000000000000','out_of_range'),
                (14,'004','inapplicable'),(10,'28','out_of_range'),
                (1,'64','out_of_range'),(2,'f'*32,'conflict')]:
            bad = fields.copy(); bad[index] = value
            if index == 14 and value == '004': bad[15] = '000001000000000000000000'
            cases.append((' '.join(bad),error))
        # Same address is forbidden even when both edits are identical.
        cases.append((' '.join(fields[:3]+['2']+fields[4:10]+fields[4:10]),'malformed'))
        for bad,error in cases:
            with self.subTest(error=error,command=bad): self.reject(port,bad,error)
        self.assertEqual(self.request(port,'status')['actions'],0)

    def test_noise_value_stored_on_noise_and_rejects_whole_batch_elsewhere(self):
        port = self.start()
        fields = self.batch(port, [(3,0,0),(0,0,0)], [0,1]).split()
        fields[8:10] = ['003', '1c0000000000000000000000']
        bad = fields.copy(); bad[14:16] = fields[8:10]
        self.reject(port, ' '.join(bad), 'inapplicable')
        self.assertEqual(self.request(port,'status')['actions'],0)
        reply = self.request(port, ' '.join(fields))
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['cells'][0]['after'][:4], '0502')
        self.assertEqual(self.context(port,'0 3 0 0')['cell'][:4], '0502')

    def test_all_noop_preserves_redo_and_mixed_noop_is_one_action(self):
        port = self.start()
        changed = self.batch(port,[(0,0,0)],[1])
        self.assertTrue(self.request(port,changed)['changed'])
        self.control(port,1)
        before = self.request(port,'status')
        noop = self.batch(port,[(0,0,0),(1,255,1)],[16,16])
        reply = self.request(port,noop)
        self.assertEqual((reply['changed'],reply['changed_count']), (False,0))
        self.assertEqual(self.request(port,'status'),before)
        mixed = self.batch(port,[(0,0,0),(1,255,1)],[16,0])
        reply = self.request(port,mixed)
        self.assertEqual([c['changed'] for c in reply['cells']],[False,True])
        after = self.request(port,'status')
        self.assertEqual((after['history'],after['redo'],after['allocations'],after['actions']), (1,0,2,1))

    def test_permission_even_noop_and_preparation_failures_preserve_all(self):
        disabled = self.start(None)
        self.reject(disabled,self.batch(disabled,[(0,0,0)],[16]),'write_disabled')
        port = self.start()
        command = self.batch(port,[(0,0,0),(1,255,1)],[1,2])
        # Existing pattern needs baseline+alternate; absent pattern needs alternate.
        for mode in (12,30,31,32):
            self.control(port,mode)
            self.reject(port,command,'allocation_failed')
        self.control(port,0)
        self.assertTrue(self.request(port,command)['ok'])

    def test_record_revalidation_publication_and_readback_do_not_allocate(self):
        port = self.start()
        command = self.batch(port,[(0,0,0),(1,255,1)],[1,2])
        self.control(port,25)
        self.assertEqual(self.request(port,command)['changed_count'],2)
        self.assertEqual(self.request(port,'status')['history'],1)

    def test_postrecord_and_postpublication_failures_are_unknown(self):
        for mode in (17,19,20):
            port = self.start()
            command = self.batch(port,[(0,0,0),(1,255,1)],[1,2])
            before = self.request(port,'status')
            self.control(port,mode)
            self.assertEqual(self.request(port,command),dict(ok=False,error='outcome_unknown'))
            after = self.request(port,'status')
            self.assertEqual((after['history'],after['actions']), (1,1))
            self.assertEqual(after['writes'],0 if mode==17 else 1)
            self.control(port,0)
            self.control(port,1)  # Recorded-but-unapplied Undo must be inert.
            undone = self.request(port,'status')
            for key in ('note_fingerprint','allocations','modified'):
                self.assertEqual(undone[key],before[key],(mode,key))

    def test_history_capacity_and_legacy_cell_interleaving(self):
        port = self.start()
        for row in range(65):
            reply = self.request(port,self.batch(port,[(0,0,row)],[0]))
            self.assertEqual(reply['changed_count'],1)
        state = self.request(port,'status')
        self.assertEqual((state['history'],state['actions']), (64,64))
        for _ in range(64): self.control(port,1)
        self.assertTrue(self.request(port,'status')['modified'])  # Evicted write still exists.
        self.assertEqual(self.context(port)['cell'][6:8],'00')
        for _ in range(64): self.control(port,2)
        ctx = self.context(port)
        legacy = f'set_cell 0 0 0 0 {ctx["document_id"]} {ctx["cell"]} 008 0000000f0000000000000000'
        self.assertTrue(self.request(port,legacy)['changed'])
        self.request(port,self.batch(port,[(0,0,0),(1,255,1)],[14,2]))
        self.control(port,1)
        self.assertEqual(self.context(port)['cell'][6:8],'0f')
        self.control(port,1)
        self.assertEqual(self.context(port)['cell'][6:8],'00')
        self.control(port,2); self.control(port,2)
        self.assertEqual(self.context(port)['cell'][6:8],'0e')

    def test_512_and_concrete_maximal_serializer_lengths(self):
        token = 'ab'*64
        port = self.start(token=token)
        identity = self.context(port,token=token)['document_id']
        raw = '000040100000000000000000'
        addresses = [(27,255-i//156,100+i%156) for i in range(512)]
        records = [f'{c} {p} {r} {raw} 008 000000000000000000000000' for c,p,r in addresses]
        command = f'set_cells 63 {identity} 512 '+' '.join(records)
        self.assertEqual(len(f'{token}\t{command}\n'), 33459)
        reply = self.request(port,command,token=token)
        expected = dict(ok=True,protocol=1,document_id=identity,track=63,changed=True,
            changed_count=512,cells=[dict(channel=c,pattern=p,row=r,changed=True,
                before=raw,after=raw[:6]+'00'+raw[8:]) for c,p,r in addresses])
        self.assertEqual(reply,expected)
        serialized = json.dumps(expected,separators=(',',':'))+'\n'
        self.assertEqual(len(serialized),64130)
        self.assertLessEqual(len(serialized),131072)
        self.assertEqual(self.request(port,'status',token=token)['history'],1)
        # Worst reply: all false flags take one byte more per entry. After Undo
        # every missing pattern is absent again; no-op must not allocate them.
        self.request(port,'macro 63 1 0',token=token)
        before_noop = self.request(port,'status',token=token)
        noop = command.replace('008 000000000000000000000000','008 000000100000000000000000')
        noop_result = self.request(port,noop,token=token)
        self.assertEqual(len(json.dumps(noop_result,separators=(',',':'))+'\n'),64641)
        self.assertEqual((noop_result['changed'],noop_result['changed_count']),(False,0))
        self.assertEqual(self.request(port,'status',token=token),before_noop)
        too_many = f'set_cells 63 {identity} 513 '+' '.join(records+[records[0]])
        self.assertFalse(self.request(port,too_many,token=token)['ok'])


    def test_batch_prefix_caps_auth_framing_and_fragmentation(self):
        import socket
        port = self.start()
        command = self.batch(port,[(0,0,0),(1,255,1)],[1,2])
        baseline = self.request(port,'status')
        token = transport.TOKEN
        cases = [(token+'\tset_cellsx '+'0'*300+'\n','too_large'),
            ('g'*64+'\tset_cells '+'0'*300+'\n','too_large'),
            ('b'*64+'\t'+command+'\n','unauthorized'),
            (token+'\t'+command+'\n\n','malformed'),
            (token+'\t'+command+'\r\n','malformed'),
            (token+'\t'+command+'\textra\n','malformed')]
        # Exact byte cap is admitted to strict parsing, cap+1 is not.
        prefix = token+'\tset_cells '
        exact = prefix+' '*(65536-len(prefix)-1)+'\n'
        cases += [(exact,'malformed'),(exact[:-1]+' \n','too_large')]
        for raw,error in cases:
            with self.subTest(error=error,length=len(raw)):
                # Like the production probe, finish at the terminal LF. A
                # rejected oversized request can leave unread inbound bytes;
                # closing that socket may send RST after its complete reply.
                with self.connect(port) as connection:
                    connection.sendall(raw.encode())
                    response = b''
                    while b'\n' not in response:
                        piece = connection.recv(4096)
                        self.assertTrue(piece, 'reply ended before terminal LF')
                        response += piece
                self.assertEqual(response,
                    json.dumps(dict(ok=False,error=error),separators=(',',':')).encode()+b'\n')
                self.assertEqual(self.request(port,'status'),baseline)
        wire = (token+'\t'+command+'\n').encode()
        with self.connect(port) as connection:
            # Break inside the command prefix, then wait for the real receiver
            # to observe incomplete input. No deadline is extended.
            connection.sendall(wire[:len(token)+6])
            connection.settimeout(.03)
            with self.assertRaises(socket.timeout): connection.recv(1)
            connection.sendall(wire[len(token)+6:])
            connection.settimeout(2)
            raw = b''
            while True:
                piece = connection.recv(4096)
                if not piece: break
                raw += piece
        self.assertEqual(raw.count(b'\n'),1)
        self.assertEqual(json.loads(raw)['changed_count'],2)
        self.assertEqual(self.request(port,'status')['history'],1)

    def test_batch_reply_cap_does_not_widen_legacy_reply_cap(self):
        port = self.start()
        command = self.batch(port,[(0,0,0)],[1])
        self.control(port,22)
        raw = self.exchange(port,f'{transport.TOKEN}\t{command}\n'.encode())
        self.assertEqual((len(raw),raw.count(b'\n')),(131072,1))
        self.assertTrue(json.loads(raw)['ok'])
        self.control(port,23)
        self.assertEqual(self.request(port,command),dict(ok=False,error='snapshot_failed'))
        self.control(port,24)
        self.assertEqual(self.request(port,'edit_context 0 0 0 0'),dict(ok=False,error='snapshot_failed'))
        self.control(port,0)
        self.assertEqual(self.request(port,'status')['history'],0)


if __name__ == '__main__':
    unittest.main()
