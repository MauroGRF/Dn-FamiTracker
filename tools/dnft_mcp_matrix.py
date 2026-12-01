"""Bounded frame-page arguments, untrusted native reply validation and lossless view.

No transport, catalog lookup, inferred effect aliases, page aggregation or writes.
"""
import re

from dnft_mcp_pitch import decode_reply as unique_json, hex_value

INVALID = ('Invalid frame matrix arguments (local; not sent); use bounded integer indices, '
           'an inclusive range, unique channels and matrix/raw format.')
UPDATED = ('Frame matrix requires an updated tracker; the current executable may predate '
           'this command. No legacy fallback was attempted.')
LIMIT = 32768
CHIPS = {0: '2A03', 1: 'VRC6', 2: 'VRC7', 4: 'FDS', 8: 'MMC5', 16: 'N163', 32: 'S5B'}
# Native chan_id_t identities, not positions in the currently selected channel list.
CHANNEL_NAMES = ('Pulse 1', 'Pulse 2', 'Triangle', 'Noise', 'DPCM',
                 'Pulse 1', 'Pulse 2', 'Saw', 'Pulse 1', 'Pulse 2', 'Voice',
                 *(f'Wave {i}' for i in range(1, 9)), 'Wave',
                 *(f'FM {i}' for i in range(1, 7)), *(f'PSG {i}' for i in range(1, 4)))
SNAPSHOT = ('Read-only page; pages are independently captured, not globally atomic. '
            'document_id is identity, not a revision or write reservation; use edit_context before writes.')
LEGEND = ('Legend: row HEX[DEC]; cell = note instrument volume effects[0..3]; '
          '... note means no note, not silence; --- halt; === release; ^0..^3 echo; '
          'X-# canonical noise; .. empty instrument; && hold; . empty volume; ... empty effect; '
          'hidden[n] marks a nonempty zero-based stored effect slot beyond visible columns; '
          'omitted hidden slots are 00/00 (ID/parameter); '
          '#ID:PP = numeric effect ID/parameter (hex), letters only from native chip legend; '
          '@ followed by 24 lowercase hex = all 12 stored bytes in native order '
          '(note octave instrument volume then four ID/parameter pairs), used whenever '
          'labels would lose bytes, including intentionally retained special-note octaves.')


def decode_reply(raw):
    if (type(raw) is not str or len(raw.encode('ascii')) > LIMIT or
            not raw.endswith('\n') or raw.count('\n') != 1 or '\r' in raw):
        raise ValueError('invalid frame reply framing/size')
    return unique_json(raw)


def integer(value, maximum, minimum=0):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError('invalid integer')
    return value


def arguments(parameters):
    if (type(parameters) is not dict or not {'track', 'frame'} <= parameters.keys() or
            parameters.keys() - {'track', 'frame', 'row_start', 'row_end', 'channels', 'format'}):
        raise ValueError('invalid fields')
    track = integer(parameters['track'], 63)
    frame = integer(parameters['frame'], 255)
    start = integer(parameters.get('row_start', 0), 255)
    end = parameters.get('row_end')
    end = 256 if end is None else integer(end, 255)
    if start > end:
        raise ValueError('reversed range')
    channels = parameters.get('channels')
    mask = 0
    if channels is not None:
        if type(channels) is not list or not 1 <= len(channels) <= 28:
            raise ValueError('invalid channels')
        for channel in channels:
            bit = 1 << integer(channel, 27)
            if mask & bit:
                raise ValueError('duplicate channel')
            mask |= bit
    view = parameters.get('format', 'matrix')
    if type(view) is not str or view not in ('matrix', 'raw'):
        raise ValueError('invalid format')
    return [track, frame, start, end, f'{mask:07x}']


def positional(values):
    if len(values) != 5:
        raise ValueError('invalid arity')
    if any(re.fullmatch(r'0|[1-9][0-9]{0,2}', v) is None for v in values[:4]):
        raise ValueError('invalid decimal')
    track, frame, start, end = map(int, values[:4])
    hex_value(values[4], 7)
    mask = int(values[4], 16)
    parameters = dict(track=track, frame=frame, row_start=start,
                      row_end=None if end == 256 else end,
                      channels=None if mask == 0 else [c for c in range(28) if mask & (1 << c)])
    arguments(parameters)
    return parameters


def fields(value, expected):
    if type(value) is not dict or value.keys() != set(expected.split()):
        raise ValueError('invalid reply fields')


def clean_reply(parameters, data):
    """Validate requested/resolved identity, row-aligned page and every stored byte.

    The native legend is authoritative for letters. We validate structure, usage,
    chip membership and uniqueness, not a second modeled native effect resolver.
    """
    track, frame, start, end, mask_text = arguments(parameters)
    fields(data, 'ok protocol document_id track frame track_count frame_count channel_count '
           'pattern_length requested_start requested_end row_start row_end next_row channels '
           'encoding data effect_legend')
    if data['ok'] is not True or integer(data['protocol'], 1) != 1:
        raise ValueError('invalid envelope')
    hex_value(data['document_id'], 32)
    for key, maximum in [('track_count', 64), ('frame_count', 256),
                         ('channel_count', 28), ('pattern_length', 256)]:
        integer(data[key], maximum, 1)
    integer(data['track'], data['track_count']-1)
    integer(data['frame'], data['frame_count']-1)
    last = data['pattern_length']-1
    end = last if end == 256 else end
    if start > end or end > last:
        raise ValueError('invalid resolved range')
    expected = dict(track=track, frame=frame, requested_start=start, requested_end=end, row_start=start)
    for key, value in expected.items():
        if integer(data[key], 255) != value:
            raise ValueError('address/range mismatch')
    mask = int(mask_text, 16)
    if mask >> data['channel_count']:
        raise ValueError('nonexistent requested channel')
    selected = [c for c in range(data['channel_count']) if not mask or mask & (1 << c)]
    channels = data['channels']
    if type(channels) is not list or len(channels) != len(selected):
        raise ValueError('invalid channel count')
    for c, index in zip(channels, selected):
        fields(c, 'channel id chip pattern effect_columns')
        if integer(c['channel'], 27) != index:
            raise ValueError('channel order/mask mismatch')
        integer(c['id'], 28)  # chan_id_t includes MMC5 Voice, unlike MAX_CHANNELS.
        if type(c['chip']) is not int or c['chip'] not in CHIPS:
            raise ValueError('invalid chip')
        integer(c['pattern'], 255)
        integer(c['effect_columns'], 4, 1)
    returned_end = start + min(end-start+1, 512//len(channels))-1
    if integer(data['row_end'], last) != returned_end:
        raise ValueError('page size mismatch')
    next_row = returned_end+1 if returned_end < end else None
    if data['next_row'] is not None:
        integer(data['next_row'], last)
    if data['next_row'] != next_row:
        raise ValueError('invalid continuation')
    if data['encoding'] != 'cell12hex-row-major':
        raise ValueError('invalid encoding')
    count = (returned_end-start+1)*len(channels)
    raw = bytes.fromhex(hex_value(data['data'], count*24))
    used = {c['chip']: set() for c in channels}
    for i in range(count):
        used[channels[i % len(channels)]['chip']].update(raw[i*12+4:i*12+12:2])
    legend = data['effect_legend']
    if type(legend) is not list or len(legend) > 7:
        raise ValueError('invalid effect legend')
    previous_chip = -1
    for group in legend:
        fields(group, 'chip effects')
        chip = group['chip']
        if type(chip) is not int or chip not in used or chip <= previous_chip:
            raise ValueError('invalid legend chip/order')
        previous_chip = chip
        entries = group['effects']
        if type(entries) is not list or not 1 <= len(entries) <= 44:
            raise ValueError('invalid effects')
        previous_id, letters = 0, set()
        for entry in entries:
            fields(entry, 'id letter')
            eid = integer(entry['id'], 44, 1)
            letter = entry['letter']
            if (eid <= previous_id or eid not in used[chip] or type(letter) is not str or
                    re.fullmatch('[0-9A-Z=]', letter) is None or letter in letters):
                raise ValueError('invalid legend entry')
            letters.add(letter)
            previous_id = eid
    return data


def render_cell(raw, channel, letters):
    note, octave, instrument, volume = raw[:4]
    lossy = (instrument > 64 and instrument != 255) or volume > 16
    if note == 0:
        label = '...'
        lossy |= octave != 0
    elif note in (13, 14):
        label = '===' if note == 13 else '---'
        lossy |= octave != 0
    elif note == 15:
        label = f'^{octave}'
        lossy |= octave > 3
    elif 1 <= note <= 12 and octave <= 7:
        pitch = octave*12+note-1
        if channel['id'] == 3:
            label = f'{pitch & 15:X}-#'
            lossy |= not 16 <= pitch <= 31
        else:
            label = ('C-', 'C#', 'D-', 'D#', 'E-', 'F-', 'F#', 'G-', 'G#', 'A-', 'A#', 'B-')[note-1]+str(octave)
    else:
        label, lossy = '?', True
    inst = '..' if instrument == 64 else '&&' if instrument == 255 else f'{instrument:02X}'
    vol = '.' if volume == 16 else f'{volume:X}'
    effects = []
    for slot in range(4):
        eid, param = raw[4+2*slot:6+2*slot]
        if eid == 0 and param == 0:
            effect = '...'
        else:
            letter = letters.get((channel['chip'], eid))
            effect = f'{letter}{param:02X}' if letter else f'#{eid:02X}:{param:02X}'
        lossy |= (eid == 0 and param != 0) or eid >= 45
        if slot < channel['effect_columns']:
            effects.append(effect)
        elif eid != 0 or param != 0:
            effects.append(f'hidden[{slot}]={effect}')
    if lossy:
        # Escape replaces note/instrument/volume; effects remain explicit so even
        # hidden NONE+parameter slots are visible, without normalizing any byte.
        return ' '.join(['@'+raw.hex(), *effects])
    return ' '.join([label, inst, vol, *effects])


def result(parameters, data):
    data = clean_reply(parameters, data)
    shared = {k: v for k, v in data.items() if k not in ('encoding', 'data')}
    shared['snapshot'] = SNAPSHOT
    if parameters.get('format', 'matrix') == 'raw':
        return dict(shared, encoding=data['encoding'], data=data['data'])
    channels = data['channels']
    letters = {(g['chip'], e['id']): e['letter'] for g in data['effect_legend'] for e in g['effects']}
    header = ['row HEX[DEC]'] + [f"ch{c['channel']} {CHIPS[c['chip']]}/{CHANNEL_NAMES[c['id']]} "
              f"id={c['id']} pattern={c['pattern']:02X}" for c in channels]
    lines = [LEGEND, ' | '.join(header)]
    raw = bytes.fromhex(data['data'])
    offset = 0
    for row in range(data['row_start'], data['row_end']+1):
        cells = []
        for channel in channels:
            cells.append(render_cell(raw[offset:offset+12], channel, letters))
            offset += 12
        lines.append(' | '.join([f'{row:02X}[{row}]', *cells]))
    return dict(shared, matrix='\n'.join(lines))
