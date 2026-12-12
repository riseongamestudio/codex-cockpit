# Active Cockdex work, 2026-12-12

The overall goal is unfinished. Do not claim all requirements complete.
Current detailed evidence: [validation020](validation-020.md),
[original native019](validation-019-native.md),
[29-message request audit](request-audit-2026-12-12.md),
[older requirements](older-request-audit-2026-12-12.md).
Historical018/019 snapshots are not pending restart instructions.

## Latest direct user steering (ongoing)

- Real phone is Android0.1.16 (human read from Settings). New PC UI shows image/file
  controls but016 lacks native file chooser. Actual020 emulator taps both pickers
  pass. User also reports Check Updates falsely says latest: it reused PC's
  version comparison; live release cache was0.1.5/currentPC0.1.20/availablefalse.
- New updater code compares actual native UA version and includes a bundled
  official signed APK. New release APK0.1.20/code21 SHA256
  ae8c4de7e86b5452f7aa943061d3040bbfa6f3224e5438294fc0fa1e59600431,
  cert7da537…2a5. `scripts/stage-android-update.py` verifies signer/package/release
  manifest and bundles fixed files under ROOT/android. Public read-only
  /api/android-update and /download/Cockdex-android.apk expose only app binary.
  Already installed first updater build and verified binary bytes/hash; subsequent
  fix for cross-site app-to-browser downloads is SOURCE ONLY until next build.
  Private APIs keep their cross-site guard. Latest native adds Attachments/1 UA
  and truthful chooser errors/callbacks; installed debug5558, not OPPO.
- Legacy016 update UI runtime on emulator (UA simulation, actualAPK020) offers020
  and opens browser. Emulator lacks Tailscale DNS; injected own127alias/ADBreverse
  then exposed public-route403. Root fixed exact public routes to request_origin
  only; focusedHTTPtests pass. Await fresh build/install and device retry.
  Agent pairing_route_review handles own5558; no real phoneADB connection.
- USER: needs per-chat agent list and ability to enter/operate agent threads.
  AgentThreads backend + /api/control/agents and shell Agent panel source exist,
  focusedtests pass. Current child old-date loading/native metadata classification
  being implemented by native_approval_audit. sender_collaboration_review adds
  capability-gated native interrupt (new staged helper only; old019 unsupported).
  Keep children out of ordinary session cards; actual navigation/actions proof
  not yet claimed. Root owns Session incoming parser/index.html.
- USER: cannot see incoming cross-chat messages. Root integrated exact host
  incoming extractor into Session as kind=collaborator (generic label, transport
  source only), dedups real fco mirror IDs, keeps distinct equal messages, bounded
  warm-cache tail migration without full cache/index invalidation, full lazy
  expansion and renderer. `verify_incoming_history.py`, detailUI, overview and full
  message suites pass. SOURCE ONLY until next build. Needs actual original message
  runtime proof; latest Planka incoming about Dropbox is a real candidate.
- Planka requested concrete Dropbox status. Root verified exact chat and replied
  truthfully: upload not fixed/no verified recovery yet, native URL verifier still
  blocks observation. Promised own safe upload-control probe before any new
  recovery instruction; do not alter verifier/close Planka forms. This remains a
  follow-up after immediate Cockdex update/agents/messages bugs.

## Current runtime

- The user has already restarted. Do not ask for another restart or stop Codex.
- PC UI/backend0.1.20 is installed, including notification preferences and
  canonical Cockdex.NativeWindow IPC identity. Frozen empty-profile smoke passed.
- Emulator5558 uses Android0.1.20/code21 with route fixes. Debug and signed release
  built. Do not touch Redmi, other emulators or request OPPO repeatedly.
- Actual owner still runs reviewed frozen Relay0.1.19; native send/images/reply
  are available in this original root. Helper0.1.20 is staged separately for a
  normal future launch; active019 and its registry remain unchanged.
- New helper passed real engine2770 metadata/sandbox/auxiliary/automatic-upgrade
  probes. New titled multi-select needs that staged helper; it is not active now.
- Authenticated LOCAL status intentionally reports push_available:false. Local
  health is push_diagnostics.available:true; do not diagnose FCM broken from the
  phone-only field. Auth storage is canonical ~/.cockdex; no raw cookies in reports.
- Native async call4225c7cf05df4c959ff13c9a7cfd11dd was answered by actual Android020
  UI, exact original tool reply reached root, spinner/wait/form removed3514ms.
  Report work/native-020-async-runtime.json. This is not a security approval proof.

## New user requests in this continuation

3. Navigation: all-sessions -> open chat -> Back must return to the exact list
   screen and scroll position. Broader route/overlay history must be coherent.
   Agent sender_collaboration_review owns JS navigation stack + tests. Root
   Android handleBack prefers CockdexNavigation.back(), checks navigation generation
   and origin before applying asynchronous callbacks, and only falls back to prior
   same-origin WebView history for older served UI. Debug/signed release built;
   latest APK and PC/backend navigation installed. CLI wall/medium scroll120 ->
   real card -> hardwareBack already returns exact overview120 instead of HOME.
   Actual Android Desktop/rows/search, Settings/filter/drawer/info/image, Accounts/
   Stats, Forward and warm/repeated notification intents all PASS. Same-chat
   notification hashes coalesce without extraBack. Warm+repeat -> oneBack restores
   CLIwallmedium scroll120; native screenshots show no stuck loader. Aggregate
   work/020-navigation-runtime.json; Windows actual backend/view419.82px scroll
   proof work/navigation-windows-020-runtime.json. Source/frozen/executable/assets
   verified current. Device released rootselected/no drafts/prefsTRUE.

1. Settings for questions/approval notifications and task-completion notifications.
   Desktop defaultOFF/OFF, phone defaultON/ON, independently stored per device.
   Implemented UI + authenticated GET/POST /api/control/notification-preferences;
   per-phone preferences live in paired canonical auth sessions, not IP/alias;
   desktop separate notification-preferences.json. FCM filters on actual delivery,
   old alert polling respects opt-out, resolution messages always retire old alerts.
   Windows gates queued+delivered show events without suppressing phone pushes.
   Error rollback and strict boolean/CSRF/device-isolation tests pass.
   PC build INSTALLED. Actual served Windows UI/backend toggle/persistence test
   PASSED and restoredOFF/OFF: work/notification-preferences-windows-runtime.json.
   Android actual settings/reload test PASS, original questionsOFF async reply reached root; no matching notification in23.687s bounded observation. Both phone preferences restoredTRUE/TRUE. work/020-android-notification-prefs-runtime.json.
2. Same paired PC changing network must auto-connect without selecting a new
   network profile. Android now feeds newly discovered exact-ID candidates into
   HMAC/auth proof flow, queues candidates while recovery busy, periodically checks
   foreground health, keeps a healthy current origin stable. Java checks pass;
   owned instrumentation using actual HMAC/auth recovered an unremembered live
   candidate while busy in4982ms. Fixture: same host/different port, injected
   discovered callback, not actual mDNS packet or physical network switch.
   work/new-network-020-runtime.json PASS; own testAPK removed. Agent
   Final Android debug installed in-place, authenticated/root+canonical pairing unchanged. Duplicate-address setup row suppressed; saved canonical row remains. work/android-020-final-install.json.
   Candidate names/hostnames never establish identity. No native production test hook.

## Latest real proofs and legacy cleanup

- Android020 missing-current-cookie with a valid alias: same-process resume,
  cold start and notification deep link all recover without new pairing;
  exact PC/proof unchanged, correct root hash. work/pairing-route-020-runtime.json.
- Real served UI + backend in owned visible Windows WebView2: one owned pair
  request auto-opens dialog, badge survives Back, clicking badge reopens, UI Reject
  resolves exact request and clears badge. No real phone pairing granted.
  work/pairing-visible-020-runtime.json. This is not the existing native window.
- .codex-acc2..5 absent. Installed/data/startup paths use Cockdex. Legacy
  CodexPoolMonitor.NativeWindow IPC name was found, fixed, tested, built/installed.
  Historical migration/fallback string readers remain intentionally compatible.
- Weekly-only quota factor7 and weekly-backed green/min(hourly,weekly*7), blocked
  orange remainder have focused regressions; served assets match source.
- Original019 native sends/images/file picker, actual Windows bitmap+file/video
  Ctrl+V, source-filtered chat sync, long input digest/outbox cleanup, quote reply,
  collapsed one-line227-char command, scroll-prefetch and work grouping all PASS.
- Original root completion -> FCM notification3288ms with Android HOME and PC tray.
  work/original-completion-019-runtime.json. Observer1752 finished; do not restart it.
- Receipts use complete-input digest, bounded80 compact user records independent
  of tool tail, preserve distinct identical native IDs and late image metadata.
  Clone source-offset index on enrichment to preserve published snapshots.
- Latest95-line QA received in root. Found Xem thêm only unclamped a truncated
  preview. Implemented explicit lazy full visible-message API/read+UI, exact
  history version/source identity and no analysis/tool access; bounded preview
  remains4000, cache8 expanded messages. New API/UI+overview/detail tests passed,
  Windows final build installed/smoked. Actual Android original95-line expansion
  PASS:2history scroll rounds, actual Xem thêm click,3935->5771 visible characters,
  all95lines+complete ending+line94 visible. Busy feedback and cached re-expand
  PASS. Root visually reviewed screenshot. work/020-android-long-message-runtime.json.

## Genuine remaining limits

- Fresh bundled2770 server schema audit found a legitimate standalone MCP form
  may omit turnId or set null. Source fixed narrowly for elicitation, exact native
  request/thread/instance identity retained; ordinary questions still require a
  turn. New frozen helper020 rebuilt/probed/staged, not active. New SHA256
  85bb36546f6b23813b588a7f47a12f958b6ed67565e783fc4629c28357c731b4.
  Native provided defaults and four typed formats are handled without string
  normalization. Explicit custom modes now use offline JSON Schema validation
  and structured nested/array/nullable controls. Generic URL consent has a
  separate capability and external browser path. Frozen packaged-resource
  self-check and both capability endpoints passed with the real2770 engine.
  Source Python/UI and native layout checks passed; UI/backend rebuilt, smoked
  and installed, preserving loaded019. New helper is staged, not active. Original
  extended/URL/security approvals are not proven by isolated fixture tests.
  See native-form-coverage-020.md and url-elicitation-coverage-020.md.
- Latest optional native permission response supports omitted scope and exact
  strictAutoReview bool/null/omission. Frozen capability/status/pending probes
  pass; source validates exact JSON subprofile types and no expanded grants.
  No UI policy selector was invented: Desktop derives this field from private
  gate/work-mode context absent from public request/thread/turn schemas.
- Reconciled old delete request132/133: original preview+UUID read receipt,
  deleted=true native receipt and one-entry controller cleanup agree; current
  supported read_thread and read-only native state confirm absent. Do not delete
  another chat. work/old-time-chat-reconciled.json.
- Current installed tray+backend sample35.7s: total0.358% CPU over32 logical cores,
 239.5MiB private memory, no renderer. Browser-like gzip HTTP desktop route was
 13.5-27.1ms/7.9KiB; all-source brief69-85.7ms/405KiB. This is bounded local
  resource/HTTP evidence, not proof of all global input latency or leaks.
- Real UDP mDNS attempt21 packets on emulator eth0 produced zero NSD queries or
  callbacks. Current cellular/NAT topology cannot establish LAN packet recovery;
  synthetic service/cookies/testAPK cleaned, canonical pairing/cookie unchanged.
  Do not relabel earlier injected-callback proof as real packet discovery.
- Owner-bound runtime-status publication now prevents a fallback/probe from
  overwriting a different active owner's diagnostics. Reader ignores conflicting
  old singleton diagnostics. Source and frozen/real-engine probes passed; current
  owner019 registry/helper/status bytes untouched. Updated backend installed.
- All native security/approval variants are not proven in Full-access/never.
  Current helper019 cannot answer titled multi with titled item anyOf. Backend
  shows accurate unsupported reason instead of fake success. No supported transfer
  from owner019 pending request to a separate020 helper/engine.
- Genuine Claude sender chip in Codex Desktop has no supported sender/hide field.
  Do not spoof callerSource, sourceThreadID or convert AI text to human input.
  docs/sender-collaboration-review-2026-12-12.md records installed host/API evidence.
- Cross-chat assessment directions ship inside plugin package; standing human
  authorization is separate. Do not promise platform-wide behavior from AGENTS.
- Mandatory cleanup policy cannot be disabled by Full access/plugin. Use narrow
  literal native file operations; distinguish policy rejection from NTFS errors.
- Original OPPO4G hotspot topology is unavailable. Emulator/instrumentation proof
  must be labeled; do not claim actual packet discovery without observing it.
- Actual original orphan result now expanded successfully via Android UI:
  missing call_id sequence14999 ->953 characters, exact backend/UI equality and
  source JSONL line40433 byte256969199 hash match. This proves the sequence
  fallback case, not every archive/rotation case. work/orphan-result-020-ui.json
  and work/orphan-result-020-source.json. Keep raw output out of reports.

## Tools and coordination

- Repo C:/Users/NGDtuanh/Documents/Codex/codex-cockpit.
- Own app WebView helper work/android-cockdex-eval.cjs; ADB forward18767 must match
  current package PID. Never use that helper on Edge.
- work/install-020-ui.py replaces ONLY Cockdex UI/backend and verifies loaded019
  unchanged. Never run install-019.py, which overwrites a loaded helper.
- Planka exact chat01a25482-749f-7e20-88bb-08c69ed4e284 reports browser issues.
  Debugger-unattached old tab resolved using new own tab on same RiseOn instance;
  do not claim/close their original tab or restart/profile-switch.
- Planka's Dropbox submission is complete after the human uploaded both icons;
  its form is awaiting review and task tab is closed. This does not establish a
  Browser Use filechooser fix; no further upload probe is needed for that task.
- GitHub Releases is the primary update source requested by the human. Latest
  published tag was v0.1.5; OPPO remains0.1.16. The020 signed APK and full Windows
  build passed; source/artifacts are being prepared for a reviewable release.
  Do not describe internal installs as a GitHub publication or OPPO update.
- Agent v2 input is blocked by the native owner. New explicit parent route sends
  text to the verified nearest non-agent Desktop ancestor; its receipt confirms
  parent admission only. No direct child injection/Stop/attachments on that route.
- Main authorized a separate worker-event gateway candidate. Public turn/start
  toolOutput with input:[] exists in bundled2770. WAL, Relay and CLI modules are
  being implemented opt-in; active delivery and idle wake are not yet verified.
  Never borrow contextThreadId or overwrite loaded019 for this candidate.
- No commit/push/release performed yet. Preserve user and other agents' work.
