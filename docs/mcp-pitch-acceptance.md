# Read-only native startup acceptance (P1)

**`--startup-only` now implements one native startup/observation/close transaction.**
It is not a pitch-edit acceptance runner. The implementation is cross-compiled
and tested through fakes; the worker has launched **zero** Wine, Xvfb, controller,
or tracker processes. Independent parent safety review must precede the first run.
No production bridge, MCP adapter, launcher, settings or audio code is changed.

## Parent invocation after safety review

From the repository root, using this exact fresh, currently unused root:

```sh
artifacts/mcp-venv/bin/python tools/native_pitch_acceptance.py --startup-only --root artifacts/controlled-pitch-acceptance/native-e79ddb52-startup01
```

Do **not** pre-create that root or run `--prepare` against it first. Startup-only
constructs its own fixtures. Every existing root, including a failed earlier run,
is refused without mutation. Preserve failures rather than reusing their prefix.
The prior `prepared-e79ddb52` fixtures/manifest remain unchanged and are not used
as a runtime working directory.

| Result | Exit | Public output / evidence |
| --- | ---: | --- |
| P1 succeeded, including normal tracker close | 0 | `P1 STARTUP PASS: read-only native startup and cleanup completed.` |
| P1/runtime/cleanup failed | 1 | `P1 STARTUP FAIL: see owned startup.json; no editing attempted.` |
| Prelaunch safety refusal | 2 | Fixed `REFUSED:` diagnostic; no root/process effects |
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
2. Construct fixture A/B and mode-0700 HOME/XDG/config/cache/data/runtime/temp,
   prefix and private directories. Environment is an allowlist constructed from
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
   SHA-256 using system BCrypt, rejects reparse paths, then calls `CreateProcessW`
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
`-Wall -Wextra -Werror`, empty stdout/stderr. Native execution remains zero.
Exact commands, results and hashes are in the build evidence manifest. The parent then reproduced a controller-substitution defect with one failing public-CLI test and pinned `CONTROLLER_SHA256` to `5b970690aa8d1684d2e29585e8c61d068846178b2d50d166c74108382b5258c5`. Missing or changed controller bytes must be refused before root creation or any process. A rebuilt controller requires explicit review and rebinding; its newly observed digest is not automatically trusted. The regression also checks unchanged fixture bytes/filesystem and that runtime dispatch is never called.

**Coverage:** S4 default-closed startup gate/isolation and S6 executable acceptance
preparation are implemented for P1. Actual P1 proof awaits parent review/run.
S1–S3/S5 editing, preservation, conflicts, no-op/undo/redo, B1/B2 and replacement
load remain entirely outside this startup-only unit; full S1–S6 acceptance is NOT
RUN. No source inspection, fakes, compilation or tool availability substitutes
for those native results. Parent owns full-suite and independent safety review.
