"""Guarded insertion via production public TCP, core/Action/History, synthetic doc."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_native_frame_pattern as native
import test_local_agent_bridge as transport

class FrameInsertionTests(unittest.TestCase):
    stop = staticmethod(native.FramePatternTests.stop)
    connect = native.FramePatternTests.connect
    exchange = native.FramePatternTests.exchange
    start = native.FramePatternTests.start
    request = native.FramePatternTests.request
    control = native.FramePatternTests.control

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name)/'frame-insertion-host')
        action = Path(cls.scratch.name)/'Action.cpp'
        action.write_text((transport.ROOT/'Source/Action.cpp').read_text().replace('#include "stdafx.h"',''))
        source = (transport.ROOT/'Source/FamiTrackerTypes.cpp').read_text()
        resolver = Path(cls.scratch.name)/'resolver.cpp'
        resolver.write_text('#include "FamiTrackerTypes.h"\n'+source[source.index('effect_t GetEffectFromChar('):])
        build = subprocess.run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-Wno-unused-parameter',
            '-ISource','Source/LocalAgentBridge.cpp','Source/LocalAgentEdit.cpp',str(action),str(resolver),
            'tests/frame_insertion_host.cpp','-o',cls.host],cwd=transport.ROOT,capture_output=True,text=True,timeout=15)
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode,build.stdout,build.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def command(self,state,**changes):
        args=dict(track=0,frame=0,identity=state['document_id'],count=6,patterns='00'*5)
        args.update(changes)
        return 'insert_frame {track} {frame} {identity} {count} {patterns}'.format(**args)

    def test_insert_after_anchor_without_note_mutation(self):
        port=self.start()
        before=self.request(port,'status')
        result=self.request(port,self.command(before))
        self.assertEqual(result,dict(ok=True,protocol=1,document_id=before['document_id'],
            track=0,after_frame=0,frame=1,changed=True,frame_count_before=6,frame_count_after=7,patterns=[1]*5))
        after=self.request(port,'status')
        self.assertEqual((after['frames'],after['history']),(7,1))
        self.assertEqual(after['note_fingerprint'],before['note_fingerprint'])
        self.assertEqual(after['allocations'],before['allocations'])

    def reject(self,port,command,error,token=transport.TOKEN):
        before=self.request(port,'status')
        self.assertEqual(self.request(port,command,token=token),dict(ok=False,error=error))
        after=self.request(port,'status')
        ignored={'reference_reads','cell_reads'}
        self.assertEqual({k:v for k,v in before.items() if k not in ignored},
                         {k:v for k,v in after.items() if k not in ignored})

    def test_strict_grammar_auth_and_all_guard_failures(self):
        port=self.start();state=self.request(port,'status');command=self.command(state)
        self.reject(port,'insert_frame bad','unauthorized',token='x'*64)
        for text in (command+' x',command+' ',command+'\r',command+'\x00',
                command.replace(' 0 ',' 00 ',1),command.replace(' 0 ',' -1 ',1),
                command.replace(' 0 ',' 0.0 ',1),command.replace(' 0 ','  0 ',1),
                command.replace(state['document_id'],'A'*32),self.command(state,patterns='0'),
                self.command(state,patterns='00'*29),self.command(state,patterns='FF'*5),
                self.command(state,count=65536),command.rsplit(' ',1)[0]):
            with self.subTest(text=text):self.reject(port,text,'malformed')
        for change in (dict(track=64),dict(frame=256),dict(count=0),dict(count=257),dict(frame=6)):
            self.reject(port,self.command(state,**change),'out_of_range')
        for change in (dict(identity='a'*32),dict(count=5),dict(patterns='00'),
                       dict(patterns='01'+'00'*4)):
            self.reject(port,self.command(state,**change),'conflict')

    def test_permission_precedes_no_free_pattern_preflight(self):
        port=self.start(flag=None);state=self.request(port,'status')
        self.control(port,30)
        self.reject(port,self.command(state),'write_disabled')

    def test_missing_empty_slot_rejects_all_without_fallback(self):
        port=self.start();state=self.request(port,'status')
        self.control(port,30) # every slot in last active channel contains a note.
        self.reject(port,self.command(state),'no_free_pattern')
        self.assertEqual(self.request(port,'status')['history'],0)

    def test_orphan_notes_hidden_rows_and_genuinely_free_zero(self):
        for op,patterns in ((39,[3,1,1,1,1]),(31,[1]*5),(37,[0]*5)):
            with self.subTest(op=op):
                port=self.start();self.control(port,op);before=self.request(port,'status')
                command=self.command(before,patterns='02'*5 if op==37 else '00'*5)
                result=self.request(port,command)
                self.assertEqual(result['patterns'],patterns)
                after=self.request(port,'status')
                self.assertEqual(after['note_fingerprint'],before['note_fingerprint'])
                self.assertEqual(after['allocations'],before['allocations'])

    def test_order_bookmarks_append_and_selection_independent_undo(self):
        for anchor in (0,5):
            with self.subTest(anchor=anchor):
                port=self.start();before=self.request(port,'status')
                rows=self.request(port,'order 0 2 0')['patterns']
                self.request(port,self.command(before,frame=anchor))
                after=self.request(port,'status')
                expected=[[f+(f>anchor),tag] for f,tag in before['bookmarks']]
                self.assertEqual(after['bookmarks'],expected)
                shifted=self.request(port,'order 0 2 0')['patterns']
                self.assertEqual(shifted,rows[:anchor+1]+[1]+rows[anchor+1:])
                self.control(port,3);self.control(port,1)
                undone=self.request(port,'status')
                self.assertEqual(undone['frames'],before['frames'])
                self.assertEqual(undone['bookmarks'],before['bookmarks'])
                self.assertEqual(undone['reference_fingerprint'],before['reference_fingerprint'])
                self.assertEqual(undone['note_fingerprint'],before['note_fingerprint'])

    def test_redo_uses_saved_slots_and_preserves_notes_without_rescanning(self):
        port=self.start();state=self.request(port,'status')
        result=self.request(port,self.command(state))
        self.control(port,1);self.control(port,39) # previously chosen1 now has a note.
        before=self.request(port,'status')
        self.control(port,2)
        after=self.request(port,'status')
        self.assertEqual(after['cell_reads'],before['cell_reads'])
        self.assertEqual(after['note_fingerprint'],before['note_fingerprint'])
        for channel,pattern in enumerate(result['patterns']):
            self.assertEqual(self.request(port,f'order 0 {channel} 1')['patterns'][0],pattern)

    def test_boundary_capacity_and_128_token_28_channels(self):
        token='a'*128;port=self.start(token=token)
        self.request(port,'macro 63 34 0',token=token)
        self.request(port,'macro 63 38 0',token=token)
        state=self.request(port,'status',token=token)
        command=self.command(state,track=63,frame=254,count=255,patterns='00'*28)
        self.assertEqual(len((token+'\t'+command+'\n').encode()),243)
        result=self.request(port,command,token=token)
        self.assertEqual((result['frame'],result['frame_count_after'],result['patterns']),(255,256,[1]*28))
        port=self.start();self.control(port,33);state=self.request(port,'status')
        self.reject(port,self.command(state,count=256),'frame_limit')

    def test_preallocation_revalidation_and_unknown_recorded_failures(self):
        for mode,error,recorded,inserted in ((12,'allocation_failed',0,False),(41,'conflict',0,False),
                (17,'outcome_unknown',1,False),(35,'outcome_unknown',1,False),
                (19,'outcome_unknown',1,True),(40,'outcome_unknown',1,True)):
            with self.subTest(mode=mode):
                port=self.start();state=self.request(port,'status');self.control(port,mode)
                result=self.request(port,self.command(state))
                self.assertEqual(result,dict(ok=False,error=error))
                after=self.request(port,'status')
                self.assertEqual(after['frames'],6+inserted)
                self.assertEqual(after['history'],recorded)
                self.assertEqual(after['allocations'],state['allocations'])
                self.assertEqual(after['note_fingerprint'],state['note_fingerprint'])
                self.control(port,0);self.control(port,1)
                self.assertEqual(self.request(port,'status')['frames'],6)
                self.assertEqual(self.request(port,'status')['reference_fingerprint'],state['reference_fingerprint'])

    def test_sane_metadata_and_actual_identity(self):
        for op in (21,22,23,24,25,26,32,28):
            with self.subTest(op=op):
                port=self.start();state=self.request(port,'status');self.control(port,op)
                self.reject(port,self.command(state),'identity_failed' if op==28 else 'snapshot_failed')

    def test_no_merge_and_stale_lifetime_before_history_pop(self):
        port=self.start();state=self.request(port,'status')
        self.request(port,self.command(state))
        self.request(port,self.command(state,count=7))
        self.assertEqual(self.request(port,'status')['history'],2)
        self.control(port,1)
        self.assertEqual(self.request(port,'status')['frames'],7)
        self.control(port,4)
        before=self.request(port,'status');self.control(port,1)
        after=self.request(port,'status')
        self.assertEqual(after['history'],0)
        for key in ('frames','reference_fingerprint','note_fingerprint','bookmarks','modified','updates'):
            self.assertEqual(after[key],before[key],key)

if __name__=='__main__':
    unittest.main()
