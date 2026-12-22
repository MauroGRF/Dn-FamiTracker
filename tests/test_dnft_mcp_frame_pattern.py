"""Official SDK frame assignment against isolated production TCP/action fixture."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import sys
import unittest
import test_dnft_mcp as base
import test_dnft_mcp_matrix as matrix_tests
import test_native_frame_pattern as native

ARGS = dict(track=0, frame=3, channel=2, document_id='a'*32, expected_pattern=5, pattern=2)
INVALID = 'Invalid frame pattern arguments (local; not sent); use the explicit bounded frame/channel, lowercase identity and expected/target patterns.'
UNKNOWN = 'Frame pattern assignment outcome unknown. Re-read the frame reference and inspect native history; do not retry automatically.'


def success(**changes):
    return dict(ok=True, protocol=1, document_id=ARGS['document_id'], track=0, frame=3,
                channel=2, changed=True, before=5, after=2) | changes


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class FramePatternMCPTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session
    endpoint = matrix_tests.MatrixTests.endpoint
    setUpClass = classmethod(native.FramePatternTests.setUpClass.__func__)
    tearDownClass = classmethod(native.FramePatternTests.tearDownClass.__func__)
    start = native.FramePatternTests.start
    stop = staticmethod(native.FramePatternTests.stop)
    connect = native.FramePatternTests.connect
    exchange = native.FramePatternTests.exchange
    request = native.FramePatternTests.request
    control = native.FramePatternTests.control

    async def test_public_assignment(self):
        async with self.endpoint(success()) as (port, requests), self.session(port) as client:
            reply = await client.call_tool('dnft_set_frame_pattern', ARGS)
            self.assertFalse(reply.is_error, reply.model_dump_json())
            self.assertEqual(reply.structured_content, success())
            self.assertEqual(requests, ['set_frame_pattern 0 3 2 '+'a'*32+' 5 2\n'])

    async def call(self, client, args):
        reply = await client.call_tool('dnft_set_frame_pattern', args)
        self.assertFalse(reply.is_error, reply.model_dump_json())
        self.assertEqual(json.loads(reply.content[0].text),reply.structured_content)
        return reply.structured_content

    async def error(self, client, args, expected=UNKNOWN, local=False):
        reply = await client.call_tool('dnft_set_frame_pattern', args)
        self.assertTrue(reply.is_error)
        self.assertIsNone(reply.structured_content)
        self.assertEqual(reply.content[0].text,expected if local else 'Error executing tool dnft_set_frame_pattern: '+expected)
        self.assertNotIn(base.TOKEN,reply.model_dump_json())

    async def test_discovery_strict_six_fields_and_annotation(self):
        async with self.session(None,None) as client:
            tools = {t.name:t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools),29)
            tool = tools['dnft_set_frame_pattern']
            self.assertEqual(tool['annotations'],dict(title=None,readOnlyHint=False,destructiveHint=True,idempotentHint=False,openWorldHint=False))
            schema = tool['inputSchema']
            self.assertEqual(set(schema['properties']),set(ARGS))
            self.assertEqual(set(schema['required']),set(ARGS))
            for key, maximum in [('track',63),('frame',255),('channel',27),('expected_pattern',255),('pattern',255)]:
                self.assertEqual((schema['properties'][key]['minimum'],schema['properties'][key]['maximum']),(0,maximum))
            self.assertEqual(schema['properties']['document_id']['pattern'],'^[0-9a-f]{32}$')

    async def test_local_rejections_send_nothing(self):
        async with self.endpoint(success()) as (port, requests), self.session(port) as client:
            cases = [{},dict(ARGS,force=True)]
            for key in ARGS:
                cases.append({k:v for k,v in ARGS.items() if k != key})
                cases += [dict(ARGS,**{key:value}) for value in (None,True,False,0.0,[],{})]
            for key, maximum in [('track',63),('frame',255),('channel',27),('expected_pattern',255),('pattern',255)]:
                cases += [dict(ARGS,**{key:value}) for value in (-1,maximum+1,'0')]
            cases += [dict(ARGS,document_id=value) for value in ('A'*32,'a'*31,'g'*32,'a'*32+'\n')]
            for args in cases:
                with self.subTest(args=args):
                    await self.error(client,args,INVALID,local=True)
            self.assertEqual(requests,[])

    async def test_assignment_matrix_reference_and_notes_preserved(self):
        port = self.start()
        async with self.endpoint(forward=port) as (proxy, requests), self.session(proxy) as client:
            page = await client.call_tool('dnft_frame_matrix',dict(track=0,frame=3,row_end=0,channels=[2],format='raw'))
            self.assertFalse(page.is_error,page.model_dump_json())
            page = page.structured_content
            self.assertEqual(page['channels'][0]['pattern'],5)
            args = dict(ARGS,document_id=page['document_id'])
            before = self.request(port,'status')
            result = await self.call(client,args)
            self.assertEqual(result,success(document_id=args['document_id']))
            after = self.request(port,'status')
            self.assertEqual((after['history'],after['reference_writes'],after['life_actions']),(1,1,1))
            for key in ('allocations','writes','cell_reads','note_fingerprint','navigation'):
                self.assertEqual(after[key],before[key],key)
            newpage = await client.call_tool('dnft_frame_matrix',dict(track=0,frame=3,row_end=0,channels=[2],format='raw'))
            self.assertFalse(newpage.is_error,newpage.model_dump_json())
            self.assertEqual(newpage.structured_content['channels'][0]['pattern'],2)
            self.assertNotEqual(newpage.structured_content['data'],page['data'])
            self.assertEqual(len(requests),3) # two EXPLICIT matrix reads, exactly one assignment.
            self.assertEqual(sum(r.startswith('set_frame_pattern ') for r in requests),1)

    async def test_noop_conflict_and_undo_redo_through_public_tool(self):
        port = self.start()
        state = self.request(port,'status')
        args = dict(ARGS,document_id=state['document_id'])
        async with self.session(port) as client:
            await self.call(client,args)
            self.control(port,3)
            self.control(port,1)
            before = self.request(port,'status')
            result = await self.call(client,dict(args,pattern=5))
            self.assertEqual((result['changed'],result['before'],result['after']),(False,5,5))
            after = self.request(port,'status')
            self.assertEqual({k:v for k,v in before.items() if k != 'reference_reads'},
                             {k:v for k,v in after.items() if k != 'reference_reads'})
            self.assertEqual(after['reference_reads']-before['reference_reads'],1)
            self.control(port,2)
            await self.error(client,args,'Frame pattern assignment rejected: conflict; no changes made.')
            self.assertEqual(self.request(port,'order 0 2 3')['patterns'][0],2)

    async def test_known_rejections_and_unknown_do_not_leak_diagnostics(self):
        payload = {}
        async with self.endpoint(payload) as (port, requests), self.session(port) as client:
            for code in ('unauthorized','malformed','too_large','busy','not_loaded','write_disabled',
                         'identity_failed','out_of_range','conflict','allocation_failed','snapshot_failed','unknown_command'):
                payload.clear();payload.update(ok=False,error=code)
                message = ('Frame pattern assignment requires an updated tracker; no changes made.' if code=='unknown_command'
                           else f'Frame pattern assignment rejected: {code}; no changes made.')
                await self.error(client,ARGS,message)
            for value in (dict(ok=False,error='outcome_unknown'),dict(ok=False,error='unexpected-private-text'),
                          dict(ok=False,error='conflict',extra='secret'),dict(ok=False,error=True)):
                payload.clear();payload.update(value)
                await self.error(client,ARGS)
            self.assertEqual(len(requests),16)

    async def test_exact_untrusted_reply_fields_and_values(self):
        payload = {}
        variants = [dict(success(),extra='secret')]
        variants += [{k:v for k,v in success().items() if k != key} for key in success()]
        for key in ('ok','protocol','track','frame','channel','before','after','changed'):
            variants += [dict(success(),**{key:value}) for value in (None,'1',[],{})]
        variants += [success(protocol=True),success(track=False),success(before=True),success(after=3),
                     success(before=4),success(changed=False),success(document_id='b'*32)]
        async with self.endpoint(payload) as (port,requests), self.session(port) as client:
            for variant in variants:
                with self.subTest(reply=variant):
                    payload.clear();payload.update(variant)
                    await self.error(client,ARGS)
            self.assertEqual(len(requests),len(variants))

    async def test_framing_duplicates_and_original_2048_limit(self):
        valid = json.dumps(success()).encode()
        for wire, accepted in ((valid+b'\n',True),(valid+b' '*(2047-len(valid))+b'\n',True),
                (valid+b' '*(2048-len(valid))+b'\n',False),(valid,False),(valid+b'\r\n',False),
                (valid+b'\n\n',False),(valid[:-1]+b',"changed":true}\n',False),(b'[]\n',False)):
            with self.subTest(length=len(wire)):
                async with self.endpoint(wire) as (port,requests), self.session(port) as client:
                    if accepted:
                        self.assertEqual(await self.call(client,ARGS),success())
                    else:
                        await self.error(client,ARGS)
                    self.assertEqual(len(requests),1)

    async def test_real_native_permission_closed(self):
        port = self.start(flag=None)
        before = self.request(port,'status')
        async with self.session(port) as client:
            await self.error(client,dict(ARGS,document_id=before['document_id']),
                             'Frame pattern assignment rejected: write_disabled; no changes made.')
        self.assertEqual(self.request(port,'status'),before)

    async def test_lost_reply_after_native_assignment_is_unknown_single_send(self):
        port = self.start()
        state = self.request(port,'status')
        requests = []
        async def respond(reader,writer):
            request = await reader.readline();requests.append(request)
            r,w = await asyncio.open_connection('127.0.0.1',port)
            w.write(request);await w.drain();await r.read()
            w.close();await w.wait_closed();writer.close();await writer.wait_closed()
        listener = await asyncio.start_server(respond,'127.0.0.1',0)
        async with listener, self.session(listener.sockets[0].getsockname()[1]) as client:
            await self.error(client,dict(ARGS,document_id=state['document_id']))
        self.assertEqual(len(requests),1)
        after = self.request(port,'status')
        self.assertEqual((after['history'],after['reference_writes']),(1,1))
        self.assertEqual(after['note_fingerprint'],state['note_fingerprint'])
        self.control(port,1)
        self.assertEqual(self.request(port,'order 0 2 3')['patterns'][0],5)

    async def test_probe_exact_exit_stdout_stderr(self):
        from test_local_agent_bridge import ROOT
        payload = {}
        async with self.endpoint(payload) as (port,requests):
            env = dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN)
            values = ['0','3','2','a'*32,'5','2']
            for value, code, stdout, stderr in ((success(),0,json.dumps(success())+'\n',''),
                    (dict(ok=False,error='conflict'),1,json.dumps(dict(ok=False,error='conflict'))+'\n',''),
                    (dict(ok=False,error='outcome_unknown'),1,'',UNKNOWN+'\n')):
                payload.clear();payload.update(value)
                process = await asyncio.create_subprocess_exec(sys.executable,str(ROOT/'tools/agent_bridge_probe.py'),
                    'set_frame_pattern',*values,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                out,err = await asyncio.wait_for(process.communicate(),10)
                self.assertEqual((process.returncode,out.decode(),err.decode()),(code,stdout,stderr))
            self.assertEqual(len(requests),3)
            process = await asyncio.create_subprocess_exec(sys.executable,str(ROOT/'tools/agent_bridge_probe.py'),
                'set_frame_pattern',*values[:4],'05','2',env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            out,err = await asyncio.wait_for(process.communicate(),10)
            choices = 'ping,status,context,order,notes,instruments,macro,dpcm,patch,wave,modulation,edit_context,set_pitch,set_cell,frame_matrix,set_frame_pattern,insert_frame,set_cells,frame_context,edit_frames,render_wav,render_status'
            usage = ('usage: agent_bridge_probe.py [-h] [--port PORT]\n'
                     f'                             [{{{choices}}}]\n'
                     '                             [parameters ...]\n'
                     'agent_bridge_probe.py: error: invalid frame pattern arguments; see --help for strict positional parameters\n')
            self.assertEqual((process.returncode,out,err.decode()),(2,b'',usage))
            self.assertEqual(len(requests),3)


if __name__ == '__main__':
    unittest.main()
