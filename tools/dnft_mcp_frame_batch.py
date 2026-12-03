"""Strict structural boundary and independent physical-table verifier; no I/O."""
import copy
import re
from dnft_mcp_cell import integer, members
from dnft_mcp_pitch import hex_value

REQUEST_LIMIT = 524288
LIMIT = 262144
BODY_LIMIT = REQUEST_LIMIT - 128 - len('\tedit_frames \n')
INVALID = 'Invalid frame batch arguments (local; not sent); use a complete strict before-order matrix and 1..256 sequential operations.'
UNKNOWN = 'Frame batch outcome unknown. Re-read frame context and inspect native history; do not retry automatically.'
UPDATED = 'Frame batch rejected: unknown_command; no changes made. Requires an updated tracker; no legacy fallback.'
CONTEXT_UNKNOWN = 'Tracker bridge unavailable or returned an invalid reply.'
REJECTIONS = frozenset(('unauthorized','malformed','too_large','unknown_command','busy',
    'not_loaded','write_disabled','identity_failed','out_of_range','conflict',
    'allocation_failed','frame_limit','no_free_pattern'))
OPS = {'set_reference':('frame','channel','pattern'), 'insert_after':('frame',),
       'delete':('frame',), 'move':('from','to'), 'reorder':('order',)}
CODES = dict(set_reference='S', insert_after='I', delete='D', move='M', reorder='R')


def fields(value, names):
    members(value, names, names)


def bounded(value, low, high):
    integer(value, high)
    if value < low:
        raise ValueError('integer below bound')
    return value


def operations(entries, count, channels):
    if type(entries) is not list or not 1 <= len(entries) <= 256:
        raise ValueError('operation count')
    wire = []
    for entry in entries:
        if type(entry) is not dict or type(entry.get('op')) is not str or entry['op'] not in OPS:
            raise ValueError('operation tag')
        tag = entry['op']
        fields(entry, ('op', *OPS[tag]))
        wire.append(CODES[tag])
        if tag == 'reorder':
            order = entry['order']
            if type(order) is not list or len(order) != count:
                raise ValueError('permutation size')
            for index in order:
                bounded(index, 0, count-1)
            if len(set(order)) != count:
                raise ValueError('permutation')
            wire.extend([str(count), *map(str,order)])
            continue
        for key in OPS[tag]:
            value = bounded(entry[key], 0, channels-1 if key=='channel' else 255 if key=='pattern' else count-1)
            wire.append(str(value))
        if tag == 'insert_after':
            count += 1
        elif tag == 'delete':
            count -= 1
        bounded(count, 1, 256)
    return wire


def arguments(command, parameters):
    if command == 'frame_context':
        fields(parameters, ('track',))
        return [bounded(parameters['track'],0,63)]
    if command != 'edit_frames':
        raise ValueError('command')
    fields(parameters, ('track','document_id','expected_order','operations'))
    track = bounded(parameters['track'],0,63)
    identity = hex_value(parameters['document_id'],32)
    rows = parameters['expected_order']
    if type(rows) is not list or not 1 <= len(rows) <= 256:
        raise ValueError('matrix rows')
    channels = None
    for row in rows:
        if type(row) is not list or not 1 <= len(row) <= 28:
            raise ValueError('matrix columns')
        if channels is not None and len(row) != channels:
            raise ValueError('ragged matrix')
        channels = len(row)
        for value in row:
            bounded(value,0,255)
    tokens = operations(parameters['operations'],len(rows),channels)
    body = ' '.join(map(str,[track,identity,len(rows),channels,
        bytes(v for row in rows for v in row).hex(),len(parameters['operations']),*tokens]))
    if len(body) > BODY_LIMIT:
        raise ValueError('body limit')
    return body


def decimal(value, low, high):
    if type(value) is not str or re.fullmatch(r'0|[1-9][0-9]{0,4}',value) is None:
        raise ValueError('decimal')
    return bounded(int(value),low,high)


def positional(command, values):
    if command == 'frame_context':
        if len(values) != 1:
            raise ValueError('arity')
        return dict(track=decimal(values[0],0,63))
    if command != 'edit_frames' or type(values) is not str or len(values)>BODY_LIMIT:
        raise ValueError('body')
    if re.fullmatch(r'[0-9a-fSIMDR]+(?: [0-9a-fSIMDR]+)*',values) is None:
        raise ValueError('framing')
    tokens = values.split(' ')
    if len(tokens)<6:
        raise ValueError('arity')
    track = decimal(tokens[0],0,63)
    identity = hex_value(tokens[1],32)
    count, channels = decimal(tokens[2],1,256), decimal(tokens[3],1,28)
    raw = bytes.fromhex(hex_value(tokens[4],count*channels*2))
    op_count = decimal(tokens[5],1,256)
    entries, offset = [], 6
    reverse = {v:k for k,v in CODES.items()}
    for _ in range(op_count):
        if offset>=len(tokens) or tokens[offset] not in reverse:
            raise ValueError('op code')
        tag = reverse[tokens[offset]]; offset += 1
        entry = dict(op=tag)
        if tag == 'reorder':
            if offset>=len(tokens):
                raise ValueError('permutation arity')
            size = decimal(tokens[offset],1,256); offset += 1
            entry['order'] = [decimal(v,0,255) for v in tokens[offset:offset+size]]
            offset += size
        else:
            for key in OPS[tag]:
                if offset>=len(tokens):
                    raise ValueError('op arity')
                entry[key] = decimal(tokens[offset],0,255); offset += 1
        entries.append(entry)
    if offset != len(tokens):
        raise ValueError('trailing tokens')
    result = dict(track=track,document_id=identity,
        expected_order=[list(raw[i:i+channels]) for i in range(0,len(raw),channels)],operations=entries)
    if arguments(command,result) != values:
        raise ValueError('noncanonical body')
    return result


def state(value, channels):
    fields(value, ('frame_count','order','physical_order','empty_patterns','bookmarks'))
    count = bounded(value['frame_count'],1,256)
    raw = bytes.fromhex(hex_value(value['order'],count*channels*2))
    physical = bytes.fromhex(hex_value(value['physical_order'],256*28*2))
    if raw != bytes(physical[r*28+c] for r in range(count) for c in range(channels)):
        raise ValueError('active/physical mismatch')
    bitmaps = value['empty_patterns']
    if type(bitmaps) is not list or len(bitmaps)!=channels:
        raise ValueError('bitmap dimensions')
    for bitmap in bitmaps:
        hex_value(bitmap,64)
    if type(value['bookmarks']) is not list:
        raise ValueError('bookmark collection')
    for mark in value['bookmarks']:
        fields(mark, ('frame','row','highlight','persist','name_hex'))
        bounded(mark['frame'],0,4294967295); bounded(mark['row'],0,4294967295)
        if type(mark['highlight']) is not list or len(mark['highlight'])!=3:
            raise ValueError('highlight')
        for number in mark['highlight']:
            if type(number) is not int or not -2147483648 <= number <= 2147483647:
                raise ValueError('highlight integer')
        if type(mark['persist']) is not bool:
            raise ValueError('persist')
        name = mark['name_hex']
        if type(name) is not str or len(name)%2 or re.fullmatch(r'[0-9a-f]*',name) is None:
            raise ValueError('bookmark bytes')
    return dict(value,patterns=[list(raw[i:i+channels]) for i in range(0,len(raw),channels)])


def simulate(before, entries, channels):
    """Independent virtual model, including inactive columns and unused tail."""
    physical = bytes.fromhex(before['physical_order'])
    rows = [list(physical[i:i+28]) for i in range(0,len(physical),28)]
    count = before['frame_count']
    marks = copy.deepcopy(before['bookmarks'])
    bitmaps = [bytes.fromhex(v) for v in before['empty_patterns']]
    for entry in entries:
        tag = entry['op']
        if tag == 'set_reference':
            rows[entry['frame']][entry['channel']] = entry['pattern']
        elif tag == 'insert_after':
            at = entry['frame']+1
            new = [0]*28
            for channel in range(channels):
                used = {row[channel] for row in rows[:count]}
                candidate = next((p for p in range(256) if p not in used and
                                  bitmaps[channel][p//8] & (1 << (p%8))),None)
                if candidate is None:
                    raise ValueError('no eligible pattern')
                new[channel] = candidate
            for i in range(count,at,-1):
                rows[i] = rows[i-1][:]
            rows[at] = new
            for mark in marks:
                if mark['frame']>=at:
                    mark['frame'] = bounded(mark['frame']+1,0,4294967295)
            count += 1
        elif tag == 'delete':
            at = entry['frame']
            for i in range(at,count-1):
                rows[i] = rows[i+1][:]
            rows[count-1] = [0]*28
            marks = [m for m in marks if m['frame']!=at]
            for mark in marks:
                if mark['frame']>at:
                    mark['frame'] -= 1
            count -= 1
        else:
            order = list(range(count))
            if tag == 'reorder':
                order = entry['order']
            else:
                order.insert(entry['to'],order.pop(entry['from']))
            rows[:count] = [rows[i][:] for i in order]
            inverse = {old:new for new,old in enumerate(order)}
            for mark in marks:
                if mark['frame']<count:
                    mark['frame'] = inverse[mark['frame']]
    return dict(frame_count=count,order=bytes(v for row in rows[:count] for v in row[:channels]).hex(),
        physical_order=bytes(v for row in rows for v in row).hex(),
        empty_patterns=before['empty_patterns'],bookmarks=marks)


def clean_reply(command, parameters, data):
    arguments(command,parameters)
    common = ('ok','protocol','document_id','track','track_count','channel_count',
              'physical_channel_count','pattern_length')
    fields(data, common + (('state','write_enabled') if command=='frame_context' else ('before','after','changed')))
    if data['ok'] is not True or type(data['protocol']) is not int or data['protocol']!=1:
        raise ValueError('envelope')
    hex_value(data['document_id'],32)
    bounded(data['track_count'],1,64)
    if bounded(data['track'],0,data['track_count']-1)!=parameters['track']:
        raise ValueError('track')
    channels = bounded(data['channel_count'],1,28)
    if bounded(data['physical_channel_count'],28,28)!=28:
        raise ValueError('physical channels')
    bounded(data['pattern_length'],1,256)
    if command=='frame_context':
        if type(data['write_enabled']) is not bool:
            raise ValueError('permission')
        return dict(data,state=state(data['state'],channels))
    if data['document_id']!=parameters['document_id'] or type(data['changed']) is not bool:
        raise ValueError('identity/change')
    before, after = state(data['before'],channels), state(data['after'],channels)
    if before['patterns']!=parameters['expected_order']:
        raise ValueError('before mismatch')
    expected = simulate(data['before'],parameters['operations'],channels)
    if data['after']!=expected or data['changed']!=(data['before']!=expected):
        raise ValueError('transformation mismatch')
    return dict(data,before=before,after=after)


def rejection(data):
    if (type(data) is dict and data.keys()=={'ok','error'} and data['ok'] is False and
        type(data['error']) is str and data['error'] in REJECTIONS):
        return UPDATED if data['error']=='unknown_command' else f"Frame batch rejected: {data['error']}; no changes made."
    return UNKNOWN
