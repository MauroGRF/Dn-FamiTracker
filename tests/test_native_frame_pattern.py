"""Public native frame-reference writes; production core/action/history, synthetic doc."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import test_native_pitch_edit as legacy
import test_local_agent_bridge as transport


class FramePatternTests(unittest.TestCase):
    stop = staticmethod(legacy.PitchTests.stop)
    connect = legacy.PitchTests.connect
    exchange = legacy.PitchTests.exchange
    start = legacy.PitchTests.start
    request = legacy.PitchTests.request
    context = legacy.PitchTests.context
    control = legacy.PitchTests.control

    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.host = str(Path(cls.scratch.name) / 'frame-pattern-host')
        action = Path(cls.scratch.name) / 'Action.cpp'
        action.write_text((transport.ROOT / 'Source/Action.cpp').read_text().replace(
            '#include "stdafx.h"', ''))
        source = (transport.ROOT / 'Source/FamiTrackerTypes.cpp').read_text()
        resolver = Path(cls.scratch.name) / 'resolver.cpp'
        resolver.write_text('#include "FamiTrackerTypes.h"\n' +
                            source[source.index('effect_t GetEffectFromChar('):])
        build = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-parameter', '-ISource', 'Source/LocalAgentBridge.cpp',
            'Source/LocalAgentEdit.cpp', str(action), str(resolver),
            'tests/frame_pattern_host.cpp', '-o', cls.host], cwd=transport.ROOT,
            capture_output=True, text=True, timeout=15)
        if build.returncode:
            cls.scratch.cleanup()
            raise AssertionError((build.returncode, build.stdout, build.stderr))

    @classmethod
    def tearDownClass(cls):
        legacy.PitchTests.tearDownClass.__func__(cls)

    def test_assigns_one_reference(self):
        port = self.start()
        context = self.context(port)
        result = self.request(port, f"set_frame_pattern 0 0 0 {context['document_id']} 0 5")
        self.assertEqual(result, dict(ok=True, protocol=1,
            document_id=context['document_id'], track=0, frame=0, channel=0,
            changed=True, before=0, after=5))

    def command(self, state, **changes):
        args = dict(track=0, frame=0, channel=0, identity=state['document_id'], expected=0, pattern=5)
        args.update(changes)
        return 'set_frame_pattern {track} {frame} {channel} {identity} {expected} {pattern}'.format(**args)

    def unchanged(self, before, after, reads):
        self.assertEqual(after['reference_reads'] - before['reference_reads'], reads)
        self.assertEqual({k:v for k,v in after.items() if k != 'reference_reads'},
                         {k:v for k,v in before.items() if k != 'reference_reads'})

    def reject(self, port, command, error, reads=0, token=transport.TOKEN):
        before = self.request(port, 'status')
        self.assertEqual(self.request(port, command, token), dict(ok=False, error=error))
        self.unchanged(before, self.request(port, 'status'), reads)

    def test_strict_grammar_auth_and_bounds(self):
        port = self.start()
        state = self.request(port, 'status')
        command = self.command(state)
        self.reject(port, 'set_frame_pattern nonsense', 'unauthorized', token='b'*64)
        for bad in (command+' extra', command+' ', command.replace(' 0 ', ' 00 ', 1),
                    command.replace(' 0 ', ' -1 ', 1), command.replace(' 0 ', ' +0 ', 1),
                    command.replace(' 0 ', ' 0.0 ', 1), command.replace(' 0 ', ' true ', 1),
                    command.replace(' 0 ', '  0 ', 1), command.replace(state['document_id'], 'F'*32),
                    command.replace(state['document_id'], 'a'*31), command+'\r', command+'\x00',
                    command.rsplit(' ',1)[0], self.command(state, pattern=65536)):
            with self.subTest(command=bad):
                self.reject(port, bad, 'malformed')
        for changes in (dict(track=64), dict(frame=256), dict(channel=28),
                        dict(expected=256), dict(pattern=256)):
            self.reject(port, self.command(state, **changes), 'out_of_range')
        self.reject(port, self.command(state, identity='0'*32), 'conflict')
        self.reject(port, self.command(state, expected=5, pattern=0), 'conflict', reads=1)

    def test_permission_checked_even_for_noop(self):
        for flag in (None, '', '0', 'true', '01', '1 ', '2', 'x'*200):
            with self.subTest(flag=flag):
                port = self.start(flag)
                state = self.request(port, 'status')
                self.reject(port, self.command(state), 'write_disabled')
                self.reject(port, self.command(state, pattern=0), 'write_disabled')

    def test_one_scalar_changes_notes_and_other_references_preserved(self):
        port = self.start()
        source = self.request(port, 'notes 0 2 5 0')
        target = self.request(port, 'notes 0 2 2 0')
        before = self.request(port, 'status')
        command = self.command(before, frame=3, channel=2, expected=5, pattern=2)
        self.assertEqual(self.request(port, command), dict(ok=True, protocol=1,
            document_id=before['document_id'], track=0, frame=3, channel=2, changed=True, before=5, after=2))
        after = self.request(port, 'status')
        self.assertEqual((after['history'], after['redo'], after['reference_writes'], after['updates'],
                          after['life_actions'], after['modified']), (1,0,1,1,1,True))
        for key in ('allocations','writes','cell_reads','note_fingerprint','navigation'):
            self.assertEqual(after[key], before[key], key)
        self.assertNotEqual(after['reference_fingerprint'], before['reference_fingerprint'])
        self.assertEqual(self.request(port, 'order 0 2 0')['patterns'][:4], [0,0,2,2])
        self.assertEqual(self.request(port, 'order 0 0 0')['patterns'][:4], [0,0,2,2])
        self.assertEqual(self.request(port, 'notes 0 2 5 0'), source)
        self.assertEqual(self.request(port, 'notes 0 2 2 0'), target)
        matrix = self.request(port, 'frame_matrix 0 3 0 0 0000004')
        self.assertEqual(matrix['channels'][0]['pattern'], 2)
        self.assertEqual(matrix['data'], '0502031000000b0000000000')

    def test_maximum_indices_empty_slot_and_request_budget(self):
        token = 'a'*128
        port = self.start(token=token)
        state = self.request(port, 'status', token)
        command = self.command(state, track=63, frame=255, channel=27, pattern=255)
        self.assertLessEqual(len((token+'\t'+command+'\n').encode()),256)
        result = self.request(port, command, token)
        self.assertEqual((result['before'],result['after'],result['changed']), (0,255,True))
        after = self.request(port, 'status', token)
        self.assertEqual((after['allocations'],after['note_fingerprint'],after['cell_reads']),
                         (state['allocations'],state['note_fingerprint'],state['cell_reads']))
        self.assertEqual(self.request(port, 'order 63 27 255', token)['patterns'],[255])
        page = self.request(port, 'frame_matrix 63 255 0 0 8000000', token)
        self.assertEqual(page['channels'][0]['pattern'],255)
        self.assertEqual(page['data'],'000040100000000000000000')

    def test_noop_preserves_redo_and_conflict_precedes_noop(self):
        port = self.start()
        state = self.request(port, 'status')
        self.request(port, self.command(state))
        self.control(port,1)
        before = self.request(port,'status')
        self.assertEqual((before['history'],before['redo'],before['modified']),(0,1,False))
        result = self.request(port,self.command(state,pattern=0))
        self.assertEqual((result['changed'],result['before'],result['after']),(False,0,0))
        self.unchanged(before,self.request(port,'status'),1)
        self.control(port,2)
        self.assertEqual(self.request(port,'order 0 0 0')['patterns'][0],5)
        self.reject(port,self.command(state), 'conflict',reads=1)

    def test_navigation_independent_undo_redo_and_no_merge(self):
        port = self.start()
        state = self.request(port,'status')
        address = dict(track=1,frame=7,channel=1)
        self.request(port,self.command(state,**address,pattern=11))
        self.control(port,3)
        self.control(port,1)
        self.assertEqual(self.request(port,'order 1 1 7')['patterns'][0],0)
        self.assertEqual(self.request(port,'order 0 0 0')['patterns'][0],0)
        self.control(port,2)
        self.assertEqual(self.request(port,'order 1 1 7')['patterns'][0],11)
        self.request(port,self.command(state,**address,expected=11,pattern=12))
        self.assertEqual(self.request(port,'status')['history'],2)
        self.control(port,1)
        self.assertEqual(self.request(port,'order 1 1 7')['patterns'][0],11)
        self.control(port,1)
        self.assertEqual(self.request(port,'order 1 1 7')['patterns'][0],0)
        final = self.request(port,'status')
        self.assertEqual((final['history'],final['redo'],final['modified'],final['navigation']),(0,2,False,1))

    def test_precommit_capacity_action_and_revalidation_failures(self):
        for mode, error, reads in ((12,'allocation_failed',1),(15,'allocation_failed',1),(16,'conflict',2)):
            with self.subTest(mode=mode):
                port = self.start()
                state = self.request(port,'status')
                self.control(port,mode)
                self.reject(port,self.command(state),error,reads)

    def test_postrecord_and_postcommit_failures_stay_undoable_unknown(self):
        for mode, applied in ((17,False),(18,True),(19,True)):
            with self.subTest(mode=mode):
                port = self.start()
                state = self.request(port,'status')
                self.control(port,mode)
                self.assertEqual(self.request(port,self.command(state)),dict(ok=False,error='outcome_unknown'))
                after = self.request(port,'status')
                self.assertEqual((after['history'],after['life_actions'],after['reference_writes']),(1,1,int(applied)))
                self.assertEqual(after['note_fingerprint'],state['note_fingerprint'])
                self.control(port,0)
                self.assertEqual(self.request(port,'order 0 0 0')['patterns'][0],5 if applied else 0)
                self.control(port,1)
                self.assertEqual(self.request(port,'order 0 0 0')['patterns'][0],0)
                self.assertFalse(self.request(port,'status')['modified'])

    def test_structural_identity_stops_stale_undo_without_mutation(self):
        port = self.start()
        old = self.request(port,'status')
        self.request(port,self.command(old))
        self.control(port,4)
        current = self.request(port,'status')
        self.assertNotEqual(old['document_id'],current['document_id'])
        self.reject(port,self.command(old,expected=5,pattern=7),'conflict')
        before = self.request(port,'status')
        result = self.request(port,self.command(current,expected=5,pattern=5))
        self.assertFalse(result['changed'])
        self.unchanged(before,self.request(port,'status'),1)
        self.control(port,1)
        after = self.request(port,'status')
        self.assertEqual((after['history'],after['redo'],after['reference_writes'],after['modified']),(0,0,1,True))
        self.assertEqual(after['reference_fingerprint'],before['reference_fingerprint'])
        self.control(port,2)
        self.assertEqual(self.request(port,'status'),after)

    def test_loaded_dimensions_and_identity_fail_closed(self):
        for mode,error,reads in ((9,'busy',0),(10,'not_loaded',0),(11,'identity_failed',0),
                (20,'snapshot_failed',0),(21,'snapshot_failed',0),(22,'snapshot_failed',0),
                (23,'snapshot_failed',0),(24,'snapshot_failed',0),(25,'snapshot_failed',0),
                (26,'snapshot_failed',1),(27,'identity_failed',0),(28,'identity_failed',0)):
            with self.subTest(mode=mode):
                port = self.start()
                state = self.request(port,'status')
                self.control(port,mode)
                self.reject(port,self.command(state),error,reads)


if __name__ == '__main__':
    unittest.main()
