"""Local Codex/Cockpit monitor. Python 3.11+, standard library only."""

import argparse
from array import array
import copy
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta
import hashlib
import ipaddress
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import statistics
import struct
import sys
import tempfile
import threading
import time
from functools import lru_cache
import uuid
from urllib.parse import parse_qs, urlsplit


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from preview import activity_meta, fast_parse, output_meta
from quota_usage import QuotaUsage
from control import Controller, ControlAuth, ControlError
from notifications import WindowsNotifier
from updates import UpdateChecker
from pet import PetManager
from pet_actions import PetActions
from pet_notifications import ActivityLedger
from external_control import ExternalControl
SESSION_ROOT = Path.home() / ".codex" / "sessions"
LOCK_ROOT = Path.home() / ".codex" / "thread-writer-locks"
LOG_DB = Path.home() / ".cockpit_tools" / "codex_local_access_logs.sqlite"
MAX_TEXT = 4000
MAX_ENTRIES = 300
MAX_LINE = 2 * 1024 * 1024
WINDOWS = {"1h", "today", "24h", "2d"}
HEALTH_PROBE_PROMPT = 'Reply with the single word OK.'


@lru_cache(maxsize=32)
def verified_probe_directory(cwd):
    """Only the known scratchpad retry helpers establish a probe origin."""
    normalized = str(cwd).replace('\\', '/').rstrip('/')
    if not re.search(r'/temp/claude/[a-f0-9]+/[a-f0-9-]+/scratchpad/codex$', normalized, re.I):
        return False
    for name in ('run-job.sh', 'resume-job.sh', 'wait-resume.sh'):
        try:
            file = Path(cwd) / name
            if file.is_symlink() or file.stat().st_size > 65536:
                continue
            for line in file.read_text(encoding='utf-8').splitlines():
                if ('until echo "' + HEALTH_PROBE_PROMPT + '"' in line
                        and 'codex exec' in line and '-s read-only' in line):
                    return True
        except (OSError, UnicodeError):
            pass
    return False
# Only a loopback reverse proxy may use explicitly configured tailnet hostnames.
REMOTE_PROXY_HOSTS = set()
for remote_config in [ROOT / 'remote-access.json', Path(os.environ.get('LOCALAPPDATA', str(ROOT))) / 'CodexPoolMonitor/remote-access.json']:
    try:
        remote_settings = json.loads(remote_config.read_text(encoding='utf-8'))
        REMOTE_PROXY_HOSTS.update(host.lower() for host in remote_settings.get('allowed_proxy_hosts', [])
                                 if isinstance(host, str) and re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,240}\.ts\.net(?::[0-9]{1,5})?', host.lower()))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
ID_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
SECRET = re.compile(
    r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{12,}"
    r"|\bsk-[A-Za-z0-9_-]{16,}"
    r'|((?:access_token|refresh_token|id_token|api_key|authorization)[\s\"\x27:=]+)[^\s,}\"\x27]{8,}'
)


def safe_text(value, limit=MAX_TEXT):
    if not isinstance(value, str):
        if value is None:
            return ""
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    value = value[:limit + 100]
    lower = value.lower()
    if any(marker in lower for marker in ("bearer", "sk-", "access_token", "refresh_token", "id_token", "api_key", "authorization")):
        value = SECRET.sub(lambda m: (m.group(1) or m.group(2) or "") + "[đã ẩn]", value)
    return value[:limit] + ("…" if len(value) > limit else "")


def stamp(value, fallback=0):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OverflowError):
        return fallback


def numeric(value):
    try:
        result = float(value or 0)
        return max(0, result) if math.isfinite(result) else 0
    except (ValueError, TypeError, OverflowError):
        return 0


def cutoff(window, now):
    if window == "today":
        return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    if window == "2d":
        return (datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
                - timedelta(days=1)).timestamp()
    return now - (3600 if window == "1h" else 86400)


def content_text(parts):
    if not isinstance(parts, list):
        return ""
    return "\n".join(p["text"][:MAX_TEXT + 100] for p in parts
                     if isinstance(p, dict) and isinstance(p.get("text"), str))[:MAX_TEXT + 100]


def real_user(text):
    text = re.sub(r"<(environment_context|permissions instructions|collaboration_mode)>.*?</\1>",
                  "", text, flags=re.S | re.I).strip()
    if not text or text.startswith(("# AGENTS.md", "<INSTRUCTIONS>", "<system", "<developer")):
        return ""
    return text


def normalize_tool_output(value, strip_headers=True, _depth=0):
    """Turn the JS exec tool's Python-repr/JSON output into readable text."""
    if _depth >= 8:
        return clean_tool_headers(str(value))
    if isinstance(value, (list, dict)):
        parsed = value
    else:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        parsed = None
        if len(text) <= MAX_LINE:
            parsed = fast_parse(text)
        if parsed is None:
            parsed = ("Kết quả vượt giới hạn đọc an toàn." if len(text) > MAX_LINE
                      and text.lstrip().startswith(("[", "{")) else text)
    if isinstance(parsed, list):
        pieces = []
        for part in parsed:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                pieces.append(normalize_tool_output(part["text"], strip_headers, _depth + 1))
            elif isinstance(part, str):
                pieces.append(normalize_tool_output(part, strip_headers, _depth + 1))
        text = "\n".join(pieces) if pieces else ""
    elif isinstance(parsed, dict):
        if "output" in parsed:
            output = parsed["output"]
            text = normalize_tool_output(output, strip_headers, _depth + 1) if output else "(không có output)"
        elif isinstance(parsed.get("text"), str):
            text = normalize_tool_output(parsed["text"], strip_headers, _depth + 1)
        elif isinstance(parsed.get("content"), list):
            text = normalize_tool_output(parsed["content"], strip_headers, _depth + 1)
        elif "chunk_id" in parsed and set(parsed) <= {"chunk_id", "exit_code", "session_id", "wall_time_seconds"}:
            text = "(không có output)"
        else:
            text = json.dumps(parsed, ensure_ascii=False)
    else:
        text = str(parsed)
        if isinstance(parsed, str) and parsed != value and parsed.lstrip().startswith(("{", "[")):
            return normalize_tool_output(parsed, strip_headers, _depth + 1)
    if not strip_headers:
        return text
    cleaned = clean_tool_headers(text)
    if cleaned != text and cleaned.lstrip().startswith(("{", "[")):
        return normalize_tool_output(cleaned, True, _depth + 1)
    return cleaned


_NOISE_LINE = re.compile(r"^[ \t]*(?:Warning: truncated output \(original token count: \d+\)|Total output lines: \d+)[ \t]*\r?(?:\n|$)", re.M)
_HEADER_LINE = re.compile(r"(?:Script completed|Output:|Wall time:?\s*[\d.]+\s*(?:s|seconds?))\s*")


def clean_tool_headers(text):
    # Only the displayed part matters (MAX_TEXT); headers sit at the top.
    text = text[:MAX_TEXT * 4]
    if "Warning: truncated" in text or "Total output lines" in text:
        text = _NOISE_LINE.sub("", text)
    lines = text.splitlines()
    begin = 0
    while begin < len(lines):
        line = lines[begin].strip()
        if line and not _HEADER_LINE.fullmatch(line):
            break
        begin += 1
    return "\n".join(lines[begin:]) if begin else text


class Session:
    def __init__(self, path, stat):
        self.path = path
        self.identity = (stat.st_dev, stat.st_ino)
        self.offset = 0
        self.mtime = stat.st_mtime
        self.id = path.stem[-36:]
        self.title = ""
        self.cwd = ""
        self.originator = ""
        self.source = ""
        self.agent_name = ""
        self.parent_id = ""
        self.model = ""
        self.start = 0
        self.last_event = 0
        self.last_assistant = ""
        self.turn_start = 0
        self.last_turn_final = False
        self.active_turns = set()
        self.unkeyed_active = False
        self.completed = False
        self.timeline = deque(maxlen=MAX_ENTRIES)
        self.conversation_tail = ()
        self.entry_offsets = array('Q')
        self.line_offset = None
        self.tool_count = 0
        self.history_version = str(time.time_ns())
        self.feed_cache = None
        self.feed_status = None
        self.preview_cache = None
        self.entries_seen = 0
        self.skipped = 0
        self.duplicates = {}
        self.caught_up = False

    def entry(self, kind, text, ts, **extra):
        text = safe_text(text, MAX_LINE if kind in {"tool_call", "tool_output"} else MAX_TEXT)
        if not text and kind not in {"tool_output", "reasoning"}:
            return
        if kind in {"user", "assistant"}:
            prev = self.duplicates.get(kind)
            signature = hashlib.sha256(text.encode("utf-8")).digest()
            self.duplicates[kind] = (signature, ts)
            if prev and prev[0] == signature and abs(ts - prev[1]) < 5:
                return
        self.entries_seen += 1
        if self.line_offset is not None:
            self.entry_offsets.append(self.line_offset)
        if kind == "tool_call":
            self.tool_count += 1
        self.timeline.append({"kind": kind, "text": text, "timestamp": ts,
                              "sequence": self.entries_seen, **extra})
        if kind in {'user', 'assistant'}:
            self.conversation_tail = (*self.conversation_tail[-1:], dict(self.timeline[-1]))

    def consume(self, item):
        if not isinstance(item, dict):
            return
        if item.get("type") == "compacted":
            ts = stamp(item.get("timestamp"), self.last_event or self.mtime)
            self.last_event = max(self.last_event, ts)
            self.entry("compacted", "Codex đã nén ngữ cảnh", ts)
            return
        p = item.get("payload")
        if not isinstance(p, dict):
            return
        ts = stamp(item.get("timestamp"), self.last_event or self.mtime)
        self.last_event = max(self.last_event, ts)
        kind = item.get("type")
        if kind == "session_meta":
            # Forked/subagent rollouts also contain inherited parent session_meta.
            # The file's owner remains authoritative throughout its full history.
            if p.get('id') != self.id:
                return
            self.cwd = safe_text(p.get("cwd"), 1000)
            self.originator = safe_text(p.get("originator"), 100)
            source = p.get("source")
            self.source = source if isinstance(source, str) else "subagent" if isinstance(source, dict) else ""
            subagent = source.get('subagent') if isinstance(source, dict) else None
            spawn = subagent.get('thread_spawn', {}) if isinstance(subagent, dict) else {}
            if not isinstance(spawn, dict):
                spawn = {}
            self.agent_name = safe_text(p.get('agent_nickname') or spawn.get('agent_nickname'), 100)
            self.parent_id = safe_text(p.get('forked_from_id') or spawn.get('parent_thread_id'), 100)
            self.start = stamp(p.get("timestamp"), ts)
        elif kind == "turn_context":
            self.cwd = safe_text(p.get("cwd") or self.cwd, 1000)
            self.model = safe_text(p.get("model") or self.model, 150)
        elif kind == "event_msg":
            event = p.get("type")
            turn = p.get("turn_id")
            if event == "task_started":
                self.completed = False
                self.turn_start = ts
                self.last_turn_final = False
                if isinstance(turn, str):
                    self.active_turns.add(turn)
                    # This is a serial session; avoid unbounded malformed identifiers.
                    if len(self.active_turns) > 32:
                        self.active_turns = {turn}
                else:
                    self.unkeyed_active = True
            elif event in {"task_complete", "turn_aborted", "task_aborted", "shutdown_complete"}:
                self.completed = event == "task_complete"
                self.last_turn_final = True
                if isinstance(turn, str):
                    self.active_turns.discard(turn)
                else:
                    self.active_turns.clear()
                self.unkeyed_active = False
                if event in {"turn_aborted", "task_aborted"}:
                    self.entry("aborted", "Đã huỷ lượt", ts)
                message = p.get("last_agent_message")
                if isinstance(message, str) and message:
                    self.last_assistant = safe_text(message)
                    self.entry("assistant", message, ts)
            elif event in {"user_message", "agent_message"}:
                self.message("user" if event == "user_message" else "assistant",
                             p.get("message") or p.get("text"), ts)
        elif kind == "response_item":
            subtype = p.get("type")
            if subtype == "message":
                # Analysis messages are private reasoning; only explicit summaries are shown.
                if p.get("channel") != "analysis":
                    self.message(p.get("role"), content_text(p.get("content")), ts)
                    if p.get("role") == "assistant":
                        self.last_turn_final = (p.get("channel") == "final" or p.get("end_turn") is True
                                                or p.get("phase") == "final_answer")
            elif subtype == "reasoning":
                self.entry("reasoning", content_text(p.get("summary")), ts)
            elif subtype in {"function_call", "custom_tool_call"}:
                args = p.get("arguments") or p.get("input") or "(không có tham số)"
                name = safe_text(p.get("name"), 120)
                activity = activity_meta(name, args)
                activity["preview"] = safe_text(activity["preview"], 300)
                activity["target"] = safe_text(activity["target"], 300)
                activity["patch_files"] = [safe_text(path, 500) for path in activity["patch_files"]]
                self.entry("tool_call", args, ts, name=name,
                           **activity,
                           call_id=safe_text(p.get("call_id") or p.get("id"), 160), done=False,
                           pending=True,
                           status="", exit_code=0, duration=None, failed=False)
            elif subtype in {"function_call_output", "custom_tool_call_output"}:
                raw_output = normalize_tool_output(p.get("output"))
                meta = output_meta(p.get("output"))
                meta["failed"] = bool(meta["failed"] or p.get("is_error"))
                status = safe_text(meta["status"], 200)
                call_id = safe_text(p.get("call_id"), 160)
                self.entry("tool_output", raw_output, ts,
                           call_id=call_id, status=status, exit_code=meta["exit_code"],
                           duration=meta["duration"], failed=meta["failed"], pending=False)
                for call in reversed(self.timeline):
                    if call["kind"] == "tool_call" and call_id and call.get("call_id") == call_id:
                        call.update(done=True, pending=False, status=status,
                                    exit_code=meta["exit_code"], duration=meta["duration"],
                                    failed=meta["failed"])
                        break

    def message(self, role, text, ts):
        if role not in {"user", "assistant"} or not isinstance(text, str):
            return
        if role == "user":
            text = real_user(text)
            if not self.title and text:
                self.title = safe_text(" ".join(text.split()), 120)
        else:
            self.last_assistant = safe_text(text)
        self.entry(role, text, ts)

    def read(self, stat, deadline=None):
        if (self.identity != (stat.st_dev, stat.st_ino) or stat.st_size < self.offset
                or (stat.st_size == self.offset and stat.st_mtime != self.mtime)):
            self.__init__(self.path, stat)
        if stat.st_size == self.offset:
            self.mtime = stat.st_mtime
            self.caught_up = True
            return
        with self.path.open("rb", buffering=1024 * 1024) as stream:
            stream.seek(self.offset)
            end = stat.st_size
            position = self.offset
            self.caught_up = True
            while position < end:
                if deadline is not None and time.perf_counter() >= deadline:
                    self.caught_up = False
                    break
                begin = position
                line = stream.readline(min(MAX_LINE + 1, end - begin))
                position += len(line)
                oversized = len(line) > MAX_LINE
                while not line.endswith(b"\n") and position < end:
                    oversized = True
                    line = stream.readline(min(MAX_LINE + 1, end - position))
                    if not line:
                        break
                    position += len(line)
                if not line.endswith(b"\n"):
                    # Do not advance over a partial last line, including split UTF-8.
                    self.offset = begin
                    self.caught_up = False
                    break
                self.offset = position
                if oversized:
                    self.skipped += 1
                    continue
                try:
                    self.line_offset = begin
                    self.consume(json.loads(line))
                except (ValueError, TypeError, RecursionError):
                    self.skipped += 1
        self.mtime = stat.st_mtime

    def snapshot(self):
        """Publish a chunk without sharing mutable transcript entries with readers."""
        result = copy.copy(self)
        result.timeline = deque((dict(e) for e in self.timeline), maxlen=MAX_ENTRIES)
        result.active_turns = set(self.active_turns)
        result.duplicates = dict(self.duplicates)
        # Offsets are append-only; readers must bound them by entries_seen.
        return result

    def history(self, before=None, count=200):
        """Re-read only indexed lines. Include one predecessor for thought timing/pairing."""
        end = min(self.entries_seen, self.entries_seen if before is None else max(0, before))
        start = max(0, end - count)
        offsets = self.entry_offsets[max(0, start - 1):end]
        stat = self.path.stat()
        replay = Session(self.path, stat)
        entries = []
        previous_position = None
        ordinal = 0
        with self.path.open("rb") as stream:
            for index, position in enumerate(offsets, max(0, start - 1)):
                stream.seek(position)
                line = stream.readline(MAX_LINE + 1)
                if len(line) > MAX_LINE or not line.endswith(b"\n"):
                    continue
                # One source line can emit both an abort marker and a final message.
                ordinal = ordinal + 1 if position == previous_position else 0
                if previous_position is None:
                    j = index - 1
                    while j >= 0 and self.entry_offsets[j] == position:
                        ordinal += 1
                        j -= 1
                previous_position = position
                parser = Session(self.path, stat)
                parser.consume(json.loads(line))
                emitted = list(parser.timeline)
                if emitted:
                    entry = emitted[min(ordinal, len(emitted) - 1)]
                    entry["sequence"] = index + 1
                    entries.append(entry)
        replay.timeline = deque(entries)
        replay.caught_up = True
        replay.turn_start = self.turn_start
        replay.active_turns = set(self.active_turns)
        replay.unkeyed_active = self.unkeyed_active
        return replay, start, end

    def fresh(self):
        return max(self.mtime, self.last_event)

    def live(self, status):
        if status != "running":
            return {"pending_call": None, "pending_calls": [], "drafting_since": None}
        calls = []
        for pending in reversed(self.timeline):
            if (pending["kind"] != "tool_call" or pending.get("done")
                    or pending["timestamp"] < self.turn_start):
                continue
            wait_seconds = numeric(pending.get("cached_wait_seconds"))
            # The full arguments remain bounded in the timeline. Never evaluate JS.
            if re.search(r"(?:sleep|wait)(?:_agent)?$", pending.get("name", "")):
                try:
                    args = json.loads(pending["text"])
                    wait_seconds = numeric(args.get("duration_ms") or args.get("timeout_ms") or args.get("yield_time_ms")) / 1000
                except (ValueError, TypeError, AttributeError):
                    pass
            call = {k: pending.get(k) for k in ("call_id", "sequence", "name", "preview", "timestamp")}
            call.update({k: pending.get(k) for k in ("action", "icon", "target")})
            call["wait_seconds"] = wait_seconds
            call["waiting"] = bool(re.search(r"(?:sleep|wait)(?:_agent)?$", pending.get("name", "")))
            calls.append(call)
        if calls:
            return {"pending_call": calls[0], "pending_calls": calls, "drafting_since": None}
        return {"pending_call": None, "pending_calls": [],
                "drafting_since": self.last_event or self.turn_start}

    def summary(self, now, lock_ids=None):
        active = bool(self.active_turns or self.unkeyed_active)
        locked = None if lock_ids is None else self.id in lock_ids
        alive = locked if lock_ids is not None else now - self.last_event < 180
        status = ("running" if active else "idle") if alive and (locked or active) else (
            "done" if self.completed and not active else "stopped")
        if not self.caught_up:
            status = "loading"
        title = ('Agent · ' + self.agent_name) if self.source == 'subagent' and self.agent_name else self.title
        probe = (self.title == HEALTH_PROBE_PROMPT and self.originator == 'codex_exec'
                 and self.source == 'exec' and verified_probe_directory(self.cwd))
        return {"id": self.id, "title": title or ("Đang đọc nội dung phiên…" if not self.caught_up else "Chưa có lời nhắn người dùng"),
                "cwd": self.cwd, "project": self.cwd.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1],
                "originator": self.originator, "source": self.source,
                "agent_name": self.agent_name, "parent_id": self.parent_id, "system_probe": probe,
                "desktop": self.originator.casefold().startswith("codex desktop"), "model": self.model,
                "start": self.start, "turn_start": self.turn_start, "last_activity": self.fresh(),
                "status": status, "lock_present": locked, "rollout_activity": self.last_event,
                "data_ready": self.caught_up, "entries_seen": self.entries_seen, "tool_count": self.tool_count,
                "last_assistant": self.last_assistant[:400]}


class SessionCache:
    """Restart checkpoint; source JSONL remains authoritative for complete history.

    Offset indexes are binary, transcripts keep only a compact recent tail. There is
    no pickle/executable state and no background process or filesystem watcher.
    """
    MAGIC = b"CCSESS01"
    # Bump when consume()/preview metadata semantics change, not just file layout.
    VERSION = 2
    MAX_BYTES = 64 * 1024 * 1024
    FIELDS = ("id", "title", "cwd", "originator", "source", "agent_name", "parent_id", "conversation_tail", "model", "start",
              "last_event", "last_assistant", "turn_start", "last_turn_final",
              "unkeyed_active", "completed", "tool_count", "history_version",
              "entries_seen", "skipped")

    def __init__(self, root=None):
        self.root = Path(root) if root is not None else (
            Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
            / "CodexPoolMonitor" / "session-cache")

    def path(self, source):
        key = hashlib.sha256(os.path.normcase(str(source.resolve())).encode("utf-8")).hexdigest()
        return self.root / (key + ".cache")

    @staticmethod
    def fingerprint(path, offset):
        with path.open("rb") as source:
            head = source.read(min(4096, offset))
            source.seek(max(0, offset - 4096))
            tail = source.read(min(4096, offset))
        return [hashlib.sha256(head).hexdigest(), hashlib.sha256(tail).hexdigest()]

    def load(self, path, stat):
        try:
            cache = self.path(path)
            if not 48 <= cache.stat().st_size <= self.MAX_BYTES:
                return None
            blob = cache.read_bytes()
            if blob[:8] != self.MAGIC or hashlib.sha256(blob[40:]).digest() != blob[8:40]:
                return None
            length = struct.unpack("<I", blob[40:44])[0]
            if not 0 < length <= len(blob) - 44:
                return None
            data = json.loads(blob[44:44 + length])
            offset = data["offset"]
            if (data["version"] not in {1, self.VERSION} or data["path"] != str(path.resolve())
                    or data["identity"] != [stat.st_dev, stat.st_ino]
                    or not isinstance(offset, int) or not 0 <= offset <= data["source_size"] <= stat.st_size
                    or stat.st_mtime_ns < data["mtime_ns"]
                    or (stat.st_size == data["source_size"] and stat.st_mtime_ns != data["mtime_ns"])
                    or self.fingerprint(path, offset) != data["fingerprint"]):
                return None
            state = data["state"]
            index = array('Q')
            index.frombytes(blob[44 + length:])
            if sys.byteorder != "little":
                index.byteswap()
            if (len(index) != state["entries_seen"] or len(data["timeline"]) > MAX_ENTRIES
                    or any(a > b for a, b in zip(index, index[1:]))
                    or (index and index[-1] >= offset)):
                return None
            session = Session(path, stat)
            for key in self.FIELDS:
                if key in state:
                    setattr(session, key, state[key])
            session.offset = offset
            session.mtime = data["mtime"]
            session.entry_offsets = index
            session.timeline = deque(data["timeline"], maxlen=MAX_ENTRIES)
            if data['version'] == 1:
                # Preserve the complete offset index/checkpoint. Legacy caches may
                # carry inherited parent metadata; repair from the bounded first
                # header instead of replaying gigabytes of source history.
                session.id = path.stem[-36:]
                with path.open('rb') as source:
                    header = source.readline(MAX_LINE + 1)
                if len(header) <= MAX_LINE:
                    record = json.loads(header)
                    if record.get('type') == 'session_meta':
                        session.consume(record)
                session.conversation_tail = tuple(dict(entry) for entry in session.timeline
                                                  if entry['kind'] in {'user', 'assistant'})[-2:]
            session.active_turns = set(data["active_turns"])
            session.duplicates = {k: (bytes.fromhex(v[0]), v[1]) for k, v in data["duplicates"].items()}
            session.caught_up = offset == stat.st_size
            session.cache_saved_offset = offset
            session.cache_saved_at = time.monotonic()
            session.cache_saved_caught_up = offset == data["source_size"]
            session.cache_saved_completed = session.completed
            return session
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, struct.error):
            return None

    def save(self, session, stat):
        if not session.offset:
            return
        previous = getattr(session, "cache_saved_offset", 0)
        elapsed = time.monotonic() - getattr(session, "cache_saved_at", 0)
        checkpoint = (not previous or session.offset - previous >= 8 * 1024 * 1024
                      or elapsed >= 10
                      or (session.caught_up and not getattr(session, "cache_saved_caught_up", False))
                      or session.completed != getattr(session, "cache_saved_completed", None))
        if session.offset == previous or not checkpoint:
            return
        temporary = None
        try:
            timeline = []
            for original in session.timeline:
                entry = dict(original)
                if entry["kind"] in {"tool_call", "tool_output"}:
                    # Preserve wait status without persisting potentially huge bodies.
                    if entry["kind"] == "tool_call":
                        entry["cached_wait_seconds"] = numeric(entry.get("cached_wait_seconds"))
                        if re.search(r"(?:sleep|wait)(?:_agent)?$", entry.get("name", "")):
                            try:
                                args = json.loads(entry["text"])
                                entry["cached_wait_seconds"] = numeric(args.get("duration_ms") or args.get("timeout_ms") or args.get("yield_time_ms")) / 1000
                            except (ValueError, TypeError, AttributeError):
                                entry["cached_wait_seconds"] = numeric(entry.get("cached_wait_seconds"))
                    entry.update(text="", lazy=True)
                timeline.append(entry)
            data = {"version": self.VERSION, "path": str(session.path.resolve()),
                    "identity": list(session.identity), "offset": session.offset,
                    "source_size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "mtime": session.mtime,
                    "fingerprint": self.fingerprint(session.path, session.offset),
                    "state": {key: getattr(session, key) for key in self.FIELDS},
                    "timeline": timeline, "active_turns": sorted(session.active_turns),
                    "duplicates": {k: [v[0].hex(), v[1]] for k, v in session.duplicates.items()}}
            metadata = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            index = array('Q', session.entry_offsets[:session.entries_seen])
            if sys.byteorder != "little":
                index.byteswap()
            payload = struct.pack("<I", len(metadata)) + metadata + index.tobytes()
            if len(payload) + 40 > self.MAX_BYTES:
                return
            self.root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.root, suffix=".tmp", delete=False) as output:
                temporary = output.name
                output.write(self.MAGIC + hashlib.sha256(payload).digest() + payload)
                output.flush()
            os.replace(temporary, self.path(session.path))
            session.cache_saved_offset = session.offset
            session.cache_saved_at = time.monotonic()
            session.cache_saved_caught_up = session.caught_up
            session.cache_saved_completed = session.completed
        except (OSError, ValueError, TypeError, OverflowError):
            pass  # A cache failure must never prevent reading authoritative history.
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass


class LogSnapshot:
    """Open Cockpit's request log directly, read-only (no copies of the 400+ MB DB)."""
    def __init__(self, source=LOG_DB):
        self.source = source

    @contextmanager
    def connection(self):
        if not self.source.exists():
            raise OSError("Không tìm thấy cơ sở dữ liệu Cockpit")
        conn = sqlite3.connect(self.source.as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            conn.execute("PRAGMA query_only=ON")
            conn.row_factory = sqlite3.Row
            yield conn
        finally:
            conn.close()


ACCOUNTS_DB = Path.home() / ".cockpit_tools" / "codex_accounts.sqlite"
ACCOUNTS_META = Path.home() / ".cockpit-smart-reset" / "accounts_meta.json"
_EMAILS = {"at": 0, "map": {}, "by_email": {}, "rows": 0, "details": {}, "meta_at": 0}
REMOVED_KEY = "removed"
REMOVED_LABEL = "Đã gỡ khỏi Cockpit"


def account_labels(rows, metadata=None):
    """Readable, unique labels; the non-secret export is optional."""
    metadata = metadata or {}
    counts = {}
    candidates, details = {}, {}
    for account_id, email, plan, position in rows:
        meta = metadata.get(account_id, {})
        if not isinstance(meta, dict):
            meta = {}
        email = safe_text(meta.get("email") or email or "Không rõ email", 250)
        workspace = safe_text(meta.get("workspace"), 250)
        plan = safe_text(meta.get("plan") or plan or "Không rõ gói", 50).upper()
        label = email.partition("@")[0] + (" · " + re.sub(r"(?i)\bWorkspace\b", "WS", workspace) if workspace else "")
        candidates[account_id] = label
        counts[label.casefold()] = counts.get(label.casefold(), 0) + 1
        details[account_id] = {"title": email + (" — " + workspace if workspace else "") + " · " + plan + " · #" + str(int(position or 0) + 1),
                               "header": email + (" — " + workspace if workspace else "") + " · " + plan,
                               "email": email, "workspace": workspace, "plan": plan,
                               "auth_error": meta.get("auth_error") if isinstance(meta.get("auth_error"), bool) else None,
                               "auth_checked_at": numeric(meta.get("auth_checked_at")),
                               "auth_http_status": meta.get("auth_http_status"),
                               "hourly_window_present": meta.get("hourly_window_present"),
                               "weekly_window_present": meta.get("weekly_window_present"),
                               **{key: numeric(meta[key]) if isinstance(meta.get(key), (int, float)) and math.isfinite(meta[key]) else None
                                  for key in ("hourly_percentage", "weekly_percentage", "hourly_reset_time", "weekly_reset_time", "usage_updated_at")}}
    labels, by_email = {}, {}
    email_counts = {}
    for detail in details.values():
        key = detail["email"].casefold()
        email_counts[key] = email_counts.get(key, 0) + 1
    used = set()
    for account_id, email, plan, position in rows:
        label = candidates[account_id]
        if counts[label.casefold()] > 1:
            label += " · #" + str(int(position or 0) + 1)
            details[account_id]["header"] += " · #" + str(int(position or 0) + 1)
        if label.casefold() in used:
            label += " · " + str(account_id)[-8:]
        used.add(label.casefold())
        labels[account_id] = label
        email = details[account_id]["email"].casefold()
        if email_counts[email] == 1:
            by_email[email] = account_id
    _EMAILS["details"] = details
    return labels, by_email


def account_emails(now):
    """Read only label metadata from Cockpit's summaries table, never credentials."""
    if now - _EMAILS["at"] < 60:
        return _EMAILS["map"]
    try:
        conn = sqlite3.connect(ACCOUNTS_DB.as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            conn.execute("PRAGMA query_only=ON")
            rows = list(conn.execute("SELECT account_id, email, plan_type, position FROM summaries"))
            metadata = {}
            _EMAILS["meta_at"] = 0
            try:
                if ACCOUNTS_META.stat().st_size <= MAX_LINE:
                    document = json.loads(ACCOUNTS_META.read_text(encoding="utf-8-sig"))
                    metadata = document.get("accounts", document)
                    if not isinstance(metadata, dict):
                        metadata = {}
                    _EMAILS["meta_at"] = numeric(document.get("written_at"))
            except (OSError, ValueError, AttributeError):
                pass
            _EMAILS["map"], _EMAILS["by_email"] = account_labels(rows, metadata)
            _EMAILS["rows"] = len(rows)
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    _EMAILS["at"] = now
    return _EMAILS["map"]


def pool_health(accounts, now):
    """Sum percentages; the usable 5h total excludes accounts blocked by week/auth."""
    registered = [a for a in accounts if a.get("registered")]
    result = {"accounts": len(registered), "auth_errors": 0, "auth_unknown": 0,
              "stale_accounts": sum(bool(a.get("meta_stale")) for a in registered),
              "updated_at": _EMAILS["meta_at"], "hourly_blocked_weekly": 0,
              "hourly_blocked_auth": 0, "hourly_unknown_weekly": 0, "hourly_usable_accounts": 0}
    def valid(a, field, window):
        value = a.get(field)
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and 0 <= value <= 100 and a.get(window + "_window_present") is not False)
    weekly = [a["weekly_percentage"] for a in registered if valid(a, "weekly_percentage", "weekly")]
    result.update(weekly_remaining=sum(weekly) if weekly else None, weekly_accounts=len(weekly))
    raw_hourly, usable = [], []
    for a in registered:
        checked = a.get("auth_checked_at") or 0
        auth_known = bool(checked and now - checked <= 1200 and isinstance(a.get("auth_error"), bool))
        auth_blocked = auth_known and a["auth_error"]
        if not auth_known:
            result["auth_unknown"] += 1
        elif auth_blocked:
            result["auth_errors"] += 1
        if not valid(a, "hourly_percentage", "hourly"):
            continue
        value = a["hourly_percentage"]
        raw_hourly.append(value)
        if auth_blocked:
            result["hourly_blocked_auth"] += int(value > 0)
        elif valid(a, "weekly_percentage", "weekly") and a["weekly_percentage"] <= 0:
            result["hourly_blocked_weekly"] += int(value > 0)
        elif not valid(a, "weekly_percentage", "weekly") and a.get("weekly_window_present") is not False:
            result["hourly_unknown_weekly"] += int(value > 0)
        else:
            usable.append(value)
            result["hourly_usable_accounts"] += int(value > 0)
    result.update(hourly_remaining=sum(usable) if raw_hourly else None,
                  hourly_raw_remaining=sum(raw_hourly) if raw_hourly else None,
                  hourly_accounts=len(usable))
    return result


FIELDS = ["accountEmail", "accountDisplayName", "accountId", "model", "upstreamModel",
          "requestedModel", "reasoningEffort", "serviceTier", "success", "httpStatus",
          "errorCategory", "errorMessage", "latencyMs", "firstResponseMs", "inputTokens",
          "outputTokens", "cachedTokens", "totalTokens", "requestKind", "transport"]
# Project approved fields inside SQLite; never load entire display JSON or credential columns.
LOG_QUERY = ("SELECT log_id, timestamp, client_thread_id, " +
             ", ".join("json_extract(CASE WHEN json_valid(data_json) THEN data_json ELSE '{}' END, "
                       "'$." + key + "') AS \"" + key + "\"" for key in FIELDS) +
             " FROM request_display_summaries WHERE timestamp >= ? ORDER BY timestamp DESC, log_id DESC")
HEADER_QUERY = """
WITH facts AS (
 SELECT timestamp,
 COALESCE(NULLIF(json_extract(doc, '$.totalTokens'), 0),
          COALESCE(json_extract(doc, '$.inputTokens'), 0) + COALESCE(json_extract(doc, '$.outputTokens'), 0)) AS tokens,
 CASE WHEN json_extract(doc, '$.success') IN (0, 'false') OR CAST(json_extract(doc, '$.httpStatus') AS REAL) >= 400
           OR COALESCE(json_extract(doc, '$.errorCategory'), '') <> '' THEN 1 ELSE 0 END AS error
 FROM (SELECT timestamp, CASE WHEN json_valid(data_json) THEN data_json ELSE '{}' END AS doc
       FROM request_display_summaries WHERE timestamp >= ?)
)
SELECT COUNT(*) AS d_requests, COALESCE(SUM(tokens), 0) AS d_tokens, COALESCE(SUM(error), 0) AS d_errors,
 COALESCE(SUM(timestamp >= ?), 0) AS h_requests,
 COALESCE(SUM(CASE WHEN timestamp >= ? THEN tokens ELSE 0 END), 0) AS h_tokens,
 COALESCE(SUM(CASE WHEN timestamp >= ? THEN error ELSE 0 END), 0) AS h_errors FROM facts
"""


# Parse budget per published chunk. Requests stay responsive regardless: the lock is held
# only to publish, and the GIL switches threads every 5 ms. Smaller chunks only add
# per-chunk snapshot + feed re-render overhead.
CHUNK_SECONDS = 0.035
SCAN_BUDGET_SECONDS = 0.12
LOG_OVERLAP_MS = 10 * 60 * 1000


def project_log(row, emails):
    status = row["httpStatus"]
    error = row["success"] in (False, 0, "false") or numeric(status) >= 400 or bool(row["errorCategory"])
    inp, out = int(numeric(row["inputTokens"])), int(numeric(row["outputTokens"]))
    account_id = row["accountId"] or _EMAILS["by_email"].get((row["accountEmail"] or "").casefold(), "")
    account = safe_text(emails.get(account_id) or ("…" + str(account_id)[-6:] if account_id else "Không rõ tài khoản"), 250)
    log_id = row["log_id"]
    return {"id": str(log_id), "timestamp": numeric(row["timestamp"]) / 1000,
            "_ms": int(numeric(row["timestamp"])),
            "_order": (0, log_id, "") if isinstance(log_id, (int, float)) else (1, 0, str(log_id)),
            "thread_id": safe_text(row["client_thread_id"], 160),
            "account": account,
            "account_title": _EMAILS["details"].get(account_id, {}).get("title", account),
            "account_key": "id:" + str(account_id) if account_id in emails else REMOVED_KEY,
            "model": safe_text(row["model"] or row["upstreamModel"] or row["requestedModel"], 150),
            "effort": safe_text(row["reasoningEffort"], 40),
            "tier": safe_text(row["serviceTier"], 40),
            "input_tokens": inp, "output_tokens": out,
            "cached_tokens": int(numeric(row["cachedTokens"])),
            "total_tokens": int(numeric(row["totalTokens"])) or inp + out,
            "latency_ms": numeric(row["latencyMs"]),
            "http_status": safe_text(status, 20), "error": bool(error),
            "error_message": safe_text(row["errorMessage"] or row["errorCategory"], 500)}


def counters(rows):
    return {"requests": len(rows), "tokens": sum(r["total_tokens"] for r in rows),
            "errors": sum(r["error"] for r in rows)}


class Monitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.files = {}
        self.session_cache = SessionCache()
        self.snapshot = LogSnapshot()
        self.requests = []
        # Everything derived from self.requests is memoised per published version:
        # requests change only when logs() republishes (every ~3 s), polls are far more frequent.
        self.requests_version = 0
        self._derived, self._derived_version = {}, -1
        self.latest_requests = {}
        self.log_updated = 0
        self.last_scan = 0
        self.scan_window = None
        self.warnings = []
        self.log_warning = ""
        self.lock_ids = None
        self.speed_stats = {}
        self.log_cache, self.log_labels, self.log_max_ms = {}, None, 0
        self.speed_as_of = 0
        self.discovered = False
        self.stop_event = threading.Event()
        self.worker = None
        self.header_stats = {key: counters([]) for key in ("1h", "24h")}
        self.metrics_ready = False
        self.quota_usage = QuotaUsage(Path(os.environ.get("LOCALAPPDATA", str(ROOT))) / "CodexPoolMonitor" / "quota_history.sqlite")

    def start(self):
        with self.lock:
            if self.worker is None:
                self.worker = threading.Thread(target=self._background, name="rollout-loader", daemon=True)
                self.worker.start()

    def stop(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=5)

    def _background(self):
        while not self.stop_event.is_set():
            try:
                self.refresh("2d", full=True)
                self.quota_usage.refresh(_EMAILS["details"], _EMAILS["meta_at"])
            except Exception as exc:
                with self.lock:
                    self.warnings = ["Lỗi đọc lịch sử: " + safe_text(str(exc), 200)]
            self.stop_event.wait(1)

    def logs(self, now):
        if now - self.log_updated < 3:
            return
        try:
            emails = account_emails(now)
            with self.snapshot.connection() as conn:
                if not self.metrics_ready:
                    # Publish aggregate metrics before projecting 20+ fields for all
                    # 2-day requests. No request handler waits for either SQL query.
                    metrics = conn.execute(HEADER_QUERY, (int((now - 86400) * 1000),
                                           *([int((now - 3600) * 1000)] * 3))).fetchone()
                    with self.lock:
                        self.header_stats = {period: {field: numeric(metrics[prefix + "_" + field])
                                                      for field in ("requests", "tokens", "errors")}
                                             for period, prefix in (("1h", "h"), ("24h", "d"))}
                        self.metrics_ready = True
                speed_rows = {}
                # Explicit approved columns only: output_generation_ms measures output
                # generation, excluding time to first response and reasoning latency.
                for speed in conn.execute(
                        "SELECT account_id, output_tokens, output_generation_ms, service_tier, requested_service_tier "
                        "FROM request_logs WHERE timestamp >= ? AND timestamp <= ?", (int((now - 3600) * 1000), int(now * 1000))):
                    key = "id:" + str(speed["account_id"]) if speed["account_id"] in emails else REMOVED_KEY
                    bucket = speed_rows.setdefault(key, {"samples": [], "requests": 0, "fast": 0})
                    bucket["requests"] += 1
                    tier = str(speed["requested_service_tier"] or speed["service_tier"] or "").lower()
                    bucket["fast"] += tier in {"priority", "fast"}
                    duration = numeric(speed["output_generation_ms"])
                    if numeric(speed["output_tokens"]) >= 200 and duration > 0:
                        bucket["samples"].append(numeric(speed["output_tokens"]) * 1000 / duration)
                speeds = {key: {"speed_n": len(b["samples"]),
                                "speed_tps": statistics.median(b["samples"]) if len(b["samples"]) >= 3 else None,
                                "fast_share": b["fast"] * 100 / b["requests"] if b["requests"] else None,
                                "speed_requests": b["requests"]} for key, b in speed_rows.items()}
                # The oldest selectable window is yesterday at local midnight.
                since_ms = int(min(cutoff("2d", now), now - 86400) * 1000)
                # Quota/auth timestamps change independently of account identity.
                # Comparing the entire details export used to invalidate all
                # historical request rows on every metadata refresh.
                labels = (dict(emails), {key: detail.get('title') for key, detail in _EMAILS['details'].items()},
                          dict(_EMAILS['by_email']))
                cache = self.log_cache
                if labels != self.log_labels or not cache:
                    cache, query_from = {}, since_ms
                else:
                    # Incremental: re-read only recent rows (overlap catches late updates).
                    query_from = max(since_ms, self.log_max_ms - LOG_OVERLAP_MS)
                for row in conn.execute(LOG_QUERY, (query_from,)):
                    cache[str(row["log_id"])] = project_log(row, emails)
                for key in [k for k, r in cache.items() if r["_ms"] < since_ms]:
                    del cache[key]
                self.log_cache, self.log_labels = cache, labels
                self.log_max_ms = max((r["_ms"] for r in cache.values()), default=since_ms)
                result = sorted(cache.values(), key=lambda r: (r["_ms"], r["_order"]), reverse=True)
                latest = {}
                for row in result:
                    latest.setdefault(row["thread_id"], row)
                with self.lock:
                    self.requests, self.latest_requests = result, latest
                    self.requests_version += 1
                    self.speed_stats, self.speed_as_of = speeds, now
                    self.log_warning = ""
        except (sqlite3.Error, OSError) as exc:
            self.log_warning = "Chưa cập nhật được Cockpit: " + safe_text(str(exc), 200)
        self.log_updated = now

    def refresh(self, window, full=False, focus=None):
        now = time.time()
        # Names only: never open, stat, lock, or modify a writer's lock file.
        try:
            self.lock_ids = {name[:-5] for name in os.listdir(LOCK_ROOT)
                             if not name.startswith(".") and name.endswith(".lock")
                             and ID_PATTERN.fullmatch(name[:-5])}
        except OSError:
            self.lock_ids = None
        self.warnings = []
        begin = datetime.fromtimestamp(cutoff(window, now)).date()
        end = datetime.fromtimestamp(now).date()
        paths = set()
        candidates = []
        day = begin
        while day <= end:
            folder = SESSION_ROOT / day.strftime("%Y/%m/%d")
            try:
                # Deliberately non-recursive. Never enumerate the sessions root.
                for path in folder.glob("rollout-*.jsonl"):
                    if path.is_symlink() or not ID_PATTERN.fullmatch(path.stem[-36:]):
                        continue
                    paths.add(path)
                    try:
                        stat = path.stat()
                        with self.lock:
                            session = self.files.get(path)
                        if session is None:
                            # Disk reads and JSON decoding never hold the request lock.
                            session = self.session_cache.load(path, stat) or Session(path, stat)
                            with self.lock:
                                self.files[path] = session
                        candidates.append((session, stat))
                    except OSError:
                        self.warnings.append("Không đọc được phiên " + path.stem[-36:])
            except OSError:
                self.warnings.append("Không đọc được thư mục " + day.isoformat())
            day += timedelta(days=1)
        # Bound the file cache to the selected date folders.
        with self.lock:
            self.files = {p: s for p, s in self.files.items() if p in paths}
            self.discovered = True
        # Files with unread bytes first (their mtime may be stale on Windows), then newest activity.
        candidates.sort(key=lambda pair: (pair[0].id in (self.lock_ids or set()), pair[0].id == focus,
                                          pair[1].st_size != pair[0].offset,
                                          max(pair[1].st_mtime, pair[0].last_event)), reverse=True)
        scan_deadline = time.perf_counter() + SCAN_BUDGET_SECONDS
        for cached, stat in candidates:
            if time.perf_counter() >= scan_deadline:
                break
            if (cached.caught_up and cached.offset == stat.st_size and cached.mtime == stat.st_mtime
                    and cached.identity == (stat.st_dev, stat.st_ino)):
                continue
            try:
                session = cached.snapshot()
                old_offset = session.offset
                session.read(stat, min(scan_deadline, time.perf_counter() + CHUNK_SECONDS))
                self.session_cache.save(session, stat)
                published = session.snapshot()
                status = published.summary(time.time(), self.lock_ids)['status']
                if old_offset != session.offset or not published.feed_cache or published.feed_status != status:
                    published.feed_cache = None
                    published.feed_cache = {1: self.feed(published, 1)}
                    published.preview_cache = self.conversation_preview(published)
                    published.feed_status = status
                with self.lock:
                    self.files[session.path] = published
            except OSError:
                self.warnings.append('Không đọc được phiên ' + cached.id)
        # Publish restored conversations before the first Cockpit SQL projection.
        # Sidebar/detail requests can use their index while quota loads separately.
        self.logs(now)
        self.last_scan, self.scan_window = now, window
        return now

    def derived(self, name, key, build):
        """Memoise a value computed from self.requests until logs() publishes a new version.
        Callers must treat the result as read-only."""
        if self._derived_version != self.requests_version:
            self._derived, self._derived_version = {}, self.requests_version
        slot = (name, key)
        if slot not in self._derived:
            self._derived[slot] = build()
        return self._derived[slot]

    def selected(self, window, now):
        since = cutoff(window, now)
        return self.derived("selected", since, lambda: [r for r in self.requests if r["timestamp"] >= since])

    def groups(self, window, now):
        def build():
            groups = {}
            for row in self.selected(window, now):
                groups.setdefault(row["thread_id"], []).append(row)
            return groups
        return self.derived("groups", cutoff(window, now), build)

    def header_counters(self, now):
        def build():
            recent = [r for r in self.requests if r["timestamp"] >= now - 86400]
            return {"1h": counters([r for r in recent if r["timestamp"] >= now - 3600]), "24h": counters(recent)}
        return self.derived("header", int(now // 10), build)

    def describe(self, session, rows, now, live=True):
        item = session.summary(now, self.lock_ids)
        # Request totals, labels and account history change only when logs republishes.
        def facts():
            result = counters(rows)
            result["accounts"] = sorted({r["account"] for r in rows})
            result["account_keys"] = sorted({r["account_key"] for r in rows})
            latest = self.latest_requests.get(session.id)
            result["current_account"] = latest["account"] if latest else ""
            result["current_account_key"] = latest["account_key"] if latest else ""
            result["current_speed_tps"] = self.speed_stats.get(result["current_account_key"], {}).get("speed_tps")
            labels = set(result["accounts"] + ([result["current_account"]] if result["current_account"] else []))
            result["account_titles"] = {label: _EMAILS["details"].get(key, {}).get("title", label)
                                      for key, label in _EMAILS["map"].items() if label in labels}
            if result["current_account"] and result["current_account"] not in result["accounts"]:
                result["accounts"].append(result["current_account"])
            return result
        item.update(self.derived("session_requests", session.id, facts))
        item["model"] = item["model"] or (rows[0]["model"] if rows else "")
        item["last_activity"] = max(item["last_activity"], rows[0]["timestamp"] if rows else 0)
        item["local"] = True
        if live:
            item.update(session.live(item["status"]))
        return item

    def account_stats(self, now):
        """All known accounts, including idle summaries rows, from refreshed caches."""
        accounts = self.derived("accounts", int(now // 10), lambda: self._account_stats(now))
        return [dict(a) for a in accounts]

    def _account_stats(self, now):
        registered = {"id:" + str(k): safe_text(v, 250) for k, v in _EMAILS["map"].items()}
        rows_by_account = {key: [] for key in registered}
        for row in self.requests:
            rows_by_account.setdefault(row["account_key"], []).append(row)
        accounts = []
        for key, rows in rows_by_account.items():
            account = registered.get(key) or REMOVED_LABEL
            last = rows[0]["timestamp"] if rows else 0
            errors = [r for r in rows[:5] if r["error"]]
            meta = _EMAILS["details"].get(key.removeprefix("id:"), {})
            auth_error = meta.get("auth_error") is True and now - (meta.get("auth_checked_at") or 0) <= 1200
            state = "error" if errors or auth_error else "working" if last >= now - 120 else "idle"
            accounts.append({"key": key, "account": account, "last_request": last, "state": state,
                             **_EMAILS["details"].get(key.removeprefix("id:"), {}),
                             **self.speed_stats.get(key, {"speed_n": 0, "speed_tps": None, "fast_share": None, "speed_requests": 0}),
                             "meta_at": _EMAILS["meta_at"],
                             "meta_stale": not _EMAILS["meta_at"] or now - _EMAILS["meta_at"] > 1200 or
                                           (bool(_EMAILS["details"].get(key.removeprefix("id:"), {}).get("usage_updated_at")) and
                                            now - numeric(_EMAILS["details"][key.removeprefix("id:")]["usage_updated_at"]) > 1200),
                             "error_message": "Cần đăng nhập lại (HTTP 401)" if auth_error else (errors[0]["error_message"] or
                                               "Yêu cầu thất bại (HTTP " + errors[0].get("http_status", "?") + ")") if errors else "",
                             "registered": key in registered,
                             "stats": {"1h": counters([r for r in rows if r["timestamp"] >= now - 3600]),
                                       "24h": counters([r for r in rows if r["timestamp"] >= now - 86400])}})
        return sorted(accounts, key=lambda a: a["last_request"], reverse=True)

    @staticmethod
    def _call_view(entry, output=None, running=False, turn_start=0, full=False, compact=False):
        keys = ("sequence", "name", "call_id", "timestamp", "preview", "action", "icon", "target",
                "patch_added", "patch_removed", "patch_files", "command_count", "status", "exit_code")
        call = {key: entry[key] for key in keys if key in entry}
        pending = not entry.get("done") and running and entry["timestamp"] >= turn_start
        call.update(kind="activity", pending=pending, done=bool(entry.get("done")),
                    failed=bool(entry.get("failed") or entry.get("exit_code")), duration=entry.get("duration"))
        if output is not None and call["duration"] is None:
            call["duration"] = max(0, output["timestamp"] - entry["timestamp"])
        if not call["done"] and not pending:
            call.update(interrupted=True)
        # Tool bodies are fetched on explicit expansion. Previously one response
        # encoded them in history_entries, group.calls and group.items, although
        # the corresponding rows were collapsed.
        if not full:
            call['lazy'] = True
        if full and not compact:
            call["text"] = entry.get("text", "")
        if output is not None and full and not compact:
            value = output.get("text", "")
            lines = value.splitlines(keepends=True)
            shown = value if full else "".join(lines[:200])[:32000]
            call.update(output=shown, output_more=len(shown) < len(value), output_lines=len(lines))
        return call

    @staticmethod
    def history_entry(entry):
        if entry['kind'] not in {'tool_call', 'tool_output'}:
            return entry
        # Keep sequence, pairing and tool state; never truncate the stored source.
        # full_call re-reads the original indexed lines when the user expands it.
        return {**{key: value for key, value in entry.items() if key != 'text'}, 'lazy': True}

    def rendered_units(self, session, limit=None, now=None, include_live=True, full=False, compact=False, raw_limit=None):
        """One public transcript model for both card and detail components."""
        if not session:
            return []
        now = time.time() if now is None else now
        status = session.summary(now, self.lock_ids)["status"]
        running = status == "running"
        raw = list(session.timeline)  # Rollout sequence, including equal timestamp entries.
        if raw_limit is not None:
            raw = raw[-raw_limit:]
        outputs = {e["call_id"]: e for e in raw if e["kind"] == "tool_output" and e.get("call_id")}
        paired = {e.get("call_id") for e in raw if e["kind"] == "tool_call"}
        units, activity, previous_ts = [], [], None

        def flush():
            if not activity:
                return
            calls = [a for a in activity if a["kind"] == "activity"]
            thoughts = [a for a in activity if a["kind"] == "reasoning"]
            thought_duration = sum(t.get("duration", 0) for t in thoughts)
            if not calls:
                units.append({**thoughts[0], "text": "\n\n".join(t["text"] for t in thoughts if t.get("text")),
                              "thought_count": len(thoughts),
                              "duration": thought_duration if thought_duration >= 0.5 else None})
                activity.clear()
                return
            files = set(path for call in calls for path in call.get("patch_files", []))
            commands = sum(call.get("command_count", 0) for call in calls)
            failed = sum(bool(call.get("failed") or call.get("interrupted")) for call in calls)
            pending = [call for call in calls if call.get("pending")]
            units.append({"kind": "group", "sequence": activity[0]["sequence"],
                          "call_id": calls[0].get("call_id", ""), "timestamp": activity[0]["timestamp"],
                          "calls": list(calls), "count": len(calls), "command_count": commands,
                          "items": [a for a in activity if a["kind"] != "reasoning" or a.get("text", "").strip()],
                          "thought_count": len(thoughts), "thought_duration": thought_duration,
                          "file_count": len(files), "failed_count": failed, "pending_count": len(pending),
                          "active_index": next((i + 1 for i, c in enumerate(calls) if c.get("pending")), 0),
                          "since": pending[0]["timestamp"] if pending else None})
            activity.clear()

        for entry in raw:
            kind, ts = entry["kind"], entry["timestamp"]
            neighbour_ts = previous_ts
            if kind == "tool_output":
                previous_ts = ts
                if entry.get("call_id") in paired:
                    continue
                # Orphan results never become raw output prose in a conversation.
                orphan = {**entry, "kind": "tool_call", "done": True, "preview": "Kết quả công cụ",
                          "target": "", "action": "result", "text": "", "icon": "↳"}
                activity.append(self._call_view(orphan, entry, full=full, compact=compact))
                continue
            if kind in {"user", "assistant"} and previous_ts is not None and ts - previous_ts > 300:
                flush()
                units.append({"kind": "turn_boundary", "timestamp": ts, "sequence": entry["sequence"]})
            previous_ts = ts
            if kind == "tool_call":
                output = outputs.get(entry.get("call_id"))
                if output:
                    entry = {**entry, **{key: output.get(key) for key in ("status", "exit_code", "duration", "failed")}, "done": True}
                activity.append(self._call_view(entry, output, running, session.turn_start, full, compact))
                continue
            unit = {key: entry[key] for key in ("kind", "text", "timestamp", "sequence")}
            if kind == "reasoning":
                # Summary records are emitted at completion; the previous item bounds elapsed thought.
                if neighbour_ts is not None and ts >= neighbour_ts:
                    unit["duration"] = ts - neighbour_ts
                activity.append(unit)
                continue
            flush()
            units.append(unit)
        flush()
        if limit is not None:
            units = units[-limit:]
        if include_live and status in {"running", "idle"}:
            live = session.live(status)
            pending = live["pending_call"]
            units.append({"kind": "live", "mode": "idle" if status == "idle" else "tool" if pending else "thinking",
                          "timestamp": now, "since": pending["timestamp"] if pending else live["drafting_since"],
                          "pending_call": pending, "pending_count": len(live["pending_calls"])})
        return units

    def feed(self, session, limit=1, live=False):
        if session and getattr(session, "feed_cache", None) and limit in session.feed_cache:
            units = list(session.feed_cache[limit])
            if live:
                status = session.summary(time.time(), self.lock_ids)["status"]
                if status in {"running", "idle"}:
                    current = session.live(status)
                    pending = current["pending_call"]
                    units.append({"kind": "live", "mode": "idle" if status == "idle" else "tool" if pending else "thinking",
                                  "timestamp": time.time(), "since": pending["timestamp"] if pending else current["drafting_since"],
                                  "pending_call": pending, "pending_count": len(current["pending_calls"])})
            return units
        units = self.rendered_units(session, limit, include_live=live, compact=True)
        for unit in units:
            if "text" in unit:
                unit["text"] = safe_text(unit["text"], 1800 if live else 240)
            if unit["kind"] != "group":
                continue
            # State contains only a tiny newest unit. Expanding it loads the group from /api/session.
            if not live or unit["count"] > 1:
                if unit["count"] == 1 and not unit.get("thought_count"):
                    call = unit["calls"][0]
                    unit.update(exit_code=call.get("exit_code", 0), duration=call.get("duration"))
                    verbs = {"run": "chạy", "edit": "sửa", "create": "tạo", "delete": "xoá",
                             "image": "xem ảnh", "process": "đọc tiến trình", "web": "tìm web",
                             "wait": "chờ", "tool": "dùng công cụ", "result": "nhận kết quả"}
                    unit["label"] = ("Đang " if call["pending"] else "Đã ") + verbs.get(call.get("action"), "chạy")
                    if call.get("target"):
                        unit["label"] += " " + safe_text(call["target"], 180)
                    if call.get("patch_added") or call.get("patch_removed"):
                        unit["label"] += " +%d −%d" % (call.get("patch_added", 0), call.get("patch_removed", 0))
                unit.pop("calls", None)
                unit.pop("items", None)
                unit["lazy"] = True
            for call in unit.get("calls", []):
                call.pop("text", None)
                call.pop("output", None)
                call.pop("patch_files", None)
                call["lazy"] = True
        return units

    @staticmethod
    def conversation_preview(session):
        """A bounded plain conversation tail, independent of tools/full history."""
        if not session:
            return []
        result = []
        for entry in reversed(session.conversation_tail or session.timeline):
            if entry['kind'] not in {'user', 'assistant'}:
                continue
            result.append({key: safe_text(entry[key], 640) if key == 'text' else entry[key]
                           for key in ('kind', 'text', 'timestamp', 'sequence')})
            if len(result) == 2:
                break
        return list(reversed(result))

    def wall(self, window, show_all=False, ids=None):
        return self.state(window, "", False, wall_view=True, show_all=show_all, ids=ids)

    def history_page(self, session_id, before=None):
        with self.lock:
            session = next((s for s in self.files.values() if s.id == session_id), None)
        if session is None:
            return None
        # The snapshot is immutable apart from its append-only offset index. File
        # reads and reconstruction happen outside the shared request lock.
        stat = session.path.stat()
        if ((stat.st_dev, stat.st_ino) != session.identity or stat.st_size < session.offset or
                (stat.st_size == session.offset and stat.st_mtime != session.mtime)):
            return {"reset": True, "entries": [], "before": 0, "end": 0}
        replay, start, end = session.history(before)
        return {"entries": [self.history_entry(e) for e in replay.timeline if e["sequence"] > start],
                "before": start, "end": end, "has_older": start > 0,
                "entries_seen": session.entries_seen, "tool_count": session.tool_count,
                "history_version": session.history_version}

    def full_call(self, session_id, call_id):
        with self.lock:
            session = next((s for s in self.files.values() if s.id == session_id), None)
        if session is None:
            return None
        before = session.entries_seen
        output = None
        # Only an explicitly expanded old call needs this bounded-memory search.
        while before > 0:
            replay, start, end = session.history(before)
            for entry in reversed(replay.timeline):
                if entry["kind"] == "tool_output" and entry.get("call_id") == call_id:
                    output = entry
                if entry["kind"] != "tool_call" or (entry.get("call_id") or str(entry["sequence"])) != call_id:
                    continue
                if output:
                    entry = {**entry, **{key: output.get(key) for key in ("status", "exit_code", "duration", "failed")}, "done": True}
                return {"call": self._call_view(entry, output, session.summary(time.time(), self.lock_ids)["status"] == "running",
                                                session.turn_start, full=True)}
            before = start
        return None

    def state(self, window, query, running, full=False, wall_view=False, show_all=False, ids=None,
              feeds_full=False, feed_ids=None, source="all", feeds_none=False):
        if full:
            self.refresh(window, full=True)
        else:
            self.start()
        with self.lock:
            now = time.time()
            groups = self.groups(window, now)
            items = []
            known = set()
            for session in self.files.values():
                known.add(session.id)
                if source == "cli" and session.originator.casefold().startswith("codex desktop"):
                    continue
                item = self.describe(session, groups.get(session.id, []), now, live=not feeds_none)
                if item["last_activity"] >= cutoff(window, now):
                    items.append(item)
            for thread, rows in groups.items():
                if thread in known:
                    continue
                items.append({"id": thread or "unknown", "title": ('Log API · ' + thread[:8]) if thread else 'Log API không có mã hội thoại',
                              "request_only": True,
                              "cwd": "", "project": "", "originator": "Cockpit", "model": rows[0]["model"],
                              "status": "unknown", "start": rows[-1]["timestamp"],
                              "last_activity": rows[0]["timestamp"], "last_assistant": "",
                              "accounts": sorted({r["account"] for r in rows}), "local": False,
                              "account_keys": sorted({r["account_key"] for r in rows}),
                              "current_account": rows[0]["account"], "current_account_key": rows[0]["account_key"],
                              "pending_call": None, "pending_calls": [], "drafting_since": None,
                              **counters(rows)})
            count_running = sum(i["status"] == "running" for i in items)
            title_map = {label: _EMAILS["details"].get(key, {}).get("title", label) for key, label in _EMAILS["map"].items()}
            for item in items:
                if not item["local"]:
                    item["current_speed_tps"] = self.speed_stats.get(item["current_account_key"], {}).get("speed_tps")
                    item["account_titles"] = {label: title_map.get(label, label) for label in item["accounts"]}
            if running:
                items = [i for i in items if i["status"] == "running"]
            if query:
                items = [i for i in items if query in (i["title"] + " " + i["cwd"] + " " + i["id"] + " " + i["model"] + " " + " ".join(i["accounts"])).casefold()]
            items.sort(key=lambda i: i["last_activity"], reverse=True)
            accounts = self.account_stats(now)
            sessions = {s.id: s for s in self.files.values()}
            result = {"now": now, "window": window, "running": count_running,
                    "liveness_source": "locks" if self.lock_ids is not None else "heuristic",
                    "stats": self.header_counters(now) if self.log_updated else self.header_stats,
                     "accounts": accounts,
                    "pool_health": pool_health(accounts, now),
                    "quota_usage": self.quota_usage.snapshot,
                    "account_sources": {"summaries_rows": _EMAILS["rows"],
                                         "registered_groups": sum(a["registered"] for a in accounts),
                                         "log_only": sum(not a["registered"] for a in accounts)},
                    "sessions": items, "parsed_sessions": sum(s.caught_up for s in self.files.values()),
                    "total_sessions": len(self.files), "discovery_complete": self.discovered,
                    "metrics_ready": self.metrics_ready,
                    "speed_as_of": self.speed_as_of, "speed_source": "request_logs.output_generation_ms",
                    "loading_sessions": sum(not s.caught_up for s in self.files.values()) + int(not self.discovered),
                    "warnings": self.warnings + ([self.log_warning] if self.log_warning else [])}
            if wall_view:
                # Reuse the single shared refresh above. Everything below reads caches only.
                if ids is not None:
                    items = [i for i in items if i["id"] in ids]
                elif not show_all:
                    items = [i for i in items if i["status"] in {"running", "idle"} or
                             (i["status"] in {"done", "stopped"} and i["last_activity"] >= now - 1800)]
                result["total"] = len(items)
                result["hidden"] = max(0, len(items) - 60)
                result["sessions"] = items[:60]
                result["recent"] = sum(i["status"] in {"done", "stopped"} and
                                       i["last_activity"] >= now - 1800 for i in result["sessions"])
            if feeds_full and feed_ids is None:
                feed_ids = set(i["id"] for i in items if i["status"] in {"running", "idle"} or
                               (i["status"] in {"done", "stopped"} and i["last_activity"] >= now - 1800))
                feed_ids = set(list(i["id"] for i in items if i["id"] in feed_ids)[:60])
            for item in result["sessions"]:
                # The full assistant message belongs to the detail endpoint.
                item.pop("last_assistant", None)
                count = 6 if wall_view or feeds_full and item["id"] in (feed_ids or set()) else 1
                item["timeline"] = [] if feeds_none else self.feed(sessions.get(item["id"]), count, live=wall_view)
                session = sessions.get(item['id'])
                if not feeds_none:
                    if session and session.preview_cache is None:
                        session.preview_cache = self.conversation_preview(session)
                    item['conversation_preview'] = session.preview_cache if session else []
                item["feed_units"] = count
            return result

    def detail(self, session_id, window, offset=0, limit=100, requests_only=False, full_call=None, recent=MAX_ENTRIES, entries_only=False):
        self.start()
        if full_call is not None:
            return self.full_call(session_id, full_call)
        with self.lock:
            now = time.time()
            thread = "" if session_id == "unknown" else session_id
            rows = list(self.groups(window, now).get(thread, []))
            session = next((s for s in self.files.values() if s.id == session_id), None)
        if session is None and not rows:
            return None
        page = {"requests": rows[offset:offset + limit], "request_total": len(rows), "offset": offset,
                "limit": limit, "has_more": offset + limit < len(rows)}
        if requests_only:
            return page
        if session is None:
            item = {"id": session_id, "title": ('Log API · ' + session_id[:8]) if session_id != 'unknown' else 'Log API không có mã hội thoại', "local": False,
                    "request_only": True,
                    "status": "unknown", "cwd": "", "project": "", "model": rows[0]["model"],
                    "start": rows[-1]["timestamp"], "last_activity": rows[0]["timestamp"],
                    "current_account": rows[0]["account"], "current_account_key": rows[0]["account_key"],
                    "current_speed_tps": self.speed_stats.get(rows[0]["account_key"], {}).get("speed_tps"),
                    "pending_call": None, "pending_calls": [], "drafting_since": None,
                    "accounts": sorted({r["account"] for r in rows}), "account_keys": sorted({r["account_key"] for r in rows}), **counters(rows)}
            return {"session": item, "timeline": [], "entries_seen": 0, "skipped_lines": 0, **page}
        tail = list(session.timeline)[-max(1, min(MAX_ENTRIES, recent)):]
        units = self.rendered_units(session, now=now, raw_limit=len(tail) or 1)
        if entries_only:
            # The client reconstructs groups from the exact raw tail already;
            # sending both copies doubles text and every collapsed call record.
            units = [unit for unit in units if unit['kind'] == 'live']
        return {"session": self.describe(session, rows, now),
                "timeline": units, "raw_count": len(tail),
                "history_entries": [self.history_entry(e) for e in tail], "history_before": session.entries_seen - len(tail),
                "history_version": session.history_version, "tool_count": session.tool_count,
                "parsed_bytes": session.offset,
                "entries_seen": session.entries_seen, "skipped_lines": session.skipped, **page}


MONITOR = Monitor()
CONTROL_FOLDER = Path(os.environ.get('LOCALAPPDATA', str(ROOT))) / 'CodexPoolMonitor'
UPDATES = UpdateChecker(CONTROL_FOLDER)
CONTROL_AUTH = ControlAuth(CONTROL_FOLDER)
NOTIFIER = WindowsNotifier(ROOT)
CONTROL = Controller(CONTROL_FOLDER, ROOT, notifier=NOTIFIER)


PET_NOTICES = ActivityLedger(CONTROL_FOLDER)


def pet_activity():
    """Status projection only, independent of transcript/API serialization."""
    with CONTROL.lock:
        pending_ids = {item['thread_id']: item.get('key') or str(item.get('created_at')) for item in CONTROL.pending.values() if item.get('state') == 'pending'}
        threads = [{'id': item['id'], 'title': item.get('title', 'Chat'), 'status': item.get('status'),
                    'revision': (item.get('messages') or [{}])[-1].get('id', ''), 'request_marker': pending_ids.get(item['id'])}
                   for item in CONTROL.threads.values()]
    external = globals().get('EXTERNAL')
    if external:
        pending_ids.update({item['thread_id']: item['key'] for item in external.relay_pending()
                            if item.get('state') == 'pending'})
        with external.cli.lock:
            pending_ids.update({item['thread_id']: item.get('key') for item in external.cli.pending.values() if item.get('state') == 'pending'})
            threads.extend({'id': item['id'], 'title': item.get('title', 'Chat'), 'status': item.get('status'),
                            'revision': (item.get('messages') or [{}])[-1].get('id', ''),
                            'request_marker': pending_ids.get(item['id'])}
                           for item in external.cli.threads.values() if item['id'] not in {row['id'] for row in threads})
    now = time.time()
    with MONITOR.lock:
        sessions = list(MONITOR.files.values())
        locks = MONITOR.lock_ids
    controlled_ids = {item['id'] for item in threads}
    for session in sessions:
        summary = session.summary(now, locks)
        status = summary['status']
        if summary['id'] not in controlled_ids:
            threads.append({'id': summary['id'], 'title': safe_text(str(summary.get('title', 'Chat')), 120),
                            'status': status, 'last_activity': summary.get('last_activity', 0),
                            'revision': str(summary.get('entries_seen', 0)),
                            'request_marker': pending_ids.get(summary['id'])})
    activity = PET_NOTICES.observe(threads, now)
    top = activity[0]['status'] if activity else 'idle'
    state = {'needs_attention': 'needs_attention', 'blocked': 'failed', 'ready': 'done', 'running': 'running', 'idle': 'idle'}[top]
    return {'pet_state': state, 'pending': bool(pending_ids), 'threads': threads, 'activity': activity[:64]}


PET = PetManager(ROOT, CONTROL_FOLDER, pet_activity)


def known_pet_thread(thread_id):
    with CONTROL.lock:
        if thread_id in CONTROL.threads:
            return True
    with MONITOR.lock:
        return any(item.id == thread_id for item in MONITOR.files.values())


def open_pet_thread(thread_id):
    import subprocess
    import sys
    from urllib.parse import urlencode
    with CONTROL.lock:
        controlled = thread_id in CONTROL.threads
    uri = 'codexpoolmonitor://request?' + urlencode({'thread': thread_id, 'view': 'control' if controlled else 'session'})
    runner = Path(sys.executable)
    if not getattr(sys, 'frozen', False) and runner.name.lower() == 'python.exe':
        runner = runner.with_name('pythonw.exe')
    command = [str(runner), uri] if getattr(sys, 'frozen', False) else [str(runner), str(ROOT / 'launcher.pyw'), uri]
    subprocess.Popen(command, cwd=str(ROOT), close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x08000000 if os.name == 'nt' else 0)


def open_pet_settings():
    import subprocess
    runner = Path(sys.executable)
    if not getattr(sys, 'frozen', False) and runner.name.lower() == 'python.exe':
        runner = runner.with_name('pythonw.exe')
    uri = 'codexpoolmonitor://settings?section=pet'
    command = [str(runner), uri] if getattr(sys, 'frozen', False) else [str(runner), str(ROOT / 'launcher.pyw'), uri]
    subprocess.Popen(command, cwd=str(ROOT), close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x08000000 if os.name == 'nt' else 0)


PET_ACTIONS = PetActions(CONTROL, CONTROL_FOLDER, open_pet_thread, known_pet_thread, open_pet_settings)

_DESKTOP_PREF = None
_DESKTOP_PREF_LOCK = threading.Lock()


def desktop_preferences():
    global _DESKTOP_PREF
    with _DESKTOP_PREF_LOCK:
        if _DESKTOP_PREF is None:
            import sys
            from desktop import StartupPreference
            runner = Path(sys.executable)
            if not getattr(sys, 'frozen', False) and runner.name.lower() == 'python.exe':
                runner = runner.with_name('pythonw.exe')
            command = ([str(runner), '--background'] if getattr(sys, 'frozen', False)
                       else [str(runner), str(ROOT / 'launcher.pyw'), '--background'])
            _DESKTOP_PREF = StartupPreference(CONTROL_FOLDER, launch_command=command)
        return _DESKTOP_PREF


def _resume_writer_state(path):
    """Probe an existing writer lock without creating, writing or removing it.

    Codex rollout/writer_lock.rs uses an exclusive OS lock; Drop can intentionally
    leave an unlocked file behind. A short shared probe distinguishes that stale
    file from a live writer. thread/resume still acquires Codex's exclusive lock,
    so a writer appearing after this advisory probe cannot be attached twice.
    """
    try:
        with path.open('rb') as stream:
            if os.name == 'nt':
                import ctypes
                from ctypes import wintypes
                import msvcrt

                class Overlapped(ctypes.Structure):
                    _fields_ = [('Internal', ctypes.c_size_t), ('InternalHigh', ctypes.c_size_t),
                                ('Offset', wintypes.DWORD), ('OffsetHigh', wintypes.DWORD),
                                ('hEvent', wintypes.HANDLE)]

                kernel = ctypes.WinDLL('kernel32', use_last_error=True)
                lock = kernel.LockFileEx
                lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped)]
                lock.restype = wintypes.BOOL
                unlock = kernel.UnlockFileEx
                unlock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.DWORD, ctypes.POINTER(Overlapped)]
                unlock.restype = wintypes.BOOL
                handle, overlap = msvcrt.get_osfhandle(stream.fileno()), Overlapped()
                if not lock(handle, 1, 0, 0xffffffff, 0xffffffff, ctypes.byref(overlap)):
                    return 'active' if ctypes.get_last_error() in {32, 33} else 'unknown'
                if not unlock(handle, 0, 0xffffffff, 0xffffffff, ctypes.byref(overlap)):
                    return 'unknown'
            else:
                import fcntl
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return 'active'
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        return 'idle'
    except FileNotFoundError:
        return 'idle'
    except OSError as failure:
        return 'active' if getattr(failure, 'winerror', None) in {32, 33} else 'unknown'


def _resume_rollout_metadata(thread_id, require_source=False):
    """Resolve only the selected ID, outside the moving two-day monitor cache."""
    with MONITOR.lock:
        session = next((s for s in MONITOR.files.values() if s.id == thread_id), None)
        if session and session.originator and not require_source:
            return session.summary(time.time(), set())
        cached_path = getattr(session, 'path', None) if session else None
    paths = [cached_path] if cached_path else []
    indexed = {}
    # The Codex thread table is indexed by ID. Read one row, never copy or scan
    # the database, and never touch account/auth state.
    for database in sorted(SESSION_ROOT.parent.glob('state_[0-9]*.sqlite'), reverse=True)[:3]:
        connection = None
        try:
            connection = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=.1)
            row = connection.execute('SELECT rollout_path, cwd, title FROM threads WHERE id=? LIMIT 1',
                                     (thread_id,)).fetchone()
            if row:
                paths.append(Path(row[0]))
                indexed = {'cwd': row[1] or '', 'title': row[2] or ''}
                break
        except (OSError, sqlite3.Error, TypeError, ValueError):
            pass
        finally:
            if connection:
                connection.close()
    # UUIDv7 timestamps locate the creation day directly when the index is absent.
    try:
        identifier = uuid.UUID(thread_id)
        if identifier.version == 7:
            created = datetime.fromtimestamp((identifier.int >> 80) / 1000).date()
            for delta in (-1, 0, 1):
                folder = SESSION_ROOT / (created + timedelta(days=delta)).strftime('%Y/%m/%d')
                paths.extend(folder.glob('rollout-*' + thread_id + '.jsonl'))
    except (ValueError, OSError, OverflowError):
        pass
    allowed = [SESSION_ROOT.resolve(), (SESSION_ROOT.parent / 'archived_sessions').resolve()]
    for path in paths[:12]:
        try:
            if (path.is_symlink() or path.suffix != '.jsonl' or path.stem[-36:] != thread_id
                    or not any(path.resolve().is_relative_to(root) for root in allowed)):
                continue
            with path.open('rb') as source:
                line = source.readline(MAX_LINE + 1)
            if len(line) > MAX_LINE:
                continue
            header = json.loads(line)
            metadata = header.get('payload', {})
            if header.get('type') != 'session_meta' or metadata.get('id') != thread_id:
                continue
            originator = metadata.get('originator', '')
            if not isinstance(originator, str) or not originator:
                continue
            return {'desktop': originator.casefold().startswith('codex desktop'),
                    'cwd': safe_text(metadata.get('cwd') or indexed.get('cwd'), 32000),
                    'title': safe_text(indexed.get('title') or 'Phiên CLI ' + thread_id[:8], 200)}
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return None


def control_resume_candidate(thread_id, owned=False):
    if not isinstance(thread_id, str) or not ID_PATTERN.fullmatch(thread_id):
        return {'eligible': False, 'reason': 'Định danh phiên không hợp lệ.', 'code': 'invalid_id'}
    if owned:
        with CONTROL.lock:
            if thread_id not in CONTROL.threads:
                return {'eligible': False, 'code': 'not_owned', 'reason': 'Cockpit không sở hữu phiên này.'}
    item = _resume_rollout_metadata(thread_id, require_source=owned)
    if not item:
        return {'eligible': False, 'code': 'missing_rollout',
                'reason': 'Chưa tìm thấy hội thoại CLI trên máy này. Dòng thống kê API không đủ để tiếp tục phiên.'}
    if item['desktop'] and not owned:
        return {'eligible': False, 'code': 'desktop',
                'reason': 'Phiên Desktop đang được ứng dụng Codex quản lý; chỉ xem'}
    writer = _resume_writer_state(LOCK_ROOT / (thread_id + '.lock'))
    if writer == 'active':
        return {'eligible': False, 'code': 'active_writer',
                'reason': 'Phiên CLI còn mở hoặc đang chạy. Đóng phiên ở ứng dụng cũ trước khi tiếp tục tại Cockpit.'}
    if writer != 'idle':
        return {'eligible': False, 'code': 'writer_state_unknown',
                'reason': 'Chưa xác minh được quyền ghi phiên CLI. Thử lại sau; phiên vẫn chỉ xem để tránh chạy đồng thời.'}
    return {'eligible': True, 'cwd': item['cwd'], 'title': item['title']}


CONTROL.resume_guard = control_resume_candidate
CONTROL.idle_resume_guard = lambda thread_id: control_resume_candidate(thread_id, owned=True)
EXTERNAL = ExternalControl(CONTROL_FOLDER / 'external-control', ROOT, CONTROL.command[0],
                           _resume_rollout_metadata, NOTIFIER)


_IDENTITY_LOCK = threading.Lock()


def get_connection_identity():
    """Private identity getter shared with discovery, never an unauth JSON response."""
    with _IDENTITY_LOCK:
        identity_path = CONTROL_FOLDER / 'connection-identity.json'
        identity = {}
        try:
            identity = json.loads(identity_path.read_text(encoding='utf-8'))
            server_id = str(uuid.UUID(identity.get('server_id') or identity.get('id')))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            server_id = str(uuid.uuid4())
            identity = {}
        secret = identity.get('proof_secret')
        if not isinstance(secret, str) or not re.fullmatch('[0-9a-f]{64}', secret):
            secret = secrets.token_hex(32)
        value = {'server_id': server_id, 'proof_secret': secret}
        if value != identity:
            identity_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=identity_path.parent,
                                                 prefix='.connection-', suffix='.tmp', delete=False) as output:
                    temporary = output.name
                    json.dump(value, output, separators=(',', ':'))
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, identity_path)
            finally:
                if temporary and os.path.exists(temporary):
                    os.unlink(temporary)
        return value


def get_connection_info():
    """Discovery integration hook; only authenticated callers receive this data."""
    return {**get_connection_identity(), 'origins': ['https://' + host for host in sorted(REMOTE_PROXY_HOSTS)]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_body(self, status, body, content_type, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            pass

    def json(self, status, data, cookie=None):
        self.send_body(status, json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8"), "application/json; charset=utf-8", cookie=cookie)

    def request_origin(self):
        """Validate peer and authority before trusting LAN or tailnet traffic."""
        try:
            peer = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            raise ControlError('Nguồn truy cập không được phép', 403)
        networks = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10')
        private = peer.version == 4 and any(peer in ipaddress.ip_network(net) for net in networks)
        if not (peer.is_loopback or private) or len(self.headers.get_all('Host', [])) != 1:
            raise ControlError('Nguồn truy cập không được phép', 403)
        host = self.headers.get('Host', '').lower()
        port = self.server.server_port
        loopback_hosts = {'127.0.0.1:' + str(port), 'localhost:' + str(port)}
        if host in loopback_hosts:
            if not peer.is_loopback:
                raise ControlError('Host không hợp lệ', 403)
            return 'http://' + host
        if host in REMOTE_PROXY_HOSTS:
            forwarded = self.headers.get('X-Forwarded-Proto', '')
            scheme = 'https' if (peer.is_loopback and forwarded == 'https') or host.endswith(':443') or ':' not in host else 'http'
            authority = host[:-4] if scheme == 'https' and host.endswith(':443') else host
            return scheme + '://' + authority
        try:
            from discovery import get_private_ipv4s
            addresses = get_private_ipv4s()
        except ImportError:
            addresses = []
        if host not in {str(address) + ':' + str(port) for address in addresses}:
            raise ControlError('Host không hợp lệ', 403)
        return 'http://' + host

    def control_context(self, write=False):
        expected_origin = self.request_origin()
        host = self.headers.get('Host', '').lower()
        local_hosts = {'127.0.0.1:' + str(self.server.server_port), 'localhost:' + str(self.server.server_port)}
        loopback = self.client_address[0] in {'127.0.0.1', '::1'}
        local = loopback and host in local_hosts
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise ControlError('Nguồn truy cập không được phép', 403)
        origin = self.headers.get('Origin')
        if write and origin != expected_origin:
            raise ControlError('Origin không hợp lệ', 403)
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
        except Exception:
            pass
        token = cookies.get('monitor_control')
        token = token.value if token else ''
        return local, token

    def _session_cookie(self, token):
        cookie = 'monitor_control=' + token + '; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800'
        if self.request_origin().startswith('https:'):
            cookie += '; Secure'
        return cookie

    def do_POST(self):
        try:
            local, token = self.control_context(write=True)
            if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                raise ControlError('Cần JSON', 415)
            if self.headers.get('Transfer-Encoding'):
                raise ControlError('Không hỗ trợ kiểu truyền này')
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 128 * 1024:
                raise ControlError('Yêu cầu quá lớn hoặc trống', 413)
            self.connection.settimeout(10)
            body = json.loads(self.rfile.read(size), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            if not isinstance(body, dict):
                raise ControlError('JSON không hợp lệ')
            route = urlsplit(self.path).path
            if route == '/api/control/pair/request':
                self.json(200, CONTROL_AUTH.request_pair(body.get('nonce'), body.get('label', 'Điện thoại')))
                return
            if route == '/api/control/pair/status':
                self.json(200, CONTROL_AUTH.pair_status(body.get('request_id'), body.get('nonce')))
                return
            if route == '/api/control/pair/claim':
                token, csrf = CONTROL_AUTH.claim_pair(body.get('request_id'), body.get('nonce'))
                self.json(200, {'csrf': csrf, **get_connection_info()}, cookie=self._session_cookie(token))
                return
            if route == '/api/control/login':
                token, csrf = CONTROL_AUTH.login(body.get('code'), local=local)
                self.json(200, {'csrf': csrf}, cookie=self._session_cookie(token))
                return
            if route == '/api/control/pet/action':
                with PET.lock:
                    key = self.headers.get('X-Cockpit-Pet', '')
                    valid = bool(local and key and PET.secret and secrets.compare_digest(key.encode(), PET.secret.encode()))
                if not valid:
                    raise ControlError('Kết nối thú cưng không hợp lệ', 401)
                self.json(200, PET_ACTIONS.perform(body))
                return
            csrf = self.headers.get('X-Monitor-CSRF', '')
            if not csrf or not CONTROL_AUTH.check(token, csrf):
                raise ControlError('Cần ghép nối thiết bị để điều khiển', 401)
            if route == '/api/control/external/action':
                self.json(200, EXTERNAL.perform(body))
                return
            if route == '/api/control/pet':
                try:
                    self.json(200, PET.update(body))
                except ValueError as exc:
                    raise ControlError(str(exc), 400)
                return
            if route == '/api/control/pet/read':
                if set(body) != {'thread_id', 'revision'} or not isinstance(body.get('revision'), str) or len(body['revision']) > 160:
                    raise ControlError('Xác nhận đã đọc không hợp lệ')
                thread_id = body.get('thread_id')
                if not isinstance(thread_id, str) or not ID_PATTERN.fullmatch(thread_id):
                    raise ControlError('Mã hội thoại không hợp lệ')
                pet_activity()
                self.json(200, {'read': PET_NOTICES.read(thread_id, revision=body['revision'])})
                return
            if route == '/api/control/pet/runtime-stop':
                if not local:
                    raise ControlError('Dừng cửa sổ thú cưng trên máy tính', 403)
                PET.stop()
                self.json(200, PET.snapshot())
                return
            if route == '/api/control/desktop':
                if not local:
                    raise ControlError('Thiết lập khởi động trên máy tính', 403)
                if set(body) != {'startup'} or not isinstance(body['startup'], bool):
                    raise ControlError('Thiết lập khởi động không hợp lệ')
                self.json(200, desktop_preferences().update(body['startup']))
                return
            if route == '/api/control/desktop/shutdown':
                if not local:
                    raise ControlError('Thoát ứng dụng trên máy tính', 403)
                if set(body) - {'force'} or not isinstance(body.get('force', False), bool):
                    raise ControlError('Yêu cầu thoát không hợp lệ')
                with CONTROL.lock:
                    busy = any(item.get('status') == 'running' for item in CONTROL.threads.values()) or bool(CONTROL.pending)
                if busy and not body.get('force'):
                    raise ControlError('Có tác vụ hoặc yêu cầu đang chờ. Thoát sẽ dừng các tác vụ do Cockpit quản lý.', 409)
                self.json(200, {'accepted': True})
                threading.Thread(target=self.server.shutdown, name='cockpit-shutdown', daemon=True).start()
                return
            if route == '/api/control/pair':
                if not local:
                    raise ControlError('Tạo mã ghép nối trên máy tính', 403)
                self.json(200, CONTROL_AUTH.pairing())
            elif route == '/api/control/pair/approve':
                if not local:
                    raise ControlError('Cho phép thiết bị trên máy tính', 403)
                self.json(200, CONTROL_AUTH.approve_pair(body.get('request_id'), body.get('decision')))
            elif route == '/api/control/action':
                self.json(200, CONTROL.perform(body))
            else:
                raise ControlError('Không tìm thấy đường dẫn', 404)
        except ControlError as exc:
            self.json(exc.status, {'error': safe_text(str(exc), 1000)})
        except (ValueError, UnicodeError):
            self.json(400, {'error': 'Yêu cầu không hợp lệ'})
        except Exception:
            self.json(500, {'error': 'Không thực hiện được; kiểm tra trạng thái phiên trước khi gửi lại'})

    def do_GET(self):
        try:
            self.control_context()
        except ControlError as exc:
            self.json(exc.status, {'error': str(exc)})
            return
        url = urlsplit(self.path)
        if url.path == '/api/control/pet/preview':
            try:
                local, token = self.control_context(write=bool(self.headers.get('Origin')))
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để xem pet', 401)
                query = parse_qs(url.query, max_num_fields=1, keep_blank_values=True)
                if set(query) != {'id'} or len(query['id']) != 1:
                    raise ValueError('Invalid pet preview query')
                self.send_body(200, PET.preview(query['id'][0]), 'image/png')
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            except (KeyError, OSError):
                self.json(404, {'error': 'Không tìm thấy pet'})
            except ValueError:
                self.json(400, {'error': 'Yêu cầu xem pet không hợp lệ'})
            return
        if url.path == '/api/control/pet/activity':
            try:
                local, token = self.control_context()
                if not local:
                    raise ControlError('Chỉ cửa sổ thú cưng cục bộ được đọc trạng thái', 403)
                value = PET.activity(self.headers.get('X-Cockpit-Pet', ''))
                if value is None:
                    raise ControlError('Kết nối thú cưng không hợp lệ', 401)
                self.json(200, value)
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/pet':
            try:
                local, token = self.control_context(write=bool(self.headers.get('Origin')))
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để xem thú cưng', 401)
                self.json(200, PET.snapshot())
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/desktop':
            try:
                local, token = self.control_context(write=bool(self.headers.get('Origin')))
                if not local or not CONTROL_AUTH.check(token):
                    raise ControlError('Thiết lập khởi động trên máy tính', 403)
                self.json(200, desktop_preferences().snapshot())
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/updates':
            try:
                local, token = self.control_context(write=bool(self.headers.get('Origin')))
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để xem cập nhật', 401)
                query = parse_qs(url.query, max_num_fields=1)
                if set(query) - {'force'} or query.get('force', ['0'])[0] not in {'0', '1'}:
                    raise ValueError('Invalid update query')
                self.json(200, UPDATES.status(force=query.get('force', ['0'])[0] == '1'))
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            except ValueError:
                self.json(400, {'error': 'Yêu cầu không hợp lệ'})
            return
        if url.path == '/api/connection-proof':
            try:
                query = parse_qs(url.query, max_num_fields=1)
                nonce = query.get('nonce', [''])[0]
                CONTROL_AUTH._pair_secret(nonce)
                origin = self.request_origin()
                identity = get_connection_identity()
                message = 'codex-cockpit-v1\n' + nonce + '\n' + identity['server_id'] + '\n' + origin
                proof = hmac.new(bytes.fromhex(identity['proof_secret']), message.encode('utf-8'), hashlib.sha256).hexdigest()
                self.json(200, {'server_id': identity['server_id'], 'origin': origin, 'proof': proof})
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            except ValueError:
                self.json(400, {'error': 'Yêu cầu không hợp lệ'})
            return
        if url.path in {'/api/connection-info', '/api/control/connection-info', '/api/control/pair/requests'}:
            try:
                local, token = self.control_context()
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để điều khiển', 401)
                if url.path == '/api/control/pair/requests':
                    if not local:
                        raise ControlError('Duyệt thiết bị trên máy tính', 403)
                    self.json(200, {'requests': CONTROL_AUTH.pending_pairs()})
                else:
                    self.json(200, get_connection_info())
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/external/capabilities':
            try:
                local, token = self.control_context()
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để điều khiển', 401)
                query = parse_qs(url.query, max_num_fields=1)
                thread_id = query.get('thread_id', [''])[0]
                candidate = control_resume_candidate(thread_id)
                if candidate.get('eligible'):
                    self.json(200, {'thread_id': thread_id, 'transport': 'cockpit', 'can_send': True,
                                    'can_respond': True, 'reason': ''})
                    return
                self.json(200, EXTERNAL.capabilities(thread_id))
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/status':
            try:
                local, token = self.control_context()
                csrf = CONTROL_AUTH.check(token)
                self.json(200, {'local': local, 'authenticated': bool(csrf), 'csrf': csrf},
                          cookie=self._session_cookie(token) if csrf else None)
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            return
        if url.path == '/api/control/state':
            try:
                local, token = self.control_context()
                if not CONTROL_AUTH.check(token):
                    raise ControlError('Cần ghép nối thiết bị để điều khiển', 401)
                query = parse_qs(url.query, max_num_fields=4)
                thread = query.get('thread_id', [''])[0]
                version = int(query.get('version', ['-1'])[0])
                candidate = None
                if ID_PATTERN.fullmatch(thread) and thread not in CONTROL.threads:
                    candidate = control_resume_candidate(thread)
                shared = EXTERNAL.snapshot(thread_id=thread, summary=query.get('summary', ['1'])[0] == '1')
                def combined_version(core):
                    return int(hashlib.sha256(json.dumps([core, shared, candidate], sort_keys=True,
                                   separators=(',', ':')).encode()).hexdigest()[:12], 16)
                with CONTROL.lock:
                    current_version = combined_version(CONTROL.version)
                if version == current_version:
                    value = {'version': current_version, 'unchanged': True}
                else:
                    value = CONTROL.snapshot(thread_id=thread, summary=query.get('summary', ['1'])[0] == '1')
                    value['version'] = combined_version(value['version'])
                    existing = {item['id'] for item in value.get('threads', [])}
                    value['threads'].extend(item for item in shared['threads'] if item['id'] not in existing)
                    value['pending'].extend(shared.get('pending', []))
                value['candidate'] = candidate
                value['notification_error'] = NOTIFIER.error
                self.json(200, value)
            except ControlError as exc:
                self.json(exc.status, {'error': str(exc)})
            except ValueError:
                self.json(400, {'error': 'Tham số điều khiển không hợp lệ'})
            return
        if url.path == "/":
            self.send_body(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
            return
        if url.path in {'/control.js', '/control.css', '/view-options.js', '/view-options.css', '/accounts.js', '/accounts.css', '/chat-filters.js', '/chat-filters.css', '/chat-shell.js', '/chat-shell.css'}:
            mime = 'application/javascript' if url.path.endswith('.js') else 'text/css'
            self.send_body(200, (ROOT / url.path[1:]).read_bytes(), mime + '; charset=utf-8')
            return
        if url.path in {"/monitor.svg", "/monitor.png", "/monitor.ico", "/favicon.ico"}:
            name = "monitor.ico" if url.path == "/favicon.ico" else url.path[1:]
            asset = ROOT / name
            mime = {".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}[asset.suffix]
            self.send_body(200, asset.read_bytes(), mime)
            return
        if url.path not in {"/api/state", "/api/wall", "/api/session", "/api/requests", "/api/history"}:
            self.json(404, {"error": "Không tìm thấy đường dẫn"})
            return
        local, token = self.control_context()
        if not local and not CONTROL_AUTH.check(token):
            self.json(401, {'error': 'Cần ghép nối thiết bị để đọc hội thoại'})
            return
        try:
            args = parse_qs(url.query, max_num_fields=12, keep_blank_values=True)
            window = args.get("window", ["2d"])[0]
            if window not in WINDOWS:
                raise ValueError("Khoảng thời gian không hợp lệ")
            if url.path == "/api/wall":
                show_all = args.get("all", ["0"])[0]
                if show_all not in {"0", "1"}:
                    raise ValueError("Giá trị all phải là 0 hoặc 1")
                ids = args.get("ids", [None])[0]
                if ids is not None:
                    ids = ids.split(",") if ids else []
                    if len(ids) > 60 or any(i != "unknown" and not ID_PATTERN.fullmatch(i) for i in ids):
                        raise ValueError("Danh sách tối đa 60 mã phiên hợp lệ")
                    ids = set(ids)
                value = MONITOR.wall(window, show_all == "1", ids)
            elif url.path == "/api/state":
                feeds = args.get("feeds", ["brief"])[0]
                source = args.get("source", ["all"])[0]
                if feeds not in {"brief", "full", "none"} or source not in {"all", "cli"}:
                    raise ValueError("Tùy chọn dữ liệu không hợp lệ")
                feed_ids = args.get("feed_ids", [None])[0]
                if feed_ids is not None:
                    feed_ids = feed_ids.split(",") if feed_ids else []
                    if len(feed_ids) > 60 or any(i != "unknown" and not ID_PATTERN.fullmatch(i) for i in feed_ids):
                        raise ValueError("Danh sách tối đa 60 mã phiên hợp lệ")
                    feed_ids = set(feed_ids)
                value = MONITOR.state(window, args.get("q", [""])[0][:300].casefold(),
                                      args.get("running", ["0"])[0] == "1",
                                      feeds_full=feeds == "full", feed_ids=feed_ids, source=source, feeds_none=feeds == "none")
            else:
                session_id = args.get("id", [""])[0]
                if session_id != "unknown" and not ID_PATTERN.fullmatch(session_id):
                    raise ValueError("Mã phiên không hợp lệ")
                offset = max(0, int(args.get("offset", ["0"])[0]))
                limit = max(1, min(200, int(args.get("limit", ["100"])[0])))
                full_call = args.get("call_id", [None])[0]
                if full_call is not None and (not full_call or len(full_call) > 160):
                    raise ValueError("Mã công cụ không hợp lệ")
                if url.path == "/api/history":
                    before = args.get("before", [None])[0]
                    value = MONITOR.history_page(session_id, None if before is None else max(0, int(before)))
                else:
                    recent = max(1, min(MAX_ENTRIES, int(args.get('recent', [str(MAX_ENTRIES)])[0])))
                    value = MONITOR.detail(session_id, window, offset, limit, url.path == "/api/requests", full_call, recent,
                                           entries_only=args.get('transcript', [''])[0] == 'entries')
                if value is None:
                    self.json(404, {"error": "Không tìm thấy phiên trong khoảng đã chọn"})
                    return
            self.json(200, value)
        except ValueError as exc:
            self.json(400, {"error": safe_text(str(exc), 200)})
        except Exception:
            self.json(500, {"error": "Không đọc được dữ liệu; hãy thử lại sau"})


def selftest():
    started = time.perf_counter()
    state = MONITOR.state("today", "", False, full=True)
    joined = sum(s["local"] and s["requests"] > 0 for s in state["sessions"])
    print("Sessions parsed today:", state["parsed_sessions"])
    print("Cockpit requests last 24h:", state["stats"]["24h"]["requests"])
    print("Threads joined:", joined)
    print("3 most recent sessions:")
    labels = {"running": "đang chạy", "idle": "chờ lệnh", "done": "xong", "stopped": "dừng", "unknown": "không rõ phiên", "loading": "đang đọc log"}
    for item in state["sessions"][:3]:
        print(json.dumps({"id": item["id"], "title": item["title"], "status": labels[item["status"]], "accounts": item["accounts"]}, ensure_ascii=False))
    for warning in state["warnings"]:
        print("WARNING:", warning)
    elapsed = time.perf_counter() - started
    print("Elapsed: %.3f s" % elapsed)
    return 1 if state["warnings"] or elapsed >= 10 else 0


def claim_server_instance(port):
    """Keep one backend per user/port, including simultaneous launcher starts."""
    if os.name != "nt":
        return True
    import msvcrt
    folder = Path(os.environ.get("LOCALAPPDATA", str(ROOT))) / "CodexPoolMonitor"
    folder.mkdir(parents=True, exist_ok=True)
    guard = (folder / ("server-" + str(port) + ".lock")).open("a+b")
    try:
        guard.seek(0)
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        guard.close()
        return None
    return guard


def main():
    global get_connection_info
    parser = argparse.ArgumentParser(description="Codex Cockpit")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument('--host', choices=['127.0.0.1', '0.0.0.0'], default='0.0.0.0')
    parser.add_argument('--no-discovery', action='store_true')
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if hasattr(__import__("sys").stdout, "reconfigure"):
        __import__("sys").stdout.reconfigure(encoding="utf-8")
    if args.selftest:
        return selftest()
    if not 1 <= args.port <= 65535:
        parser.error("Cổng phải nằm trong khoảng 1–65535")
    instance_guard = claim_server_instance(args.port)
    if instance_guard is None:
        return 0
    from network import ServerBindings
    from discovery import get_private_ipv4s
    bindings = ServerBindings(Handler, args.port, get_private_ipv4s if args.host != '127.0.0.1' else lambda: [])
    bindings.refresh()
    advertiser = None
    try:
        from discovery import DiscoveryAdvertiser, connection_info
        identity = get_connection_identity()
        get_connection_info = lambda: {**identity, **connection_info(args.port, REMOTE_PROXY_HOSTS, server_id=identity['server_id'])}
        if args.host != '127.0.0.1' and args.port == 8765 and not args.no_discovery:
            advertiser = DiscoveryAdvertiser(CONTROL_FOLDER, args.port, REMOTE_PROXY_HOSTS, server_id=identity['server_id'], on_addresses_changed=bindings.refresh)
    except (ImportError, OSError, RuntimeError):
        # Local operation remains available when multicast is unavailable.
        advertiser = None
    with bindings.primary as server:
        if advertiser:
            advertiser.start()
        MONITOR.start()
        EXTERNAL.start()
        PET.attach(args.port)
        if __import__("sys").stdout:
            print("Codex Cockpit: http://127.0.0.1:%d" % args.port, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            PET.stop()
            if advertiser:
                advertiser.stop()
            bindings.close()
            EXTERNAL.close()
            CONTROL.close()
            NOTIFIER.close()
            MONITOR.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
