# Oversized tool terminal records

An actual Fish Sort `exec` call completed after 3.5 seconds. Its terminal output
contained an image and occupied 2,180,886 bytes, exceeding the existing 2 MiB
record display limit. Skipping the entire record left its matching call pending
while the chat legitimately continued other work.

The size limit remains. An oversized completed line may now project only its
terminal identity and an explicit omitted-output placeholder. A strict bounded
16 KiB JSON header must establish top-level `response_item`, an allowed tool
output subtype and exact `call_id` before `output`. Reordered, duplicate or
unrecognized headers are rejected. No IDs are searched inside text or images.

The output is then structurally validated in 64 KiB UTF-8 chunks without storing
string values/keys or decoding base64. Nesting is bounded at 64. The trailer must
close the payload/root, allowing only the known optional Desktop passthrough and
root metadata objects within a 16 KiB trailer. Duplicate terminal metadata,
unknown trailer fields, malformed JSON/UTF-8, overdeep records and incomplete EOF
fail closed. The original actual output validated in approximately 229 ms on this
host; no source or running cache was modified by that read-only check.

The normal record consumer closes only the exact matching open call. Indexed
history and full-call replay use the same validated projection, so expanding the
activity preserves the known completion and omitted-output explanation. The
existing skipped-record counter, partial EOF behavior and oversized compaction
handling remain intact.

Cache schema version is unchanged. Only old checkpoints without the new metadata
marker, with skipped records and open tool calls, are rejected for authoritative
source replay. Unrelated checkpoints remain warm. Newly saved checkpoints carry
the marker and preserve the exact terminal sequence/history offsets.

Focused tests cover both output variants, exact/different IDs, body-embedded IDs,
malformed/reordered/duplicate metadata, Unicode boundaries, full opaque JSON,
partial EOF completion, next-line parsing, history/full-call/cache restoration
and targeted old-cache invalidation. Partial-record progress, overview and the
existing 21 MB persistent-cache regression also pass. Runtime deployment and
post-reload API readback are owned by the root release task.

## Installed 0.1.23 readback

The affected rollout was approximately 375–377 MB. Targeted old-cache rejection
therefore produced a real initial replay; early `loading` responses with no
pending calls were not evidence of a failed fix. An isolated read-only parse of
that exact source took 10.9 seconds, while the live background collector shared
its work budget across sessions. No live cache was manually deleted or changed.

The installed backend later returned `data_ready: true`, status `running` for
the chat's legitimate newer work, and no pending calls. An exact expanded-call
GET for `call_279d39a52a1949419e177cd6186fc97e` then returned HTTP 200,
`done: true`, `pending: false`, and the 51-character omitted-output explanation.
This confirms both the overview lifecycle and expanded activity projection on
the installed backend, rather than inferring success from tests alone.

Evidence: `work/oversized-terminal-023-ready-samples.json`,
`work/oversized-terminal-023-fullcall-readback.json`, and
`work/oversized-terminal-023-readback-diagnosis.json`.
