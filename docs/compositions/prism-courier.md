# Prism Courier

**An original 12-frame 2A03 piece is loaded in the current tracker document, ready for human playback. It has not been saved or auditioned by the agent.** The working title is descriptive here; native song metadata was not renamed through an unsupported API.

## Musical design

- **Length:** 12 frames × 64 rows, 48 bars; approximately 76.8 seconds per loop at the existing tempo 150 / speed 6.
- **Center:** E minor, with a Dorian A7 lift, borrowed Cm6, and half-diminished/dominant tension.
- **Motif:** a syncopated rising E–G–B call followed by a descending answer; developed through altered endings, register changes and a short sixteenth-note climax rather than copied game melodies.
- **References:** energetic pulse-led action, colorful harmonic turns and playful staccato rhythm; no transcription of Mega Man, Touhou or Mario themes, and no claim to know the user's unprovided leitmotifs.
- **Loop:** the final B7 turnaround returns to the introductory Em9 through native frame-order looping; no global effects or tempo changes were inserted.

| Frame (hex) | Role | Four-bar harmonic route |
|---|---|---|
| 00 | Introductory call | Em9 · Cmaj7 · Am7 · B7 |
| 01 | Main theme | Em9 · Cmaj7 · Gmaj7 · Dadd9 |
| 02 | Dorian variation | Em9 · A7 · Cmaj7 · B7 |
| 03 | Answer | Gmaj7 · D/F# · Am7 · B7 |
| 04 | Register lift | Em9 · Cmaj7 · F# half-diminished · B7 |
| 05 | Open, lighter bridge | Cmaj7 · Dadd9 · Gmaj7 · Em9 |
| 06 | Borrowed-minor bridge | Am9 · Cm6 · G/B · B7(b9) |
| 07 | Development | Am7 · D7 · Gmaj7 · Cmaj7 |
| 08 | Climax | F# half-diminished · B7(b9) · Em9 · B7 |
| 09 | Reprise with changed arpeggios | Em9 · Cmaj7 · Gmaj7 · Dadd9 |
| 0A | Resolving answer | Cmaj7 · Am9 · B7(b9) · Em9 |
| 0B | Loop turnaround | Cmaj7 · Dadd9 · F# half-diminished · B7 |

## Existing instrument roles

Pulse 1 uses slot **07, PULSE 2**, for the articulated lead. Pulse 2 alternates **0A, PULSE**, **01, ACORDE 2**, and **08, PULSE 3**, between arpeggios and bridge answers. Triangle bass uses the existing unnamed slot **00**. Noise combines **04, NOISE 2**, **05, NOISE 3**, and **06, NOISE**, for kick-like, snare-like and closed-hat roles. Eight existing slots are used; their definitions were not edited. DPCM is deliberately unused.

## Observed verification

Current document identity: `3398d1916ff7c6429d2b63186e9f4da0`, track 0. The human had prepared a blank one-frame, five-channel module with twelve imported instruments. No existing music was overwritten.

- One structural transaction inserted eleven frames, giving unique patterns 00–0B in each channel.
- Twelve accepted cell batches wrote **2,263 cells**, including **1,383 pitched/noise onsets** and explicit note halts for articulation. Each batch changed 140–204 cells.
- Each immediate full-frame raw readback matched the precomputed score. A separate final sequential capture matched **all 3,840 cells** and the complete physical frame structure.
- All **768 DPCM cells** remained canonical empty. Tempo/speed, one-track count and 64-row length were preserved.
- Twelve instrument catalog entries and all thirty queried macro records matched their initial captures. Unqueried definition fields and hidden note rows are not claimed to have been independently byte-audited.
- Aggregate raw-cell SHA256: `5cbccabfc887ddaab18958c4a6fc3139e10d4e4b864c2d5ca844630be100a9f9`.

The first 174-cell request was rejected atomically with `out_of_range`, before any notes changed: the composer had encoded ordinary noise notes below native index 16. Diagnosis located the native requirement **16–31**. The original score/error/ledger remain retained. A separate corrected revision offsets the intended noise periods by 16; the noise-contract check was observed **RED (exit 1) → GREEN (exit 0)**. The human explicitly authorized one additional corrected frame-00 attempt, which passed; all remaining frame batches passed once. Total: fourteen native attempts, thirteen successful actions, one recognized rejection, no identical resends or UNKNOWN outcomes.

All tracker queries and edits in this composition were sequential. No Save, playback, keyboard automation, instrument/macro mutation, private configuration access, compilation, workflow or publication was performed. The document remains modified and unsaved for the human to audition and preserve. Musical listening quality, hardware playback and composition Undo/Redo were not tested or claimed.

## Local record

- Specification and log: `odd/tasks/prism-courier.md`.
- Original preflight, rejected score/request and diagnosis: `artifacts/compositions/prism-courier-3398d191/`.
- Applied score, per-frame guarded transactions, readbacks and final verification: its `revision-01/` subdirectory.

The saved plans are recovery evidence, not an instruction to replay mutations. Existing exclusive attempt ledgers remain consumed; any further musical changes need fresh snapshots and the human's requested scope.
