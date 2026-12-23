"""Strict full-cell boundary; legacy pitch validation remains independent."""
import dnft_mcp_pitch as pitch

# Source/FamiTrackerTypes.h effect_t: EF_NONE=0, 45 entries before EF_COUNT.
# Keep this count/schema in sync; the public SDK test pins it to the native enum.
EF_COUNT = 45
# Noise value v is stored as pitched MIDI 16+v (Source/LocalAgentEdit.h ValidateCell,
# Source/FamiTrackerTypes.h MIDI_NOTE): octave=(16+v)//12, note=(16+v)%12+1.
NOISE_TABLE = ' '.join(f'{v:X}-#={(16 + v) % 12 + 1}/{(16 + v) // 12}' for v in range(16))
CELL_GUIDE = (
    'Noise: write changes.noise 0..15, the value dnft_frame_matrix shows as 0-#..F-#; do not combine it '
    'with note. The tracker rejects it as inapplicable on any other channel. Tracker builds without this '
    'field reject it out_of_range; there, write the same value as note/octave exactly from this table: '
    + NOISE_TABLE + '. '
    'Any other pitched note/octave on Noise is rejected out_of_range; volume 0..15 works normally. '
    'Triangle volume: 0 silences; 1..15 all play at the same full level (no volume steps); '
    'Triangle notes are ordinary pitched notes.')
CHANNEL_GUIDE = (
    'Channel guide for writing cells. Identify a channel by its id/chip from dnft_frame_matrix or '
    'dnft_track_context before writing; 2A03 ids are 0 Pulse 1, 1 Pulse 2, 2 Triangle, 3 Noise, 4 DPCM. '
    'Pulse: pitched notes; volume 0..15 is real loudness; duty comes from the instrument or the V effect. '
    + CELL_GUIDE + ' dnft_set_pitch rejects Noise (inapplicable); use dnft_set_cell(s) with changes.noise. '
    "DPCM: note plus instrument select a sample through the instrument's DPCM key map "
    '(dnft_dpcm_map), not a pitch. Effects and instruments must suit the channel; the tracker rejects '
    'incompatible ones as inapplicable, the same rule as the editor.')
INVALID = 'Invalid cell arguments (local; not sent); use the explicit address, identity, expected_cell and nonempty strict changes.'
UNKNOWN = 'Cell edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.'


def integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('invalid integer')
    return value


def members(value, allowed, required=(), nonempty=True):
    if (type(value) is not dict or not value.keys() <= set(allowed) or
        not set(required) <= value.keys() or (nonempty and not value)):
        raise ValueError('invalid fields')


def noise_pair(value):
    """Native note/octave stored for a noise value 0..15."""
    return (16 + value) % 12 + 1, (16 + value) // 12


def validate_patch(mask, patch):
    """Validate touched channel-independent fields only, never omitted bytes."""
    if not mask or bool(mask & 1) != bool(mask & 2):
        raise ValueError('invalid mask')
    if any(value and not mask & (1 << i) for i, value in enumerate(patch)):
        raise ValueError('unselected patch byte')
    if mask & 3:
        note, octave = patch[:2]
        integer(note, 31)  # 16..31 carry a noise value for the native channel check.
        integer(octave, 7)
        if (note > 15 and octave != 0) or (note in (0, 13, 14) and octave != 0) or (note == 15 and octave > 3):
            raise ValueError('noncanonical note')
    if mask & 4:
        integer(patch[2], 64)
    if mask & 8:
        integer(patch[3], 16)
    for i in range(4, 12, 2):
        if mask & (1 << i):
            integer(patch[i], EF_COUNT - 1)


def arguments(command, parameters):
    if command != 'set_cell':
        raise ValueError('invalid operation')
    fields = (*pitch.ADDRESS, 'document_id', 'expected_cell', 'changes')
    members(parameters, fields, fields)
    address = {key: parameters[key] for key in pitch.ADDRESS}
    pitch.arguments('edit_context', address)
    identity = pitch.hex_value(parameters['document_id'], 32)
    before = pitch.hex_value(parameters['expected_cell'], 24)
    changes = parameters['changes']
    members(changes, ('note', 'noise', 'instrument', 'volume', 'effects'))
    if 'note' in changes and 'noise' in changes:
        raise ValueError('ambiguous note')
    patch = bytearray(12)
    mask = 0
    if 'note' in changes:
        pair = changes['note']
        members(pair, ('note', 'octave'), ('note', 'octave'))
        patch[0] = integer(pair['note'], 15)
        patch[1] = integer(pair['octave'], 7)
        mask |= 3
    if 'noise' in changes:
        patch[0] = 16 + integer(changes['noise'], 15)
        mask |= 3
    for field, index, maximum in [('instrument', 2, 64), ('volume', 3, 16)]:
        if field in changes:
            patch[index] = integer(changes[field], maximum)
            mask |= 1 << index
    if 'effects' in changes:
        effects = changes['effects']
        if type(effects) is not list or not 1 <= len(effects) <= 4:
            raise ValueError('invalid effects')
        seen = set()
        for effect in effects:
            members(effect, ('slot', 'id', 'param'), ('slot',))
            if not ('id' in effect or 'param' in effect):
                raise ValueError('empty effect')
            slot = integer(effect['slot'], 3)
            if slot in seen:
                raise ValueError('duplicate slot')
            seen.add(slot)
            for field, offset, maximum in [('id', 0, EF_COUNT - 1), ('param', 1, 255)]:
                if field in effect:
                    index = 4 + 2 * slot + offset
                    patch[index] = integer(effect[field], maximum)
                    mask |= 1 << index
    validate_patch(mask, patch)
    return [*address.values(), identity, before, f'{mask:03x}', patch.hex()]


def positional(command, values):
    if command != 'set_cell' or len(values) != 8:
        raise ValueError('invalid arity')
    parameters = pitch.positional('edit_context', values[:4])
    identity, before, mask, patch = values[4:]
    pitch.hex_value(identity, 32)
    pitch.hex_value(before, 24)
    pitch.hex_value(mask, 3)
    pitch.hex_value(patch, 24)
    validate_patch(int(mask, 16), bytes.fromhex(patch))
    return dict(parameters, document_id=identity, expected_cell=before, mask=mask, patch=patch)


def clean_reply(command, parameters, data):
    # Reuse the public read boundary for strict envelope/address types. No read is sent.
    checked = pitch.clean_reply('edit_context', {k: parameters[k] for k in pitch.ADDRESS},
        dict(data, cell=data.get('before'), write_enabled=True, frames=[]))
    before = pitch.hex_value(data.get('before'), 24)
    after = pitch.hex_value(data.get('after'), 24)
    # Recompute the full merge independently of the returned before/after.
    expected = bytearray.fromhex(parameters['expected_cell'])
    mask, patch = int(parameters['mask'], 16), bytes.fromhex(parameters['patch'])
    for i, value in enumerate(patch):
        if mask & (1 << i):
            expected[i] = value
    if mask & 3 and patch[0] > 15:
        expected[0], expected[1] = noise_pair(patch[0] - 16)
    if (checked['document_id'] != parameters['document_id'] or before != parameters['expected_cell'] or
        after != expected.hex() or type(data.get('changed')) is not bool or data['changed'] != (before != after)):
        raise ValueError('result mismatch')
    return {k: checked[k] for k in ('ok', 'protocol', 'document_id', *pitch.ADDRESS)} | dict(
        changed=data['changed'], before=pitch.cell(before), after=pitch.cell(after))


def rejection(data):
    message = pitch.rejection(data)
    return UNKNOWN if message == pitch.UNKNOWN else message.replace('Pitch edit', 'Cell edit', 1)
