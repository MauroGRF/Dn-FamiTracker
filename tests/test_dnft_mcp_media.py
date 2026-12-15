"""Official SDK discovery and calls for media tools; fake corrscope, real analysis task."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import test_dnft_mcp as base

MEDIA_TOOLS = {'dnft_media_jobs', 'dnft_oscilloscope_start', 'dnft_oscilloscope_status',
               'dnft_audio_analysis_start', 'dnft_audio_analysis_status', 'dnft_audio_analysis_report'}
FAKE_CORRSCOPE = '''import sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("-r") + 1])
out.write_bytes(b"fake-mp4")
print("rendered", out.name)
'''


def sine(path, frequency, seconds=0.6, rate=44100):
    import math
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b''.join(int(12000 * math.sin(2 * math.pi * frequency * i / rate)).to_bytes(2, 'little', signed=True)
                                 for i in range(int(seconds * rate))))


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class MediaMCPTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.root = Path(self.scratch.name) / 'media'
        fake = Path(self.scratch.name) / 'fake_corrscope.py'
        fake.write_text(FAKE_CORRSCOPE)
        self.saved = {k: os.environ.get(k) for k in ('DNFT_MEDIA_ROOT', 'DNFT_CORRSCOPE_CMD')}
        os.environ['DNFT_MEDIA_ROOT'] = str(self.root)
        os.environ['DNFT_CORRSCOPE_CMD'] = json.dumps([sys.executable, str(fake)])
        wav = self.root / 'song' / 'wav'
        wav.mkdir(parents=True)
        sine(wav / 'master.wav', 440)
        sine(wav / '00 - Pulse 1.wav', 440)
        sine(wav / '01 - Triangle.wav', 220)

    def tearDown(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.scratch.cleanup()

    async def call(self, client, name, arguments):
        result = await client.call_tool(name, arguments)
        text = result.content[0].text if result.content else ''
        return result.is_error, (json.loads(text) if not result.is_error else text)

    async def wait(self, client, name):
        for _ in range(200):
            error, state = await self.call(client, name, {'job': 'song'})
            self.assertFalse(error, state)
            if state['status'] != 'running':
                return state
            await asyncio.sleep(0.05)
        self.fail(f'{name} never finished')

    async def test_media_tools_discovery_annotations(self):
        async with self.session(None, None) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
        self.assertEqual(len(tools), 28)
        self.assertLessEqual(MEDIA_TOOLS, tools.keys())
        for name in ('dnft_media_jobs', 'dnft_oscilloscope_status', 'dnft_audio_analysis_status',
                     'dnft_audio_analysis_report'):
            self.assertTrue(tools[name].annotations.read_only_hint, name)
        for name in ('dnft_oscilloscope_start', 'dnft_audio_analysis_start'):
            self.assertFalse(tools[name].annotations.read_only_hint, name)
            self.assertFalse(tools[name].annotations.destructive_hint, name)
        self.assertIn('not hearing', tools['dnft_audio_analysis_start'].description)

    async def test_jobs_oscilloscope_and_analysis_end_to_end(self):
        async with self.session(None, None) as client:
            error, jobs = await self.call(client, 'dnft_media_jobs', {})
            self.assertFalse(error, jobs)
            self.assertEqual(jobs['jobs'], [{'job': 'song', 'master': True,
                                             'channels': ['Pulse 1', 'Triangle']}])
            error, started = await self.call(client, 'dnft_oscilloscope_start',
                                             {'job': 'song', 'options': {'background': '#202020'}})
            self.assertFalse(error, started)
            done = await self.wait(client, 'dnft_oscilloscope_status')
            self.assertEqual(done['status'], 'done', done)
            self.assertTrue(done['video'])
            error, started = await self.call(client, 'dnft_audio_analysis_start', {'job': 'song'})
            self.assertFalse(error, started)
            done = await self.wait(client, 'dnft_audio_analysis_status')
            self.assertEqual(done['status'], 'done', done)
            error, report = await self.call(client, 'dnft_audio_analysis_report', {'job': 'song', 'channel': 0})
            self.assertFalse(error, report)
            self.assertIn('A-4', json.dumps(report))

    async def test_invalid_inputs_are_tool_errors(self):
        async with self.session(None, None) as client:
            for name, arguments in [('dnft_oscilloscope_start', {'job': '../x'}),
                                    ('dnft_oscilloscope_start', {'job': 'song', 'options': {'nope': 1}}),
                                    ('dnft_audio_analysis_start', {'job': 'missing'}),
                                    ('dnft_audio_analysis_report', {'job': 'song'})]:
                error, message = await self.call(client, name, arguments)
                self.assertTrue(error, (name, arguments))
                self.assertNotIn('Traceback', message)


if __name__ == '__main__':
    unittest.main()
