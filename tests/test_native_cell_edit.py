"""Public native TCP/core; synthetic document, compatibility and history, not MFC."""
import unittest
import test_native_pitch_edit as pitch

RAW = pitch.RAW


class CellTests(unittest.TestCase):
    # Reuse the public TCP runner/helpers without importing its test cases.
    setUpClass = classmethod(pitch.PitchTests.setUpClass.__func__)
    tearDownClass = classmethod(pitch.PitchTests.tearDownClass.__func__)
    stop = staticmethod(pitch.PitchTests.stop)
    connect = pitch.PitchTests.connect
    exchange = pitch.PitchTests.exchange
    start = pitch.PitchTests.start
    request = pitch.PitchTests.request
    context = pitch.PitchTests.context
    reject = pitch.PitchTests.reject
    control = pitch.PitchTests.control

    def command(self, context, mask='008', patch='000000100000000000000000', raw=None, identity=None):
        return 'set_cell {track} {channel} {pattern} {row} {identity} {raw} {mask} {patch}'.format(
            **{k: context[k] for k in ('track', 'channel', 'pattern', 'row')},
            identity=identity or context['document_id'], raw=raw or context['cell'], mask=mask, patch=patch)

    def change(self, ctx, changes):
        patch = bytearray(12)
        for byte, value in changes.items():
            patch[byte] = value
        return self.command(ctx, f'{sum(1 << b for b in changes):03x}', patch.hex())

    def reject_change(self, port, ctx, changes, error):
        self.reject(port, self.change(ctx, changes), error)
        address = ' '.join(str(ctx[k]) for k in ('track', 'channel', 'pattern', 'row'))
        self.assertEqual(self.context(port, address), ctx)

    def accept_change(self, port, ctx, changes):
        expected = bytearray.fromhex(ctx['cell'])
        for byte, value in changes.items():
            expected[byte] = value
        reply = self.request(port, self.change(ctx, changes))
        self.assertEqual(reply, dict(ok=True, protocol=1, document_id=ctx['document_id'],
            **{k: ctx[k] for k in ('track', 'channel', 'pattern', 'row')},
            before=ctx['cell'], after=expected.hex(), changed=ctx['cell'] != expected.hex()))
        address = ' '.join(str(ctx[k]) for k in ('track', 'channel', 'pattern', 'row'))
        self.assertEqual(self.context(port, address)['cell'], expected.hex())
        return self.context(port, address)

    def test_cell_grammar_and_volume_merge(self):
        port = self.start()
        ctx = self.context(port)
        result = self.request(port, self.command(ctx))
        self.assertEqual(result, dict(ok=True, protocol=1, changed=True,
            document_id=ctx['document_id'], track=0, channel=0, pattern=0, row=0,
            before=RAW, after=RAW[:6] + '10' + RAW[8:]))
        self.assertEqual(self.context(port)['cell'], result['after'])
        for mask, patch in [('000', '00' * 12), ('001', '00' * 12), ('002', '00' * 12),
                            ('008', '010000100000000000000000'), ('00A', '00' * 12),
                            ('1000', '00' * 12), ('8', '00' * 12), ('008', 'FF' * 12),
                            ('008', '00' * 11)]:
            self.reject(port, self.command(self.context(port), mask, patch), 'malformed')

    def test_touched_note_validation_and_unknown_channel(self):
        port = self.start()
        for channel in (0, 3, 4):
            ctx = self.context(port, f'0 {channel} 0 0')
            for note, octave in [(0, 1), (13, 1), (14, 1), (15, 4), (32, 0), (255, 255), (1, 8)]:
                self.reject_change(port, ctx, {0: note, 1: octave}, 'out_of_range')
        ctx = self.context(port, '0 6 0 0')
        self.reject_change(port, ctx, {0: 0, 1: 0}, 'inapplicable')
        ctx = self.context(port, '0 3 0 0')
        for note, octave in [(1, 0), (4, 1), (9, 2), (12, 7)]:
            self.reject_change(port, ctx, {0: note, 1: octave}, 'out_of_range')

    def test_create_clear_special_echo_noise_dpcm_boundaries(self):
        port = self.start()
        for channel in (0, 3, 4):
            ctx = self.context(port, f'0 {channel} 254 0')
            pairs = [(5, 1), (8, 2)] if channel == 3 else [(1, 0), (12, 7)]
            for note, octave in pairs + [(0, 0), (13, 0), (14, 0)] + [(15, i) for i in range(4)]:
                ctx = self.accept_change(port, ctx, {0: note, 1: octave})

    def test_noise_value_is_stored_as_native_note_only_on_noise(self):
        port = self.start()
        for value in range(16):
            ctx = self.context(port, '0 3 254 0')
            reply = self.request(port, self.change(ctx, {0: 16 + value, 1: 0, 3: 9}))
            note, octave = (16 + value) % 12 + 1, (16 + value) // 12
            expected = bytes([note, octave]).hex() + ctx['cell'][4:6] + '09' + ctx['cell'][8:]
            self.assertEqual((reply['ok'], reply['after']), (True, expected))
            self.assertEqual(self.context(port, '0 3 254 0')['cell'], expected)
        for channel in (0, 2, 4, 5, 6):  # tonal, DPCM and unknown channels
            ctx = self.context(port, f'0 {channel} 0 0')
            for value in (16, 31):
                self.reject_change(port, ctx, {0: value, 1: 0}, 'inapplicable')
        ctx = self.context(port, '0 3 0 0')
        for note, octave in [(16, 1), (31, 7), (32, 0)]:
            self.reject_change(port, ctx, {0: note, 1: octave}, 'out_of_range')

    def test_instrument_occupied_compatible_clear_not_hold(self):
        port = self.start()
        for channel, valid, invalid in [(0, (0, 2, 64), (1, 3, 63)),
                                        (4, (0, 64), (1, 2, 3)), (5, (1, 64), (0, 2, 3))]:
            ctx = self.context(port, f'0 {channel} 0 0')
            for value in (65, 254, 255):
                self.reject_change(port, ctx, {2: value}, 'out_of_range')
            for value in invalid:
                self.reject_change(port, ctx, {2: value}, 'inapplicable')
            for value in valid:
                ctx = self.accept_change(port, ctx, {2: value})

    def test_volume_bounds_and_omitted_corrupt_note(self):
        port = self.start()
        ctx = self.context(port, '0 0 1 4')  # invalid old octave remains untouched
        for volume in (17, 254, 255):
            self.reject_change(port, ctx, {3: volume}, 'out_of_range')
        for volume in (0, 15, 16):
            ctx = self.accept_change(port, ctx, {3: volume})

    def test_effect_merged_pair_range_compatibility_and_partner_preservation(self):
        port = self.start()
        ctx = self.context(port)
        for slot in range(4):
            byte = 4 + 2 * slot
            for value in (45, 255):  # EF_COUNT and beyond, before compatibility
                self.reject_change(port, ctx, {byte: value}, 'out_of_range')
            self.reject_change(port, ctx, {byte: 7}, 'inapplicable')  # unused PORTAOFF
            ctx = self.accept_change(port, ctx, {byte: 0})  # EF_NONE retains unusual param
            ctx = self.accept_change(port, ctx, {byte + 1: 255})
            ctx = self.accept_change(port, ctx, {byte: 1})  # SPEED retains param
            ctx = self.accept_change(port, ctx, {byte: 37, byte + 1: 31})  # groove
            self.reject_change(port, ctx, {byte + 1: 32}, 'inapplicable')
        ctx = self.context(port, '0 4 0 0')
        self.reject_change(port, ctx, {4: 6}, 'inapplicable')  # portamento on DPCM
        ctx = self.accept_change(port, ctx, {4: 29, 5: 15})  # DPCM pitch
        self.reject_change(port, ctx, {5: 16}, 'inapplicable')
        ctx = self.context(port)
        self.reject_change(port, ctx, {10: 26, 11: 0}, 'inapplicable')  # FDS-only hidden slot
        ctx = self.context(port, '0 0 0 1')
        self.reject_change(port, ctx, {11: 1}, 'out_of_range')  # retained corrupt effect id

    def test_conflict_all_bytes_identity_permissions_and_syntax(self):
        port = self.start()
        ctx = self.context(port)
        for byte in range(12):
            raw = bytearray.fromhex(ctx['cell'])
            raw[byte] ^= 1
            self.reject(port, self.command(ctx, raw=raw.hex()), 'conflict')
        self.reject(port, self.command(ctx, identity='0' * 32), 'conflict')
        self.reject(port, self.command(ctx), 'unauthorized', 'b' * 64)
        valid = self.command(ctx)
        for command in [valid + ' extra', valid + '\x00', valid.replace('set_cell ', 'set_cell  '),
                        valid.replace(ctx['document_id'], 'F' * 32), valid.replace(RAW, 'g' * 24),
                        valid.replace('set_cell 0 ', 'set_cell 00 ', 1)]:
            self.reject(port, command, 'malformed')
        for flag in (None, '', '0', 'true'):
            disabled = self.start(flag)
            self.reject(disabled, self.command(self.context(disabled)), 'write_disabled')
        for address in ('64 0 0 0', '0 28 0 0', '0 0 256 0', '0 0 0 256'):
            command = valid.split(' ')
            command[1:5] = address.split()
            self.reject(port, ' '.join(command), 'out_of_range')

    def test_whole_cell_history_noop_redo_and_omissions(self):
        port = self.start()
        ctx = self.context(port)
        changes = {0: 15, 1: 3, 2: 0, 3: 16, 10: 1, 11: 42}
        after = self.accept_change(port, ctx, changes)
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['writes'], state['modified']), (1, 0, 1, True))
        self.control(port, 3)
        self.control(port, 1)
        self.assertEqual(self.context(port), ctx)
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['modified']), (0, 1, False))
        self.accept_change(port, ctx, {0: 1, 1: 3})
        self.assertEqual(self.request(port, 'status'), state)
        self.reject_change(port, ctx, {3: 17}, 'out_of_range')
        self.assertEqual(state['writes'], 2)
        self.control(port, 2)
        self.assertEqual(self.context(port), after)
        state = self.request(port, 'status')
        self.assertEqual((state['history'], state['redo'], state['writes'], state['modified']), (1, 0, 3, True))
        self.control(port, 1)
        self.accept_change(port, ctx, {3: 0})
        self.assertEqual(self.request(port, 'status')['redo'], 0)

    def test_capacity_identity_and_unknown_transport_outcome(self):
        port = self.start()
        ctx = self.context(port)
        self.control(port, 14)
        for mode, error in [(9, 'busy'), (10, 'not_loaded'), (11, 'identity_failed'),
                            (12, 'allocation_failed'), (15, 'allocation_failed')]:
            self.control(port, mode)
            self.reject(port, self.command(ctx), error)
            self.control(port, 0)
        self.control(port, 5)
        self.reject(port, self.command(ctx), 'conflict')
        ctx = self.context(port)
        connection = self.connect(port)
        connection.sendall(f'{pitch.TOKEN}\t{self.command(ctx)}\n'.encode())
        state = self.request(port, 'status')
        self.assertEqual(state['writes'], 1)
        connection.close()  # unknown to abandoning caller; never retry
        self.assertEqual(self.context(port)['cell'], RAW[:6] + '10' + RAW[8:])

    def test_maximum_wire_bounds_and_old_pitch(self):
        token = 'f' * 128
        port = self.start(token=token)
        ctx = self.context(port, '63 27 255 255', token)
        command = self.command(ctx, 'fff', '010300100000000000000000')
        self.assertEqual(len(f'{token}\t{command}\n'.encode()), 239)
        self.assertTrue(self.request(port, command, token)['changed'])
        maximal = command.split(' ')
        maximal[1:5] = ['65535'] * 4
        self.assertEqual(len(f'{token}\t{" ".join(maximal)}\n'.encode()), 249)
        self.reject(port, ' '.join(maximal), 'out_of_range', token)
        current = self.context(port, '63 27 255 255', token)
        result = self.request(port, pitch.PitchTests.command(self, current), token)
        self.assertEqual(result['after'], '0c07' + current['cell'][4:])


if __name__ == '__main__':
    unittest.main()
