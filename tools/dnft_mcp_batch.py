"""Batch-only strict boundary; reuse the existing cell patch invariants."""
import re
import dnft_mcp_cell as cell
import dnft_mcp_pitch as pitch

REQUEST_LIMIT = 65536
LIMIT = 131072
# Reserve the maximum credential, tab, operation, space and terminal LF.
BODY_LIMIT = REQUEST_LIMIT - 128 - len('\tset_cells \n')
INVALID = 'Invalid cell batch arguments (local; not sent); use one track, document_id and 1..512 unique strict cells.'
UNKNOWN = 'Cell batch outcome unknown. Re-read the cells and inspect native history; do not retry automatically.'
UPDATED = 'Cell batch rejected: unknown_command; no changes made. Requires an updated tracker; no legacy fallback.'


def arguments(command, parameters):
    if command != 'set_cells':
        raise ValueError('invalid operation')
    cell.members(parameters, ('track', 'document_id', 'cells'), ('track', 'document_id', 'cells'))
    track = cell.integer(parameters['track'], 63)
    identity = pitch.hex_value(parameters['document_id'], 32)
    entries = parameters['cells']
    if type(entries) is not list or not 1 <= len(entries) <= 512:
        raise ValueError('invalid count')
    records, seen = [], set()
    for entry in entries:
        fields = ('channel', 'pattern', 'row', 'expected_cell', 'changes')
        cell.members(entry, fields, fields)
        wire = cell.arguments('set_cell', dict(entry, track=track, document_id=identity))
        address = tuple(wire[1:4])
        if address in seen:
            raise ValueError('duplicate cell')
        seen.add(address)
        records.extend([*wire[1:4], *wire[5:]])
    body = ' '.join(map(str, [track, identity, len(entries), *records]))
    if len(body) > BODY_LIMIT:
        raise ValueError('oversize body')
    return body


def positional(command, body):
    if command != 'set_cells' or type(body) is not str or len(body) > BODY_LIMIT:
        raise ValueError('invalid batch input')
    # Exactly canonical spaces, no terminal framing or Unicode whitespace.
    if re.fullmatch(r'[0-9a-f]+(?: [0-9a-f]+)*', body) is None:
        raise ValueError('invalid framing')
    values = body.split(' ')
    if len(values) < 3 or re.fullmatch(r'[1-9][0-9]{0,2}', values[2]) is None:
        raise ValueError('invalid count')
    count = int(values[2])
    if not 1 <= count <= 512 or len(values) != 3 + count * 6:
        raise ValueError('invalid arity')
    track, identity = values[:2]
    records, seen = [], set()
    for offset in range(3, len(values), 6):
        ch, pattern, row, before, mask, patch = values[offset:offset+6]
        record = cell.positional('set_cell', [track, ch, pattern, row, identity, before, mask, patch])
        address = tuple(record[k] for k in ('channel', 'pattern', 'row'))
        if address in seen:
            raise ValueError('duplicate cell')
        seen.add(address)
        records.append(record)
    return dict(track=records[0]['track'], document_id=identity, cells=records)


def clean_reply(command, parameters, data):
    fields = {'ok','protocol','document_id','track','changed','changed_count','cells'}
    if (command != 'set_cells' or type(data) is not dict or data.keys() != fields or
        data['ok'] is not True or type(data['protocol']) is not int or data['protocol'] != 1 or
        type(data['track']) is not int or data['track'] != parameters['track'] or
        data['document_id'] != parameters['document_id'] or type(data['changed']) is not bool or
        type(data['changed_count']) is not int or type(data['cells']) is not list or
        len(data['cells']) != len(parameters['cells'])):
        raise ValueError('invalid batch envelope')
    results = []
    for expected, result in zip(parameters['cells'], data['cells']):
        if type(result) is not dict or result.keys() != {'channel','pattern','row','changed','before','after'}:
            raise ValueError('invalid result fields')
        checked = cell.clean_reply('set_cell', expected, dict(result, ok=True, protocol=1,
            document_id=data['document_id'], track=data['track']))
        results.append({k:checked[k] for k in ('channel','pattern','row','changed','before','after')})
    count = sum(result['changed'] for result in results)
    if data['changed_count'] != count or data['changed'] != bool(count):
        raise ValueError('invalid changed count')
    return dict(ok=True, protocol=1, document_id=data['document_id'], track=data['track'],
                changed=bool(count), changed_count=count, cells=results)


def rejection(data):
    if (type(data) is dict and data.keys() == {'ok','error'} and data['ok'] is False and
        type(data['error']) is str and data['error'] in pitch.REJECTIONS - {'snapshot_failed'}):
        if data['error'] == 'unknown_command':
            return UPDATED
        return f"Cell batch rejected: {data['error']}; no changes made."
    return UNKNOWN
