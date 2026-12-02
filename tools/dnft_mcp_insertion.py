"""Strict insertion boundary: explicit context, fresh references, no retry/fallback."""
import re
from dnft_mcp_pitch import hex_value
from dnft_mcp_frame import REJECTIONS as FRAME_REJECTIONS

FIELDS=('track','frame','document_id','expected_frame_count','expected_patterns')
INVALID='Invalid frame insertion arguments (local; not sent); use explicit bounded anchor/count, lowercase identity and the complete pattern vector.'
UNKNOWN='Frame insertion outcome unknown. Re-read the frame order and inspect native history; do not retry automatically.'
REJECTIONS=FRAME_REJECTIONS|{'frame_limit','no_free_pattern'}


def arguments(command, parameters):
    if command != 'insert_frame' or type(parameters) is not dict or set(parameters) != set(FIELDS):
        raise ValueError('invalid fields')
    for key,lo,hi in (('track',0,63),('frame',0,255),('expected_frame_count',1,256)):
        value=parameters[key]
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError('invalid integer')
    hex_value(parameters['document_id'],32)
    patterns=parameters['expected_patterns']
    if type(patterns) is not list or not 1 <= len(patterns) <= 28:
        raise ValueError('invalid vector')
    if any(type(value) is not int or not 0 <= value <= 255 for value in patterns):
        raise ValueError('invalid pattern')
    return [parameters['track'],parameters['frame'],parameters['document_id'],
            parameters['expected_frame_count'],''.join(f'{value:02x}' for value in patterns)]


def positional(command, values):
    if len(values) != len(FIELDS):
        raise ValueError('invalid arity')
    result=dict(zip(FIELDS,values))
    for key in ('track','frame','expected_frame_count'):
        if re.fullmatch(r'0|[1-9][0-9]{0,4}',result[key]) is None:
            raise ValueError('invalid decimal')
        result[key]=int(result[key])
    raw=result['expected_patterns']
    if not 2 <= len(raw) <= 56 or len(raw)%2:
        raise ValueError('invalid vector length')
    hex_value(raw,len(raw))
    result['expected_patterns']=[int(raw[i:i+2],16) for i in range(0,len(raw),2)]
    arguments(command,result)
    return result


def clean_reply(command, parameters, data):
    arguments(command,parameters)
    if type(data) is not dict or set(data) != {'ok','protocol','document_id','track','after_frame',
            'frame','changed','frame_count_before','frame_count_after','patterns'}:
        raise ValueError('invalid reply fields')
    if data['ok'] is not True or type(data['protocol']) is not int or data['protocol'] != 1 or data['changed'] is not True:
        raise ValueError('invalid envelope')
    if hex_value(data['document_id'],32) != parameters['document_id']:
        raise ValueError('identity mismatch')
    for key,expected in (('track',parameters['track']),('after_frame',parameters['frame']),
            ('frame',parameters['frame']+1),('frame_count_before',parameters['expected_frame_count']),
            ('frame_count_after',parameters['expected_frame_count']+1)):
        if type(data[key]) is not int or data[key] != expected:
            raise ValueError('address/count mismatch')
    if not data['after_frame'] < data['frame_count_before'] or data['frame'] > 255 or data['frame_count_after'] > 256:
        raise ValueError('impossible insertion')
    patterns=data['patterns']
    if type(patterns) is not list or len(patterns) != len(parameters['expected_patterns']):
        raise ValueError('invalid result vector')
    for pattern,anchor in zip(patterns,parameters['expected_patterns']):
        if type(pattern) is not int or not 0 <= pattern <= 255 or pattern == anchor:
            raise ValueError('invalid fresh reference')
    return dict(data)


def rejection(data):
    code=data.get('error')
    if data.keys()=={'ok','error'} and data.get('ok') is False and type(code) is str and code in REJECTIONS:
        if code=='unknown_command':
            return 'Frame insertion requires an updated tracker; no changes made.'
        return f'Frame insertion rejected: {code}; no changes made.'
    return UNKNOWN
