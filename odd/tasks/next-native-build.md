# Next native build: pending items
Collects work deferred until the next native compilation (Windows CI build plus live Wine acceptance), so native changes share one build cycle. Not started; each item becomes its own feature document when authorized.
Branch: to be decided when started. Delivery: one feature per item; they share only the build/CI cycle.

## Specs
S1. User (2026-12-14): "deja como pendiente para la siguiente compilacion el formateo de los canales". Channel-aware cell input: let agents write Noise as a value 0..15 instead of the raw note/octave encoding, validated natively against the channel type so a noise value sent to a pitched channel is rejected instead of being stored as a pitched note. The adapter alone cannot do this safely: it does not know channel types without an implicit read (see Log L2). Current mitigation: published channel guide and noise table (`tools/dnft_mcp_cell.py` `CHANNEL_GUIDE`).
S2. User (2026-12-14): "junto con lo que sera el propio GUI agentico para prompts". An agentic prompt GUI inside the tracker. Scope, design and security model not yet specified; requires its own exploration and product decisions before implementation.

## Tasks
- T1 | S1 | parent inline | code done, branch `feat/mcp-noise-value` | Native channel-aware noise input + adapter field + tests + docs. Pending: Windows build and live acceptance, shared with T2.
- T2 | S2 | not started | pending | Explore and specify the agentic prompt GUI before any implementation.

## Log
L1. User request verbatim: "commitea. y si, deja como pendiente para la siguiente compilacion el formateo de los canales, junto con lo que sera el propio GUI agentico para prompts, no se que te parezca."
L2. 2026-12-14 context: an adapter-only `noise: 0-15` field was rejected because a value sent to a pulse channel would silently become a pitched note (D-2 for noise A). Safe options: implicit channel-type read (breaks "no implicit reads") or native validation (needs build). Guide-only text change shipped instead; full Python suite 315/315 OK.
L3. 2026-12-22 User verbatim: "noise por canal y GUI agentico creo que pueden ser en un mismo instante. lo de pro cerrar debemos atenderlo". T1 and T2 share the same native build; T2 still needs its product decisions before implementation. The open items of `mcp-audio-render.md` are closed first.
L4. 2026-12-23 User verbatim: "mientras tanto, empecemos con el noise por canal y GUI agentico". T1 design: `changes.noise` 0..15 travels as note byte 16+v with octave 0, a value every earlier build rejects as out_of_range; the native side checks the channel, answers inapplicable outside Noise and stores the usual note/octave. RED 1 native + 2 SDK errors -> GREEN. Full suite by module, 5 in parallel on 4 cores: 402 tests, two modules hit fixture time limits and both passed when rerun. frame_batch_compat allows exactly the new field.
