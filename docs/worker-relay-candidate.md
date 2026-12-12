# Worker Relay candidate — opt-in, not shipped in020

The worker transport is a separate candidate. Running019, staged020, release020,
Main's files and the active review/configuration are not changed by this source.

## Reviewed activation

The packaged candidate uses the existing Desktop console entrypoint and reviewed
activation plan. Add this optional boolean to the candidate plan only after its
worker registration/gateway review:

```json
"workerEventsEnabled": true
```

Omitting it or setting `false` retains ordinary Relay behavior, with worker
capabilities absent and worker endpoints unavailable. Strings, numbers and null
are invalid. No environment variable enables the feature.

Desktop must launch the candidate helper as its original app-server transport,
with the existing reviewed engine/hash/gates. The supported argument shape is:

```text
CodexDesktopRelay.exe --plan <reviewed-candidate-plan.json> -- app-server
```

This describes Desktop's launch, not a standalone service that can own an already
running Main. Selecting the candidate or changing its live plan requires a
coordinated future Desktop restart; this work does not perform those steps.

When the flag is true, startup first verifies that the reviewed protocol baseline
contains `turn/start.toolOutput`, then runs the existing model-free bundled-engine
upgrade checker. That checker regenerates experimental schemas, validates the
whole contract plus a separate worker paging contract, and checks isolated
initialization/sandbox readiness. The separate worker contract covers
`TurnStartParams`, `ThreadItemsListParams` and `ThreadItemsListResponse`; it must
be packaged alongside the general contract. It does not alter the020 baseline.
Failure
does not expose worker support. Existing fallback keeps the native child on its
ordinary transport instead of changing its policy or inventing caller identity.

## Private gateway contract

Authenticated loopback status advertises `worker_events:true`,
`worker_events_protocol:1`, `worker_tool_output:true`, `epoch` and `alive` only
when the worker gate is enabled. The privileged gateway owns registration and
the durable WAL; workers never receive the Relay registry credential.

- `POST /v1/worker/target`: `{epoch,main_thread_id}`. Reads the exact target with
  `thread/read`, requiring a loaded idle/active, non-agent Desktop main thread.
  It never resumes or starts a thread.
- `POST /v1/worker/event`: `{epoch,event_id,worker_thread_id,main_thread_id,
  payload_hash,envelope}`. IDs and hash must match the canonical registered
  envelope. Native parameters contain only `threadId`, empty `input` and
  `toolOutput` named `cockdex.worker_event`; no human input, borrowed context,
  permission or model override is used.
- `POST /v1/worker/history`: the same exact event-bound request, read-only. After
  target metadata validation (`thread/read` with `includeTurns:false`), it reads
  `thread/items/list` newest-first with `limit:100`, at most4 pages/400 items and
  a6-second total deadline. Each reply retains the existing8MiB native frame
  guard. It never loads full Main history, including on very large chats. It
  examines only authoritative `ThreadItemEntry.item` with a native `turnId`.
  Only the
  matching `cockdex.worker_event` with the complete immutable envelope/hash is
  returned. Other history text never crosses this endpoint. Missing, partial,
  oversized, identity-mismatched or unreadable history remains uncertain and
  never licenses a resend. The privileged gateway resolves the stored event;
  workers cannot supply their own history as proof.

Duplicate JSON keys in native evidence are rejected. Cursor stalls, exhausted
page/time budgets, missing or oversized pages remain uncertain; none authorizes
a replay. Focused fixtures explicitly fail if recovery requests full history.

A successful native protocol response yields `accepted:true` and the exact event,
worker, Main, epoch and returned turn ID. It does not prove that Main read or
finished processing the event. Distinct synthetic engine fixtures cover idle
start and active queue behavior; no live Main delivery has been tested here.
Public semantics: [App Server, Start a turn](https://learn.chatgpt.com/docs/app-server#start-a-turn).

Proven pre-dispatch or explicit native rejection is typed. Transport loss,
oversized/truncated native replies and malformed acknowledgements remain
uncertain and retain an owner tombstone; the same event is not automatically
replayed. A local parse/size failure is not represented as a native rejection.

Focused checks: `tests/verify_worker_relay.py`; the small2770 generated schema
projection under `tests/fixtures` is portable evidence for the feature shape.
Real engine compatibility remains a mandatory activation check, not replaced
by that fixture or a schema-presence assertion.
