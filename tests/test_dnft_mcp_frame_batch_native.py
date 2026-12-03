"""SDK/native integration helper, discovered only via FrameTests' shared build.

No imported TestCase aliases: unittest discovery must not compile/run another
suite by accident. All peers/configuration below are private disposable fixtures.
"""
import asyncio
import copy
import json
from pathlib import Path


async def mixed_batch_native_history(case, sdk):
    port = case.start()
    baseline = case.request(port, 'status')
    other_track = case.context(port, 1)
    before = case.context(port)
    rows = [bytes(f if c < 2 and f < 3 else (f*17+c*7) % 256
                  for c in range(28)) for f in range(256)]
    marks = [dict(frame=f, row=400 if f == 2 else 4294967295,
                  highlight=[-2147483648, 2147483647, -7], persist=bool(f % 2),
                  name_hex='' if f == 0 else 'ff0078')
             for f in (0, 1, 1, 2, 1000)]
    raw_before = dict(frame_count=3, order='000001010202',
                      physical_order=b''.join(rows).hex(),
                      empty_patterns=['ff'*32]*2, bookmarks=marks)
    case.assertEqual(before, dict(ok=True, protocol=1, document_id='1'*32,
        track=0, track_count=2, channel_count=2, physical_channel_count=28,
        pattern_length=64, write_enabled=True, state=raw_before))
    case.assertEqual(baseline, dict(ok=True, document_id='1'*32, history=0,
        redo=0, note_arrays=58, writes=0, updates=0, actions=0, modified=False,
        exceeded=False, cursor=2, selected=0, selecting=True,
        note_fingerprint=baseline['note_fingerprint'], hidden_cell=baseline['hidden_cell']))
    case.assertTrue(baseline['note_fingerprint'].isdigit())
    case.assertEqual(baseline['hidden_cell'], '0000401000000000000000ad')

    # I0: A X B C; M3->0: C A X B; R: X C B A; D1: X B A;
    # S1c1=9. This removes C's bookmark, retains duplicates/hidden rows,
    # permutes inactive columns, and zeros the vacated physical row3.
    raw_after = copy.deepcopy(raw_before)
    changed_b = bytes([1, 9]) + rows[1][2:]
    raw_after.update(order='030301090000', physical_order=b''.join([
        bytes([3, 3])+bytes(26), changed_b, rows[0], bytes(28), *rows[4:]]).hex(),
        bookmarks=[dict(m, frame={0: 2, 1: 1}.get(m['frame'], m['frame']))
                   for m in marks if m['frame'] != 2])
    operations = [dict(op='insert_after', frame=0),
                  dict(op='move', **{'from': 3, 'to': 0}),
                  dict(op='reorder', order=[2, 0, 3, 1]),
                  dict(op='delete', frame=1),
                  dict(op='set_reference', frame=1, channel=1, pattern=9)]
    expected_wire = (sdk.TOKEN+'\tedit_frames 0 '+'1'*32+
                     ' 3 2 000001010202 5 I 0 M 3 0 R 4 2 0 3 1 D 1 S 1 1 9\n').encode()
    requests, replies, relay_errors = [], [], []

    async def relay(reader, writer):
        upstream = None
        try:
            request = await reader.readline()
            requests.append(request)
            native_reader, upstream = await asyncio.open_connection('127.0.0.1', port)
            upstream.write(request)
            await upstream.drain()
            response = await native_reader.readline()
            replies.append(response)
            writer.write(response)
            await writer.drain()
        except Exception as error:
            relay_errors.append(repr(error))
        finally:
            if upstream is not None:
                upstream.close()
                await upstream.wait_closed()
            writer.close()
            await writer.wait_closed()

    listener = await asyncio.start_server(relay, '127.0.0.1', 0, limit=524289)
    async with listener:
        private = Path(case.scratch.name) / 'sdk-native-private'
        private.mkdir(mode=0o700)
        config = private / 'bridge.json'
        config.write_text(json.dumps(dict(port=listener.sockets[0].getsockname()[1], token=sdk.TOKEN)))
        config.chmod(0o600)
        config_bytes = config.read_bytes()
        # Reuse official SDK interpreter, production adapter, safe config/env
        # handling, initialization and exact quiet-stderr assertion.
        async with sdk.MCPTests.session(case, None, None, config) as client:
            async def context(expected):
                result = await client.call_tool('dnft_frame_context', dict(track=0))
                case.assertFalse(result.is_error, result.model_dump_json())
                public = copy.deepcopy(expected)
                active = bytes.fromhex(expected['order'])
                public['patterns'] = [list(active[i:i+2]) for i in range(0, len(active), 2)]
                case.assertEqual(result.structured_content, dict(before, state=public))
                case.assertEqual(json.loads(result.content[0].text), result.structured_content)
                case.assertEqual(case.context(port)['state'], expected)
                case.assertEqual(case.context(port, 1), other_track)

            def status(history, redo, writes, modified, actions):
                case.assertEqual(case.request(port, 'status'), dict(baseline,
                    history=history, redo=redo, writes=writes, updates=writes,
                    modified=modified, actions=actions))

            await context(raw_before)
            status(0, 0, 0, False, 0)
            result = await client.call_tool('dnft_edit_frames', dict(track=0,
                document_id=before['document_id'], expected_order=[[0, 0], [1, 1], [2, 2]],
                operations=operations))
            case.assertFalse(result.is_error, result.model_dump_json())
            expected_result = {k: v for k, v in before.items() if k not in ('state', 'write_enabled')}
            expected_result.update(changed=True, before=raw_before, after=raw_after)
            case.assertEqual(json.loads(replies[-1]), expected_result)
            public_result = copy.deepcopy(expected_result)
            public_result['before']['patterns'] = [[0, 0], [1, 1], [2, 2]]
            public_result['after']['patterns'] = [[3, 3], [1, 9], [0, 0]]
            case.assertEqual(result.structured_content, public_result)
            case.assertEqual(json.loads(result.content[0].text), public_result)
            await context(raw_after)
            status(1, 0, 1, True, 1)
            # Native fixture macro controls only: exactly Undo, Redo, final Undo.
            for control, expected, counters in [
                    (1, raw_before, (0, 1, 2, False, 1)),
                    (2, raw_after, (1, 0, 3, True, 1)),
                    (1, raw_before, (0, 1, 4, False, 1))]:
                case.assertEqual(case.control(port, control), dict(ok=True))
                await context(expected)
                status(*counters)
        case.assertEqual(config.read_bytes(), config_bytes)
    # Count and compare the entire actual adapter->probe->TCP transcript:
    # no implicit context reads, scalar fallback, resends, or extra commands.
    context_wire = (sdk.TOKEN+'\tframe_context 0\n').encode()
    case.assertEqual(requests, [context_wire, expected_wire] + [context_wire]*4)
    case.assertEqual(len(replies), 6)
    case.assertEqual(relay_errors, [])
