"""Official SDK and modeled TCP boundary; no configured bridge or MFC proof."""
import asyncio
import contextlib
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import test_dnft_mcp as base

RAW = '010340100000000000000000'
IDENTITY = 'a' * 32
INVALID = 'Invalid cell batch arguments (local; not sent); use one track, document_id and 1..512 unique strict cells.'
UNKNOWN = 'Cell batch outcome unknown. Re-read the cells and inspect native history; do not retry automatically.'
UPDATED = 'Cell batch rejected: unknown_command; no changes made. Requires an updated tracker; no legacy fallback.'


def arguments():
    return dict(track=0, document_id=IDENTITY, cells=[dict(channel=0, pattern=0, row=0,
        expected_cell=RAW, changes=dict(volume=0))])


def reply():
    return dict(ok=True, protocol=1, document_id=IDENTITY, track=0, changed=True,
        changed_count=1, cells=[dict(channel=0, pattern=0, row=0, changed=True,
        before=RAW, after=RAW[:6]+'00'+RAW[8:])])


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class BatchMCPTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)

    @contextlib.asynccontextmanager
    async def fixture(self, payload):
        state = dict(requests=[], applied=0)
        async def respond(reader, writer):
            request = await reader.readline()
            state['requests'].append(request)
            state['applied'] += 1  # Modeled dispatch, not native atomicity evidence.
            raw = payload() if callable(payload) else json.dumps(payload).encode()+b'\n'
            if raw is not None:
                writer.write(raw)
                await writer.drain()
            writer.close()
            await writer.wait_closed()
        listener = await asyncio.start_server(respond, '127.0.0.1', 0, limit=65537)
        async with listener:
            yield listener.sockets[0].getsockname()[1], state

    async def test_schema(self):
        async with self.session(None, None) as client:
            tools = {t.name:t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertIn('dnft_set_cells', tools)
            self.assertEqual(len(tools), 29)
            tool = tools['dnft_set_cells']
            self.assertEqual(tool['annotations'], dict(title=None, readOnlyHint=False,
                destructiveHint=True, idempotentHint=False, openWorldHint=False))
            schema = tool['inputSchema']
            self.assertEqual(set(schema['required']), {'track','document_id','cells'})
            cells = schema['properties']['cells']
            self.assertEqual((cells['minItems'],cells['maxItems']), (1,512))
            item = schema['$defs'][cells['items']['$ref'].split('/')[-1]]
            self.assertFalse(item['additionalProperties'])
            self.assertEqual(set(item['required']), {'channel','pattern','row','expected_cell','changes'})

    async def test_local_strict_before_any_send(self):
        async with self.fixture(reply()) as (port,state), self.session(port) as client:
            valid = arguments()
            cases = [{}, dict(valid, extra=1)]
            for key in valid:
                cases += [dict(valid, **{key:v}) for v in (None, True, 0.0, '0')]
            for entries in ([], [valid['cells'][0]]*513, [valid['cells'][0]]*2, [None]):
                cases.append(dict(valid, cells=entries))
            for key in valid['cells'][0]:
                for value in (None, True, 0.0):
                    cases.append(dict(valid, cells=[dict(valid['cells'][0], **{key:value})]))
            for bad in ({'volume':True}, {}, {'note':{'note':0,'octave':1}},
                        {'effects':[{'slot':0}]}, {'volume':0,'extra':1}):
                cases.append(dict(valid, cells=[dict(valid['cells'][0], changes=bad)]))
            cases.append(dict(valid, cells=[valid['cells'][0],dict(valid['cells'][0],row=1,changes={})]))
            for args in cases:
                with self.subTest(args=args):
                    result = await client.call_tool('dnft_set_cells', args)
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, INVALID)
                    self.assertEqual(state, dict(requests=[],applied=0))

    async def test_public_batch_decoded_one_send_and_poison(self):
        payload = reply()
        async with self.fixture(lambda: json.dumps(payload).encode()+b'\n') as (port,state), self.session(port) as client:
            result = await client.call_tool('dnft_set_cells', arguments())
            self.assertFalse(result.is_error, result.model_dump_json())
            self.assertEqual(result.structured_content['cells'][0]['before']['raw'], RAW)
            self.assertEqual(result.structured_content['cells'][0]['after']['raw'], reply()['cells'][0]['after'])
            self.assertEqual(len(state['requests']), 1)
            self.assertTrue(state['requests'][0].startswith((base.TOKEN+'\tset_cells 0 '+IDENTITY+' 1 ').encode()))
            poisons = [dict(reply(), **{k:v}) for k,v in [('changed_count',0),('changed_count',True),
                ('changed',False),('protocol',True),('track',True),('document_id','b'*32),('extra',1),('cells',[])]]
            for key,value in [('before','ff'*12),('after',RAW),('row',1),('channel',True),('changed',1),('extra',0)]:
                bad = reply(); bad['cells'][0][key] = value; poisons.append(bad)
            for bad in poisons:
                payload.clear(); payload.update(bad)
                prior = len(state['requests'])
                result = await client.call_tool('dnft_set_cells', arguments())
                self.assertEqual(result.content[0].text, 'Error executing tool dnft_set_cells: '+UNKNOWN)
                self.assertEqual(len(state['requests']), prior+1)

    async def test_unknown_command_no_fallback(self):
        async with self.fixture(dict(ok=False,error='unknown_command')) as (port,state), self.session(port) as client:
            result = await client.call_tool('dnft_set_cells', arguments())
            self.assertTrue(result.is_error)
            self.assertEqual(result.content[0].text, 'Error executing tool dnft_set_cells: '+UPDATED)
            self.assertEqual(len(state['requests']), 1)


class ProbeBatchTests(unittest.IsolatedAsyncioTestCase):
    fixture = BatchMCPTests.fixture

    async def run_probe(self, port, body, *argv, command='set_cells'):
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(port), DNFT_BRIDGE_TOKEN=base.TOKEN)
        process = await asyncio.create_subprocess_exec(sys.executable,
            str(base.ROOT/'tools/agent_bridge_probe.py'), command, *argv, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await asyncio.wait_for(process.communicate(body), 5)
        return process.returncode, stdout, stderr

    def body(self, count=1):
        records = [f'0 0 {i%256} {RAW} 008 000000000000000000000000' for i in range(count)]
        return ('0 '+IDENTITY+' '+str(count)+' '+' '.join(records)).encode()

    async def test_stdin_one_send_and_success_exact_streams(self):
        good = reply()
        async with self.fixture(good) as (port,state):
            result = await self.run_probe(port,self.body())
            self.assertEqual(result, (0,json.dumps(good).encode()+b'\n',b''))
            self.assertEqual(state['requests'], [(base.TOKEN+'\tset_cells ').encode()+self.body()+b'\n'])

    async def test_reject_all_stdin_before_socket_and_old_command_preserved(self):
        async with self.fixture(reply()) as (port,state):
            good = self.body()
            cases = [b'',good+b'\n',good+b'\r',good+b'\x00',good+b' ',b' '+good,
                good.replace(b'0 ',b'00 ',1),good.replace(b' 1 ',b' 0 ',1),
                self.body(2).replace(b'0 0 1 ',b'0 0 0 '),b'0'*65537,
                good.replace(b'008',b'000'),good.replace(b'008',b'001'),
                good.replace(b'008',b'00A'),good+b'\xff']
            for body in cases:
                code,out,err = await self.run_probe(port,body)
                self.assertEqual((code,out),(2,b''))
                self.assertTrue(err.endswith(b'error: invalid cell batch stdin; see --help for strict bounded input\n'),err)
                self.assertNotIn(base.TOKEN.encode(),err)
                self.assertEqual(state,dict(requests=[],applied=0))
            code,out,err = await self.run_probe(port,good,'extra')
            self.assertEqual((code,out),(2,b''))
            self.assertEqual(state['requests'],[])
            # Existing ping does not consume batch stdin or reinterpret it.
        async with self.fixture(dict(ok=True,protocol=1,reply='pong')) as (port,state):
            code,out,err = await self.run_probe(port,good,command='ping')
            self.assertEqual((code,err),(0,b''))
            self.assertEqual(json.loads(out),dict(ok=True,protocol=1,reply='pong'))
            self.assertEqual(state['requests'],[(base.TOKEN+'\tping\n').encode()])

    async def test_poison_exact_unknown_streams_never_resend(self):
        good = json.dumps(reply()).encode()+b'\n'
        poisons = [None,b'{bad\n',good[:-1],good.replace(b'\n',b'\r\n'),
            b'{"ok":true,"ok":false,"error":"conflict"}\n',b' '*131072+b'\n',
            b'\xff\n',b'{"ok":false,"error":"snapshot_failed"}\n',
            b'{"ok":false,"error":"outcome_unknown"}\n']
        for raw in poisons:
            async with self.fixture(lambda:raw) as (port,state):
                self.assertEqual(await self.run_probe(port,self.body()),(1,b'',(UNKNOWN+'\n').encode()))
                self.assertEqual((len(state['requests']),state['applied']),(1,1))

    async def test_joint_order_count_and_flags(self):
        good = reply()
        second = dict(good['cells'][0],row=1,changed=False,after=RAW)
        good['cells'].append(second)
        body = self.body(2).replace(b'0 0 1 '+RAW.encode()+b' 008 000000000000000000000000',
            b'0 0 1 '+RAW.encode()+b' 008 000000100000000000000000')
        async with self.fixture(good) as (port,state):
            self.assertEqual((await self.run_probe(port,body))[0],0)
        cases = []
        for field,value in [('changed_count',2),('changed',False),('track',True)]:
            cases.append(dict(good,**{field:value}))
        cases += [dict(good,cells=list(reversed(good['cells']))),dict(good,cells=good['cells']*2)]
        for bad in cases:
            async with self.fixture(bad) as (port,state):
                self.assertEqual(await self.run_probe(port,body),(1,b'',(UNKNOWN+'\n').encode()))
                self.assertEqual(len(state['requests']),1)


# This class crosses official MCP stdio -> production probe/TCP -> production
# native parser/core/action/storage/History. Only Document/MFC compatibility is
# modeled. The separate TCP-poison tests above establish no-resend semantics.
import test_native_cell_batch as native


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class BatchNativeMCPTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(native.BatchTests.setUpClass.__func__)
    tearDownClass = classmethod(native.BatchTests.tearDownClass.__func__)
    session = base.MCPTests.session
    start = native.BatchTests.start
    stop = staticmethod(native.BatchTests.stop)
    connect = native.BatchTests.connect
    exchange = native.BatchTests.exchange
    request = native.BatchTests.request
    context = native.BatchTests.context
    control = native.BatchTests.control

    def entries(self, port, addresses, volume=0):
        return [dict(channel=c,pattern=p,row=r,
            expected_cell=self.context(port,f'0 {c} {p} {r}')['cell'],
            changes=dict(volume=volume)) for c,p,r in addresses]

    async def test_real_native_joint_write_rejection_and_single_undo_redo(self):
        port = self.start()
        baseline = self.request(port,'status')
        entries = self.entries(port,[(0,0,4),(1,255,1)])
        self.assertEqual(entries[0]['expected_cell'][2:4],'ff')  # Untouched corrupt octave.
        args = dict(track=0,document_id=baseline['document_id'],cells=entries)
        async with self.session(port) as client:
            reply = await client.call_tool('dnft_set_cells',args)
            self.assertFalse(reply.is_error,reply.model_dump_json())
            self.assertEqual(reply.structured_content['changed_count'],2)
            applied = self.request(port,'status')
            self.assertEqual((applied['history'],applied['writes'],applied['actions']), (1,1,1))
            self.assertEqual(applied['hidden_cell'],baseline['hidden_cell'])
            for entry,result in zip(entries,reply.structured_content['cells']):
                self.assertEqual(result['before']['raw'],entry['expected_cell'])
                address = f"0 {entry['channel']} {entry['pattern']} {entry['row']}"
                self.assertEqual(self.context(port,address)['cell'],result['after']['raw'])
            noise = self.entries(port,[(3,0,0)])
            noise[0]['changes'] = dict(noise=12)
            reply = await client.call_tool('dnft_set_cells',dict(args,cells=noise))
            self.assertFalse(reply.is_error,reply.model_dump_json())
            self.assertEqual(reply.structured_content['cells'][0]['after']['raw'][:4],'0502')
            self.control(port,1)
            applied = self.request(port,'status')
            bad = copy.deepcopy(args)
            for entry in bad['cells']:
                entry['expected_cell'] = self.context(port,f"0 {entry['channel']} {entry['pattern']} {entry['row']}")['cell']
                entry['changes'] = dict(volume=1)
            bad['cells'][-1]['expected_cell'] = 'ff'*12
            rejected = await client.call_tool('dnft_set_cells',bad)
            self.assertEqual(rejected.content[0].text,'Error executing tool dnft_set_cells: Cell batch rejected: conflict; no changes made.')
            self.assertEqual(self.request(port,'status'),applied)
            self.control(port,1)
            undone = self.request(port,'status')
            for key in ('note_fingerprint','allocations','modified'):
                self.assertEqual(undone[key],baseline[key],key)
            noop = copy.deepcopy(args)
            for entry in noop['cells']: entry['changes'] = dict(volume=16)
            reply = await client.call_tool('dnft_set_cells',noop)
            self.assertFalse(reply.is_error,reply.model_dump_json())
            self.assertEqual((reply.structured_content['changed'],reply.structured_content['changed_count']), (False,0))
            self.assertEqual(self.request(port,'status'),undone)
            self.control(port,2)
            self.assertEqual(self.request(port,'status')['note_fingerprint'],applied['note_fingerprint'])

    async def test_real_512_cells_through_bounded_stdin_and_one_history_item(self):
        port = self.start()
        state = self.request(port,'status')
        raw = '000040100000000000000000'
        entries = [dict(channel=27,pattern=255-i//156,row=100+i%156,
            expected_cell=raw,changes=dict(volume=0)) for i in range(512)]
        async with self.session(port) as client:
            reply = await client.call_tool('dnft_set_cells',dict(track=63,
                document_id=state['document_id'],cells=entries))
            self.assertFalse(reply.is_error,reply.model_dump_json())
            self.assertEqual(reply.structured_content['changed_count'],512)
            self.assertEqual(len(reply.structured_content['cells']),512)
            for entry,result in zip(entries,reply.structured_content['cells']):
                for key in ('channel','pattern','row'): self.assertEqual(result[key],entry[key])
                self.assertEqual(result['after']['raw'],raw[:6]+'00'+raw[8:])
            after = self.request(port,'status')
            self.assertEqual((after['history'],after['writes'],after['actions']), (1,1,1))
            self.control(port,1)
            undone = self.request(port,'status')
            for key in ('note_fingerprint','allocations','modified'):
                self.assertEqual(undone[key],state[key],key)


if __name__ == '__main__':
    unittest.main()
