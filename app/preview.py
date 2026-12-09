import json
import functools
import json
import re

_CALL = re.compile(r"tools\.(\w+)\s*\(")
_STR = {'"': re.compile(r'"((?:[^"\\]|\\.)*)"', re.S),
        "'": re.compile(r"'((?:[^'\\]|\\.)*)'", re.S),
        "`": re.compile(r"`((?:[^`\\]|\\.)*)`", re.S)}
_PATCH = re.compile(r"\*\*\* (Add|Update|Delete) File: ([^\r\n\"']+)")
_NOISE = re.compile(r"^\s*(?:\[Console\]::\w*Encoding\s*=[^;]*;\s*|\$OutputEncoding\s*=[^;]*;\s*|chcp \d+[^;]*;\s*)+", re.I)
_VERB = {"Add": "tạo", "Update": "sửa", "Delete": "xoá"}


def _js_string(text, key):
    """Value of `key: "..."` (or '...' / `...`) inside a JS object literal, decoded."""
    m = re.search(r"[\"']?%s[\"']?\s*:\s*([\"'`])" % key, text)
    if not m:
        return ""
    s = _STR[m.group(1)].match(text, m.end() - 1)
    if not s:
        return text[m.end():m.end() + 200]
    raw = s.group(1)
    try:
        return json.loads('"' + raw.replace("\n", "\\n") + '"') if m.group(1) == '"' else raw.replace("\\n", "\n")
    except ValueError:
        return raw


def _short(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _base(path):
    return path.strip().replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def tool_preview(name, args, limit=220):
    """One readable line for a Codex tool call: the real commands inside an `exec` script."""
    args = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    short_name = name.rsplit(".", 1)[-1].rsplit("__", 1)[-1]
    if short_name in ("sleep", "wait", "wait_agent"):
        try:
            value = json.loads(args)
            ms = value.get("duration_ms") or value.get("timeout_ms") or value.get("yield_time_ms")
            return f"chờ {round(ms / 1000)} giây" if ms else "chờ"
        except (ValueError, AttributeError, TypeError):
            return "chờ"
    calls = list(_CALL.finditer(args))
    if not calls and short_name == "apply_patch":
        files = [f"{_VERB[v]} {_base(p)}" for v, p in _PATCH.findall(args.replace("\\n", "\n"))]
        return _short("✎ " + (", ".join(dict.fromkeys(files)) or "sửa file"), limit)
    if not calls and short_name == "view_image":
        return "🖼 " + _base(_js_string(args, "path") or "ảnh")
    if not calls and short_name == "write_stdin":
        return "⌨ đọc tiến trình"
    if not calls and "web" in name:
        query = _js_string(args, "q") or _js_string(args, "query")
        return _short("🔎 " + (query or "tìm web"), limit)
    if not calls:
        for key in ("cmd", "command"):
            v = _js_string(args, key)
            if v:
                return _short("$ " + v, limit)
        return _short(args, limit)
    parts = []
    for i, m in enumerate(calls):
        body = args[m.end():calls[i + 1].start() if i + 1 < len(calls) else len(args)]
        tool = m.group(1)
        if tool == "exec_command":
            parts.append("$ " + (_NOISE.sub("", _js_string(body, "cmd")) or "?"))
        elif tool == "apply_patch":
            files = [f"{_VERB[v]} {_base(p)}" for v, p in _PATCH.findall(body.replace("\\n", "\n"))]
            parts.append("✎ " + (", ".join(dict.fromkeys(files)) or "sửa file"))
        elif tool == "write_stdin":
            chars = _js_string(body, "chars")
            parts.append("⌨ " + (repr(chars)[1:-1] if chars else "đọc tiếp tiến trình"))
        elif tool == "view_image":
            parts.append("🖼 " + _base(_js_string(body, "path") or "ảnh"))
        elif tool.startswith("web"):
            q = _js_string(body, "q") or _js_string(body, "query")
            parts.append("🔎 " + (q or "tìm web"))
        elif tool == "clock__curr_time":
            parts.append("xem giờ")
        else:
            parts.append(tool)
    first = _short(parts[0], limit)
    if len(parts) > 1:
        first = _short(parts[0], limit - 14) + f"  (+{len(parts) - 1} lệnh)"
    return first


_WALL = re.compile(r"(?:Wall time:?\s*|wall_time_seconds[\"']?\s*:\s*)([\d.]+)", re.I)
_EXIT = re.compile(r"(?:exit[_ ]code|exited with code)[\"']?\s*:?\s*(-?\d+)", re.I)


def patch_details(name, args):
    """Extract actual patch bodies, including patches nested in JS tool scripts."""
    text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    bodies = []
    if "apply_patch" not in name and "apply_patch" not in text:
        return {"patch_added": 0, "patch_removed": 0, "patch_files": []}
    if "*** Begin Patch" in text and text.lstrip().startswith("***"):
        bodies = [text]
    else:
        # JSON tool arguments can wrap the patch; JS exec scripts use a string literal.
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, str):
            bodies = [parsed]
        elif isinstance(parsed, dict):
            bodies = [v for v in parsed.values() if isinstance(v, str) and "*** Begin Patch" in v]
        if not bodies:
            for match in re.finditer(r"(?:tools\.)?apply_patch\s*\(\s*([\"'`])", text):
                literal = _STR[match.group(1)].match(text, match.end() - 1)
                if literal:
                    raw = literal.group(1)
                    try:
                        bodies.append(json.loads('"' + raw.replace("\n", "\\n") + '"')
                                      if match.group(1) == '"' else raw.replace("\\n", "\n"))
                    except ValueError:
                        bodies.append(raw.replace("\\n", "\n"))
            if not bodies:
                candidate = _js_string(text, "patch") or _js_string(text, "input")
                if candidate:
                    bodies = [candidate]
    lines = "\n".join(bodies).splitlines()
    files = list(dict.fromkeys(p.strip() for body in bodies for _, p in _PATCH.findall(body)))
    return {"patch_added": sum(line.startswith("+") and not line.startswith("+++") for line in lines),
            "patch_removed": sum(line.startswith("-") and not line.startswith("---") for line in lines),
            "patch_files": files}


def activity_meta(name, args):
    """Small, display-ready activity metadata; no client-side argument parsing."""
    text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
    preview = tool_preview(name, args)
    details = patch_details(name, args)
    action, icon, target = "run", "›", preview
    if preview.startswith("✎"):
        action, icon = "edit", "✎"
        target = preview[1:].strip()
        if target.startswith("tạo "):
            action, target = "create", target[4:]
        elif target.startswith("xoá "):
            action, target = "delete", target[4:]
        elif target.startswith("sửa "):
            target = target[4:]
    elif preview.startswith("⌨"):
        action, icon, target = "process", "↳", ""
    elif preview.startswith("🖼"):
        action, icon, target = "image", "▧", preview[1:].strip()
    elif preview.startswith("🔎"):
        action, icon, target = "web", "⌕", preview[1:].strip()
    elif preview.startswith("chờ"):
        action, icon, target = "wait", "◷", preview[3:].strip()
    elif preview.startswith("$"):
        target = preview[1:].strip()
    elif not _CALL.search(text):
        action, icon, target = "tool", "›", name.rsplit(".", 1)[-1]
    command_count = len(re.findall(r"tools\.exec_command\s*\(", text))
    if not command_count and (preview.startswith("$") or action == "run"):
        command_count = 1
    return {"preview": preview, "action": action, "icon": icon, "target": target,
            "command_count": command_count, **details}



_REPR_TEXT = re.compile(r"""'text':\s*(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""", re.S)
_ESC = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", re.S)
_SIMPLE_ESC = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"',
               "0": "\0", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
_WALL_LINE = re.compile(r"^[ \t]*Wall time.*$", re.M)
_EXIT_LINE = re.compile(r"^[ \t]*(?:Process exited|exit[_ ]code|exited with code).*$", re.M | re.I)
_FAIL_LINE = re.compile(r"^[ \t]*(?:Script failed|Traceback|Error:|Error executing tool)", re.M)


def _unescape(match):
    code = match.group(1)
    if code[0] in "xuU" and len(code) > 1:
        return chr(int(code[1:], 16))
    return _SIMPLE_ESC.get(code, "\\" + code)


@functools.lru_cache(maxsize=256)
def fast_parse(text):
    """Parse a tool-output envelope once: JSON, or the Python-repr list of
    {'type', 'text'} parts that Codex's exec tool writes. Never evaluates code.
    Returns None when the text is not such an envelope."""
    if not isinstance(text, str) or len(text) > 2 * 1024 * 1024:
        return None
    s = text.lstrip()
    if s[:1] not in ("[", "{", '"'):  # '"' = a JSON-encoded string wrapping another envelope
        return None
    try:
        return json.loads(s)
    except (ValueError, RecursionError):
        pass
    if s.startswith("[{") and "'text'" in s[:300]:
        parts = [{"type": "input_text",
                  "text": _ESC.sub(_unescape, m.group(1) if m.group(1) is not None else m.group(2))}
                 for m in _REPR_TEXT.finditer(s)]
        if parts:
            return parts
    if len(s) <= 4096:  # rare small Python-repr envelopes; cheap at this size
        try:
            import ast
            return ast.literal_eval(s)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            pass
    return None


def output_meta(value):
    """Read result envelopes, without mistaking printed source/output for an exit code."""
    durations, exits, failures = [], [], []

    def scan(item, depth=0):
        if depth >= 8:
            return
        if isinstance(item, dict):
            if any(key in item for key in ("exit_code", "wall_time_seconds", "is_error", "isError")):
                try:
                    code = int(item.get("exit_code") or 0)
                    if code:
                        exits.append(code)
                except (TypeError, ValueError, OverflowError):
                    pass
                try:
                    duration = float(item["wall_time_seconds"])
                    if 0 <= duration < float("inf"):
                        durations.append(duration)
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
                failures.append(item.get("is_error") is True or item.get("isError") is True)
                return  # stdout may contain examples of failures; it is not metadata.
            if "output" in item:
                scan(item["output"], depth + 1)
            elif "text" in item:
                scan(item["text"], depth + 1)
            elif "content" in item:
                scan(item["content"], depth + 1)
            return
        if isinstance(item, list):
            for part in item:
                scan(part, depth + 1)
            return
        if not isinstance(item, str) or len(item) > 2 * 1024 * 1024:
            return
        parsed = fast_parse(item)
        if parsed is not None and parsed != item:
            scan(parsed, depth + 1)
            return
        for line in _WALL_LINE.findall(item):
            wall = _WALL.search(line)
            if wall:
                try:
                    duration = float(wall.group(1))
                    if 0 <= duration < float("inf"):
                        durations.append(duration)
                except ValueError:
                    pass
        for line in _EXIT_LINE.findall(item):
            exits.extend(int(c) for c in _EXIT.findall(line) if int(c))
        if _FAIL_LINE.search(item):
            failures.append(True)
        if "Output:\n" in item:
            scan(item.split("Output:\n", 1)[1], depth + 1)

    scan(value)
    failed = bool(exits or any(failures))
    duration = durations[0] if durations else None
    exit_code = exits[0] if exits else 0
    bits = ([f"{duration:.1f}s"] if duration is not None else [])
    if exits:
        bits.append("mã thoát " + ",".join(map(str, sorted(set(exits)))))
    elif failed:
        bits.append("lỗi")
    return {"status": " · ".join(bits), "duration": duration, "exit_code": exit_code, "failed": failed}


def output_preview(text):
    """Compatibility helper for callers that only need the short status."""
    return output_meta(text)["status"]
