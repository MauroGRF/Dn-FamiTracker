# Read-only native startup acceptance (P1)

**`--startup-only` now implements one native startup/observation/close transaction.**
It is not a pitch-edit acceptance runner. The implementation is cross-compiled
and tested through fakes; the worker has launched **zero** Wine, Xvfb, controller,
or tracker processes. Narrow readiness-delta review and explicit new-controller
hash binding must precede the next P1 attempt. No production bridge, MCP adapter, launcher, settings
or audio code is changed.

## Confirmed guard false positive and bounded correction

Parent job-14 ran the fixed-input diagnostic headlessly once: exit 0 in 1.637s,
empty stderr. Both paths were refused at `Z:\home` (component index 7,
attributes `0x410`, valid but reparse). Both BCrypt digests passed with all
NTSTATUS values zero. This confirms an ancestor ABOVE the trusted repository was
incorrectly checked; it does not indicate an artifact or crypto failure. The
failed P1 attempt never launched the tracker or reached SDK observations.

The controller now receives the trusted repository explicitly from its existing
fixed module-location derivation. It requires exact root-plus-separator
containment, rejects traversal/normalization aliases before attribute reads, and
checks **every component strictly below that root, including the leaf**, for
missing/reparse attributes. External ancestors and the already trusted root are
not rechecked. Candidate/fixture hashes remain fixed; no provider, BCrypt argument,
write permission, startup ownership or unrelated capacity handling is changed.

The controller-only read-only mode uses the SAME derivation and guard results as
startup, with no process/job/window path reached:

```text
native_pitch_controller.exe --check-paths native-e79ddb52-startup01
```

Only the parent may execute this after review, using its approved headless owned
prefix environment with DISPLAY explicitly empty and XAUTHORITY/bridge variables omitted—not a shared
or default Wine prefix. It emits one bounded JSON record with individual path and
hash booleans, `*_hash_checked`, and `accepted`; exit 0 means the guard passed,
**not P1 acceptance**. A rejected internal path is not followed for hashing
(`hash_checked:false`); exit 2 refuses. Invalid invocation/module validation also
refuses before filesystem guard reporting. No arbitrary paths or selectors exist.

**Previous guard binding completed:** the parent inspected the controller delta, independently
hashed the rebuilt PE and explicitly bound Python `CONTROLLER_SHA256` to
`5b6dd92057f5da32e0fe05385307d5bca5745a8c5a0f3362885ab390e5bd20a5`, matching
`artifacts/controlled-pitch-acceptance/build/trusted-repo-guard01-build.json`.
No digest was auto-adopted. Independent static review found no code blocker;
its stale-binding documentation finding is corrected here. Parent job15 then
passed the native positive case but FAILED the intended native negative case,
as detailed below. Prepared fixtures, failed startup01 evidence and all native
results remain preserved. The host-only correction in 3436690c did not change
that C source/PE or binding. The parent has now inspected the readiness delta, independently verified its new PE
and explicitly rebound Python to `30cc339be1551c1de506a252c8d08c9b16ce86ae476bf604c0bb7a3a910a396f`.
Independent static review accepted the delta. The single fresh startup03 attempt then FAILED (helper exit 1, 17.899 seconds): the child was already signaled with exit code 3 before cleanup. No further native attempt is authorized in this stopped diagnostic cycle.

## POSIX file-link refusal: host layer, not a relabeled native pass

Parent job15's positive `--check-paths native-e79ddb52-startup01` case exited 0
with all seven booleans true. Its negative fixture at `guard-internal-link01/fixtureA.ftm` was a
**valid relative POSIX file symlink** to
`../native-e79ddb52-startup01/fixtureA.ftm`. C also accepted that input, exiting 0
with all seven booleans true and empty stderr. **That negative FAILED and remains
FAILED.** Wine did not expose this POSIX link as `FILE_ATTRIBUTE_REPARSE_POINT`.
The eight portable C tests prove only behavior when Win32 supplies that flag;
they do not perform POSIX lstat and are not native Windows-reparse-negative proof.
No dangling-link, absolute-link or directory-junction substitute changes this fact.

The real startup pipeline now adds `validate_host_inputs(root)` on the Linux
host, immediately after `prepare(root, hashes)` in `startup_only`, before
`Startup.run()`, private credential/directory initialization, Xvfb/Wine Popen or
SDK activity. This read-only function checks only the fixed candidate and
`root/fixtureA.ftm`, requires a direct owned root under the canonical repository's
acceptance base, rejects traversal/outside boundaries, and reuses
`no_symlink_path` before file existence checks. POSIX leaf/parent symlinks are
rejected without resolving or following the link. Fixed hash checks and the
later native Win32 guard are unchanged. The 115-second/no-write/cleanup contracts
are unchanged; a host refusal occurs before any runtime resources exist.

A post-preparation refusal returns exit 2, empty stdout, and exactly:

```text
REFUSED: host input guard rejected candidate or fixture; owned preparation preserved.
```

Own fixtures/preparation evidence and link target remain unchanged. The root is
not reusable by the startup CLI. For the parent's one-shot existing-input
observation, call the public read-only Python function `validate_host_inputs(root)`
with the absolute existing startup01 root and the original guard-internal-link01
root. This function does not create/reuse a prefix or launch anything. After
narrow review, expected outcomes are normal return and ValueError respectively;
the parent completed both actual host observations: valid inputs accepted and the same POSIX link rejected, with target/link bytes and timestamps unchanged and zero Wine processes. Do not rerun the already-passed
native positive or relabel the failed native negative. Host rejection plus the
existing native positive validates the revised dual-layer pipeline, not native
Win32 detection of POSIX links. Parent startup02/job16 then FAILED, exit 1 in
19.094s: guards passed, child started, no ready event, then closed; no SDK/edit.
The old closed event discarded HANDLE/exit information and cannot establish
spontaneous exit rather than controller cleanup. Both failed roots stay preserved.

## Bounded readiness hypothesis and retained-HANDLE observations

Parent static inspection of the fixed a5f8c8... candidate found ASCII
`AfxFrameOrView140s`, plus dynamic `Afx:%p:%x` and `Afx:%p:%x:%p:%p:%p`
formats; UTF16 class literals were absent. This supports an exact additional
classifier branch, **not proof of the actual runtime window class**. No custom
class mismatch or missing DLL is established. The controller now accepts ONLY
exact `AfxFrameOrView140s` or its previous `Afx:` prefix, still gated by the
retained child's PID, visibility and no owner. No broader MFC prefix or selector,
extra window enumeration, timing, modal policy or cleanup change is introduced.

Existing ready/closed JSON events add only this bounded observability schema:

| Field | Type / meaning |
| --- | --- |
| main_class_kind | `mfc_frame_140s` / `afx_dynamic` / `none`; last accepted classifier branch, never raw class/title |
| input_idle_result | DWORD result of the existing 10000ms WaitForInputIdle: 0 success, 258 timeout, 4294967295 WAIT_FAILED |
| input_idle_error | DWORD immediate GetLastError, queried/emitted ONLY for WAIT_FAILED |
| readiness_failure | Closed only: `none` / `child_exited` / `modal_failure` / `main_window_missing`; sampled at readiness failure, modal flag takes precedence |
| pre_wait_result | Closed only: retained HANDLE zero-time WaitForSingleObject result |
| pre_signaled / pre_active | Strict booleans from pre_wait_result == 0 / == 258; both false for an unknown/failed wait |
| pre_exit_valid / post_exit_valid | Strict booleans: GetExitCodeProcess succeeded before cleanup / after existing close attempts |
| pre_exit_code / post_exit_code | DWORD, present only for the corresponding successful query |
| pre_exit_error / post_exit_error | DWORD immediate GetLastError, present only for the corresponding failed query |
| closure_method | `already_exited` / `wm_close` / `terminate`; actual existing operation attempted, not a success claim |

Ready carries class kind and input-idle fields. Closed carries all applicable
fields above plus its unchanged forced boolean. All process samples and the closed
record occur BEFORE CloseHandle. No new event/classification is added. Exit code
259 (STILL_ACTIVE) **alone is not evidence of an active process**; use the wait
observation. `already_exited` means no WM_CLOSE/TerminateProcess was issued; exit
can also be observed during the existing 5s wait, so consult the pre flags rather
than assuming it had exited before cleanup. `terminate` retains forced failure.
Python copies only these optional fields into sanitized startup.json controller
records; DWORDs require exact int (not bool), 0..4294967295, booleans exact bool,
and enums the listed strings. Malformed diagnostics reject before event/state
mutation; arbitrary titles, class strings and other payload data are not logged.
Old events without these optional fields retain their previous behavior.

RED: 48 tests, two intended failures: the actual old C predicate returned 0 for
the standard frame class; public fake protocol discarded the new observations.
All prior 46 passed. GREEN: 48/48 in 1.421s, no harness corrections. Additional
validator branches have GREEN evidence, not independent per-rule RED. Extracted
C proves classifier behavior and legacy/negative cases only; protocol tests use
fake pipes, not Wine. MinGW -Wall -Wextra -Werror build succeeded once; no native
execution. Evidence/hashes: `build/readiness-class01-build.json` under the acceptance
artifacts. The parent explicitly rebound Python to `30cc339be1551c1de506a252c8d08c9b16ce86ae476bf604c0bb7a3a910a396f` after reviewing the delta and independently hashing the PE; no digest was auto-adopted. The parent reran 48/48 focused tests successfully; actual runtime class and successful P1 remain unproved. Startup03 recorded `main_class_kind:none`, `readiness_failure:child_exited`, `pre_wait_result:0`, `pre_signaled:true`, `pre_active:false`, valid pre/post exit codes both 3, and `closure_method:already_exited`. The process had terminated before cleanup; no WM_CLOSE/forced termination caused this failure. Application exit code 3 is not, by itself, a root-cause diagnosis or Win32 path error. No SDK call or editing occurred. Preserve `native-e79ddb52-startup03/startup.json`; further work in this cycle is source-only.

## Completed startup03 invocation — failed; do not rerun

The host observations already passed. After narrow delta review, explicit PE
binding and parent static verification, use this fresh root, never either failed root:

```sh
artifacts/mcp-venv/bin/python tools/native_pitch_acceptance.py --startup-only --root artifacts/controlled-pitch-acceptance/native-e79ddb52-startup03
```

Do **not** pre-create that root or run `--prepare` against it first. Startup-only
constructs its own fixtures. Every existing root, including a failed earlier run,
is refused without mutation. Preserve failures rather than reusing their prefix.
The prior `prepared-e79ddb52` fixtures/manifest remain unchanged and are not used
as a runtime working directory. One parent attempt only, SAME 115s/C deadlines,
no SDK retry, broader modal clicks, display/prefix fallback or timeout increase.
If the same unexplained failure recurs, stop rather than begin another blind loop.

| Result | Exit | Public output / evidence |
| --- | ---: | --- |
| P1 succeeded, including normal tracker close | 0 | `P1 STARTUP PASS: read-only native startup and cleanup completed.` |
| P1/runtime/cleanup failed | 1 | `P1 STARTUP FAIL: see owned startup.json; no editing attempted.` |
| Pre-preparation safety refusal | 2 | Fixed `REFUSED:` diagnostic; no root/process effects |
| Post-preparation host-input refusal | 2 | Exact host-guard diagnostic above; own preparation preserved, no runtime effects |
| Default preflight or fixture-only preparation | 3 | Explicit NOT RUN, never launches |
| Reserved full `--run` | 3 | Full editing matrix not implemented; never launches |

A successful P1 still prints
`NOT RUN: full S1-S6 editing acceptance has not executed.`
`startup.json` records P1 PASS/FAIL separately from overall NOT RUN,
`editing_attempted:false`, elapsed time, verified build hashes, sanitized
subprocess diagnostics and controller classifications. It never contains fixture
credentials, the X cookie, the full environment or private configuration contents.
Preparation/report write failures use a separate fixed failure message and exit 1.

## What the executable path does

1. Validate both fixed tracker/controller hashes, SDK/tools, and a fresh direct-child
   lowercase-slug root. Reject symlink components, existing/dangling symlink roots,
   arbitrary paths and traversal before any process or writes. Select one display;
   existing X lock/socket means refusal, not replacement or retry. Xvfb itself owns
   the display reservation atomically; a racing collision fails this invocation.
2. Construct fixture A/B, then run `validate_host_inputs(root)` before runtime
   resource initialization or any process. Only after host input validation create mode-0700
   HOME/XDG/config/cache/data/runtime/temp, prefix and private directories. Environment is an allowlist constructed from
   constants/owned paths, not a copy of the caller environment. Override all six
   POSIX variables the official SDK otherwise inherits. No real DISPLAY,
   XAUTHORITY, Wine prefix, private config, API credentials or write opt-in is used.
3. Generate a mode-0600 standard-library Xauthority file (FamilyWild,
   MIT-MAGIC-COOKIE-1, fresh 16-byte secret). Spawn one owned Xvfb with
   `-nolisten tcp -auth OWNFILE`, never `-ac`. Verify an authenticated X11 setup
   on the newly selected socket. No display fallback or launch/authentication retry.
4. Bootstrap only the fresh `WINEARCH=win64` prefix through `wine regedit /S`.
   Set `WINEDLLOVERRIDES=mscoree,mshtml=` to prevent optional component installs.
   The registry import sets source-backed Dn-FamiTracker General keys
   `Check for new versions=0`, `Single instance=0`, `Wave preview=0`, and Sound
   `Volume=0`. Set fresh-prefix Wine `Drivers/Audio=""` to disable host audio.
   There is no invented native no-audio flag. No playback is requested.
5. Create fresh loopback port/token/config through the existing
   `dnft_bridge_config.load_config` invariants; config is mode 0600. Controller,
   tracker, probes and MCP receive only controlled environments. **No process gets
   `DNFT_BRIDGE_ALLOW_WRITE`, including the tracker.** Bootstrap/Xvfb do not need
   bridge credentials. The ordinary project/PROBAR-MCP launcher is never used.
6. Launch the external controller through Wine. It derives repository/candidate/
   fixture paths from its own fixed build location plus the validated slug, checks
   SHA-256 using system BCrypt, rejects reparse paths strictly below the trusted
   repository boundary, then calls `CreateProcessW`
   on only the fixed verified candidate with owned fixture A. It retains
   PROCESS_INFORMATION and places its suspended child in a kill-on-close job
   before resuming. No arbitrary binary/path/PID/HWND/message arguments exist.
7. Controller emits bounded JSON `started`/`ready`/`status`/`closed` events and
   accepts only `status` and `close` on stdin. Python never treats a Windows PID
   as a Linux signal target. Windows enumeration/messages filter the retained
   child's PID. No global keyboard, mouse, focus, broadcasts or editing commands.
8. Official project-venv MCP stdio performs exactly one each of `dnft_ping`,
   `dnft_status` (native document metadata), `dnft_track_context` and
   `dnft_edit_context`. Assert loaded/unmodified fixture A, two tracks/five
   channels/two frames/16 rows, actual raw first cell and refs `[0,1]`, opaque
   document identity and **native `write_enabled:false`**. There is no separate
   public `dnft_document` tool; status supplies document metadata. A parse failure,
   unexpected fixture, write-enabled gate, rejected read or timeout is FAIL.

## Owned dialogs, deadlines and cleanup

Only the two source-known audio diagnostics are dismissible:
`WASAPI error: Could not find sound device!` and
`WASAPI error: Could not open audio stream!`
(`Dn-FamiTracker.rc` IDS_SOUND_ERROR/IDS_SOUND_BUFFER_ERROR; posted from
`Source/SoundGen.cpp`). The visible dialog and controls must belong to the child
PID, have exact known static text and exactly one IDOK button. Each control
message has a timeout; controls/dismissals are capped. Every other owned modal
fails with `unknown_owned_modal` and the owned dialog class in the report, never
blind OK. No unrelated process/window is controlled or inspected for content.

The Python transaction has a 115-second monotonic limit (five-second margin
below 120), reserving 20 seconds for teardown. Display startup is bounded at 8s,
bootstrap at 45s, controller readiness at 22s, status at 3s, SDK reads at 18s;
all use the remaining work budget. SDK shutdown is bounded by the official SDK's
own shielded process cleanup. The controller also has its own 60-second lifetime.
There are no automatic MCP call or launch retries.

Every runtime exception enters cleanup. Send `close` first; the controller sends
bounded WM_CLOSE to its revalidated own main window, waits 5s, then, if necessary,
terminates **only its retained child HANDLE**, waits 2s and reports forced cleanup
as failure. EOF also closes the child. The job bounds abrupt controller exit.
Python shuts down only its retained Linux Popen handles, normally terminating its
own Xvfb last. Forced non-display Linux cleanup fails P1. No process-name kills,
global wineserver-k, system-wide enumeration/signals, parent/user tracker targets,
sudo, sandbox changes or global settings.

**Wine background-service limitation:** detached Wine services not represented by
retained handles are not enumerated or killed. Reports explicitly state this;
any inherited diagnostic pipe still open is flagged. The fresh prefix/root is
preserved for parent inspection. No claim of zero residual Wine services is made.
Diagnostic capture is memory-bounded and redacted before disk writes.

## Preparation and observed verification

The existing fixture constructors and all 19 prior preparation tests are retained.
FTM uses the literal 18-byte `FamiTracker Module` + LE u32 version 0x0450,
16-byte block IDs/version/length, PARAMS v6, HEADER v3, FRAMES v3, PATTERNS v4,
and terminal `END`. Four visible effects avoid v6 hidden-effect serialization.
Fixtures contain no instruments/samples and are never played.

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p test_native_pitch_acceptance.py -v
x86_64-w64-mingw32-gcc -O2 -Wall -Wextra -Werror -municode tests/native_pitch_controller.c -o artifacts/controlled-pitch-acceptance/build/native_pitch_controller.exe -luser32
```

New RED observation: the 21-test run had two errors because `--startup-only` was
not recognized. This proves missing CLI behavior only, not independent per-rule
RED for environment/cleanup internals. New runtime/SDK tests are explicitly
**fakes, not native proof**. They exercise environment/auth/config construction,
prelaunch no-effects, exact exits/messages, read-call allowlist, native-result
validation, each launch/SDK exception, forced-close failure, protocol rejection,
deadlines and diagnostic redaction. Fixture decoder's earlier correction budget
was not reset. New test-harness fixes corrected an accidental comparison against
legitimate constant `1` and over-escaped newline bytes in newly added pipe tests.

The worker's original 35-test focused suite passed; real controller cross-compilation passes with
`-Wall -Wextra -Werror`, empty stdout/stderr. Worker native execution remains zero;
parent's failed startup/diagnostic observations are distinguished above.
Exact commands, results and hashes are in the build evidence manifest. The parent then reproduced a controller-substitution defect with one failing public-CLI test and pinned `CONTROLLER_SHA256` to `5b970690aa8d1684d2e29585e8c61d068846178b2d50d166c74108382b5258c5`. Missing or changed controller bytes must be refused before root creation or any process. A rebuilt controller requires explicit review and rebinding; its newly observed digest is not automatically trusted. The regression also checks unchanged fixture bytes/filesystem and that runtime dispatch is never called.

The boundary correction adds eight tests executing the exact extracted C guard
under a POSIX `GetFileAttributesW` shim, not a toy guard or git-history fixture.
The RED run had 44 tests and 18 expected assertion/subtest failures, including the
external reparse refusal and unwanted ancestor reads. GREEN is 44/44, retaining
all 36 preparation/pin checks. Tests assert exact exit/stdout/stderr, queried
components, restored path buffers and unchanged temp files; they cover internal
directory/leaf reparses, missing descendants, outside/prefix lookalikes, traversal
and aliases. This is portable branch evidence, **not Wine-native proof**. The
read-only mode's parent observations are now known: native positive passed and
POSIX-file-link negative FAILED. Windows-reparse rejection remains modeled, not
natively proved.

The additive host correction has one public-main RED: after normal preparation,
a valid relative POSIX fixture link incorrectly yielded mocked P1 PASS/exit 0
instead of refusal. The direct-function boundary test also initially reported the
missing API; that is not separate deep-rule behavioral RED. GREEN is 46/46, with
all previous 44 tests retained. The public regression asserts exact refusal,
no runtime/Popen/SDK calls, no link-following existence check, unchanged target
bytes/mtime and post-injection filesystem snapshot, and preserved own preparation.
Additional host cases cover valid files, missing inputs and outside/traversal
boundaries. Runtime is mocked; real links/lstat run only in OS-temp test state.
No actual old artifact root, Wine prefix, private config or native PE was touched.

**Coverage:** S4 adds authoritative POSIX input confinement to the real startup
path; S6 records incremental tests and the failed native negative honestly. Parent
already explicitly bound `CONTROLLER_SHA256` to the unchanged
`5b6dd92057f5da32e0fe05385307d5bca5745a8c5a0f3362885ab390e5bd20a5` and accepted the
C guard by independent static review. This Python addition has passed narrow
review and actual host observations. The second P1 attempt passed the guards and created the candidate process, but readiness was not recognized (19.094 seconds; helper exit 1), with no SDK reads or edits. Its final closed event may represent an early child exit or controller-initiated cleanup. The Windows child exit code and pre-cleanup state were discarded; neither spontaneous exit nor successful MFC initialization is established. P1 remains FAILED; no automatic retry.
S1–S3/S5 editing, preservation, conflicts, no-op/undo/redo, B1/B2 and replacement
load remain entirely outside this startup-only unit; full S1–S6 acceptance is NOT
RUN. No source inspection, fakes, compilation or tool availability substitutes
for those native results. Parent owns full-suite and independent safety review.
