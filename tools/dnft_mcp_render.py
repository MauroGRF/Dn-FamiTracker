"""Strict agent WAV render boundary: explicit request, fixed media folder, no retries.

render_wav TRACK loops|seconds AMOUNT DOCUMENT_ID JOB starts an asynchronous
native render of master.wav plus one "NN - Channel.wav" per channel into
<media root>/<job>/wav/; render_status polls it. The native side picks the
folder from the launcher; requests never carry a path.
"""
import re
from dnft_mcp_pitch import hex_value

FIELDS = ('track', 'mode', 'amount', 'document_id', 'job')
LIMITS = {'loops': 16, 'seconds': 600}
JOB = re.compile(r'[a-z0-9][a-z0-9-]{0,47}')
FILE = re.compile(r'(\d{2}) - ([\x20-\x7e]{1,32})\.wav')
STATES = ('idle', 'rendering', 'done', 'failed')
INVALID = ('Invalid WAV render arguments (local; not sent); use an explicit track 0..63, '
           'mode loops (1..16) or seconds (1..600), lowercase document_id and a job id '
           'of 1..48 a-z, 0-9 or "-" characters.')
UNKNOWN = 'WAV render outcome unknown. Poll dnft_render_status before starting again.'
UPDATED = 'WAV render requires an updated tracker build; nothing rendered.'
REJECTIONS = frozenset(('unauthorized', 'malformed', 'too_large', 'unknown_command', 'busy', 'not_loaded',
                        'media_unavailable', 'identity_failed', 'out_of_range', 'conflict', 'snapshot_failed',
                        'io_failed', 'allocation_failed'))
HINTS = {
    'busy': 'the tracker is playing, a dialog is open or a render is already running',
    'media_unavailable': 'start the tracker with tools/launch_dnft_mcp.py so it knows the media folder',
    'conflict': 'document_id no longer matches the open module; re-read it',
    'io_failed': 'the job folder or a WAV file could not be created',
}
ERRORS = frozenset(('io_failed', 'cancelled'))


def arguments(command, parameters):
    if type(parameters) is not dict:
        raise ValueError('invalid fields')
    if command == 'render_status':
        if parameters:
            raise ValueError('render_status takes no arguments')
        return []
    if command != 'render_wav' or set(parameters) != set(FIELDS):
        raise ValueError('invalid fields')
    track, mode, amount = parameters['track'], parameters['mode'], parameters['amount']
    if type(track) is not int or not 0 <= track <= 63:
        raise ValueError('invalid track')
    if type(mode) is not str or mode not in LIMITS:
        raise ValueError('invalid mode')
    if type(amount) is not int or not 1 <= amount <= LIMITS[mode]:
        raise ValueError('invalid amount')
    hex_value(parameters['document_id'], 32)
    job = parameters['job']
    if type(job) is not str or JOB.fullmatch(job) is None:
        raise ValueError('invalid job')
    return [track, mode, amount, parameters['document_id'], job]


def positional(command, values):
    if command == 'render_status':
        if values:
            raise ValueError('render_status takes no arguments')
        return {}
    if len(values) != len(FIELDS):
        raise ValueError('invalid arity')
    parameters = dict(zip(FIELDS, values))
    for key in ('track', 'amount'):
        if re.fullmatch(r'0|[1-9][0-9]{0,4}', parameters[key]) is None:
            raise ValueError('invalid decimal')
        parameters[key] = int(parameters[key])
    arguments(command, parameters)
    return parameters


def _files(files, count):
    if type(files) is not list or len(files) != count or not 2 <= count <= 29 or files[0] != 'master.wav':
        raise ValueError('invalid file list')
    for index, name in enumerate(files[1:]):
        match = FILE.fullmatch(name) if type(name) is str else None
        if match is None or int(match.group(1)) != index:
            raise ValueError('invalid file name')


def clean_reply(command, parameters, data):
    arguments(command, parameters)
    if type(data) is not dict or data.get('ok') is not True or type(data.get('protocol')) is not int \
            or data['protocol'] != 1:
        raise ValueError('invalid envelope')
    if command == 'render_wav':
        if set(data) != {'ok', 'protocol', 'job', 'state', 'track', 'mode', 'amount', 'file_count', 'files'}:
            raise ValueError('invalid reply fields')
        if (data['job'] != parameters['job'] or data['state'] != 'rendering' or data['mode'] != parameters['mode']
                or type(data['track']) is not int or data['track'] != parameters['track']
                or type(data['amount']) is not int or data['amount'] != parameters['amount']
                or type(data['file_count']) is not int):
            raise ValueError('request mismatch')
        _files(data['files'], data['file_count'])
        return dict(data)
    if set(data) != {'ok', 'protocol', 'state', 'job', 'file_index', 'file_count', 'current', 'error'}:
        raise ValueError('invalid reply fields')
    state, job, index, count = data['state'], data['job'], data['file_index'], data['file_count']
    current, code = data['current'], data['error']
    if state not in STATES or type(index) is not int or type(count) is not int or not 0 <= index <= count <= 29:
        raise ValueError('invalid progress')
    if state == 'idle':
        if (job, index, count, current, code) != (None, 0, 0, None, None):
            raise ValueError('invalid idle state')
        return dict(data)
    if type(job) is not str or JOB.fullmatch(job) is None or count < 2:
        raise ValueError('invalid job')
    if current is not None and (type(current) is not str or (current != 'master.wav' and FILE.fullmatch(current) is None)):
        raise ValueError('invalid current file')
    if state == 'rendering' and (index >= count or current is None or code is not None):
        raise ValueError('invalid rendering state')
    if state == 'done' and (index != count or current is not None or code is not None):
        raise ValueError('invalid done state')
    if state == 'failed' and (index >= count or current is None or code not in ERRORS):
        raise ValueError('invalid failed state')
    return dict(data)


def rejection(data):
    code = data.get('error') if type(data) is dict else None
    if type(data) is dict and data.keys() == {'ok', 'error'} and data['ok'] is False and code in REJECTIONS:
        if code == 'unknown_command':
            return UPDATED
        hint = HINTS.get(code)
        return f'WAV render rejected: {code}; nothing rendered.' + (f' Hint: {hint}.' if hint else '')
    return UNKNOWN
