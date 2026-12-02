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


if __name__ == '__main__':
    unittest.main()
