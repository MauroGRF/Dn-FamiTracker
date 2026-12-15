"""Official SDK insertion against isolated production TCP/core/action fixture."""
import asyncio
import json
import os
import sys
import unittest
import test_dnft_mcp as base
import test_dnft_mcp_matrix as matrix_tests
import test_native_frame_insertion as native

INVALID='Invalid frame insertion arguments (local; not sent); use explicit bounded anchor/count, lowercase identity and the complete pattern vector.'
UNKNOWN='Frame insertion outcome unknown. Re-read the frame order and inspect native history; do not retry automatically.'
ARGS=dict(track=0,frame=0,document_id='a'*32,expected_frame_count=6,expected_patterns=[0]*5)

def success(**changes):
    return dict(ok=True,protocol=1,document_id=ARGS['document_id'],track=0,
        after_frame=0,frame=1,changed=True,frame_count_before=6,frame_count_after=7,patterns=[1]*5)|changes

@unittest.skipIf(base.ClientSession is None,'Official MCP SDK required')
class InsertionMCPTests(unittest.IsolatedAsyncioTestCase):
    session=base.MCPTests.session
    endpoint=matrix_tests.MatrixTests.endpoint
    setUpClass=classmethod(native.FrameInsertionTests.setUpClass.__func__)
    tearDownClass=classmethod(native.FrameInsertionTests.tearDownClass.__func__)
    start=native.FrameInsertionTests.start
    stop=staticmethod(native.FrameInsertionTests.stop)
    request=native.FrameInsertionTests.request
    exchange=native.FrameInsertionTests.exchange
    connect=native.FrameInsertionTests.connect
    control=native.FrameInsertionTests.control

    async def test_public_insertion(self):
        async with self.endpoint(success()) as (port,requests),self.session(port) as client:
            reply=await client.call_tool('dnft_insert_frame',ARGS)
            self.assertFalse(reply.is_error,reply.model_dump_json())
            self.assertEqual(reply.structured_content,success())
            self.assertEqual(requests,['insert_frame 0 0 '+'a'*32+' 6 0000000000\n'])

    async def call(self,client,args):
        reply=await client.call_tool('dnft_insert_frame',args)
        self.assertFalse(reply.is_error,reply.model_dump_json())
        self.assertEqual(json.loads(reply.content[0].text),reply.structured_content)
        return reply.structured_content

    async def error(self,client,args,message=UNKNOWN,local=False):
        reply=await client.call_tool('dnft_insert_frame',args)
        self.assertTrue(reply.is_error)
        self.assertIsNone(reply.structured_content)
        self.assertEqual(reply.content[0].text,message if local else 'Error executing tool dnft_insert_frame: '+message)
        self.assertNotIn(base.TOKEN,reply.model_dump_json())

    async def test_discovery_and_five_required_strict_fields(self):
        async with self.session(None,None) as client:
            tools={t.name:t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools),28)
            tool=tools['dnft_insert_frame']
            self.assertEqual(tool['annotations'],dict(title=None,readOnlyHint=False,destructiveHint=True,idempotentHint=False,openWorldHint=False))
            schema=tool['inputSchema']
            self.assertEqual(set(schema['properties']),set(ARGS));self.assertEqual(set(schema['required']),set(ARGS))
            vector=schema['properties']['expected_patterns']
            self.assertEqual((vector['minItems'],vector['maxItems']),(1,28))
            self.assertEqual((vector['items']['minimum'],vector['items']['maximum']),(0,255))
            self.assertEqual(schema['properties']['expected_frame_count']['minimum'],1)
            self.assertEqual(schema['properties']['expected_frame_count']['maximum'],256)

    async def test_local_rejections_send_nothing(self):
        async with self.endpoint(success()) as (port,requests),self.session(port) as client:
            cases=[{},dict(ARGS,force=True)]
            for key in ARGS:
                cases.append({k:v for k,v in ARGS.items() if k!=key})
                cases += [dict(ARGS,**{key:value}) for value in (None,True,False,{},0.0)]
            for key,lo,hi in [('track',0,63),('frame',0,255),('expected_frame_count',1,256)]:
                cases += [dict(ARGS,**{key:value}) for value in (lo-1,hi+1,'0',[])]
            cases += [dict(ARGS,expected_patterns=value) for value in ([],[0]*29,'00',[True],[0.0],[-1],[256],[[0]],[None])]
            cases += [dict(ARGS,document_id=value) for value in ('A'*32,'a'*31,'g'*32,'a'*32+'\n')]
            for args in cases:
                with self.subTest(args=args):await self.error(client,args,INVALID,local=True)
            self.assertEqual(requests,[])

    async def test_native_insert_explicit_matrix_and_undo_redo(self):
        port=self.start();state=self.request(port,'status');args=dict(ARGS,document_id=state['document_id'])
        async with self.endpoint(forward=port) as (proxy,requests),self.session(proxy) as client:
            result=await self.call(client,args)
            self.assertEqual(result,success(document_id=args['document_id']))
            self.assertEqual(len(requests),1)
            after=self.request(port,'status')
            self.assertEqual((after['frames'],after['history'],after['bookmarks']),(7,1,[[0,41],[4,73],[6,95]]))
            for key in ('note_fingerprint','allocations','writes','navigation'):
                self.assertEqual(after[key],state[key],key)
            page=await client.call_tool('dnft_frame_matrix',dict(track=0,frame=1,row_end=0,format='raw'))
            self.assertFalse(page.is_error,page.model_dump_json())
            self.assertEqual([c['pattern'] for c in page.structured_content['channels']],[1]*5)
            self.assertEqual(len(requests),2)
            self.control(port,3);self.control(port,1)
            undo=self.request(port,'status')
            for key in ('frames','reference_fingerprint','note_fingerprint','bookmarks'):
                self.assertEqual(undo[key],state[key],key)
            self.control(port,2)
            self.assertEqual(self.request(port,'status')['frames'],7)

    async def test_real_native_no_free_guard_and_permission_rejections(self):
        for flag,error in ((None,'write_disabled'),('1','no_free_pattern')):
            port=self.start(flag=flag);self.control(port,30);state=self.request(port,'status')
            async with self.endpoint(forward=port) as (proxy,requests),self.session(proxy) as client:
                await self.error(client,dict(ARGS,document_id=state['document_id']),f'Frame insertion rejected: {error}; no changes made.')
                self.assertEqual(len(requests),1)
            after=self.request(port,'status');ignored={'reference_reads','cell_reads'}
            self.assertEqual({k:v for k,v in state.items() if k not in ignored},{k:v for k,v in after.items() if k not in ignored})
        port=self.start();state=self.request(port,'status')
        async with self.session(port) as client:
            await self.error(client,dict(ARGS,document_id=state['document_id'],expected_frame_count=5),
                             'Frame insertion rejected: conflict; no changes made.')
        self.assertEqual(self.request(port,'status'),state)

    async def test_all_known_errors_and_unexpected_outcomes(self):
        payload={}
        async with self.endpoint(payload) as (port,requests),self.session(port) as client:
            codes=('unauthorized','malformed','too_large','busy','not_loaded','write_disabled','identity_failed',
                   'out_of_range','conflict','allocation_failed','snapshot_failed','frame_limit','no_free_pattern','unknown_command')
            for code in codes:
                payload.clear();payload.update(ok=False,error=code)
                message=('Frame insertion requires an updated tracker; no changes made.' if code=='unknown_command'
                         else f'Frame insertion rejected: {code}; no changes made.')
                await self.error(client,ARGS,message)
            for value in (dict(ok=False,error='outcome_unknown'),dict(ok=False,error=base.TOKEN),
                          dict(ok=False,error='conflict',extra='private'),dict(ok=False,error=True)):
                payload.clear();payload.update(value);await self.error(client,ARGS)
            self.assertEqual(len(requests),18)

    async def test_exact_untrusted_reply_and_fresh_vector(self):
        payload={};variants=[dict(success(),extra='private')]
        variants += [{k:v for k,v in success().items() if k!=key} for key in success()]
        for key in ('ok','protocol','track','after_frame','frame','changed','frame_count_before','frame_count_after'):
            variants += [dict(success(),**{key:value}) for value in (None,'1',[],{})]
        variants += [success(protocol=True),success(track=False),success(changed=False),success(frame=2),
                     success(frame_count_before=5),success(frame_count_after=8),success(document_id='b'*32)]
        variants += [success(patterns=value) for value in (None,{},[],[1]*4,[1]*6,[0]*5,[True]*5,[1.0]*5,[256]*5)]
        async with self.endpoint(payload) as (port,requests),self.session(port) as client:
            for variant in variants:
                with self.subTest(reply=variant):
                    payload.clear();payload.update(variant);await self.error(client,ARGS)
            self.assertEqual(len(requests),len(variants))

    async def test_lf_duplicates_truncation_and_2048_cap(self):
        valid=json.dumps(success()).encode()
        for wire,accepted in ((valid+b'\n',True),(valid+b' '*(2047-len(valid))+b'\n',True),
                (valid+b' '*(2048-len(valid))+b'\n',False),(valid,False),(valid+b'\r\n',False),
                (valid+b'\n\n',False),(valid[:-1]+b',"changed":true}\n',False),(b'[]\n',False)):
            with self.subTest(length=len(wire)):
                async with self.endpoint(wire) as (port,requests),self.session(port) as client:
                    if accepted:self.assertEqual(await self.call(client,ARGS),success())
                    else:await self.error(client,ARGS)
                    self.assertEqual(len(requests),1)

    async def test_lost_and_invalid_after_application_are_unknown_single_send(self):
        for fault in ('lost','wrong_count'):
            port=self.start();state=self.request(port,'status');requests=[]
            async def respond(reader,writer):
                request=await reader.readline();requests.append(request)
                r,w=await asyncio.open_connection('127.0.0.1',port)
                w.write(request);await w.drain();raw=await r.read();w.close();await w.wait_closed()
                if fault=='wrong_count':
                    value=json.loads(raw);value['frame_count_after']=8
                    writer.write(json.dumps(value).encode()+b'\n');await writer.drain()
                writer.close();await writer.wait_closed()
            listener=await asyncio.start_server(respond,'127.0.0.1',0)
            async with listener,self.session(listener.sockets[0].getsockname()[1]) as client:
                await self.error(client,dict(ARGS,document_id=state['document_id']))
            self.assertEqual(len(requests),1)
            after=self.request(port,'status')
            self.assertEqual((after['frames'],after['history']),(7,1))
            self.assertEqual(after['note_fingerprint'],state['note_fingerprint'])
            self.control(port,1)
            self.assertEqual(self.request(port,'status')['reference_fingerprint'],state['reference_fingerprint'])

    async def test_probe_exact_exit_stdout_stderr(self):
        from test_local_agent_bridge import ROOT
        payload={}
        async with self.endpoint(payload) as (port,requests):
            env=dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN)
            values=['0','0','a'*32,'6','00'*5]
            for value,code,stdout,stderr in ((success(),0,json.dumps(success())+'\n',''),
                    (dict(ok=False,error='no_free_pattern'),1,json.dumps(dict(ok=False,error='no_free_pattern'))+'\n',''),
                    (dict(ok=False,error='outcome_unknown'),1,'',UNKNOWN+'\n')):
                payload.clear();payload.update(value)
                p=await asyncio.create_subprocess_exec(sys.executable,str(ROOT/'tools/agent_bridge_probe.py'),
                    'insert_frame',*values,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                out,err=await asyncio.wait_for(p.communicate(),10)
                self.assertEqual((p.returncode,out.decode(),err.decode()),(code,stdout,stderr))
            p=await asyncio.create_subprocess_exec(sys.executable,str(ROOT/'tools/agent_bridge_probe.py'),
                'insert_frame',*values[:-1],'FF',env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            out,err=await asyncio.wait_for(p.communicate(),10)
            choices='ping,status,context,order,notes,instruments,macro,dpcm,patch,wave,modulation,edit_context,set_pitch,set_cell,frame_matrix,set_frame_pattern,insert_frame,set_cells,frame_context,edit_frames,render_wav,render_status'
            usage=('usage: agent_bridge_probe.py [-h] [--port PORT]\n'
                f'                             [{{{choices}}}]\n'
                '                             [parameters ...]\n'
                'agent_bridge_probe.py: error: invalid frame insertion arguments; see --help for strict positional parameters\n')
            self.assertEqual((p.returncode,out,err.decode()),(2,b'',usage))
            self.assertEqual(len(requests),3)

if __name__=='__main__':
    unittest.main()
