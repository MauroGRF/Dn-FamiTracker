# Assign one frame/channel pattern reference

`set_frame_pattern` changes one numbered pattern reference, not the notes in a
pattern. It is separate from duplication, cloning, frame insertion/deletion,
range editing or track management. Windows candidate35eac703 includes this
operation and guarded insertion; CI46914759831 passed all9 jobs. Live write/undo
acceptance is still pending. The previously opened matrix candidate837deb9a does
not gain this operation automatically; no application or shortcut was replaced.

## Reference semantics

A frame stores a pattern number for each channel. Pattern numbers are scoped to
**track + channel**: Pulse 1 pattern 02 is unrelated to Pulse 2 pattern 02.
Multiple frames may refer to the same numbered pattern within one channel.
Changing a reference affects only the addressed frame/channel. The old pattern
and every other frame reference stay intact; the selected target is not copied.
All numbers 0–255 are valid slots, including unallocated/empty ones. Selecting an
empty slot does not allocate note storage or erase the formerly referenced notes.

For example, assigning Triangle in frame 03 from 05 to 02 changes only that
frame-list entry. Any frame already using Triangle pattern 02 continues to share
its content. Triangle pattern 05 remains available. This is an explanatory
example, **not an edit authorized on the user's open song**.

## MCP quick path

The additive `dnft_set_frame_pattern` tool has six required arguments:

```json
{"track":0,"frame":3,"channel":2,"document_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_pattern":5,"pattern":2}
```

This is a dummy identity, not a runnable edit on the open module. Obtain a fresh
identity/reference from matrix metadata first and explicitly choose the address.
Track/frame/channel and both pattern values are strict bounded integers; null,
booleans, numeric strings/floats, missing fields and extra keys are rejected
locally before transport. All previous 15 tools retain their schemas and results;
discovery becomes 16. The new tool advertises write/destructive/non-idempotent
hints: callers must not automatically retry it, despite same-value no-op support.

The probe exposes the same positional operation and help. A verified precommit
native error is reported as `Frame pattern assignment rejected: CODE; no changes
made.` An older tracker returning `unknown_command` explicitly requests an
updated tracker; it does not trigger a fallback. The compiled candidate is at
`artifacts/mcp-frame-insertion/35eac703/app/Dn-FamiTracker.exe`. It has not been
launched; using it requires a separately controlled application switch.

Lost, malformed, duplicate-key, oversized, unexpected, inconsistent or uncertain
replies return `Frame pattern assignment outcome unknown. Re-read the frame
reference and inspect native history; do not retry automatically.` Known native
errors keep their exact two-field envelope; diagnostics and credentials are not
exposed. New-operation replies reject CRLF as well as truncation/extra newlines,
without tightening legacy operation grammars. Readback is explicit: a successful
assignment sends exactly one native request, not hidden pre/post matrix queries.

## Native command

```text
set_frame_pattern TRACK FRAME CHANNEL DOCUMENT_ID EXPECTED_PATTERN PATTERN
```

All six positional fields are required. Numeric fields are unsigned canonical
decimal integers: no sign, leading zero (except `0`), whitespace padding,
coercion or extra fields. Document ID is exactly 32 lowercase hexadecimal digits.
The current native document must contain the addressed track, frame and channel.
Static limits: track 0–63, frame 0–255, channel 0–27, both patterns 0–255.

Read the current reference and document identity from `dnft_frame_matrix` metadata
before requesting an assignment. A matrix snapshot is not a reservation or a
content revision: only identity and the addressed scalar reference are compared.
An ABA reference change that returns to the expected value is not detected.

Authentication is unchanged. The tracker must have started with the exact native
write opt-in, independently of holding the token. Permission is checked even for
a no-op. The expected reference must match **before** same-value/no-op handling.
There is no force, retry, batch, implicit matrix read or note validation/repair.

The request keeps the existing 256-byte cap including token/tab/newline. This
operation uses the old 2048-byte reply cap; only `frame_matrix` uses 32768 bytes.

## Reply and history boundary

```json
{"ok":true,"protocol":1,"document_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","track":0,"frame":3,"channel":2,"changed":true,"before":5,"after":2}
```

The field set is exact. `before` equals the requested expected reference, `after`
equals the requested target and `changed` equals `before != after`. Scalar
readback occurs after commit. No note bytes or automatic verification reads are
embedded. Request a separate matrix snapshot to check the displayed pattern.

A no-op creates no history entry, does not truncate redo, and does not change the
modified flag or prepare history capacity. An effective assignment records one
non-merging native action with explicit track/frame/channel. Initial Redo stays
disarmed until history owns the action, then Commit applies the scalar setter,
marks the document modified and updates the frame view. Undo/redo use those same
explicit addresses, independent of later cursor/selection navigation.

Document lifetime invalidation participates in the existing stale-history guard,
which runs before pop and modified bookkeeping. Existing invalid history may be
cleared by normal stale-history invalidation; arbitrary native `AddAction`
rejection does not promise rollback of such stale-history cleanup.

Precommit errors include `write_disabled`, `identity_failed`, `out_of_range`,
`conflict`, `busy`, `not_loaded`, `malformed`, `unauthorized`, `too_large`,
`allocation_failed` and `snapshot_failed`. Bad transport, unexpected/invalid
replies, exceptions after recording/commit or failed scalar readback do not prove
rejection: treat them as **outcome unknown**. Never automatically retry; re-read
the frame reference and inspect native history first. A lost reply can follow an
applied, undoable assignment.

## Verification limits

`tests/test_native_frame_pattern.py` compiles production transport, parsing,
scalar preparation/apply, the **actual templated action** and native `History`
against a synthetic document. Only `Action.cpp`'s MFC PCH include is removed. The
fixture also compiles the exact production effect resolver for matrix readback;
it does not substitute a modeled effect table.

The fixture owns a real fixed-size frame-reference table and note backing map,
with fingerprints, allocation cardinality, writes, reads, notifications, lifetime
and history counters. It has no mutable note setter in the frame-action provider.
Tests cover shared references, empty slots, maxima, guard order, no-op/redo,
selection-independent undo/redo, no merge, precommit allocation/revalidation
failures, recorded postcommit ambiguity, stale identity and unchanged note data.
Its recording harness models `AddAction` order; it is **not native MFC execution**.

`tests/test_dnft_mcp_frame_pattern.py` uses the official MCP SDK with that
isolated production TCP/action fixture. It checks strict discovery/arguments,
local rejection without sends, exact results/errors, duplicate/framing/size
validation, explicit matrix readback, preserved notes/history and a lost reply
after a real fixture assignment. The latter must stay UNKNOWN with exactly one
send and an undoable action; it is not a test on the user's open application.

The action is header-only so the same implementation can be instantiated in
portable tests and the application. Header listings are registered in CMake and
the Windows project/filters; no new compiled translation unit or dependency is
needed. Windows/MFC compilation passed for x64/Win32 Release, Debug and both ASAN
configurations in CI46914759831. This does not establish runtime UI notifications,
locking, allocation behavior or application undo/redo; those remain pending
separate disposable-state live acceptance. No current user module was edited.

Portable acceptance for this stage passed: native 11/11, official SDK 11/11 and
integrated 214/214. A baseline differential preserved all 15 prior schemas and
compared 30 native replies, 15 exact probe exit/stdout/stderr cases and 30 SDK
calls. Independent static review passed; it did not run Windows/MFC. Initial
failed checks, the isolated diagnostic and remaining proof limits are retained
in the [feature log](../odd/tasks/mcp-frame-pattern.md), not erased by the final
successful run.
