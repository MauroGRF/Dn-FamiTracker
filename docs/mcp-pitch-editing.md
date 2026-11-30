# Native opt-in: change one existing pitch

The native bridge now has a **read-only edit context** and a separate **single-cell pitch operation**. Writes are closed by default, even with a valid bridge token. This is the native T1 portion only: the Python probe, launcher and MCP adapter do **not yet expose these operations**. Do not send edits to the user's running tracker. Native build and human-authorized disposable-module acceptance are still required.

## Safe workflow

1. On a rebuilt executable, read `edit_context` for an explicit zero-based **track, channel, pattern, row**. No selection is changed.
2. Retain the returned document identity and **complete raw cell**, and inspect `frames`. A pattern edit affects every frame referencing that pattern in that track/channel; an empty list means no frame currently references it.
3. Only in an authorized disposable module, submit one `set_pitch` with that identity, raw expected cell and new note/octave. A context is a snapshot, **not a reservation**.
4. Check `changed`, `before` and `after`. If the reply is lost, truncated, invalid, or `outcome_unknown`, **do not retry automatically**. Inspect the cell and native history; readback alone cannot identify who made a change.

There is no pitch insertion, deletion, batch, instrument, volume, effect or special-note editing. Only existing notes 1–12/octaves 0–7 on the explicit tonal-channel whitelist can be changed. Noise, DPCM, MMC5 PCM voice and unknown channel types are rejected even if their bytes resemble a pitch. All instrument/volume bytes and all four effect ID/parameter pairs, including hidden/unusual values, are retained exactly.

## Startup permission and credential limit

| Setting | Native behavior |
|---|---|
| `DNFT_BRIDGE_ALLOW_WRITE` absent | Read-only |
| Exact ASCII `1` | Enable pitch writes for this process |
| Any other value, including empty, `0`, `true`, `01`, whitespace or oversized input | Read-only; existing read operations remain available |
| Missing both port/token, even with write flag | Bridge stays disabled |
| Partial/invalid port/token, socket/timer failure | Existing disabled/warning behavior unchanged |

The flag is read once at native bridge startup, not per request, and is not saved in application settings. Authentication and write permission are independent. **Everyone holding this bridge credential gains write ability while native opt-in is enabled**; there is no per-client role, approval prompt or credential rotation. Loopback/token protection is not isolation from other processes under a compromised local account.

This unit does not add launcher `--allow-write`, strip inherited launcher enablement, or expose MCP write tools. Those are subsequent dependent units. Until then, do not treat normal launcher behavior as a completed permission boundary. Never store the flag in private credential JSON or forward it into a client/model environment.

## Wire contract, protocol 1

One request per TCP connection, unchanged 256-byte request and 2048-byte JSON-line reply limits:

```text
TOKEN\tedit_context TRACK CHANNEL PATTERN ROW\n
TOKEN\tset_pitch TRACK CHANNEL PATTERN ROW DOCUMENT_ID EXPECTED_CELL NOTE OCTAVE\n
```

`\t`/`\n` denote one actual tab/LF; all other separators are single ASCII spaces. There are exactly four context arguments or eight write arguments. No JSON request, quoting, optional fields or dependencies are added.

- Decimal fields are canonical ASCII integers 0–65535: no signs, leading zeroes except `0`, empty fields, booleans, floats, overflow, trailing whitespace or extra arguments.
- `DOCUMENT_ID` is exactly **32 lowercase hexadecimal characters**.
- `EXPECTED_CELL` is exactly **24 lowercase hexadecimal characters**, encoding these 12 unsigned raw bytes in order: `note, octave, instrument, volume, effect0_id, effect0_param, effect1_id, effect1_param, effect2_id, effect2_param, effect3_id, effect3_param`. It is not a memory-layout dump, and effect letters are not write inputs.
- Native valid address maxima are track 63, channel 27, pattern 255, row 255; actual document counts can be smaller. NOTE is 1–12 (C–B), OCTAVE 0–7. New pitch bounds and tonal-target rules are checked after syntax/authentication.
- At the longest 128-character token, the largest valid request is **216 bytes** including tab/LF: `128+1+9+8+2+2+3+3+32+24+2+1+1`. Even using five digits in all six decimal positions, the syntactic envelope is **233 bytes**, below the proposed 249-byte envelope and existing 256-byte ceiling.

Illustrative command bodies only (not executable probe/MCP examples):

```text
edit_context 0 0 0 0
set_pitch 0 0 0 0 0123456789abcdef0123456789abcdef 0103fffe00ff01fe02fdfffc 12 7
```

The identity and expected cell above are placeholders. Never manufacture them for a real document.

### Exact successful response schemas

All indices/note data are integers where represented numerically. Hex strings are lowercase. No paths, document titles or selection information are included.

**Context:**

```json
{"ok":true,"protocol":1,"document_id":"0123456789abcdef0123456789abcdef","track":0,"channel":0,"pattern":0,"row":0,"write_enabled":false,"cell":"0103fffe00ff01fe02fdfffc","frames":[0,3]}
```

`frames` contains **all** current references in ascending frame order, without pagination or truncation (at most 256 entries). The complete serialized reply is size-checked. Context can read non-tonal, special or unallocated blank cells without allocating pattern storage; reading a cell does not promise it is writable. Write capability appears here only, **not in old `status` fields**.

**Write, changed:**

```json
{"ok":true,"protocol":1,"document_id":"0123456789abcdef0123456789abcdef","track":0,"channel":0,"pattern":0,"row":0,"changed":true,"before":"0103fffe00ff01fe02fdfffc","after":"0c07fffe00ff01fe02fdfffc"}
```

A successful no-op has the identical schema, `changed:false`, and equal `before`/`after`. It requires the same successful identity/full-cell comparison as a changed write. It does not prepare history capacity, truncate redo, add an action, allocate pattern storage or mark the module modified.

### Error and unknown-result semantics

Errors have exactly `{"ok":false,"error":"CODE"}` followed by LF. Existing transport/read errors retain their shapes and behavior.

| Code | Meaning |
|---|---|
| `unauthorized` | Wrong token; command parsing/document callback not reached |
| `malformed` | Invalid syntax, hex, canonical decimal, overflow or arity; no document callback |
| `too_large` / `unknown_command` | Existing request bound/unknown verb behavior |
| `busy` / `not_loaded` | Document lock unavailable / no loaded document; no mutation |
| `write_disabled` | Authenticated write without native startup permission |
| `identity_failed` | No valid native identity; fail closed |
| `out_of_range` | Address outside current bounds, or new note/octave outside allowed pitch range |
| `conflict` | Identity or **any** expected raw byte differs from the current cell |
| `inapplicable` | Current cell is not a valid existing tonal pitch, or channel is not whitelisted |
| `allocation_failed` | Pre-mutation response/action allocation or history capacity preparation failed; no data/logical-history mutation |
| `snapshot_failed` | Read/serialization failed, including a context reply exceeding bounds |
| `outcome_unknown` | Recorded commit/readback/view update failed; do not interpret as rejection or retry |

For syntactically valid writes, permission precedes identity availability, address validation, identity equality, new-pitch bounds, nonallocating read, complete native-note equality, and tonal eligibility. Then the no-op check precedes all history changes. Authentication precedes command parsing (existing transport framing/size checks still precede authentication). The UI callback uses existing `LockDocument(0)` and RAII release, with no new threads or network waits.

## Identity, history and structural safety

### Identity is not an edit revision

Windows uses `CoCreateGuid` (explicit Ole32 linkage) to generate a fresh 128-bit/32-hex identity per document object and renew it at `DeleteContents`, the central SDI replacement hook. A failed replacement that reached this hook cannot reuse the previous identity. A failed open before replacement may retain the unchanged old document and identity. GUID generation failure clears identity rather than retaining a stale value.

Track addition/removal/reordering, channel rebinding/replacement/swapping and pattern-length changes also renew identity. Reads, saving, ordinary cell edits, cursor/frame navigation and frame reference edits do not rotate it. Reference lists are snapshots, not reserved bindings. Identity is not a path, pointer, restarting counter, secret, global edit revision or value-version log. **Changing a cell and changing it back (ABA) is not detected** by the full expected-before comparison.

### Dedicated explicit-address action

The new Action captures the document and exact pattern address plus complete before/after notes. All seven required virtuals are implemented; navigation-state methods are no-ops. Undo/redo use direct `ReadPatternNote`/`SetDataAtPattern` access and `UPDATE_PATTERN`, never `ReplaceNote`, selection-dependent note actions, frame lookup, cursor changes or `SelectTrack`.

- Existing native global history is **64 entries**, not remote selective rollback. New edits truncate redo.
- Native `SelectTrack` **always resets undo, including selection of the same track**. No cross-track-switch history persistence is promised. An explicit edit to a nonselected track does not itself select it.
- Structural target changes must not silently retarget an action. A small shared UI-thread liveness token counts agent-action lifetimes, including redo entries. Structural changes mark it stale only when agent actions exist. Before AddAction/pop/execute, the frame clears affected history; stale undo returns **before** the old modified-flag bookkeeping. History inspection/menu paths do not expose stale actions as available.
- Destructors only decrement shared token state. They never call a destroyed document/frame. The frame retains the token across document destruction/replacement. No-agent structural history behavior remains unchanged. This lazy invalidation avoids unsafe callbacks or deleting an action while another action is executing.

### Bounded failure handling

`History::PrepareCapacity` reserves both existing private stacks to their 64-entry maximum before ownership transfer or mutation. Either reserve can fail without changing logical entries, order or redo. Existing Push/Pop semantics and the Action virtual interface are unchanged. The successful reply and new action are allocated before mutation.

The dedicated action defers its initial Redo until AddAction has recorded it. Thus the commit's view/title/modified notification failures cannot leave an **unrecorded** pitch mutation. Successful application is read back before returning success. A post-record/commit failure is conservatively `outcome_unknown`, with history retained; it is not an unchanged-state rejection. A rejected SaveState is deleted by AddAction, and the caller does not dereference it.

This is not an absolute out-of-memory rollback framework: catastrophic allocation failure in parsing, error construction or transport reply handling can prevent any reply. Other native actions retain their existing exception behavior. MFC notification/teardown/audio-lock execution must still be checked on the actual native build.

## Verification evidence and limits

The fixture builds the **production TCP transport, edit parser/validation/serialization/application helper, native note equality, and production History**. For Linux compilation only, a temporary copy of `Action.cpp` omits its MFC PCH include; its remaining implementation is unchanged. The fixture document and Action subclass are synthetic. Fixture-only `macro 63 OP 0` controls are not tracker operations and are never compiled into the native application.

Test-first baseline: the first new-suite run observed 14 tests, 20 assertion failures (including opt-in subtests), all new-operation failures being `unknown_command`; the pre-existing unauthorized-before-parse behavior passed. This establishes unavailable operations, **not independent RED execution of each deeper rule**. The first implementation run exposed one fixture maximum-channel assumption (29 instead of native 28); that fixture/test boundary was corrected. Subsequent coverage adds real first/second-reserve allocation fault injection, entry/redo ordering, allocation-free prepared Push/Pop, the 64-entry limit and preservation of no-agent history.

```sh
python3 -m unittest discover -s tests -p 'test_native_pitch_edit.py' -v
python3 -m unittest discover -s tests -p 'test_local_agent_bridge.py' -v
python3 -m unittest discover -s tests -p 'test_musical_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_instrument_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_inspection_headers.py' -v
```

Observed final delegated checks (all exit 0): pitch suite **18 tests**, transport **11**, musical inspection **6**, instrument inspection **5**, header macro smoke **1**; **41 tests total**. `git diff --check` was silent, and Python ElementTree parsed both project XML files. These are focused delegated checks, not the parent-owned integrated suite or baseline differential.

Tests use OS-temporary fixture binaries only and clean them at teardown. Public TCP responses/status demonstrate rejection preservation, full-byte conflicts, no-op/redo retention, pitch preservation, navigation/fixed-address behavior, shared/unreferenced patterns, identity/structural controls, request/reply bounds and a caller closing without consuming a write reply after a separate public oracle confirms application. This last case demonstrates an abandoned result, not an injected native network failure. Busy/unloaded/identity-failure controls and document allocation counters are synthetic; they are **not native MFC proof**. Native GUID calls, deferred native Action integration, notification exceptions, real load/reorder/remove/channel lifecycle, audio responsiveness and SelectTrack behavior remain native acceptance obligations.

Parent-owned follow-up: baseline compatibility differential, independent static review, integrated suites, native Windows build and separately authorized disposable-module undo/load acceptance. No native build, Wine/live edit, user-module mutation, commit or publishing is claimed by this unit.
