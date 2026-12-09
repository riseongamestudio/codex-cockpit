# Existing Codex Desktop integration boundary

The current Windows Desktop bridge is a local, version-sensitive app-tools
named pipe. `app/external_desktop.py` uses only the endpoint published by the
existing bridge registry (`codex-host.json`) or the process environment
(`CODEX_APP_TOOLS_PIPE_PATH` + `CODEX_THREAD_ID`). It never reads auth files,
copies cookies, starts `codex`, writes rollout files, or starts a second agent.

Before sending, it calls framed JSON-RPC `tools/list` and accepts a route only
when the catalog contains `send_message_to_thread` whose schema has string
`threadId`, `hostId`, and `prompt`, whose host schema permits explicit `local`. It then
calls `tools/call` with the exact user text:

```json
{
  "arguments": {"threadId": "<selected>", "hostId": "local", "prompt": "<exact text>"},
  "namespace": "<catalog namespace>",
  "tool": "send_message_to_thread",
  "threadId": "<verified Desktop context>",
  "callId": "cockpit-call-<operation UUID>",
  "turnId": "cockpit-turn-<operation UUID>"
}
```

`DesktopAdapter.capabilities(id)` reports `can_send: true` only after this
catalog check. `can_respond` is deliberately false: the current Desktop
app-tools catalog exposes no approval, request-answer, elicitation, or
server-request response tool. A normal `send_message_to_thread` call cannot be
used as an approval response.

Writes have an operation UUID. Accepted writes are returned once; transport
loss becomes `delivery_unknown` and the same operation is locked until the
caller inspects the selected Desktop chat. The adapter never retries a submitted
write. Multiple registered Desktop pipes are rejected as ambiguous rather than
guessed. The adapter keeps a bounded in-memory ledger; the Cockpit caller should
persist its own operation receipt if it must survive restart.

The official app-server contract does define ordinary input and approvals on a
shared app-server connection. `thread/resume` reopens a stored thread and
`turn/start`/`turn/steer` submit input; approval responses must be JSON-RPC
responses to the original server-request ID on the same authoritative live
app-server instance, through the subscriber receiving the request/replay. App-server
documentation states that requests include `threadId` and `turnId`, and that
only capable clients receive/answer approvals. The open-source server keeps
pending callbacks by request ID plus recipient/capability information, filters human-approval replies
to registered capable connections, and replays pending requests only to an
eligible reconnecting connection. This is why writing a synthetic approval into
history, sending an ordinary chat message, or guessing a request ID would be
incorrect. See the [app-server protocol](https://learn.chatgpt.com/docs/app-server)
and the upstream [outgoing request/replay implementation](https://github.com/openai/codex/blob/main/codex-rs/app-server/src/outgoing_message.rs).

The installed Desktop process currently runs its app-server over its own stdio
child (no public `--listen` endpoint was observed). The Desktop application
source includes a `CODEX_CLI_PATH` executable override, but that is a runtime
selection hook rather than a documented external-client attachment contract.
The current code removes the Windows registered-core/sandbox metadata for an
override and only adds `features.windows_sandbox_service=true` for the bundled
core path. The optional [Desktop relay](desktop-relay-stage.md) preserves the original
engine and uses the public service feature flag. It requires a reviewed
configuration and a future Desktop startup; current private stdio connections
cannot be retrofitted. Metadata probes on the tested host reported sandbox
service readiness `ready`. Native Desktop UI response verification remains
separate from those protocol and readiness checks. It must not silently patch the signed app, restore private
environment metadata, or claim that an independently started app-server is the
existing Desktop chat.

The current adapter and fixtures cover exact-host catalog validation, raw prompt
delivery, unknown-write locking, duplicate operation handling, ambiguous pipe
rejection, access denial, and no-live-message behavior:

```text
python tests/verify_external_desktop.py
```

For controlling the current Desktop host from an actual phone, OpenAI also
documents [Remote connections](https://learn.chatgpt.com/docs/remote-connections)
and [Codex on mobile](https://learn.chatgpt.com/docs/mobile). That separate,
supported route pairs the ChatGPT mobile app with the same-account Desktop host
and supports sending, answering and approvals. Availability depends on account,
workspace and rollout. This adapter does not activate Remote Control or reuse
its credentials; Cockpit cannot claim those phone-app capabilities as its own.
