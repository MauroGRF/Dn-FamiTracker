# Edit one complete pattern cell safely (MCP and native protocol)

`set_cell` adds masked single-cell editing beside unchanged `set_pitch`. It can
create, replace or clear notes, assign existing instruments, change volume, and
edit any of the four stored effect slots. The additive `dnft_set_cell` MCP tool
uses the same native TCP boundary; the original thirteen tools, including
`dnft_set_pitch`, retain their contracts. Ranges, pattern/song structure and
instrument creation remain out of scope. Portable fixture success is not native
application acceptance: the new native code is not yet built/live-accepted.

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

## MCP quick path

1. Call `dnft_edit_context` with explicit `track`, `channel`, `pattern`, `row`.
   Check `write_enabled` and all `frames` sharing the cell.
2. Retain the returned `document_id` and `expected_cell` unchanged.
3. Call `dnft_set_cell` once with that address, identity, expected cell and
   nonempty `changes`. The adapter does not preview, select, enable writes,
   change configuration or retry on your behalf.

Example arguments (illustrative identity/before only, replace from context):

```json
{"track":0,"channel":0,"pattern":0,"row":0,"document_id":"0123456789abcdef0123456789abcdef","expected_cell":"0103fffe00ff01fe02fdfffc","changes":{"note":{"note":15,"octave":3},"instrument":64,"volume":16,"effects":[{"slot":3,"id":0}]}}
```

| `changes` member | Contract |
|---|---|
| `note` | Atomic object with exactly `note` and `octave`; canonical pairs below |
| `instrument` | Integer 0..64; occupied/channel-compatible 0..63, 64 clears; not hold255 |
| `volume` | Integer 0..16; 16 clears |
| `effects` | Nonempty list, at most four unique entries `{slot,id?,param?}`; slot 0..3, at least one of ID/parameter |
| Effect `id`, `param` | Raw numeric ID 0..44, parameter 0..255, not display letters |

No nulls, booleans in integer fields, coercions, extra members, duplicate slots,
empty changes/effects/entries or split note pairs are accepted. Runtime validation
before transport is authoritative; SDK schema publishes bounds and strict nested
objects. Local validation checks channel-independent values; native code decides
channel applicability and validates each touched **merged** effect pair. Omitted
partners, hidden slots, hold255 and unusual stored bytes remain unchanged.

Success returns `ok`, `protocol`, identity/address, strict boolean `changed`,
and decoded `before`/`after` objects with `raw` and all fields/effects. The adapter
independently recomputes the full expected merge and rejects inconsistent replies.
The tool is annotated destructive, non-idempotent, not read-only, closed-world:
it can clear/replace the addressed cell, with no side effects outside that cell
(other than its native undo/history bookkeeping and shared pattern references).

Local rejection starts `Invalid cell arguments (local; not sent);`.
A known native pre-mutation rejection reports
`Cell edit rejected: CODE; no changes made.` Lost, timed out, malformed, duplicate,
invalid or unrecognized replies instead report exactly:

```text
Cell edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.
```

Never interpret that as rejection or resend automatically. Missing local config
reports `Cell edit not sent.`; startup permission remains independently native.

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
| Noise value `C-#` (note byte 16 + value, octave 0; Noise only) | `003` | `1c0000000000000000000000` |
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
| Noise value | Note byte 16..31 with octave 0 means noise value 0..15. Only the Noise channel accepts it; other channels answer `inapplicable`. It is stored, and returned in `after`, as the note/octave above |
| Instrument | Occupied slot 0..63, accepted by native channel compatibility; DPCM additionally requires 2A03. Empty 64 clears. Hold 255 cannot be assigned |
| Volume | 0..16, with 16 meaning empty |
| Effect | Numeric raw ID less than `EF_COUNT`, then native `IsEffectCompatible` on the **merged ID/parameter pair** |

### Channel guide published to agents

Agents only see tool descriptions and server instructions, not this document.
The adapter therefore publishes a channel guide (`tools/dnft_mcp_cell.py`
`CHANNEL_GUIDE`) as MCP server instructions, and its Noise/Triangle part
(`CELL_GUIDE`) at the end of the `dnft_set_cell` and `dnft_set_cells`
descriptions. It changes no validation or protocol.

Write noise with `changes: {"noise": 0..15}`, in `dnft_set_cell` and
`dnft_set_cells`. It cannot be combined with `note`. The tracker checks the
channel itself, so a noise value sent to a pitched channel is rejected instead
of becoming a note. Tracker builds without this field reject it as
`out_of_range` and change nothing.

Noise values as `dnft_frame_matrix` labels them, and the note/octave they are stored as:

| Noise | 0-# | 1-# | 2-# | 3-# | 4-# | 5-# | 6-# | 7-# | 8-# | 9-# | A-# | B-# | C-# | D-# | E-# | F-# |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| note/octave | 5/1 | 6/1 | 7/1 | 8/1 | 9/1 | 10/1 | 11/1 | 12/1 | 1/2 | 2/2 | 3/2 | 4/2 | 5/2 | 6/2 | 7/2 | 8/2 |

Triangle volume: 0 silences and 1..15 all play at the same full level
(`CTriangleChan::GetChannelVolume`). Values are accepted, as in the editor, but
have no loudness steps. `dnft_set_pitch` rejects Noise as `inapplicable`.

Unknown/non-tonal/non-noise/non-DPCM channel types reject explicitly selected
notes, including special notes. DPCM does not require a sample map. No instrument
is implicitly assigned when a note changes. Each effect partner may be omitted;
the retained partner still participates in compatibility validation. `EF_NONE`
is accepted even with a retained nonzero parameter. A parameter-only change to
an existing corrupt effect ID fails range checking. Every stored slot is editable,
regardless of the current number of visible columns.

**Effect ID maintenance:** `Source/FamiTrackerTypes.h` defines `effect_t` with
`EF_NONE=0` and 45 entries before `EF_COUNT`, so the adapter uses IDs 0..44.
When this enum changes, update `EF_COUNT` in `tools/dnft_mcp_cell.py`, the tool
help/ranges and tests together. The SDK test derives the count from the source
and fails on drift; runtime does not parse installed C++ headers.

The diagnostic probe accepts the wire form directly:
`python3 tools/agent_bridge_probe.py set_cell T C P R ID32 BEFORE24 MASK3 PATCH24`.
`--help` describes both `set_pitch` and `set_cell`. It checks strict mask/patch
syntax and channel-independent ranges before connecting, sends once, validates
the complete merge, and uses the same fixed unknown-outcome message on stderr
with exit 1 and empty stdout when a post-dispatch reply cannot be trusted.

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

The parent integrated portable suite passed **170/170 tests**, with no skips;
`git diff --check` and shell syntax checks also passed. An independent **static**
review found no actionable blockers (zero independent runtime probes). A baseline
differential against `abe9efdc` matched 26 native replies, 13 probe exit/stdout/
stderr checks, 26 SDK calls and the 13 existing tool schemas. The only allowed
probe stderr difference was the requested `set_cell` choice in argparse usage.
The initial exact differential failed on that expected help addition; the adjusted
comparison passed. No application executable was built during these checks.

`tests/test_dnft_mcp_cell.py` uses official SDK stdio sessions and the native TCP
host fixture to exercise arguments, schema/discovery, masked merges, no-op/undo/
redo, rejected-state preservation and one-send transport faults. This is portable,
synthetic success only, not a live new-tool acceptance claim.

`tests/test_native_cell_edit.py` exercises production TCP, grammar, numeric merge,
serialization, equality and production History with a synthetic document/Action.
Its explicitly modeled compatibility checks cover occupied/missing instrument
slots, VRC7 separation, the DPCM 2A03 restriction, EF_NONE, speed, groove bounds,
unused effects, DPCM pitch and incompatible hidden effects. They do **not** execute
MFC `CTrackerChannel` helpers or prove native UI/locking/allocation behavior.
`tests/test_native_pitch_edit.py` preserves pitch coverage;
`tests/test_musical_inspection.py` covers existing pattern reads. Native application
build is now verified by CI run [46709729483](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/46709729483)
for commit `01d9e053` (all nine jobs successful). The verified x64 Release executable
is `artifacts/mcp-complete-cells/01d9e053/app/Dn-FamiTracker.exe`, SHA-256
`c246015ffc10a60bafac0192873accf2fb5081e0ce161775747587efd521fdea`.
The user subsequently opened this candidate and authorized live test additions.
Actual configured MCP calls created a complete `C-4 00 C 037` cell, then changed
only volume to `A`, with exact full-byte readback and preserved omitted fields.
The user's native Ctrl+Z restored volume `C`, confirmed by MCP readback.
A later authorized two-voice phrase added 13 cells (including HALT) with 14/14
exact readbacks including the preserved original cell, without saving or changing
song structure. A subsequent authorized replacement arranged a four-bar, four-channel loop
(Am–F–C–G): 59 effective edits and one confirmed no-op, with 256/256 full-frame
readbacks matching and 197 unchanged cells preserved. This also exercised native
canonical noise-note storage and effect compatibility. Audio quality was not
evaluated. The user subsequently reported native undo/redo working; this is human
manual acceptance, not an independently read exact-byte undo/redo roundtrip.
Echo/DPCM and save/reload acceptance remain unverified.

With eleven user-created instruments present, a later explicit request replaced
all 54 previously occupied composition cells and added seven events for a new
Dm–Bb–F–C piece. All 61 single-cell writes were confirmed, followed by 256/256
exact raw readbacks and 46 unchanged macro readbacks. No instrument data, DPCM
channel, song structure or tempo was edited, and the file was not saved.

## Manual candidate opening

Save your work and close the previous tracker normally before opening the candidate
from a desktop terminal at the repository root:

```sh
python3 tools/open_tracker_readonly.py --allow-write
```

This access now targets the verified `01d9e053` candidate. Without `--allow-write`
it remains read-only. Desktop/audio/Wine environment and private connection settings
are preserved as before; no tracker is started by the preparation/tests themselves.
The old executable remains at
`artifacts/controlled-mcp-pitch/e79ddb52/app/Dn-FamiTracker.exe`.

Use a disposable module containing an existing instrument. Confirm that the
candidate and module are open before authorizing any MCP write test. Refresh or
reconnect the MCP server if the client still shows the old tool listing;
`dnft_set_cell` must be available. Do not use the unrelated launcher's default
executable as evidence that this candidate was opened.
