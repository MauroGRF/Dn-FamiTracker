# Edit one complete pattern cell safely (native protocol)

`set_cell` adds masked single-cell editing beside unchanged `set_pitch`. It can
create, replace or clear notes, assign existing instruments, change volume, and
edit any of the four stored effect slots. This guide describes the native TCP
boundary, not an already-delivered MCP tool. Ranges, pattern/song structure and
instrument creation remain out of scope.

## Quick path

1. Start the bridge with its existing authentication configuration and explicit
   startup `DNFT_BRIDGE_ALLOW_WRITE=1`. Missing or other values disable writes.
2. Read `edit_context T C P R`. Retain its `document_id` and complete `cell`.
3. Send one authenticated `set_cell` using exactly that identity and before-cell.
   Inspect `changed`, `before` and `after`; read context again if needed.

The existing framing is `TOKEN<TAB>COMMAND<LF>`. Never log real tokens. Addresses
are zero-based **track, channel, pattern, row**, not frame/cursor coordinates.
All frame references to that pattern see the same cell edit.

```text
edit_context 0 0 0 0
set_cell 0 0 0 0 0123456789abcdef0123456789abcdef 0103fffe00ff01fe02fdfffc 008 000000100000000000000000
```

The example changes volume to the empty sentinel 16, preserving every other byte
(including the unusual instrument, volume-before and hidden effects). Replace
the illustrative identity and before-cell with a fresh context. Success uses the
existing envelope; for this example its relevant fields are:

```json
{"ok":true,"protocol":1,"document_id":"0123456789abcdef0123456789abcdef","track":0,"channel":0,"pattern":0,"row":0,"changed":true,"before":"0103fffe00ff01fe02fdfffc","after":"0103ff1000ff01fe02fdfffc"}
```

## Wire contract

```text
set_cell T C P R ID32 BEFORE24 MASK3 PATCH24
set_pitch T C P R ID32 BEFORE24 NOTE OCTAVE
```

Both write verbs have nine positional fields including the verb. Use exactly
one ASCII space between fields, canonical unsigned decimal addresses (no signs
or leading zeroes), and lowercase hexadecimal of the indicated exact lengths.
`MASK3` is a nonzero twelve-bit mask: **bit 0 selects the first serialized byte**,
not the first hexadecimal character. Every unselected patch byte must be zero.
No extra fields, quoting, normalization, force, batch or retry option exists.

| Serialized byte | Mask bit | Meaning |
|---|---|---|
| 0, 1 | 0, 1 | Note and octave, always selected together |
| 2 | 2 | Instrument |
| 3 | 3 | Volume |
| 4, 5 | 4, 5 | Effect slot 0 ID, parameter |
| 6, 7 | 6, 7 | Effect slot 1 ID, parameter |
| 8, 9 | 8, 9 | Effect slot 2 ID, parameter |
| 10, 11 | 10, 11 | Effect slot 3 ID, parameter |

Useful patches (same grammar, fresh identity/before required each time):

| Intent | Mask | Patch |
|---|---|---|
| Clear note only | `003` | `000000000000000000000000` |
| Echo index 3 | `003` | `0f0300000000000000000000` |
| Clear instrument only | `004` | `000040000000000000000000` |
| Clear effect slot 3 ID, retain its parameter | `400` | `000000000000000000000000` |
| Set effect slot 3 parameter to 42, retain its ID | `800` | `00000000000000000000002a` |

Omission is never clearing. Comparison covers the identity and **all twelve
before bytes**, including unselected fields and invisible effect columns, before
merging. Corrupt/unusual omitted bytes are preserved, not revalidated or repaired.

## Validation of explicitly selected fields

| Field | Accepted values |
|---|---|
| Note pair | NONE `0/0`, RELEASE `13/0`, HALT `14/0`; ECHO `15/index` with index 0..3 |
| Pitched note | Tonal and DPCM: note 1..12, octave 0..7 |
| Noise note | Same note/octave representation, but MIDI `12*octave+note-1` must be 16..31 (boundaries `5/1`, `8/2`) |
| Instrument | Occupied slot 0..63, accepted by native channel compatibility; DPCM additionally requires 2A03. Empty 64 clears. Hold 255 cannot be assigned |
| Volume | 0..16, with 16 meaning empty |
| Effect | Numeric raw ID less than `EF_COUNT`, then native `IsEffectCompatible` on the **merged ID/parameter pair** |

Unknown/non-tonal/non-noise/non-DPCM channel types reject explicitly selected
notes, including special notes. DPCM does not require a sample map. No instrument
is implicitly assigned when a note changes. Each effect partner may be omitted;
the retained partner still participates in compatibility validation. `EF_NONE`
is accepted even with a retained nonzero parameter. A parameter-only change to
an existing corrupt effect ID fails range checking. Every stored slot is editable,
regardless of the current number of visible columns.

## Errors and history guarantees

Errors use the existing exact shape `{"ok":false,"error":"CODE"}`.

| Code | Cell-edit meaning |
|---|---|
| `unauthorized` | Authentication rejected before parsing/document callbacks |
| `malformed` | Invalid grammar/hex/arity, zero mask, split note mask, or nonzero unselected patch byte |
| `write_disabled` | Startup write opt-in absent or invalid |
| `out_of_range` | Address, selected note encoding/instrument/volume, or touched merged effect ID outside its numeric range |
| `inapplicable` | Unknown note channel, empty/incompatible instrument slot, or incompatible merged effect pair |
| `conflict` | Identity or any before byte differs, or action admission rejects |
| `busy`, `not_loaded`, `identity_failed`, `snapshot_failed` | Existing document/read preconditions failed |
| `allocation_failed` | Preparation failed before mutation |
| `outcome_unknown` | Failure after action ownership/application may have begun; do not retry automatically |

Native dispatch runs under the existing UI-thread `LockDocument` guard. Portable
numeric checks and the narrow native channel/document checks finish before history
capacity preparation. An effective edit reuses one whole-cell native Action,
prepared capacity, ownership-before-application, fixed-address undo/redo and
readback. A no-op changes neither history, redo, modified state nor cell storage.
Rejected input does not mutate document/history. Ordinary effective edits truncate
redo as before; document identity invalidation retains the existing history guard.
`set_pitch` remains limited to replacing an existing tonal pitch with note 1..12,
octave 0..7, preserving all other bytes; it does not gain these new validations.

Fixed bounds remain 256 request bytes and 2048 response bytes. At maximum valid
addresses with a 128-character token, a cell request is 239 bytes including
framing (249 for four syntactic 65535 addresses, which are rejected by range).

A lost response is an unknown outcome to the caller, even if the write succeeded.
Read context and decide explicitly; never force or automatically resend. Full
comparison does not detect an intervening A-to-B-to-A change.

## Evidence and remaining acceptance

`tests/test_native_cell_edit.py` exercises production TCP, grammar, numeric merge,
serialization, equality and production History with a synthetic document/Action.
Its explicitly modeled compatibility checks cover occupied/missing instrument
slots, VRC7 separation, the DPCM 2A03 restriction, EF_NONE, speed, groove bounds,
unused effects, DPCM pitch and incompatible hidden effects. They do **not** execute
MFC `CTrackerChannel` helpers or prove native UI/locking/allocation behavior.
`tests/test_native_pitch_edit.py` preserves pitch coverage;
`tests/test_musical_inspection.py` covers existing pattern reads. Native application
build and live full-cell undo/redo acceptance remain separately authorized work;
prior manual pitch acceptance is not evidence for the new command.
