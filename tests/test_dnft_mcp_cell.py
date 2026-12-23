"""Official SDK against native TCP fixture; no real tracker or module."""
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
import test_dnft_mcp as base
import test_dnft_mcp_pitch as pitch

ADDRESS = pitch.ADDRESS
RAW = pitch.RAW
INVALID = 'Invalid cell arguments (local; not sent); use the explicit address, identity, expected_cell and nonempty strict changes.'
UNKNOWN = 'Cell edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.'


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class CellMCPTests(unittest.IsolatedAsyncioTestCase):
    setUpClass = classmethod(pitch.PitchMCPTests.setUpClass.__func__)
    tearDownClass = classmethod(pitch.PitchMCPTests.tearDownClass.__func__)
    start = pitch.PitchMCPTests.start
    stop = staticmethod(pitch.PitchMCPTests.stop)
    connect = pitch.PitchMCPTests.connect
    exchange = pitch.PitchMCPTests.exchange
    request = pitch.PitchMCPTests.request
    control = pitch.PitchMCPTests.control
    session = pitch.PitchMCPTests.session
    reply_fixture = pitch.PitchMCPTests.reply_fixture
    fault_proxy = pitch.PitchMCPTests.fault_proxy
    call = pitch.PitchMCPTests.call
    error = pitch.PitchMCPTests.error
    context = pitch.PitchMCPTests.context

    def write(self, ctx, changes, **overrides):
        return dict(**{k: ctx[k] for k in ADDRESS}, document_id=ctx['document_id'],
                    expected_cell=ctx['expected_cell'], changes=changes, **overrides)

    async def test_volume_public_merge(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            result = await self.call(client, 'dnft_set_cell', self.write(ctx, dict(volume=16)))
            self.assertEqual(result['before'], ctx['cell'])
            self.assertEqual(result['after']['raw'], RAW[:6]+'10'+RAW[8:])
            self.assertTrue(result['changed'])
            self.assertEqual((await self.context(client))['cell'], result['after'])

    async def test_strict_changes_rejected_locally_unchanged(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            before = self.request(port, 'status')
            cases = [None, {}, [], True, {'extra': 1}, {'effects': []}, {'effects': [{}]},
                {'effects': [{'slot': 0}]}, {'effects': [{'slot': 0, 'id': 0}, {'slot': 0, 'param': 1}]},
                {'note': {'note': 1}}, {'note': {'note': 0, 'octave': 1}},
                {'note': {'note': 13, 'octave': 1}}, {'note': {'note': 14, 'octave': 1}},
                {'note': {'note': 15, 'octave': 4}}, {'note': {'note': 16, 'octave': 0}},
                {'note': {'note': 1, 'octave': 8}}, {'note': {'note': 1, 'octave': 0, 'x': 1}}]
            cases += [{'noise': 3, 'note': {'note': 5, 'octave': 1}}]
            for field, maximum in [('instrument', 64), ('volume', 16), ('noise', 15)]:
                cases += [{field: value} for value in (None, True, '0', 0.0, -1, maximum+1, 255)]
            for key, maximum in [('slot', 3), ('id', 44), ('param', 255)]:
                cases += [{'effects': [dict(slot=0, id=0) | {key: value}]} for value in
                          (None, True, '0', 0.0, -1, maximum+1)]
            cases += [{'effects': value} for value in (None, {}, True, [None], [0], [{'slot': 0, 'x': 1}])]
            for key in ('note', 'octave'):
                cases += [{'note': dict(note=1, octave=0) | {key: value}} for value in (None, True, '0', 0.0, -1)]
            for changes in cases:
                with self.subTest(changes=changes):
                    result = await client.call_tool('dnft_set_cell', self.write(ctx, changes))
                    self.assertTrue(result.is_error)
                    self.assertEqual(result.content[0].text, INVALID)
                    self.assertEqual(self.request(port, 'status'), before)
                    self.assertEqual((await self.context(client))['cell'], ctx['cell'])
            valid = self.write(ctx, {'volume': 0})
            bad_args = [{}, {**valid, 'force': True}]
            for key in valid:
                bad_args += [{**valid, key: v} for v in (None, True, 0.0)]
            for key in ADDRESS:
                bad_args += [{**valid, key: v} for v in ('0', -1, 256 if key in ('row','pattern') else 64)]
            bad_args += [{**valid, 'document_id': 'A'*32}, {**valid, 'expected_cell': 'g'*24}]
            for args in bad_args:
                result = await client.call_tool('dnft_set_cell', args)
                self.assertTrue(result.is_error)
                self.assertEqual(result.content[0].text, INVALID)
                self.assertEqual(self.request(port, 'status'), before)

    async def test_noise_value_written_on_noise_and_rejected_elsewhere(self):
        port = self.start()
        async with self.session(port) as client:
            for value in range(16):
                ctx = await self.context(client, channel=3, pattern=254)
                result = await self.call(client, 'dnft_set_cell', self.write(ctx, dict(noise=value, volume=9)))
                self.assertEqual((result['after']['note'], result['after']['octave'], result['after']['volume']),
                                 ((16 + value) % 12 + 1, (16 + value) // 12, 9))
                self.assertEqual((await self.context(client, channel=3, pattern=254))['cell'], result['after'])
            for channel in (0, 4):
                ctx = await self.context(client, channel=channel)
                before = self.request(port, 'status')
                await self.error(client, 'dnft_set_cell', self.write(ctx, dict(noise=0)),
                                 'Cell edit rejected: inapplicable; no changes made.')
                self.assertEqual(self.request(port, 'status'), before)
                self.assertEqual((await self.context(client, channel=channel))['cell'], ctx['cell'])

    async def test_all_fields_slots_partners_special_notes_and_history(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            changes = dict(note=dict(note=15, octave=3), instrument=0, volume=16,
                           effects=[dict(slot=3, id=1, param=42)])
            result = await self.call(client, 'dnft_set_cell', self.write(ctx, changes))
            expected = '0f030010'+RAW[8:20]+'012a'
            self.assertEqual(result['after']['raw'], expected)
            state = self.request(port, 'status')
            self.assertEqual((state['history'],state['redo'],state['writes']), (1,0,1))
            self.control(port, 3); self.control(port, 1)
            self.assertEqual((await self.context(client))['cell'], ctx['cell'])
            state = self.request(port, 'status')
            noop = await self.call(client, 'dnft_set_cell', self.write(ctx, {'note': dict(note=1,octave=3)}))
            self.assertFalse(noop['changed'])
            self.assertEqual(self.request(port,'status'),state)
            self.control(port,2)
            self.assertEqual((await self.context(client))['cell']['raw'],expected)
            for channel in (0,3,4):
                ctx = await self.context(client, channel=channel, pattern=254)
                pairs = [(5,1),(8,2)] if channel == 3 else [(1,0),(12,7)]
                for note, octave in pairs+[(0,0),(13,0),(14,0)]+[(15,i) for i in range(4)]:
                    result = await self.call(client,'dnft_set_cell',self.write(ctx,{'note':dict(note=note,octave=octave)}))
                    self.assertEqual(result['after']['raw'], bytes([note,octave]).hex()+ctx['expected_cell'][4:])
                    ctx = await self.context(client, channel=channel, pattern=254)
            ctx = await self.context(client)
            for changes in [dict(instrument=v) for v in (0,2,64)]+[dict(volume=v) for v in (0,15,16)]:
                result = await self.call(client,'dnft_set_cell',self.write(ctx,changes))
                ctx = await self.context(client)
                self.assertEqual(ctx['cell'],result['after'])
            for slot in range(4):
                for effect in (dict(id=0),dict(param=0),dict(param=255),dict(id=1)):
                    before = bytes.fromhex(ctx['expected_cell'])
                    result = await client.call_tool('dnft_set_cell',self.write(ctx,dict(effects=[dict(slot=slot,**effect)])))
                    self.assertFalse(result.is_error,result.model_dump_json())
                    after = bytearray(before)
                    for key, offset in [('id',0),('param',1)]:
                        if key in effect:
                            after[4+2*slot+offset] = effect[key]
                    self.assertEqual(result.structured_content['after']['raw'],after.hex())
                    ctx = await self.context(client)
                state = self.request(port,'status')
                await self.error(client,'dnft_set_cell',self.write(ctx,dict(effects=[dict(slot=slot,id=44)])),
                                 'Cell edit rejected: inapplicable; no changes made.')
                self.assertEqual(self.request(port,'status'),state)
            # Full merge, all slots, explicit upper address; no old bytes normalized.
            ctx = await self.context(client,track=63,channel=27,pattern=255,row=255)
            changes = dict(note=dict(note=12,octave=7),instrument=64,volume=0,
                           effects=[dict(slot=i,id=0,param=255) for i in (3,1,2,0)])
            full = await self.call(client,'dnft_set_cell',self.write(ctx,changes))
            self.assertEqual(full['after']['raw'],'0c074000'+'00ff'*4)
            corrupt = await self.context(client,pattern=1,row=4)
            result = await self.call(client,'dnft_set_cell',self.write(corrupt,dict(volume=16)))
            self.assertEqual(result['after']['raw'],corrupt['expected_cell'][:6]+'10'+corrupt['expected_cell'][8:])

    async def test_native_rejections_identity_full_before_and_auth(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
            before = self.request(port,'status')
            for byte in range(12):
                raw = bytearray.fromhex(RAW); raw[byte] ^= 1
                args = self.write(ctx, {'volume':16}); args['expected_cell'] = raw.hex()
                await self.error(client,'dnft_set_cell',args,'Cell edit rejected: conflict; no changes made.')
                self.assertEqual(self.request(port,'status'),before)
            for changes in ({'instrument':63}, {'effects':[dict(slot=0,id=7)]},
                            {'effects':[dict(slot=3,param=1)]}):
                code = 'out_of_range' if changes == {'effects':[dict(slot=3,param=1)]} else 'inapplicable'
                await self.error(client,'dnft_set_cell',self.write(ctx,changes),f'Cell edit rejected: {code}; no changes made.')
                self.assertEqual(self.request(port,'status'),before)
            args = self.write(ctx,{'volume':16}); args['document_id'] = '0'*32
            await self.error(client,'dnft_set_cell',args,'Cell edit rejected: conflict; no changes made.')
            for channel, changes, code in [(3,dict(note=dict(note=1,octave=0)),'out_of_range'),
                (4,dict(effects=[dict(slot=0,id=6)]),'inapplicable'),
                (6,dict(note=dict(note=0,octave=0)),'inapplicable')]:
                other = await self.context(client,channel=channel)
                await self.error(client,'dnft_set_cell',self.write(other,changes),f'Cell edit rejected: {code}; no changes made.')
                self.assertEqual(self.request(port,'status'),before)
        for flag, token, code in [(None,base.TOKEN,'write_disabled'),('1','b'*64,'unauthorized')]:
            port = self.start(flag)
            async with self.session(port) as client:
                ctx = await self.context(client)
            before = self.request(port,'status')
            async with self.session(port,token) as client:
                await self.error(client,'dnft_set_cell',self.write(ctx,{'volume':16}),f'Cell edit rejected: {code}; no changes made.')
            self.assertEqual(self.request(port,'status'),before)

    async def test_reply_validation_filtering_known_and_unknown_errors(self):
        args = dict(ADDRESS, document_id='a'*32, expected_cell=RAW, changes=dict(volume=16))
        good = dict(ok=True,protocol=1,document_id='a'*32,**ADDRESS,changed=True,before=RAW,after=RAW[:6]+'10'+RAW[8:])
        payload = dict(good,private=base.TOKEN)
        async with self.reply_fixture(payload) as port, self.session(port) as client:
            self.assertNotIn(base.TOKEN,json.dumps(await self.call(client,'dnft_set_cell',args)))
            cases = [dict(good,**{k:v}) for k,v in [('protocol',True),('track',True),('channel',1),
                ('document_id','b'*32),('before','ff'*12),('after',RAW),('changed',1),('changed',False)]]
            cases += [dict(ok=False,error='private'),dict(ok=False,error='conflict',extra=base.TOKEN)]
            for bad in cases:
                payload.clear(); payload.update(bad)
                await self.error(client,'dnft_set_cell',args,UNKNOWN)
            for code in ('unauthorized','malformed','too_large','unknown_command','busy','not_loaded','write_disabled',
                         'identity_failed','out_of_range','conflict','inapplicable','allocation_failed','snapshot_failed'):
                payload.clear(); payload.update(ok=False,error=code)
                await self.error(client,'dnft_set_cell',args,f'Cell edit rejected: {code}; no changes made.')

    async def test_post_dispatch_faults_exactly_one_send(self):
        for mode in ('lost','malformed','truncated','unknown','identity','result','timeout','duplicate','oversize','nonascii'):
            port = self.start()
            async with self.session(port) as client:
                ctx = await self.context(client)
            before = self.request(port,'status')
            async with self.fault_proxy(port,mode) as (proxy,counts), self.session(proxy) as client:
                await self.error(client,'dnft_set_cell',self.write(ctx,dict(volume=16)),UNKNOWN)
                self.assertEqual(counts['sends'],1)
            self.assertEqual(self.request(port,'status')['writes'],before['writes']+1)

    async def test_probe_faults_exact_streams_one_send(self):
        for mode in ('lost','malformed','truncated','unknown','identity','result','timeout','duplicate','oversize','nonascii'):
            port = self.start()
            ctx = self.request(port,'edit_context 0 0 0 0')
            before = self.request(port,'status')
            async with self.fault_proxy(port,mode) as (proxy,counts):
                env = dict(os.environ,DNFT_BRIDGE_PORT=str(proxy),DNFT_BRIDGE_TOKEN=base.TOKEN)
                process = await asyncio.create_subprocess_exec(sys.executable,
                    str(base.ROOT/'tools/agent_bridge_probe.py'),'set_cell','0','0','0','0',
                    ctx['document_id'],ctx['cell'],'008','000000100000000000000000',
                    env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                stdout, stderr = await asyncio.wait_for(process.communicate(),5)
                self.assertEqual((process.returncode,stdout,stderr),(1,b'',(UNKNOWN+'\n').encode()))
                self.assertEqual(counts['sends'],1)
            self.assertEqual(self.request(port,'status')['writes'],before['writes']+1)

    async def test_local_config_error_then_lazy_recovery(self):
        port = self.start()
        async with self.session(port) as client:
            ctx = await self.context(client)
        state = self.request(port,'status')
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)/'bridge.json'
            async with self.session(None,None,config) as client:
                result = await client.call_tool('dnft_set_cell',self.write(ctx,dict(volume=16)))
                self.assertEqual(result.content[0].text,
                    'Error executing tool dnft_set_cell: Cell edit not sent. Private bridge configuration unavailable or unsafe. Run PROBAR-MCP.sh; check private file ownership and permissions.')
                self.assertEqual(self.request(port,'status'),state)
                config.write_text(json.dumps(dict(port=port,token=base.TOKEN)))
                config.chmod(0o600)
                contents = config.read_bytes()
                await self.call(client,'dnft_set_cell',self.write(ctx,dict(volume=16)))
                self.assertEqual(config.read_bytes(),contents)

    async def test_discovery_nested_schema_and_enum_maintenance(self):
        async with self.session(None,None) as client:
            tools = {t.name:t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools),29)
            tool = tools['dnft_set_cell']
            self.assertEqual(tool['annotations'],dict(title=None,readOnlyHint=False,destructiveHint=True,idempotentHint=False,openWorldHint=False))
            schema = tool['inputSchema']
            self.assertEqual(set(schema['required']),set(ADDRESS)|{'document_id','expected_cell','changes'})
            def resolve(s):
                return schema['$defs'][s['$ref'].split('/')[-1]] if '$ref' in s else s
            changes = resolve(schema['properties']['changes'])
            self.assertFalse(changes['additionalProperties'])
            note = resolve(changes['properties']['note'])
            self.assertEqual(set(note['required']),{'note','octave'})
            self.assertFalse(note['additionalProperties'])
            noise = changes['properties']['noise']
            self.assertEqual((noise['type'],noise['minimum'],noise['maximum']),('integer',0,15))
            effect = resolve(changes['properties']['effects']['items'])
            self.assertFalse(effect['additionalProperties'])
            for key, maximum in [('slot',3),('id',44),('param',255)]:
                self.assertEqual(effect['properties'][key]['maximum'],maximum)
            result = await client.call_tool('dnft_set_cell',dict(ADDRESS,document_id='a'*32,expected_cell=RAW,changes={'volume':0}))
            self.assertIn('Cell edit not sent.',result.content[0].text)
        source = (base.ROOT/'Source/FamiTrackerTypes.h').read_text()
        enum = source.split('enum effect_t : unsigned char {',1)[1].split('EF_COUNT',1)[0]
        self.assertEqual(len(re.findall(r'^\s*EF_\w+',enum,re.M)),45)

    async def test_channel_guide_published_to_agents(self):
        # Noise value v is stored as MIDI 16+v: octave=(16+v)//12, note=(16+v)%12+1.
        table = ' '.join(f'{v:X}-#={(16+v)%12+1}/{(16+v)//12}' for v in range(16))
        self.assertTrue(table.startswith('0-#=5/1 ') and table.endswith('F-#=8/2'))
        async with self.session(None, None) as client:
            instructions = (await client.initialize()).instructions or ''
            tools = {t.name: t.description for t in (await client.list_tools()).tools}
        for text in (instructions, tools['dnft_set_cell'], tools['dnft_set_cells']):
            self.assertIn(table, text)
            self.assertIn('Triangle volume: 0 silences; 1..15 all play at the same full level', text)
        self.assertIn('dnft_set_pitch rejects Noise', instructions)
        self.assertIn('Pulse', instructions)
        self.assertIn('DPCM', instructions)

    def test_probe_strict_wire_and_exact_rejections(self):
        port = self.start()
        env = dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN)
        def run(*args):
            return subprocess.run([sys.executable,str(base.ROOT/'tools/agent_bridge_probe.py'),*args],
                                  env=env,capture_output=True,text=True,timeout=5)
        ctx = self.request(port,'edit_context 0 0 0 0')
        prefix = ['set_cell','0','0','0','0',ctx['document_id'],RAW]
        expected_usage = run('--help').stdout.split('\n\n',1)[0]
        for mask, patch in [('000','00'*12),('001','00'*12),('002','00'*12),('8','00'*12),
                            ('008','FF'*12),('008','010000100000000000000000'),('008','00'*11),
                            ('004','0000ff000000000000000000'),('003','000100000000000000000000')]:
            before = self.request(port,'status')
            result = run(*prefix,mask,patch)
            self.assertEqual((result.returncode,result.stdout),(2,''))
            # Compare the complete public usage/error; no request/credential is echoed.
            self.assertEqual(result.stderr,expected_usage+'\nagent_bridge_probe.py: error: invalid cell arguments; see --help for strict positional parameters\n')
            self.assertEqual(self.request(port,'status'),before)
        result = run(*prefix,'008','000000100000000000000000')
        self.assertEqual((result.returncode,result.stderr),(0,''))
        self.assertEqual(json.loads(result.stdout)['after'],RAW[:6]+'10'+RAW[8:])
        result = run(*prefix,'008','000000100000000000000000')
        self.assertEqual((result.returncode,result.stderr,result.stdout),(1,'','{"ok":false,"error":"conflict"}\n'))


if __name__ == '__main__':
    unittest.main()
