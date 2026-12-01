"""Official SDK + production edit core/History with synthetic document/actions only."""
import asyncio
import contextlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
import test_dnft_mcp as base
import test_native_pitch_edit as native

ADDRESS = dict(track=0, channel=0, pattern=0, row=0)
RAW = native.RAW
INVALID = 'Invalid pitch arguments (local; not sent); use the explicit bounded address, lowercase hex identity/cell and note/octave.'
UNKNOWN = 'Pitch edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.'


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class PitchMCPTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(native.PitchTests.setUpClass.__func__)
    tearDownClass = classmethod(native.PitchTests.tearDownClass.__func__)
    start = native.PitchTests.start
    stop = staticmethod(native.PitchTests.stop)
    connect = native.PitchTests.connect
    exchange = native.PitchTests.exchange
    request = native.PitchTests.request
    control = native.PitchTests.control
    session = base.MCPTests.session
    reply_fixture = base.MCPTests.reply_fixture

    async def call(self, client, name, args):
        result = await client.call_tool(name, args)
        self.assertFalse(result.is_error, result.model_dump_json())
        self.assertEqual(json.loads(result.content[0].text), result.structured_content)
        return result.structured_content

    async def context(self, client, **address):
        return await self.call(client, 'dnft_edit_context', {**ADDRESS, **address})

    def write(self, ctx, **changes):
        return {**{k: ctx[k] for k in ADDRESS}, 'document_id': ctx['document_id'],
                'expected_cell': ctx['expected_cell'], 'note': 12, 'octave': 7, **changes}

    async def error(self, client, name, args, message):
        result = await client.call_tool(name, args)
        self.assertTrue(result.is_error, result.model_dump_json())
        self.assertIsNone(result.structured_content)
        self.assertEqual(result.content[0].text, f'Error executing tool {name}: {message}')
        self.assertNotIn(base.TOKEN, result.model_dump_json())

    async def test_discovery_without_config_and_strict_schemas_annotations(self):
        async with self.session(None, None) as client:
            tools = {t.name: t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools), 14)
            for name in ('dnft_edit_context', 'dnft_set_pitch'):
                self.assertIn(name, tools)
                write = name == 'dnft_set_pitch'
                annotations = tools[name]['annotations']
                self.assertEqual(annotations, dict(title=None, readOnlyHint=not write, destructiveHint=False,
                                                   idempotentHint=not write, openWorldHint=False))
                schema = tools[name]['inputSchema']
                fields = set(ADDRESS) | ({'document_id', 'expected_cell', 'note', 'octave'} if write else set())
                self.assertEqual(set(schema['properties']), fields)
                self.assertEqual(set(schema['required']), fields)
                for key, maximum in dict(track=63, channel=27, pattern=255, row=255, note=12, octave=7).items():
                    if key in fields:
                        self.assertEqual(schema['properties'][key]['type'], 'integer')
                        self.assertEqual(schema['properties'][key]['maximum'], maximum)
                if write:
                    self.assertEqual(schema['properties']['document_id']['pattern'], '^[0-9a-f]{32}$')
                    self.assertEqual(schema['properties']['expected_cell']['pattern'], '^[0-9a-f]{24}$')
            args = dict(ADDRESS, document_id='a'*32, expected_cell=RAW, note=12, octave=7)
            for name, valid in (('dnft_edit_context', ADDRESS), ('dnft_set_pitch', args)):
                for bad in ({}, {**valid, 'force': True}, {**valid, 'track': True}, {**valid, 'track': '0'},
                            {**valid, 'row': 0.0}, {**valid, 'pattern': 256}):
                    result = await client.call_tool(name, bad)
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, INVALID)

    async def test_context_success_noop_preservation_readback_and_shared_refs(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            self.assertEqual(ctx['expected_cell'], RAW)
            self.assertEqual(ctx['frames'], list(range(256)))
            self.assertTrue(ctx['write_enabled'])
            self.assertEqual(ctx['cell'], dict(raw=RAW, note=1, octave=3, instrument=255, volume=254,
                effects=[dict(id=i, param=p) for i, p in ((0,255),(1,254),(2,253),(255,252))]))
            before = self.request(port, 'status')
            noop = await self.call(client, 'dnft_set_pitch', self.write(ctx, note=1, octave=3))
            self.assertFalse(noop['changed'])
            self.assertEqual(noop['before'], ctx['cell'])
            self.assertEqual(noop['after'], ctx['cell'])
            self.assertEqual(self.request(port, 'status'), before)
            changed = await self.call(client, 'dnft_set_pitch', self.write(ctx))
            self.assertTrue(changed['changed'])
            self.assertEqual(changed['before'], ctx['cell'])
            self.assertEqual(changed['after']['raw'], '0c07'+RAW[4:])
            self.assertEqual((await self.context(client))['cell'], changed['after'])
            self.control(port, 1)
            before = self.request(port, 'status')
            await self.call(client, 'dnft_set_pitch', self.write(ctx, note=1, octave=3))
            self.assertEqual(self.request(port, 'status'), before)
            self.assertEqual(before['redo'], 1)
            unreferenced = await self.context(client, track=63, channel=27, pattern=255, row=255)
            self.assertEqual(unreferenced['frames'], [])
            await self.call(client, 'dnft_set_pitch', self.write(unreferenced))

    async def test_full_cell_identity_conflicts_native_errors_and_non_tonal(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            before = self.request(port, 'status')
            for byte in range(12):
                raw = bytearray.fromhex(RAW)
                raw[byte] ^= 1
                await self.error(client, 'dnft_set_pitch', self.write(ctx, expected_cell=raw.hex()),
                                 'Pitch edit rejected: conflict; no changes made.')
                self.assertEqual(self.request(port, 'status'), before)
            await self.error(client, 'dnft_set_pitch', self.write(ctx, document_id='0'*32),
                             'Pitch edit rejected: conflict; no changes made.')
            for address in (dict(channel=3), dict(channel=4), dict(pattern=1), dict(pattern=254)):
                other = await self.context(client, **address)
                await self.error(client, 'dnft_set_pitch', self.write(other),
                                 'Pitch edit rejected: inapplicable; no changes made.')
                self.assertEqual(self.request(port, 'status'), before)
            for op, code in ((9,'busy'), (10,'not_loaded'), (11,'identity_failed'), (12,'allocation_failed')):
                self.control(port, op)
                await self.error(client, 'dnft_set_pitch', self.write(ctx),
                                 f'Pitch edit rejected: {code}; no changes made.')
                self.assertEqual(self.request(port, 'status'), before)
                self.control(port, 0)
            self.control(port, 5)
            await self.error(client, 'dnft_set_pitch', self.write(ctx),
                             'Pitch edit rejected: conflict; no changes made.')
        port = self.start(flag=None)
        async with self.session(port) as client:
            ctx = await self.context(client)
            self.assertFalse(ctx['write_enabled'])
            before = self.request(port, 'status')
            await self.error(client, 'dnft_set_pitch', self.write(ctx),
                             'Pitch edit rejected: write_disabled; no changes made.')
            self.assertEqual(self.request(port, 'status'), before)

    async def test_invalid_args_before_transport_and_preserve_state(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            valid = self.write(ctx)
            before = self.request(port, 'status')
            for name, args in (('dnft_edit_context', ADDRESS), ('dnft_set_pitch', valid)):
                cases = [{}, {**args, 'selection': 1}]
                for key in args:
                    cases += [{**args, key: v} for v in (True, None, 0.5)]
                    if isinstance(args[key], int):
                        cases += [{**args, key: v} for v in ('0', -1, 65536)]
                if name == 'dnft_set_pitch':
                    cases += [{**args, key: value} for key, value in (('note',0),('note',13),('octave',8),
                        ('document_id','A'*32),('expected_cell','a'*23),('expected_cell','g'*24))]
                for bad in cases:
                    result = await client.call_tool(name, bad)
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, INVALID)
                    self.assertEqual(self.request(port, 'status'), before)

    async def test_write_error_envelopes_known_rejections_vs_unknown(self):
        args = dict(ADDRESS, document_id='a'*32, expected_cell=RAW, note=12, octave=7)
        payload = {}
        async with self.reply_fixture(payload) as port, self.session(port) as client:
            for code in ('unauthorized','malformed','too_large','unknown_command','busy','not_loaded',
                         'write_disabled','identity_failed','out_of_range','conflict','inapplicable',
                         'allocation_failed','snapshot_failed'):
                payload.clear(); payload.update(ok=False,error=code)
                await self.error(client,'dnft_set_pitch',args,f'Pitch edit rejected: {code}; no changes made.')
            for data in (dict(ok=False,error='private'),dict(ok=False,error='conflict',private=base.TOKEN),
                         dict(ok=False,error='outcome_unknown'),dict(ok=True,error='conflict')):
                payload.clear(); payload.update(data)
                await self.error(client,'dnft_set_pitch',args,UNKNOWN)

    async def test_write_direct_unknown_outcome_without_context_dependency(self):
        args = dict(ADDRESS, document_id='a'*32, expected_cell=RAW, note=12, octave=7)
        async with self.reply_fixture(dict(ok=False, error='outcome_unknown')) as port, self.session(port) as client:
            await self.error(client, 'dnft_set_pitch', args, UNKNOWN)

    async def test_strict_arguments_without_context_dependency(self):
        async with self.session(None, None) as client:
            result = await client.call_tool('dnft_set_pitch', dict(ADDRESS, track=True))
            self.assertTrue(result.is_error)
            self.assertEqual(result.content[0].text, INVALID)

    async def test_reply_validation_and_filtering(self):
        ctx = dict(ok=True, protocol=1, document_id='a'*32, **ADDRESS, write_enabled=True, cell=RAW, frames=[0,3])
        args = dict(ADDRESS, document_id='a'*32, expected_cell=RAW, note=12, octave=7)
        result = dict(ok=True, protocol=1, document_id='a'*32, **ADDRESS,
                      changed=True, before=RAW, after='0c07'+RAW[4:])
        for name, valid, arguments in (('dnft_edit_context',ctx,ADDRESS), ('dnft_set_pitch',result,args)):
            payload = {**valid, 'private': base.TOKEN}
            async with self.reply_fixture(payload) as port, self.session(port) as client:
                clean = await self.call(client, name, arguments)
                self.assertNotIn(base.TOKEN, json.dumps(clean))
                if name == 'dnft_edit_context':
                    payload.update(cell='ff'*12, frames=[])
                    unusual = await self.call(client, name, arguments)
                    self.assertEqual(unusual['cell']['note'], 255)
                    self.assertEqual(unusual['expected_cell'], 'ff'*12)
                cases = [{**valid, 'protocol':True}, {**valid, 'track':1}, {**valid,'document_id':'A'*32}]
                if name == 'dnft_edit_context':
                    cases += [{**valid, key:value} for key,value in (('write_enabled',1),('cell','x'*24),
                        ('frames',[3,0]),('frames',[0,0]),('frames',[256]),('frames',[True]),('frames',list(range(257))))]
                else:
                    cases += [{**valid,key:value} for key,value in (('document_id','b'*32),('before','0200'+RAW[4:]),
                        ('after','0c07'+RAW[4:-2]+'00'),('after',RAW),('changed',False),('changed',1))]
                for bad in cases:
                    payload.clear(); payload.update(bad)
                    await self.error(client, name, arguments, UNKNOWN if name == 'dnft_set_pitch' else
                                     'Tracker bridge unavailable or returned an invalid reply.')

    @contextlib.asynccontextmanager
    async def fault_proxy(self, upstream, mode):
        counts = dict(sends=0)
        async def respond(reader, writer):
            request = await reader.readline()
            counts['sends'] += 1
            remote_r, remote_w = await asyncio.open_connection('127.0.0.1', upstream)
            remote_w.write(request); await remote_w.drain()
            reply = await remote_r.readline()
            remote_w.close(); await remote_w.wait_closed()
            if mode == 'timeout':
                await asyncio.sleep(3.2)
            elif mode == 'malformed':
                writer.write(b'{bad\n'); await writer.drain()
            elif mode == 'unknown':
                writer.write(b'{"ok":false,"error":"outcome_unknown"}\n'); await writer.drain()
            elif mode == 'duplicate':
                writer.write(b'{"ok":true,"ok":false,"error":"conflict"}\n'); await writer.drain()
            elif mode == 'oversize':
                writer.write(b' ' * 2049 + b'\n'); await writer.drain()
            elif mode == 'nonascii':
                writer.write(b'{"ok":false,"error":"\\xff"}\n'); await writer.drain()
            elif mode in ('identity', 'result'):
                data = json.loads(reply)
                if mode == 'identity':
                    data['document_id'] = '0'*32
                else:
                    data['after'] = data['after'][:-2] + '00'
                writer.write(json.dumps(data).encode()+b'\n'); await writer.drain()
            elif mode == 'truncated':
                writer.write(reply[:-1]); await writer.drain()
            writer.close(); await writer.wait_closed()
        listener = await asyncio.start_server(respond, '127.0.0.1', 0)
        async with listener:
            yield listener.sockets[0].getsockname()[1], counts

    async def test_post_dispatch_faults_unknown_exactly_one_send(self):
        for mode in ('lost','malformed','truncated','unknown','identity','result','timeout','duplicate','oversize','nonascii'):
            port = self.start()
            async with self.session(port) as client:
                ctx = await self.context(client)
            before = self.request(port, 'status')
            args = self.write(ctx, note=2 if ctx['cell']['note'] != 2 else 1, octave=0)
            async with self.fault_proxy(port, mode) as (proxy, counts), self.session(proxy) as client:
                await self.error(client, 'dnft_set_pitch', args, UNKNOWN)
                self.assertEqual(counts['sends'], 1)
            after = self.request(port, 'status')
            self.assertEqual(after['writes'], before['writes']+1)

    async def test_local_config_errors_lazy_config_and_wrong_credentials(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
        args = self.write(ctx)
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)/'bridge.json'
            async with self.session(None,None,config) as client:
                self.assertEqual(len((await client.list_tools()).tools),14)
                result = await client.call_tool('dnft_set_pitch',args)
                self.assertTrue(result.is_error)
                self.assertIn('not sent',result.content[0].text)
                config.write_text(json.dumps(dict(port=port,token=base.TOKEN)))
                config.chmod(0o600)
                before = config.read_bytes()
                await self.context(client)
                await self.call(client,'dnft_set_pitch',args)
                self.assertEqual(config.read_bytes(),before)
        async with self.session(port,'b'*64) as client:
            await self.error(client,'dnft_set_pitch',args,'Pitch edit rejected: unauthorized; no changes made.')
        async with self.session(None,None) as client:
            result = await client.call_tool('dnft_set_pitch',args)
            self.assertIn('not sent',result.content[0].text)

    def test_probe_help_and_strict_positionals(self):
        port = self.start()
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(port), DNFT_BRIDGE_TOKEN=base.TOKEN)
        probe = base.ROOT/'tools/agent_bridge_probe.py'
        def run(*argv):
            return subprocess.run([sys.executable,str(probe),*argv],env=env,capture_output=True,text=True,timeout=5)
        help_result = run('--help')
        self.assertEqual(help_result.returncode,0)
        for word in ('edit_context','set_pitch','read-only','write','conflict'):
            self.assertIn(word,help_result.stdout)
        ctx = run('edit_context','0','0','0','0')
        self.assertEqual((ctx.returncode,ctx.stderr),(0,''))
        ctx = json.loads(ctx.stdout)
        prefix = ['set_pitch','0','0','0','0',ctx['document_id'],ctx['cell']]
        for tail in (['0','0'],['13','0'],['1','8'],['01','0'],['true','0'],['1'],['1','0','extra']):
            before = self.request(port,'status')
            rejected = run(*prefix,*tail)
            self.assertEqual((rejected.returncode,rejected.stdout),(2,''))
            self.assertEqual(self.request(port,'status'),before)
        changed = run(*prefix,'12','7')
        self.assertEqual((changed.returncode,changed.stderr),(0,''))
        self.assertTrue(json.loads(changed.stdout)['changed'])


if __name__ == '__main__':
    unittest.main()
