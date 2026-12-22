"""Official SDK + exact production TCP snapshot/resolver, not a live tracker."""
import asyncio
import contextlib
import copy
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest
import test_dnft_mcp as base
import test_native_frame_matrix as native_fixture

INVALID = 'Invalid frame matrix arguments (local; not sent); use bounded integer indices, an inclusive range, unique channels and matrix/raw format.'
UNAVAILABLE = 'Tracker bridge unavailable or returned an invalid reply.'
UPDATED = 'Frame matrix requires an updated tracker; the current executable may predate this command. No legacy fallback was attempted.'
EMPTY = '000040100000000000000000'


def page(cells=None, channels=None):
    channels = channels or [dict(channel=0, id=0, chip=0, pattern=7, effect_columns=1)]
    cells = cells or [EMPTY]
    rows = len(cells) // len(channels)
    return dict(ok=True, protocol=1, document_id='a'*32, track=0, frame=0,
        track_count=1, frame_count=1, channel_count=max(c['channel'] for c in channels)+1,
        pattern_length=rows, requested_start=0, requested_end=rows-1, row_start=0,
        row_end=rows-1, next_row=None, channels=channels, encoding='cell12hex-row-major',
        data=''.join(cells), effect_legend=[])


def stored(note=0, octave=0, instrument=64, volume=16, effects=None):
    return bytes([note, octave, instrument, volume, *(effects or [0]*8)]).hex()


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class MatrixTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session
    available_port = base.MCPTests.available_port
    start_bridge = base.MCPTests.start_bridge
    stop_bridge = staticmethod(base.MCPTests.stop_bridge)

    @classmethod
    def setUpClass(cls):
        native_fixture.FrameMatrixTests.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def host_port(self):
        port = self.available_port()
        self.start_bridge(port)
        return port

    def native(self, port, command):
        with socket.create_connection(('127.0.0.1', port), timeout=3) as connection:
            connection.sendall(f'{base.TOKEN}\t{command}\n'.encode())
            raw = b''
            while chunk := connection.recv(4096):
                raw += chunk
        return json.loads(raw)

    @contextlib.asynccontextmanager
    async def endpoint(self, payload=None, forward=None):
        requests = []
        async def respond(reader, writer):
            request = await reader.readline()
            requests.append(request.split(b'\t', 1)[-1].decode())
            try:
                if forward is not None:
                    r, w = await asyncio.open_connection('127.0.0.1', forward)
                    w.write(request)
                    await w.drain()
                    wire = await r.read()
                    w.close()
                    await w.wait_closed()
                else:
                    wire = payload if isinstance(payload, bytes) else json.dumps(payload).encode()+b'\n'
                writer.write(wire)
                await writer.drain()
            except (ConnectionError, BrokenPipeError):
                pass
            finally:
                writer.close()
                await writer.wait_closed()
        listener = await asyncio.start_server(respond, '127.0.0.1', 0)
        async with listener:
            yield listener.sockets[0].getsockname()[1], requests

    async def call(self, client, arguments):
        result = await client.call_tool('dnft_frame_matrix', arguments)
        self.assertFalse(result.is_error, result.model_dump_json())
        self.assertEqual(json.loads(result.content[0].text), result.structured_content)
        return result.structured_content

    async def error(self, client, arguments, message=UNAVAILABLE, local=False):
        result = await client.call_tool('dnft_frame_matrix', arguments)
        self.assertTrue(result.is_error)
        self.assertIsNone(result.structured_content)
        self.assertEqual(result.content[0].text, message if local else 'Error executing tool dnft_frame_matrix: '+message)
        self.assertNotIn(base.TOKEN, result.model_dump_json())

    async def test_public_tool_exists(self):
        async with self.endpoint(dict(ok=False, error='unknown_command')) as (port, requests), self.session(port) as client:
            await self.error(client, dict(track=0, frame=0), UPDATED)
            self.assertEqual(requests, ['frame_matrix 0 0 0 256 0000000\n'])
            tools = {t.name: t for t in (await client.list_tools()).tools}
            self.assertEqual(len(tools), 29)
            schema = tools['dnft_frame_matrix'].input_schema
            self.assertEqual(set(schema['required']), {'track', 'frame'})
            self.assertEqual(set(schema['properties']), {'track', 'frame', 'row_start', 'row_end', 'channels', 'format'})
            self.assertEqual(schema['properties']['format']['default'], 'matrix')
            self.assertEqual(tools['dnft_frame_matrix'].annotations, tools['dnft_ping'].annotations)

    async def test_four_ranges_null_defaults_selection_and_one_capture(self):
        native_port = self.host_port()
        async with self.endpoint(forward=native_port) as (port, requests), self.session(port) as client:
            for extra, start, end in [({}, 0, 63), ({'row_end':9}, 0, 9),
                    ({'row_start':50}, 50, 63), ({'row_start':13,'row_end':17}, 13, 17),
                    ({'row_end':None,'channels':None}, 0, 63)]:
                before = self.native(native_port, 'status')
                n = len(requests)
                result = await self.call(client, dict(track=0, frame=0, **extra))
                # 28 channels default: row-aligned max 512 cells.
                self.assertEqual((result['requested_start'], result['requested_end']), (start, end))
                self.assertEqual(result['row_end'], min(end, start+17))
                self.assertIn('matrix', result)
                self.assertNotIn('data', result)
                self.assertNotIn('encoding', result)
                self.assertEqual(len(requests)-n, 1)
                after = self.native(native_port, 'status')
                self.assertEqual(after.pop('reads')-before.pop('reads'), (result['row_end']-start+1)*28)
                self.assertEqual(after, before)
            n = len(requests)
            before = self.native(native_port, 'status')
            result = await self.call(client, dict(track=0, frame=0, channels=[4,2,0,3,1]))
            self.assertEqual((result['row_start'], result['row_end'], result['next_row']), (0,63,None))
            self.assertEqual([c['channel'] for c in result['channels']], list(range(5)))
            self.assertEqual(requests[n:], ['frame_matrix 0 0 0 256 000001f\n'])
            after = self.native(native_port, 'status')
            self.assertEqual(after.pop('reads')-before.pop('reads'), 320)
            self.assertEqual(after, before)

    async def test_28_channel_15_pages_no_gaps_and_raw_only(self):
        native_port = self.host_port()
        async with self.endpoint(forward=native_port) as (port, requests), self.session(port) as client:
            row, total = 0, 0
            before = self.native(native_port, 'status')
            while row is not None:
                result = await self.call(client, dict(track=1, frame=0, row_start=row, format='raw'))
                self.assertEqual(result['row_start'], total)
                self.assertNotIn('matrix', result)
                self.assertEqual(result['encoding'], 'cell12hex-row-major')
                total += result['row_end']-row+1
                self.assertEqual(len(result['data']), (result['row_end']-row+1)*28*24)
                expected = bytearray()
                for r in range(row,result['row_end']+1):
                    for c in range(28):
                        i = (r+2*c)%256
                        expected.extend(x%256 for x in [i,i+1,i+2,i+3,i,255-i,i+1,254-i,i+2,253-i,i+3,252-i])
                self.assertEqual(result['data'],expected.hex())
                row = result['next_row']
                self.assertEqual(row, total if total < 256 else None)
            self.assertEqual((total, len(requests)), (256,15))
            after = self.native(native_port, 'status')
            self.assertEqual(after.pop('reads')-before.pop('reads'), 256*28)
            self.assertEqual(after, before)

    async def test_local_rejections_no_transport_or_state_changes(self):
        native_port = self.host_port()
        args = dict(track=0, frame=0)
        bad = [{}, {**args,'unexpected':0}, {**args,'row_start':2,'row_end':1}]
        for field in ('track','frame','row_start'):
            bad += [{**args,field:v} for v in (None,True,'0',0.0,-1,256 if field != 'track' else 64)]
        bad += [{**args,'row_end':v} for v in (True,'1',1.0,-1,256)]
        bad += [{**args,'channels':v} for v in ([],[0,0],[28],[-1],[True],['0'],[0.0],0,'all')]
        bad += [{**args,'format':v} for v in (None,True,'RAW',0,[])]
        async with self.endpoint(forward=native_port) as (port, requests), self.session(port) as client:
            before = self.native(native_port, 'status')
            for value in bad:
                with self.subTest(value=value):
                    await self.error(client, value, INVALID, local=True)
                    self.assertEqual(self.native(native_port, 'status'), before)
            self.assertEqual(requests, [])

    async def test_matrix_labels_canonical_fields_hidden_and_legend_once(self):
        cells = [stored(), stored(1,4,0,15,[1,6,0,0,1,7,0,0]),
                 stored(14,0,255), stored(13), *[stored(15,i) for i in range(4)]]
        payload = page(cells)
        payload['effect_legend'] = [dict(chip=0,effects=[dict(id=1,letter='F')])]
        async with self.endpoint(payload) as (port, _), self.session(port) as client:
            result = await self.call(client, dict(track=0,frame=0))
            matrix = result['matrix']
            self.assertEqual(matrix.count('Legend:'), 1)
            self.assertIn('row HEX[DEC] | ch0 2A03/Pulse 1 id=0 pattern=07', matrix)
            self.assertIn('00[0] | ... .. . ...\n', matrix)
            self.assertIn('01[1] | C-4 00 F F06 hidden[2]=F07\n', matrix)
            for slot in range(1,4):
                self.assertNotIn(f'hidden[{slot}]=...', matrix)
            self.assertIn('omitted hidden slots are 00/00', matrix)
            for text in ('--- && .', '=== .. .', '^0 .. .', '^1 .. .', '^2 .. .', '^3 .. .'):
                self.assertIn(text, matrix)
            for text in ('not silence', '@', '12 stored bytes', 'hidden', 'zero-based'):
                self.assertIn(text, matrix)
            self.assertIn('not a revision', result['snapshot'])
            self.assertIn('independently', result['snapshot'])
            self.assertIn('reservation', result['snapshot'])
            self.assertNotIn('data', result)

    async def test_noise_canonical_aliases_and_boundaries_public_sdk(self):
        pitches = [16,0,15,31,32]
        cells = [stored(n%12+1,n//12) for n in pitches]
        self.assertEqual(cells[:2],['050140100000000000000000','010040100000000000000000'])
        payload = page(cells,[dict(channel=0,id=3,chip=0,pattern=0,effect_columns=1)])
        async with self.endpoint(payload) as (port,requests), self.session(port) as client:
            result = await self.call(client,dict(track=0,frame=0))
            rows = result['matrix'].splitlines()[2:]
            for row,pitch,raw in zip(rows,pitches,cells):
                with self.subTest(pitch=pitch):
                    if 16 <= pitch <= 31:
                        self.assertIn(f' | {pitch & 15:X}-# .. . ...',row)
                        self.assertNotIn('@'+raw,row)
                    else:
                        self.assertIn('@'+raw,row)
                    for slot in range(1,4):
                        self.assertNotIn(f'hidden[{slot}]=...',row)
            self.assertEqual(len(requests),1)

    async def test_noise_canonical_and_every_lossy_byte_escaped(self):
        canonical = [stored(n%12+1,n//12) for n in range(16,32)]
        # Full-cell escapes must distinguish stored special octaves (not corruption),
        # unknown note/octave/instrument/volume, noncanonical noise, unknown effects,
        # and NONE with parameter in any slot, including hidden slots.
        unusual = [stored(0,4),stored(13,7),stored(14,4),stored(15,4),stored(16),
                   stored(1,8),stored(1,0),stored(4,1),stored(9,2),
                   stored(instrument=65),stored(volume=17)]
        for slot in range(4):
            effects = [0]*8
            effects[slot*2+1] = 255
            unusual.append(stored(effects=effects))
            effects[slot*2] = 255
            unusual.append(stored(effects=effects))
        payload = page(canonical+unusual, [dict(channel=0,id=3,chip=0,pattern=255,effect_columns=1)])
        async with self.endpoint(payload) as (port, _), self.session(port) as client:
            result = await self.call(client, dict(track=0,frame=0))
            for n in range(16):
                self.assertIn(f'{n:02X}[{n}] | {n:X}-# .. .', result['matrix'])
            for raw in unusual:
                self.assertIn('@'+raw, result['matrix'])
            self.assertIn('hidden[3]=#00:FF',result['matrix'])
            self.assertIn('hidden[3]=#FF:FF',result['matrix'])
            for slot in range(1,4):
                self.assertNotIn(f'hidden[{slot}]=...',result['matrix'])
            for raw in canonical:
                self.assertNotIn('@'+raw, result['matrix'])
            self.assertNotIn('corrupt', result['matrix'])

    async def test_authoritative_chip_collisions_and_numeric_fallback(self):
        channels = [dict(channel=i,id=i,chip=chip,pattern=i,effect_columns=4)
                    for i,chip in enumerate((0,4,2,32,16))]
        ids = [8,26,34,30,39]
        cells = [stored(effects=[eid,10,7,20,0,0,0,0]) for eid in ids]
        payload = page(cells, channels)
        payload['effect_legend'] = [dict(chip=chip,effects=[dict(id=eid,letter=letter)])
            for chip,eid,letter in [(0,8,'H'),(2,34,'H'),(4,26,'H'),(16,39,'Z'),(32,30,'H')]]
        async with self.endpoint(payload) as (port, _), self.session(port) as client:
            result = await self.call(client, dict(track=0,frame=0))
            self.assertEqual(result['matrix'].count('H0A #07:14'),4)
            self.assertIn('Z0A #07:14', result['matrix'])
            payload['effect_legend'] = []
            result = await self.call(client, dict(track=0,frame=0))
            for eid in ids:
                self.assertIn(f'#{eid:02X}:0A', result['matrix'])

    async def test_untrusted_replies_types_ranges_masks_metadata_and_legend(self):
        good = page([stored(effects=[1,1,0,0,0,0,0,0])])
        good['effect_legend'] = [dict(chip=0,effects=[dict(id=1,letter='F')])]
        bad = []
        for key in good:
            value = copy.deepcopy(good)
            del value[key]
            bad.append(value)
        for key in ('protocol','track','frame','track_count','frame_count','channel_count',
                    'pattern_length','requested_start','requested_end','row_start','row_end'):
            for invalid in (True,-1,1.0,'0',None,65536):
                bad.append({**good,key:invalid})
        for key,value in [('ok',1),('document_id','A'*32),('document_id','a'*31),
                ('track',1),('frame',1),('requested_end',1),('next_row',0),('next_row',False),
                ('encoding','other'),('data','A'*24),('data','0'*23),('data','g'*24),
                ('channels',[]),('channels',[good['channels'][0]]*2),('effect_legend',None)]:
            bad.append({**good,key:value})
        for key in good['channels'][0]:
            for value in (True,-1,1.0,None,65536):
                p = copy.deepcopy(good)
                p['channels'][0][key] = value
                bad.append(p)
        for key,value in [('effect_columns',0),('effect_columns',5),('id',29),('chip',3),('pattern',256)]:
            p = copy.deepcopy(good)
            p['channels'][0][key] = value
            bad.append(p)
        for legend in ([dict(chip=0,effects=[])], good['effect_legend']*2,
                [dict(chip=4,effects=[dict(id=1,letter='F')])],
                [dict(chip=0,effects=[dict(id=1,letter='F')]*2)]):
            bad.append({**good,'effect_legend':legend})
        for key,value in [('id',0),('id',45),('id',True),('id',2),('letter','FF'),('letter','\n'),('letter',None)]:
            p = copy.deepcopy(good)
            p['effect_legend'][0]['effects'][0][key] = value
            bad.append(p)
        payload = {}
        async with self.endpoint(payload) as (port, requests), self.session(port) as client:
            for invalid in bad:
                with self.subTest(payload=invalid):
                    payload.clear()
                    payload.update(invalid)
                    before = len(requests)
                    await self.error(client, dict(track=0,frame=0))
                    self.assertEqual(len(requests)-before,1)
        # Valid shape but requested selection differs; never accept all in its place.
        payload = page(channels=[dict(channel=0,id=0,chip=0,pattern=0,effect_columns=1),
                                 dict(channel=1,id=1,chip=0,pattern=0,effect_columns=1)], cells=[EMPTY]*2)
        async with self.endpoint(payload) as (port, _), self.session(port) as client:
            await self.error(client, dict(track=0,frame=0,channels=[0]))

    async def test_duplicate_malformed_truncated_oversize_and_native_errors_no_fallback(self):
        valid = json.dumps(page()).encode()
        wires = [b'{"ok":true,"ok":false}\n', valid[:-1]+b',"track":0}\n',
                 valid.replace(b'"channel": 0',b'"channel": 0, "channel": 0')+b'\n',
                 valid[:-1],valid+b'\n\n',valid+b'\r\n',b'NaN\n',b'\xff\n',
                 b'{"ok":true,"padding":"'+b'x'*32768+b'"}\n']
        for wire in wires:
            async with self.endpoint(wire) as (port, requests), self.session(port) as client:
                await self.error(client, dict(track=0,frame=0))
                self.assertEqual(len(requests),1)
        for code,message in [('unknown_command',UPDATED),('busy','Tracker document is busy; try again after the editor is ready.'),
                ('out_of_range','Inspection index is out of range.'),('snapshot_failed','Tracker could not provide a document snapshot.'),
                ('not_loaded','No tracker module is loaded.'),('identity_failed',UNAVAILABLE),('untrusted',UNAVAILABLE)]:
            async with self.endpoint(dict(ok=False,error=code)) as (port, requests), self.session(port) as client:
                await self.error(client, dict(track=0,frame=0),message)
                self.assertEqual(len(requests),1)

    async def test_new_budget_old_budget_and_old_native_preservation(self):
        native_port = self.host_port()
        async with self.endpoint(forward=native_port) as (port, requests), self.session(port) as client:
            raw = await self.call(client, dict(track=0,frame=0,channels=list(range(5)),format='raw'))
            self.assertGreater(len(raw['data']),2048)
            # Existing notes grammar and output remain unchanged.
            result = await client.call_tool('dnft_pattern_rows',dict(track=0,channel=0,pattern=0,row_start=0))
            self.assertEqual(result.structured_content,self.native(native_port,'notes 0 0 0 0'))
        oversized = b'{"ok":true,"protocol":1,"loaded":false,"padding":"'+b'x'*2050+b'"}\n'
        async with self.endpoint(oversized) as (port, requests), self.session(port) as client:
            result = await client.call_tool('dnft_status',{})
            self.assertEqual(result.content[0].text,'Error executing tool dnft_status: '+UNAVAILABLE)
            self.assertEqual(requests,['status\n'])

    async def test_exact_wire_budgets_probe_faults_and_unknown_command(self):
        probe = str(base.ROOT/'tools/agent_bridge_probe.py')
        valid = json.dumps(page(),separators=(',',':')).encode()
        cases = [(valid+b' '*(32767-len(valid))+b'\n',0,''),
                 (valid+b' '*(32768-len(valid))+b'\n',1,'Local agent bridge: bridge reply exceeds 32768 bytes\n'),
                 (valid,1,'Local agent bridge: incomplete or malformed bridge reply\n'),
                 (b'{"ok":true,"ok":false}\n',1,'Local agent bridge: duplicate reply field\n'),
                 (b'{"ok":false,"error":"unknown_command"}\n',1,UPDATED+'\n')]
        for wire,code,stderr in cases:
            async with self.endpoint(wire) as (port,requests):
                env = dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN)
                result = await asyncio.to_thread(subprocess.run,
                    [sys.executable,probe,'frame_matrix','0','0','0','256','0000000'],
                    env=env,capture_output=True,text=True,timeout=5)
                expected_stdout = wire.decode() if code == 0 or 'unknown_command' in wire.decode() else ''
                self.assertEqual((result.returncode,result.stdout,result.stderr),(code,expected_stdout,stderr))
                self.assertEqual(requests,['frame_matrix 0 0 0 256 0000000\n'])
            async with self.endpoint(wire) as (port,requests), self.session(port) as client:
                if code == 0:
                    await self.call(client,dict(track=0,frame=0))
                else:
                    await self.error(client,dict(track=0,frame=0),UPDATED if 'unknown_command' in wire.decode() else UNAVAILABLE)
                self.assertEqual(len(requests),1)
        status = b'{"ok":true,"protocol":1,"loaded":false}'
        for size in (2048,2049):
            wire = status+b' '*(size-1-len(status))+b'\n'
            async with self.endpoint(wire) as (port,requests), self.session(port) as client:
                result = await client.call_tool('dnft_status',{})
                self.assertEqual(result.is_error,size>2048)
                if size == 2048:
                    self.assertEqual(result.structured_content,dict(ok=True,protocol=1,loaded=False))
                else:
                    self.assertEqual(result.content[0].text,'Error executing tool dnft_status: '+UNAVAILABLE)
                self.assertEqual(requests,['status\n'])

    def test_probe_success_invalid_arguments_exact_diagnostics_and_help(self):
        port = self.host_port()
        env = dict(os.environ,DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=base.TOKEN)
        probe = str(base.ROOT/'tools/agent_bridge_probe.py')
        command = ['frame_matrix','0','0','0','256','000001f']
        result = subprocess.run([sys.executable,probe,*command],env=env,capture_output=True,text=True,timeout=5)
        self.assertEqual((result.returncode,result.stderr),(0,''))
        expected = self.native(port,' '.join(command))
        self.assertEqual(result.stdout,json.dumps(expected,separators=(',',':'))+'\n')
        before = self.native(port,'status')
        for parameters in ([],['0','0','0','256','000001F'],['00','0','0','256','000001f'],
                ['0','0','2','1','000001f'],['0','0','0','257','000001f'],['0','0','0','256','000001f','x']):
            result = subprocess.run([sys.executable,probe,'frame_matrix',*parameters],env=env,capture_output=True,text=True,timeout=5)
            self.assertEqual((result.returncode,result.stdout),(2,''))
            expected_usage = ('usage: agent_bridge_probe.py [-h] [--port PORT]\n'
                '                             [{ping,status,context,order,notes,instruments,macro,dpcm,patch,wave,modulation,edit_context,set_pitch,set_cell,frame_matrix,set_frame_pattern,insert_frame,set_cells,frame_context,edit_frames,render_wav,render_status}]\n'
                '                             [parameters ...]\n')
            self.assertEqual(result.stderr,expected_usage+'agent_bridge_probe.py: error: invalid frame matrix arguments; see --help for strict positional parameters\n')
            self.assertEqual(self.native(port,'status'),before)
        result = subprocess.run([sys.executable,probe,'--help'],capture_output=True,text=True,timeout=5)
        self.assertEqual((result.returncode,result.stderr),(0,''))
        self.assertIn('32768',result.stdout)
        self.assertIn('CHANNEL_MASK',result.stdout)


if __name__ == '__main__':
    unittest.main()
