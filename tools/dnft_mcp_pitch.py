"""Strict, noncoercing pitch boundary; raw cell bytes are opaque write inputs."""
import json
import re

TOOL_OPERATIONS = {'dnft_edit_context': 'edit_context', 'dnft_set_pitch': 'set_pitch'}
ADDRESS = {'track': 63, 'channel': 27, 'pattern': 255, 'row': 255}
INVALID = 'Invalid pitch arguments (local; not sent); use the explicit bounded address, lowercase hex identity/cell and note/octave.'
UNKNOWN = 'Pitch edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.'
REJECTIONS = frozenset(('unauthorized', 'malformed', 'too_large', 'unknown_command', 'busy',
    'not_loaded', 'write_disabled', 'identity_failed', 'out_of_range', 'conflict',
    'inapplicable', 'allocation_failed', 'snapshot_failed'))


def decode_reply(raw):
    def unique_pairs(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise ValueError('duplicate reply field')
            data[key] = value
        return data
    return json.loads(raw, object_pairs_hook=unique_pairs)


def hex_value(value, length):
    if type(value) is not str or re.fullmatch('[0-9a-f]{%d}' % length, value) is None:
        raise ValueError('invalid hex')
    return value


def arguments(command, parameters):
    if command not in TOOL_OPERATIONS.values() or type(parameters) is not dict:
        raise ValueError('invalid operation')
    fields = dict(ADDRESS)
    if command == 'set_pitch':
        fields.update(document_id=None, expected_cell=None, note=12, octave=7)
    if parameters.keys() != fields.keys():
        raise ValueError('invalid fields')
    for key, maximum in fields.items():
        value = parameters[key]
        if maximum is None:
            hex_value(value, 32 if key == 'document_id' else 24)
        elif type(value) is not int or not (1 if key == 'note' else 0) <= value <= maximum:
            raise ValueError('invalid integer')
    return [parameters[key] for key in fields]


def positional(command, values):
    fields = list(ADDRESS)
    if command == 'set_pitch':
        fields += ['document_id', 'expected_cell', 'note', 'octave']
    if len(values) != len(fields):
        raise ValueError('invalid arity')
    parameters = {}
    for key, value in zip(fields, values):
        if key not in ('document_id', 'expected_cell'):
            if re.fullmatch(r'0|[1-9][0-9]{0,4}', value) is None:
                raise ValueError('invalid decimal')
            value = int(value)
        parameters[key] = value
    arguments(command, parameters)
    return parameters


def cell(raw):
    data = bytes.fromhex(hex_value(raw, 24))
    return dict(raw=raw, note=data[0], octave=data[1], instrument=data[2], volume=data[3],
                effects=[dict(id=data[i], param=data[i+1]) for i in range(4, 12, 2)])


def clean_reply(command, parameters, data):
    arguments(command, parameters)
    if data.get('ok') is not True or type(data.get('protocol')) is not int or data['protocol'] != 1:
        raise ValueError('invalid envelope')
    identity = hex_value(data.get('document_id'), 32)
    clean = dict(ok=True, protocol=1, document_id=identity)
    for key in ADDRESS:
        if type(data.get(key)) is not int or data[key] != parameters[key]:
            raise ValueError('address mismatch')
        clean[key] = data[key]
    if command == 'edit_context':
        if type(data.get('write_enabled')) is not bool:
            raise ValueError('invalid capability')
        raw = hex_value(data.get('cell'), 24)
        frames = data.get('frames')
        if (type(frames) is not list or len(frames) > 256 or
            any(type(f) is not int or not 0 <= f <= 255 for f in frames) or
            any(a >= b for a, b in zip(frames, frames[1:]))):
            raise ValueError('invalid references')
        return dict(clean, write_enabled=data['write_enabled'], expected_cell=raw,
                    cell=cell(raw), frames=frames)
    before = hex_value(data.get('before'), 24)
    after = hex_value(data.get('after'), 24)
    expected_after = bytes([parameters['note'], parameters['octave']]).hex() + before[4:]
    if (identity != parameters['document_id'] or before != parameters['expected_cell'] or
        after != expected_after or type(data.get('changed')) is not bool or
        data['changed'] != (before != after)):
        raise ValueError('result mismatch')
    return dict(clean, changed=data['changed'], before=cell(before), after=cell(after))


def rejection(data):
    """Only a well-formed known native error proves rejection, never raw diagnostics."""
    code = data.get('error')
    if (data.keys() == {'ok', 'error'} and data.get('ok') is False and
        type(code) is str and code in REJECTIONS):
        return f'Pitch edit rejected: {code}; no changes made.'
    return UNKNOWN
