"""Strict scalar frame-reference boundary; no transport, notes, retries or copies."""
import re
from dnft_mcp_pitch import hex_value

FIELDS = dict(track=63, frame=255, channel=27, document_id=None, expected_pattern=255, pattern=255)
INVALID = ('Invalid frame pattern arguments (local; not sent); use the explicit bounded '
           'frame/channel, lowercase identity and expected/target patterns.')
UNKNOWN = ('Frame pattern assignment outcome unknown. Re-read the frame reference and '
           'inspect native history; do not retry automatically.')
REJECTIONS = frozenset(('unauthorized', 'malformed', 'too_large', 'unknown_command', 'busy',
    'not_loaded', 'write_disabled', 'identity_failed', 'out_of_range', 'conflict',
    'allocation_failed', 'snapshot_failed'))


def arguments(command, parameters):
    if command != 'set_frame_pattern' or type(parameters) is not dict or parameters.keys() != FIELDS.keys():
        raise ValueError('invalid fields')
    for key, maximum in FIELDS.items():
        value = parameters[key]
        if maximum is None:
            hex_value(value, 32)
        elif type(value) is not int or not 0 <= value <= maximum:
            raise ValueError('invalid integer')
    return [parameters[key] for key in FIELDS]


def positional(command, values):
    if len(values) != len(FIELDS):
        raise ValueError('invalid arity')
    parameters = {}
    for key, value in zip(FIELDS, values):
        if key != 'document_id':
            if re.fullmatch(r'0|[1-9][0-9]{0,4}', value) is None:
                raise ValueError('invalid decimal')
            value = int(value)
        parameters[key] = value
    arguments(command, parameters)
    return parameters


def clean_reply(command, parameters, data):
    arguments(command, parameters)
    if type(data) is not dict or data.keys() != {'ok','protocol','document_id','track','frame','channel','changed','before','after'}:
        raise ValueError('invalid reply fields')
    if data['ok'] is not True or type(data['protocol']) is not int or data['protocol'] != 1:
        raise ValueError('invalid envelope')
    if hex_value(data['document_id'], 32) != parameters['document_id']:
        raise ValueError('identity mismatch')
    for key in ('track','frame','channel'):
        if type(data[key]) is not int or data[key] != parameters[key]:
            raise ValueError('address mismatch')
    for key, expected in (('before',parameters['expected_pattern']),('after',parameters['pattern'])):
        if type(data[key]) is not int or data[key] != expected:
            raise ValueError('reference mismatch')
    if type(data['changed']) is not bool or data['changed'] != (data['before'] != data['after']):
        raise ValueError('changed mismatch')
    return dict(data)


def rejection(data):
    code = data.get('error')
    if (data.keys() == {'ok','error'} and data.get('ok') is False and
            type(code) is str and code in REJECTIONS):
        if code == 'unknown_command':
            return 'Frame pattern assignment requires an updated tracker; no changes made.'
        return f'Frame pattern assignment rejected: {code}; no changes made.'
    return UNKNOWN
