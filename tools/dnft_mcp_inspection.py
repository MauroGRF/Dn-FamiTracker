"""Bounded public inspection grammar and allowlist-only native reply validation.

No transport or configuration here: both public entry points reuse this grammar.
Raw native bytes and unsigned sequence metadata are deliberately not interpreted.
"""

# Positional order is the production LocalAgentInspection::Parse wire order.
OPERATIONS = {
    'context': (('track', 63), ('channel_start', 27)),
    'order': (('track', 63), ('channel', 27), ('frame_start', 255)),
    'notes': (('track', 63), ('channel', 27), ('pattern', 255), ('row_start', 255)),
    'instruments': (('slot_start', 63),),
    'macro': (('slot', 63), ('sequence_type', 4), ('item_start', 251)),
    'dpcm': (('slot', 63), ('key_start', 95)),
    'patch': (('slot', 63),),
    'wave': (('slot', 63), ('wave_index', 63), ('item_start', 239)),
    'modulation': (('slot', 63), ('item_start', 31)),
}
TOOL_OPERATIONS = dict(zip((
    'dnft_track_context', 'dnft_frame_order', 'dnft_pattern_rows', 'dnft_instruments',
    'dnft_macro', 'dnft_dpcm_map', 'dnft_vrc7_patch', 'dnft_wave', 'dnft_fds_modulation',
), OPERATIONS))
UINT = 4294967295


def require(condition):
    if not condition:
        raise ValueError('Invalid inspection data')


def integer(value, low=0, high=UINT):
    require(type(value) is int and low <= value <= high)
    return value


def arguments(operation, values):
    fields = OPERATIONS[operation]
    require(isinstance(values, dict) and set(values) == {key for key, _ in fields})
    return [integer(values[key], 0, maximum) for key, maximum in fields]


class Object:
    """Copy only explicitly read, validated fields; never pass native objects through."""
    def __init__(self, data):
        require(isinstance(data, dict))
        self.data, self.clean = data, {}

    def number(self, key, low=0, high=UINT):
        value = integer(self.data.get(key), low, high)
        self.clean[key] = value
        return value

    def boolean(self, key):
        value = self.data.get(key)
        require(type(value) is bool)
        self.clean[key] = value
        return value

    def identity(self, key, expected):
        require(self.number(key) == expected)

    def array(self, key, size, read):
        values = self.data.get(key)
        require(isinstance(values, list) and len(values) == size)
        self.clean[key] = [read(value, i) for i, value in enumerate(values)]

    def page(self, start, count, size):
        self.identity('start', start)
        require(start < count or start == count == 0)
        end = min(start + size, count)
        expected = end if end < count else None
        value = self.data.get('next', False)
        require(value is None if expected is None else type(value) is int and value == expected)
        self.clean['next'] = expected
        return end - start


def clean_reply(operation, args, data):
    """Validate operation identity, exact page progression, and all nested shapes."""
    values = arguments(operation, args)
    obj = Object(data)
    require(obj.boolean('ok'))
    obj.identity('protocol', 1)
    start = values[-1]
    if operation in ('context', 'order', 'notes'):
        obj.identity('track', args['track'])
        if operation != 'context':
            obj.identity('channel', args['channel'])
        if operation == 'context':
            tracks = obj.number('track_count', 1, 64)
            count = obj.number('channel_count', 1, 28)
            require(args['track'] < tracks)
            obj.number('pattern_length', 1, 256)
            obj.number('frame_count', 1, 256)
            obj.number('tempo', 0, 255)
            obj.number('speed', 0, 255)
            obj.boolean('groove')
            def channel(value, i):
                child = Object(value)
                child.identity('channel', start + i)
                child.number('id', 0, 255)
                child.number('chip', 0, 255)
                child.number('effect_columns', 1, 4)
                return child.clean
            obj.array('channels', obj.page(start, count, 4), channel)
        elif operation == 'order':
            count = obj.number('frame_count', 1, 256)
            obj.array('patterns', obj.page(start, count, 16), lambda v, i: integer(v, 0, 255))
        else:
            obj.identity('pattern', args['pattern'])
            count = obj.number('pattern_length', 1, 256)
            def effect(value, i):
                child = Object(value)
                child.number('id', 0, 255)
                child.number('param', 0, 255)
                letter = child.data.get('letter', False)
                require(letter is None or isinstance(letter, str) and len(letter) == 1 and 32 <= ord(letter) < 127)
                child.clean['letter'] = letter
                return child.clean
            def row(value, i):
                child = Object(value)
                child.identity('row', start + i)
                for field in ('note', 'octave', 'instrument', 'volume'):
                    child.number(field, 0, 255)
                child.array('effects', 4, effect)
                return child.clean
            obj.array('rows', obj.page(start, count, 4), row)
    elif operation == 'instruments':
        obj.identity('start', start)
        entries = data.get('instruments')
        require(isinstance(entries, list) and len(entries) <= 1)
        end = 64
        if entries:
            child = Object(entries[0])
            slot = child.number('slot', start, 63)
            child.number('type', 1, 6)
            name = child.data.get('name')
            require(isinstance(name, str))
            # Native CP_ACP decoding produces at most 127 UTF-16 code units.
            require(len(name.encode('utf-16-le')) <= 254)
            child.clean['name'] = name
            obj.clean['instruments'] = [child.clean]
            end = slot + 1
        else:
            obj.clean['instruments'] = []
        expected = end if end < 64 else None
        value = data.get('next', False)
        require(value is None if expected is None else type(value) is int and value == expected)
        obj.clean['next'] = expected
    else:
        obj.identity('slot', args['slot'])
        kind = obj.number('type', 1, 6)
        applicable = {'macro': (1, 2, 4, 5, 6), 'dpcm': (1,), 'patch': (3,),
                      'wave': (4, 5), 'modulation': (4,)}
        require(kind in applicable[operation])
        if operation == 'patch':
            obj.number('patch', 0, 15)
            obj.array('registers', 8, lambda v, i: integer(v, 0, 255))
        elif operation == 'macro':
            obj.identity('sequence_type', args['sequence_type'])
            require(args['sequence_type'] < (3 if kind == 4 else 5))
            obj.boolean('enabled')
            index = data.get('index', False)
            require(index is None if kind == 4 else type(index) is int and 0 <= index < 128)
            obj.clean['index'] = index
            present = obj.boolean('present')
            count = obj.number('count', 0, 252)
            for field in ('loop', 'release', 'setting'):
                obj.number(field)
            if not present:
                require(count == 0 and data['setting'] == 0 and data['loop'] == data['release'] == UINT)
            obj.array('items', obj.page(start, count, 16), lambda v, i: integer(v, -128, 127))
        elif operation == 'dpcm':
            obj.identity('count', 96)
            def key(value, i):
                child = Object(value)
                child.identity('key', start + i)
                sample = child.number('sample_index', 0, 64)
                slot = child.data.get('sample_slot', False)
                require(slot is None if sample == 0 else type(slot) is int and slot == sample - 1)
                child.clean['sample_slot'] = slot
                for field in ('pitch', 'loop_offset', 'delta'):
                    child.number(field, 0, 255)
                child.boolean('loop')
                return child.clean
            obj.array('keys', obj.page(start, 96, 8), key)
        elif operation == 'wave':
            obj.identity('wave', args['wave_index'])
            count = obj.number('wave_size', 1, 64 if kind == 4 else 240)
            waves = obj.number('wave_count', 1, 1 if kind == 4 else 64)
            require(args['wave_index'] < waves)
            if kind == 4:
                require(count == 64)
            else:
                obj.number('wave_position')
            obj.array('items', obj.page(start, count, 16), lambda v, i: integer(v, 0, 255 if kind == 4 else UINT))
        else:
            obj.boolean('enabled')
            for field in ('speed', 'depth', 'delay'):
                obj.number(field)
            obj.identity('count', 32)
            obj.array('items', obj.page(start, 32, 16), lambda v, i: integer(v))
    return obj.clean
