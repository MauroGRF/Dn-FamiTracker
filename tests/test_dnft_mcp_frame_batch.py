"""Independent fake-native TCP replies; never connects to a configured tracker."""
import asyncio
import contextlib
import json
import os
import sys
import tempfile
import unittest
import test_dnft_mcp as base

IDENTITY = 'a' * 32
INVALID = 'Invalid frame batch arguments (local; not sent); use a complete strict before-order matrix and 1..256 sequential operations.'
UNKNOWN = 'Frame batch outcome unknown. Re-read frame context and inspect native history; do not retry automatically.'


def arguments(operations=None):
    return dict(track=0, document_id=IDENTITY, expected_order=[[0], [1]],
                operations=operations or [dict(op='set_reference', frame=0, channel=0, pattern=2)])


def state(rows=None, bookmarks=None):
    rows = rows or [[0], [1]]
    physical = [row + [0]*27 for row in rows] + [[0]*28 for _ in range(256-len(rows))]
    return dict(frame_count=len(rows), order=bytes(v for r in rows for v in r).hex(),
                physical_order=bytes(v for r in physical for v in r).hex(),
                empty_patterns=['ff'*32], bookmarks=bookmarks or [])


def reply(before=None, after=None):
    before = before or state()
    after = after or state([[2], [1]])
    return dict(ok=True, protocol=1, document_id=IDENTITY, track=0, track_count=1,
                channel_count=1, physical_channel_count=28, pattern_length=64,
                changed=before != after, before=before, after=after)


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class FrameBatchTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)

    @contextlib.asynccontextmanager
    async def fixture(self, payload):
        counters = dict(requests=[], applied=0)
        async def respond(reader, writer):
            counters['requests'].append(await reader.readline())
            counters['applied'] += 1
            raw = payload() if callable(payload) else json.dumps(payload).encode()+b'\n'
            if raw is not None:
                chunks = raw if isinstance(raw, list) else [raw]
                for chunk in chunks:
                    writer.write(chunk)
                    await writer.drain()
                    if len(chunks)>1:
                        await asyncio.sleep(0.001)
            writer.close()
            await writer.wait_closed()
        listener = await asyncio.start_server(respond, '127.0.0.1', 0, limit=524289)
        async with listener:
            yield listener.sockets[0].getsockname()[1], counters

    async def test_local_admission_all_five_operations(self):
        async with self.fixture(reply()) as (port, counters), self.session(port) as client:
            cases = [dict(op='set_reference', frame=0, channel=True, pattern=1),
                     dict(op='insert_after', frame=2), dict(op='delete', frame=0),
                     dict(op='move', **{'from':0, 'to':2}), dict(op='reorder', order=[0,0])]
            for operation in cases:
                with self.subTest(operation=operation):
                    ops = [dict(op='delete', frame=0), operation] if operation['op']=='delete' else [operation]
                    result = await client.call_tool('dnft_edit_frames', arguments(ops))
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, INVALID)
                    self.assertEqual(counters, dict(requests=[], applied=0))
            for bad in (dict(arguments(), track=True), dict(arguments(), extra=1),
                        dict(arguments(), expected_order=[[True]]),
                        dict(arguments(), expected_order=[[0],[0,1]]),
                        dict(arguments(), expected_order=[]),
                        dict(arguments(), expected_order=[[0]*29]),
                        dict(arguments(), expected_order=[[0]]*257),
                        dict(arguments(), operations=[]),
                        dict(arguments(), operations=[dict(op='delete',frame=0)]*257),
                        dict(arguments(), operations=[dict(op='insert_after',frame=0,extra=1)]),
                        dict(arguments(), operations=[dict(op='insert_after',frame=0)],expected_order=[[0]]*256),
                        dict(arguments(), operations=[dict(op='move',**{'from':0.0,'to':0})]),
                        dict(arguments(), operations=[dict(op='set_reference',frame=0,channel=0,pattern=None)])):
                result = await client.call_tool('dnft_edit_frames', bad)
                self.assertEqual(result.content[0].text, INVALID)
                self.assertEqual(counters, dict(requests=[], applied=0))

    async def test_context_schema_and_raw_bytes(self):
        data = reply()
        data = {k:v for k,v in data.items() if k not in ('before','after','changed')}
        data.update(write_enabled=False, state=state(bookmarks=[dict(frame=4294967295,
            row=4294967295,highlight=[-2147483648,2147483647,0],persist=True,name_hex='ff00')]))
        async with self.fixture(data) as (port,counters), self.session(port) as client:
            tools = {t.name:t for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools),20)
            schema = tools['dnft_edit_frames'].model_dump(by_alias=True)['inputSchema']
            self.assertEqual(set(schema['required']), {'track','document_id','expected_order','operations'})
            self.assertIn('discriminator',schema['properties']['operations']['items'])
            result = await client.call_tool('dnft_frame_context',dict(track=0))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(result.structured_content['state'],dict(data['state'],patterns=[[0],[1]]))
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tframe_context 0\n').encode()])

    async def test_set_reference_and_full_state_tampering_no_resend(self):
        payload = reply()
        async with self.fixture(lambda:json.dumps(payload).encode()+b'\n') as (port,counters), self.session(port) as client:
            result = await client.call_tool('dnft_edit_frames',arguments())
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(result.structured_content['after']['patterns'],[[2],[1]])
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tedit_frames 0 '+IDENTITY+' 2 1 0001 1 S 0 0 2\n').encode()])
            poisons = [dict(reply(),changed=False),dict(reply(),protocol=True),dict(reply(),track_count=True)]
            for field,value in [('order','0301'),('physical_order','02ff'+reply()['after']['physical_order'][4:]),
                                ('empty_patterns',['fe'+'ff'*31]),('bookmarks',[dict(frame=0,row=0,highlight=[0,0,0],persist=False,name_hex='')])]:
                bad=reply(); bad['after'][field]=value; poisons.append(bad)
            for target in ('before','after'):
                for field,value in [('frame_count',True),('order','0001' if target=='after' else '0002'),
                                    ('physical_order','FF'*7168),('empty_patterns',['ff'*31]),('extra',0)]:
                    bad=reply();bad[target][field]=value;poisons.append(bad)
                for field,value in [('frame',4294967296),('row',-1),('highlight',[True,0,0]),
                                    ('persist',0),('name_hex','Ff'),('extra',0)]:
                    bad=reply();mark=dict(frame=0,row=200,highlight=[0,0,0],persist=True,name_hex='ff')
                    mark[field]=value;bad[target]['bookmarks']=[mark];poisons.append(bad)
            for bad in poisons:
                payload.clear();payload.update(bad)
                previous=len(counters['requests'])
                result=await client.call_tool('dnft_edit_frames',arguments())
                self.assertTrue(result.is_error)
                self.assertEqual(result.content[0].text,'Error executing tool dnft_edit_frames: '+UNKNOWN)
                self.assertEqual(len(counters['requests']),previous+1)

    async def test_sequential_operations_hidden_rows_and_outside_bookmarks(self):
        mark = dict(frame=1,row=200,highlight=[-1,4,0],persist=True,name_hex='ff00')
        outside = dict(mark,frame=300,row=4294967295,name_hex='')
        before = state(bookmarks=[mark,dict(mark),outside])
        physical = bytearray.fromhex(before['physical_order'])
        physical[27]=7; physical[55]=9; physical[255*28+27]=123
        before['physical_order']=physical.hex()
        # I0 => [0,2,1], M2->0 => [1,0,2], R[2,0,1] => [2,1,0],
        # D1 => [2,0], S1=4. Both original frame1 bookmarks are deleted.
        ops = [dict(op='insert_after',frame=0),dict(op='move',**{'from':2,'to':0}),
               dict(op='reorder',order=[2,0,1]),dict(op='delete',frame=1),
               dict(op='set_reference',frame=1,channel=0,pattern=4)]
        after = state([[2],[4]],bookmarks=[outside])
        final = bytearray.fromhex(after['physical_order'])
        final[55]=7; final[255*28+27]=123
        after['physical_order']=final.hex()
        payload = reply(before,after)
        async with self.fixture(payload) as (port,counters), self.session(port) as client:
            result = await client.call_tool('dnft_edit_frames',arguments(ops))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(result.structured_content['after']['bookmarks'],[outside])
            self.assertEqual(len(counters['requests']),1)

    async def test_permutation_preserves_hidden_bookmark_rows_duplicates_order(self):
        first = dict(frame=1,row=200,highlight=[0,0,0],persist=False,name_hex='ff')
        outside = dict(first,frame=300,name_hex='')
        before=state(bookmarks=[first,outside,dict(first)])
        after=state([[1],[0]],bookmarks=[dict(first,frame=0),outside,dict(first,frame=0)])
        payload=reply(before,after)
        async with self.fixture(payload) as (port,counters), self.session(port) as client:
            result=await client.call_tool('dnft_edit_frames',arguments([dict(op='reorder',order=[1,0])]))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(result.structured_content['after']['bookmarks'],after['bookmarks'])
            self.assertEqual(len(counters['requests']),1)

    async def test_noop_and_insertion_reservations_then_free_again(self):
        payload=reply(state(),state())
        async with self.fixture(lambda:json.dumps(payload).encode()+b'\n') as (port,counters), self.session(port) as client:
            ops=[dict(op='move',**{'from':1,'to':1}),dict(op='reorder',order=[0,1])]
            result=await client.call_tool('dnft_edit_frames',arguments(ops))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertFalse(result.structured_content['changed'])
            ops=[dict(op='insert_after',frame=0),dict(op='insert_after',frame=1),
                 dict(op='delete',frame=1),dict(op='insert_after',frame=0)]
            # Slots2 then3 reserved; delete2 frees it, next insertion selects2.
            payload.clear();payload.update(reply(state(),state([[0],[2],[3],[1]])))
            result=await client.call_tool('dnft_edit_frames',arguments(ops))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(len(counters['requests']),2)
            before=state();physical=bytearray.fromhex(before['physical_order']);physical[55]=9
            before['physical_order']=physical.hex()
            payload.clear();payload.update(reply(before,state()))
            result=await client.call_tool('dnft_edit_frames',arguments([
                dict(op='delete',frame=1),dict(op='insert_after',frame=0)]))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertTrue(result.structured_content['changed'])
            self.assertEqual(result.structured_content['before']['patterns'],result.structured_content['after']['patterns'])
            self.assertEqual(len(counters['requests']),3)

    async def test_sdk_native_errors_and_lost_replies_no_fallback(self):
        raw=b''
        async with self.fixture(lambda:raw) as (port,counters), self.session(port) as client:
            for code in ('conflict','frame_limit','no_free_pattern','unknown_command',
                         'snapshot_failed','outcome_unknown','unrecognized'):
                raw=json.dumps(dict(ok=False,error=code)).encode()+b'\n'
                result=await client.call_tool('dnft_edit_frames',arguments())
                self.assertTrue(result.is_error)
                text=result.content[0].text
                if code in ('conflict','frame_limit','no_free_pattern','unknown_command'):
                    self.assertIn('no changes made.',text)
                else:
                    self.assertEqual(text,'Error executing tool dnft_edit_frames: '+UNKNOWN)
                self.assertEqual(len(counters['requests']),counters['applied'])
            previous=len(counters['requests'])
            for raw in (None,b'[]\n',b'{"ok":false,"ok":true}\n'):
                result=await client.call_tool('dnft_edit_frames',arguments())
                self.assertEqual(result.content[0].text,'Error executing tool dnft_edit_frames: '+UNKNOWN)
                previous+=1
                self.assertEqual(len(counters['requests']),previous)

    async def test_insert_rejects_nonlowest_bitmap_exhaustion_and_overflow_success(self):
        before=state()
        cases=[(before,state([[0],[3],[1]]))]  # 2, not3, is the lowest eligible.
        occupied=state();occupied['empty_patterns']=['00'*32]
        impossible=state([[0],[2],[1]]);impossible['empty_patterns']=['00'*32]
        cases.append((occupied,impossible))
        mark=dict(frame=4294967295,row=200,highlight=[0,0,0],persist=True,name_hex='ff')
        overflow=state(bookmarks=[mark]);after=state([[0],[2],[1]],bookmarks=[mark])
        cases.append((overflow,after))
        payload=reply()
        async with self.fixture(lambda:json.dumps(payload).encode()+b'\n') as (port,counters), self.session(port) as client:
            for before,after in cases:
                payload.clear();payload.update(reply(before,after))
                result=await client.call_tool('dnft_edit_frames',arguments([dict(op='insert_after',frame=0)]))
                self.assertEqual(result.content[0].text,'Error executing tool dnft_edit_frames: '+UNKNOWN)
            self.assertEqual(len(counters['requests']),3)
            before=state();before['empty_patterns']=['10'+'00'*31]  # LSB-first: only slot4 empty.
            after=state([[0],[4],[1]]);after['empty_patterns']=before['empty_patterns']
            payload.clear();payload.update(reply(before,after))
            result=await client.call_tool('dnft_edit_frames',arguments([dict(op='insert_after',frame=0)]))
            self.assertFalse(result.is_error,result.model_dump_json())
            self.assertEqual(len(counters['requests']),4)


class ProbeFrameBatchTests(unittest.IsolatedAsyncioTestCase):
    fixture=FrameBatchTests.fixture

    async def probe(self,port,body=b'',command='edit_frames',parameters=()):
        process=await asyncio.create_subprocess_exec(sys.executable,
            str(base.ROOT/'tools/agent_bridge_probe.py'),command,*parameters,
            env=dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        out,err=await asyncio.wait_for(process.communicate(body),5)
        return process.returncode,out,err

    def body(self):
        return ('0 '+IDENTITY+' 2 1 0001 1 S 0 0 2').encode()

    async def test_exact_streams_stdin_and_old_ping(self):
        good=reply()
        async with self.fixture(good) as (port,counters):
            self.assertEqual(await self.probe(port,self.body()),(0,json.dumps(good).encode()+b'\n',b''))
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tedit_frames ').encode()+self.body()+b'\n'])
        pong=dict(ok=True,protocol=1,reply='pong')
        async with self.fixture(pong) as (port,counters):
            self.assertEqual(await self.probe(port,b'invalid new stdin',command='ping'),
                             (0,json.dumps(pong).encode()+b'\n',b''))
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tping\n').encode()])

    async def test_strict_stdin_never_sends_rejected_tail(self):
        good=self.body()
        cases=[b'',good+b'\n',good+b'\r',good+b' ',b' '+good,good+b'\xff',
               good.replace(b'0 ',b'00 ',1),good.replace(b'S 0 0 2',b'S 0 0 2 D 0'),
               good.replace(b'S 0 0 2',b'R 2 0 0'),b'0'*524289]
        async with self.fixture(reply()) as (port,counters):
            for body in cases:
                code,out,err=await self.probe(port,body)
                self.assertEqual((code,out),(2,b''))
                self.assertTrue(err.endswith(b'error: invalid structural frame arguments; see --help for strict bounded input\n'),err)
                self.assertNotIn(base.TOKEN.encode(),err)
                self.assertEqual(counters,dict(requests=[],applied=0))

    async def test_malformed_lost_applied_replies_unknown_never_resend(self):
        good=json.dumps(reply()).encode()+b'\n'
        cases=[None,b'{bad\n',good[:-1],good.replace(b'\n',b'\r\n'),b'[]\n',
               b'{"ok":true,"ok":false}\n',b' '*262144+b'\n',b'\xff\n',
               b'{"ok":false,"error":"snapshot_failed"}\n',
               b'{"ok":false,"error":"outcome_unknown"}\n']
        for raw in cases:
            async with self.fixture(lambda:raw) as (port,counters):
                self.assertEqual(await self.probe(port,self.body()),(1,b'',(UNKNOWN+'\n').encode()))
                self.assertEqual((len(counters['requests']),counters['applied']),(1,1))

    async def test_precommit_codes_only_and_upgrade_without_fallback(self):
        codes=('unauthorized','malformed','too_large','unknown_command','busy','not_loaded',
               'write_disabled','identity_failed','out_of_range','conflict','allocation_failed',
               'frame_limit','no_free_pattern')
        for code in codes:
            data=dict(ok=False,error=code)
            async with self.fixture(data) as (port,counters):
                self.assertEqual(await self.probe(port,self.body()),(1,json.dumps(data).encode()+b'\n',b''))
                self.assertEqual(len(counters['requests']),1)

    async def test_context_uses_only_small_request_and_large_reply(self):
        data=reply();data={k:v for k,v in data.items() if k not in ('before','after','changed')}
        data.update(state=state(),write_enabled=True)
        async with self.fixture(data) as (port,counters):
            self.assertGreater(len(json.dumps(data)),2048)
            self.assertEqual(await self.probe(port,b'ignored stdin',command='frame_context',parameters=('0',)),
                             (0,json.dumps(data).encode()+b'\n',b''))
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tframe_context 0\n').encode()])

    async def test_worst_widths_fragmentation_and_command_specific_caps(self):
        native=state()  # Replace dimensions with full-width fixture, not SDK modeling.
        native.update(frame_count=256,order='ff'*7168,physical_order='ff'*7168,
                      empty_patterns=['ff'*32]*28)
        data=reply(native,native);data['channel_count']=28
        tokens=' '.join(['R 256 '+' '.join(map(str,range(256)))]*256)
        body=('0 '+IDENTITY+' 256 28 '+'ff'*7168+' 256 '+tokens).encode()
        self.assertGreater(len(body),65536)
        raw=json.dumps(data).encode()+b'\n'
        async with self.fixture(lambda:[raw[:100],raw[100:12000],raw[12000:]]) as (port,counters):
            self.assertEqual(await self.probe(port,body),(0,raw,b''))
            self.assertEqual(len(counters['requests']),1)
            self.assertEqual(counters['requests'][0],(base.TOKEN+'\tedit_frames ').encode()+body+b'\n')
        # Large reply remains forbidden for old ping; its stdin is still ignored.
        async with self.fixture(data) as (port,counters):
            code,out,err=await self.probe(port,body,command='ping')
            self.assertEqual((code,out),(1,b''))
            self.assertEqual(err,b'Local agent bridge: bridge reply exceeds 2048 bytes\n')
            self.assertEqual(counters['requests'],[(base.TOKEN+'\tping\n').encode()])


if __name__ == '__main__':
    unittest.main()
