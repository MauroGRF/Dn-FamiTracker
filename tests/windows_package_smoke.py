"""End-to-end check of an unpacked Windows package, run with its own Python:

    PACKAGE\\python\\python.exe tests\\windows_package_smoke.py PACKAGE

Opens the real tracker, so it needs a desktop and no other tracker open. The key
is created in a throwaway folder and no installed agent is touched.
"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest import mock

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TRACKER = 'Dn-FamiTracker.exe'
AUDIO = {'dnft_render_wav', 'dnft_render_status', 'dnft_media_jobs', 'dnft_oscilloscope_start',
         'dnft_oscilloscope_status', 'dnft_audio_analysis_start', 'dnft_audio_analysis_status',
         'dnft_audio_analysis_report'}


def expect(name, condition, detail=''):
    print('ok  ' if condition else 'FAIL', name, '' if condition else detail, flush=True)
    if not condition:
        raise SystemExit(1)


def running():
    found = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {TRACKER}', '/FO', 'CSV', '/NH'],
                           capture_output=True, text=True, errors='replace')
    return TRACKER.lower() in found.stdout.lower()


def close():
    subprocess.run(['taskkill', '/F', '/IM', TRACKER], capture_output=True)
    for _ in range(40):
        if not running():
            return
        time.sleep(0.25)
    raise SystemExit('the tracker did not close')


def script(package, name, *arguments):
    done = subprocess.run([str(package / name), *arguments], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors='replace', timeout=120)
    return done.returncode, done.stdout + done.stderr


async def call(client, name, arguments=None):
    result = await client.call_tool(name, arguments or {})
    return result.structured_content if not result.is_error else result.content[0].text


async def connected(client):
    """The tracker may take a while to answer after it starts."""
    reply = None
    for _ in range(60):
        reply = await call(client, 'dnft_ping')
        if type(reply) is dict:
            return True
        await asyncio.sleep(0.5)
    print(reply)
    return False


async def frame(client):
    return await call(client, 'dnft_frame_context', {'track': 0})


async def check(package, config):
    server = StdioServerParameters(command=sys.executable, env=dict(os.environ),
                                   args=[str(package / 'tools/dnft_mcp.py'), '--config', str(config)])

    async def session(work):
        async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            return await work(client)

    async def reading(client):
        names = {tool.name for tool in (await client.list_tools()).tools}
        expect('audio tools are not offered', not names & AUDIO, names & AUDIO)
        expect('editing and opening tools are offered', {'dnft_set_cell', 'dnft_open', 'dnft_status'} <= names)
        expect('tracker answers', await connected(client))
        status = await call(client, 'dnft_status')
        expect('status is read', type(status) is dict and status['frame_count'] == 1, status)
        expect('a second tracker is not opened', (await call(client, 'dnft_open'))['state'] == 'already_running')
        reply = await insert(client)
        expect('editing is refused', 'write_disabled' in str(reply), reply)
        expect('the song is unchanged', (await call(client, 'dnft_status'))['frame_count'] == 1)

    async def insert(client):
        context = await frame(client)
        order = context['state']['patterns']
        return await call(client, 'dnft_insert_frame', dict(
            track=0, frame=0, document_id=context['document_id'], expected_frame_count=len(order),
            expected_patterns=order[0]))

    async def editing(client):
        expect('tracker answers with editing', await connected(client))
        reply = await insert(client)
        expect('an edit is applied', (await call(client, 'dnft_status'))['frame_count'] == 2, reply)

    async def tied(client):
        reply = await call(client, 'dnft_open')
        expect('an agent that would close the tracker cannot open it', 'could lose unsaved work' in str(reply), reply)
        expect('nothing was opened', not running())

    async def opening(client):
        reply = await call(client, 'dnft_open')
        expect('the agent opens the tracker', type(reply) is dict and reply['state'] == 'starting', reply)
        expect('it opens read only', reply['write_enabled'] is False)
        expect('the opened tracker answers', await connected(client))

    code, output = script(package, 'start-tracker.bat')
    expect('start-tracker.bat', code == 0, output)
    await session(reading)
    code, output = script(package, 'start-tracker.bat')
    expect('start-tracker.bat refuses a second tracker', code != 0 and 'already open' in output, output)
    close()
    code, output = script(package, 'start-tracker-editing.bat')
    expect('start-tracker-editing.bat', code == 0, output)
    await session(editing)
    close()
    await session(tied)
    with mock.patch('mcp.os.win32.utilities._create_job_object', return_value=None):  # As agents without jobs do.
        await session(opening)
    await asyncio.sleep(3)
    expect('the tracker stays open when the agent closes', running())
    close()


def main():
    package = Path(sys.argv[1]).resolve()
    if running():
        raise SystemExit('close the open tracker first')
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        os.environ['LOCALAPPDATA'] = scratch
        code, output = script(package, 'setup.bat', '--agents', '')
        expect('setup.bat', code == 0 and 'mcpServers' in output, output)
        config = Path(scratch) / 'Dn-FamiTracker-Agent/bridge.json'
        expect('the key is created', config.is_file())
        try:
            asyncio.run(check(package, config))
        finally:
            subprocess.run(['taskkill', '/F', '/IM', TRACKER], capture_output=True)


if __name__ == '__main__':
    main()
