"""Official SDK WAV render tools against a fake bridge reply fixture (no native tracker)."""
import json
import os
from pathlib import Path
import tempfile
import unittest

import test_dnft_mcp as base
import test_dnft_mcp_matrix as matrix_tests

ID = 'a' * 32
ARGS = dict(track=1, document_id=ID, job='song-1', mode='seconds', amount=90)
FILES = ['master.wav', '00 - Pulse 1.wav', '01 - Pulse 2.wav', '02 - Triangle.wav']
INVALID = ('Invalid WAV render arguments (local; not sent); use an explicit track 0..63, '
           'mode loops (1..16) or seconds (1..600), lowercase document_id and a job id '
           'of 1..48 a-z, 0-9 or "-" characters.')
UNKNOWN = 'WAV render outcome unknown. Poll dnft_render_status before starting again.'
UNAVAILABLE = 'Tracker bridge unavailable or returned an invalid reply.'


def started(**changes):
    return dict(ok=True, protocol=1, job='song-1', state='rendering', track=1, mode='seconds', amount=90,
                file_count=4, files=FILES) | changes


def status(state='idle', job=None, index=0, count=0, current=None, error=None):
    return dict(ok=True, protocol=1, state=state, job=job, file_index=index, file_count=count,
                current=current, error=error)


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class RenderMCPTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session
    endpoint = matrix_tests.MatrixTests.endpoint

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.media = Path(self.scratch.name) / 'media'
        saved = os.environ.get('DNFT_MEDIA_ROOT')
        os.environ['DNFT_MEDIA_ROOT'] = str(self.media)
        self.addCleanup(lambda: os.environ.pop('DNFT_MEDIA_ROOT', None) if saved is None
                        else os.environ.__setitem__('DNFT_MEDIA_ROOT', saved))

    def wav_dir(self, job='song-1'):
        return str(self.media.resolve() / job / 'wav')

    async def call(self, client, name, args):
        reply = await client.call_tool(name, args)
        self.assertFalse(reply.is_error, reply.model_dump_json())
        self.assertEqual(json.loads(reply.content[0].text), reply.structured_content)
        return reply.structured_content

    async def error(self, client, name, args, message, local=False):
        reply = await client.call_tool(name, args)
        self.assertTrue(reply.is_error)
        self.assertIsNone(reply.structured_content)
        self.assertEqual(reply.content[0].text, message if local else f'Error executing tool {name}: {message}')
        self.assertNotIn(base.TOKEN, reply.model_dump_json())

    async def test_discovery_annotations_and_schema(self):
        async with self.session(None, None) as client:
            tools = {t.name: t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
        self.assertEqual(len(tools), 28)
        self.assertEqual(tools['dnft_render_wav']['annotations'],
                         dict(title=None, readOnlyHint=False, destructiveHint=False, idempotentHint=False,
                              openWorldHint=False))
        self.assertEqual(tools['dnft_render_status']['annotations'], tools['dnft_ping']['annotations'])
        schema = tools['dnft_render_wav']['inputSchema']
        self.assertEqual(set(schema['properties']), set(ARGS))
        self.assertEqual(set(schema['required']), {'track', 'document_id', 'job'})
        self.assertEqual(schema['properties']['mode']['enum'], ['loops', 'seconds'])
        self.assertFalse(tools['dnft_render_status']['inputSchema'].get('properties'))
        description = tools['dnft_render_wav']['description']
        for text in ('dnft_render_status', 'dnft_oscilloscope_start', 'dnft_audio_analysis_start',
                     'master.wav', 'NN - Channel.wav'):
            self.assertIn(text, description)

    async def test_start_sends_one_explicit_request(self):
        async with self.endpoint(started()) as (port, requests), self.session(port) as client:
            result = await self.call(client, 'dnft_render_wav', ARGS)
            self.assertEqual(result, started(wav_dir=self.wav_dir()))
            self.assertEqual(requests, [f'render_wav 1 seconds 90 {ID} song-1\n'])

    async def test_defaults_render_the_song_once(self):
        reply = started(mode='loops', amount=1, track=0)
        async with self.endpoint(reply) as (port, requests), self.session(port) as client:
            result = await self.call(client, 'dnft_render_wav', dict(track=0, document_id=ID, job='song-1'))
            self.assertEqual(result['mode'], 'loops')
            self.assertEqual(requests, [f'render_wav 0 loops 1 {ID} song-1\n'])

    async def test_local_rejections_send_nothing(self):
        cases = [{}, dict(ARGS, force=True), dict(ARGS, path='/tmp/x')]
        for key in ('track', 'document_id', 'job'):
            cases.append({k: v for k, v in ARGS.items() if k != key})
        cases += [dict(ARGS, track=value) for value in (-1, 64, True, '1', 1.0, None)]
        cases += [dict(ARGS, mode=value) for value in ('frames', 'LOOPS', None, 1)]
        cases += [dict(ARGS, mode='loops', amount=value) for value in (0, 17)]
        cases += [dict(ARGS, amount=value) for value in (0, 601, True, 1.5, '90')]
        cases += [dict(ARGS, document_id=value) for value in ('A' * 32, 'a' * 31, 'g' * 32, ID + '\n')]
        cases += [dict(ARGS, job=value) for value in ('', '-x', 'Song', 'a_b', '../x', 'a/b', 'a' * 49, 'x\n')]
        async with self.endpoint(started()) as (port, requests), self.session(port) as client:
            for args in cases:
                with self.subTest(args=args):
                    await self.error(client, 'dnft_render_wav', args, INVALID, local=True)
            await self.error(client, 'dnft_render_status', {'job': 'song-1'},
                             'This read-only tool accepts no arguments.', local=True)
            self.assertEqual(requests, [])

    async def test_native_rejections_are_explained(self):
        hints = {'busy': 'Hint: the tracker is playing', 'media_unavailable': 'Hint: start the tracker with',
                 'conflict': 'Hint: document_id no longer matches', 'io_failed': 'Hint: the job folder'}
        for code in ('busy', 'not_loaded', 'media_unavailable', 'identity_failed', 'out_of_range', 'conflict',
                     'snapshot_failed', 'io_failed', 'malformed', 'unauthorized', 'allocation_failed'):
            async with self.endpoint(dict(ok=False, error=code)) as (port, requests), self.session(port) as client:
                reply = await client.call_tool('dnft_render_wav', ARGS)
                self.assertTrue(reply.is_error)
                text = reply.content[0].text
                self.assertIn(f'WAV render rejected: {code}; nothing rendered.', text)
                if code in hints:
                    self.assertIn(hints[code], text)
        async with self.endpoint(dict(ok=False, error='unknown_command')) as (port, _), self.session(port) as client:
            await self.error(client, 'dnft_render_wav', ARGS,
                             'WAV render requires an updated tracker build; nothing rendered.')
            await self.error(client, 'dnft_render_status', {},
                             'WAV render requires an updated tracker build; nothing rendered.')

    async def test_invalid_start_replies_are_unknown(self):
        bad = [started(job='other'), started(state='done'), started(track=0), started(amount=1),
               started(files=FILES[:3]), started(files=['master.wav', '01 - Pulse 1.wav', *FILES[2:]]),
               started(files=['x.wav', *FILES[1:]]), started(extra=1), dict(ok=False, error='weird'),
               b'not json\n', b'{"ok":true,"ok":true}\n']
        for payload in bad:
            with self.subTest(payload=payload):
                async with self.endpoint(payload) as (port, _), self.session(port) as client:
                    await self.error(client, 'dnft_render_wav', ARGS, UNKNOWN)

    async def test_status_states(self):
        cases = [
            (status(), status()),
            (status('rendering', 'song-1', 2, 4, '01 - Pulse 2.wav'),
             status('rendering', 'song-1', 2, 4, '01 - Pulse 2.wav') | dict(wav_dir=self.wav_dir())),
            (status('done', 'song-1', 4, 4), status('done', 'song-1', 4, 4) | dict(wav_dir=self.wav_dir())),
            (status('failed', 'take-2', 0, 4, 'master.wav', 'cancelled'),
             status('failed', 'take-2', 0, 4, 'master.wav', 'cancelled') | dict(wav_dir=self.wav_dir('take-2'))),
        ]
        for reply, expected in cases:
            async with self.endpoint(reply) as (port, requests), self.session(port) as client:
                self.assertEqual(await self.call(client, 'dnft_render_status', {}), expected)
                self.assertEqual(requests, ['render_status\n'])

    async def test_invalid_status_replies(self):
        bad = [status(job='x'), status('rendering', 'song-1', 4, 4, 'master.wav'),
               status('rendering', 'song-1', 0, 4), status('done', 'song-1', 3, 4),
               status('failed', 'song-1', 0, 4, 'master.wav', 'boom'), status('paused', 'song-1', 0, 4),
               status('rendering', 'Song', 0, 4, 'master.wav'), status('rendering', 'song-1', 0, 4, '../x.wav'),
               status() | dict(extra=True), status('done', 'song-1', 30, 30)]
        for payload in bad:
            with self.subTest(payload=payload):
                async with self.endpoint(payload) as (port, _), self.session(port) as client:
                    await self.error(client, 'dnft_render_status', {}, UNAVAILABLE)


if __name__ == '__main__':
    unittest.main()
