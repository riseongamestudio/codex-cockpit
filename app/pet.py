"""Optional native Windows pet. Run in a separate --pet process, never a WebView.

Importing this module creates no window/thread/backend. Pillow is loaded only when
decoding an explicitly installed character asset. No input hooks or model calls.
"""
from bisect import bisect_right
from collections import OrderedDict
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from functools import cached_property
import hashlib
import hmac
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from urllib.parse import quote

STATES = ('idle', 'running', 'thinking', 'needs_attention', 'done', 'failed',
          'running-right', 'running-left', 'waving', 'jumping', 'waiting', 'review')
MAX_FPS = 24
MIN_FRAME_MS = math.ceil(1000 / MAX_FPS)
MAX_FRAMES = 120
MAX_CACHE_BYTES = 8 * 1024 * 1024
MAX_ACTIVITY_BYTES = 128 * 1024
MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_SOURCE_PIXELS = 4 * 1024 * 1024
MAX_SOURCE_FRAMES = 2000
MAX_SOURCE_PIXEL_WORK = 128 * 1024 * 1024
WINDOW_CLASS = 'CodexCockpitPetV1'
# Published hatch-pet compose_atlas.py contract; no generated art is bundled here.
CODEX_ROWS = {'idle': (0, 6), 'running-right': (1, 8), 'running-left': (2, 8),
              'waving': (3, 4), 'jumping': (4, 5), 'failed': (5, 8),
              'waiting': (6, 6), 'running': (7, 6), 'review': (8, 6)}
CODEX_STATE_MAP = {'idle': 'idle', 'running': 'running', 'thinking': 'review',
                   'needs_attention': 'waiting', 'done': 'waving', 'failed': 'failed'}


@dataclass(frozen=True)
class Frame:
    bgra: bytes
    duration_ms: int


@dataclass(frozen=True)
class Animation:
    width: int
    height: int
    frames: tuple

    @cached_property
    def nbytes(self):
        return sum(len(frame.bgra) for frame in self.frames)

    @cached_property
    def duration_ms(self):
        return sum(frame.duration_ms for frame in self.frames)

    @cached_property
    def boundaries(self):
        values, total = [], 0
        for frame in self.frames:
            total += frame.duration_ms
            values.append(total)
        return tuple(values)

    def frame_at(self, elapsed_ms, *, repeat=True):
        """Skip missed frames after a pause; never issue catch-up redraw bursts."""
        if not repeat and elapsed_ms >= self.duration_ms:
            return 0, 0
        position = max(0, int(elapsed_ms)) % self.duration_ms
        index = bisect_right(self.boundaries, position)
        return index, max(MIN_FRAME_MS, self.boundaries[index] - position)


@dataclass(frozen=True)
class AtlasAsset:
    path: Path
    row: int
    count: int
    duration_ms: int = 100


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    states: dict

    def asset(self, state):
        return self.states.get(state) or self.states['idle']


class AssetPack:
    def __init__(self, folder):
        supplied = Path(folder).resolve()
        self.folder = supplied.parent if supplied.is_file() else supplied
        manifest = self.folder / 'manifest.json'
        if supplied.name == 'pet.json' or not manifest.exists():
            self._codex_pet(self.folder / 'pet.json')
            return
        if manifest.stat().st_size > 128 * 1024:
            raise ValueError('Pet manifest too large')
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('Unsupported pet manifest')
        size = data.get('logical_size', 160)
        if isinstance(size, bool) or not isinstance(size, int) or not 128 <= size <= 192:
            raise ValueError('Pet size must be 128..192 logical pixels')
        self.logical_size = size
        rows = data.get('characters')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
            raise ValueError('An installed character is required')
        self.characters = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('Invalid character')
            key, name, states = row.get('id'), row.get('name'), row.get('states')
            if (not isinstance(key, str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,47}', key)
                    or key in seen or not isinstance(name, str) or not 1 <= len(name) <= 60
                    or any(ord(character) < 32 for character in name)
                    or not isinstance(states, dict) or 'idle' not in states or set(states) - set(STATES)):
                raise ValueError('Invalid character identity/states')
            assets = {}
            for state, value in states.items():
                if not isinstance(value, str) or '\\' in value:
                    raise ValueError('Asset paths must be relative portable paths')
                relative = PurePosixPath(value)
                if relative.is_absolute() or '..' in relative.parts:
                    raise ValueError('Asset path leaves pack')
                asset = (self.folder / value).resolve()
                if (not asset.is_relative_to(self.folder) or asset.suffix.lower() not in {'.webp', '.gif', '.png'}
                        or not asset.is_file()):
                    raise ValueError('Asset missing or unsupported')
                assets[state] = asset
            self.characters.append(Character(key, name, assets))
            seen.add(key)

    def _codex_pet(self, manifest):
        if manifest.stat().st_size > 128 * 1024:
            raise ValueError('Pet manifest too large')
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Invalid Codex pet manifest')
        key, name, value = data.get('id'), data.get('displayName'), data.get('spritesheetPath')
        if (not isinstance(key, str) or not 1 <= len(key) <= 128 or any(ord(c) < 32 for c in key)
                or not isinstance(name, str) or not 1 <= len(name) <= 80 or any(ord(c) < 32 for c in name)
                or not isinstance(value, str) or '\\' in value):
            raise ValueError('Invalid Codex pet identity')
        relative = PurePosixPath(value)
        path = (self.folder / value).resolve()
        if (relative.is_absolute() or '..' in relative.parts or not path.is_relative_to(self.folder)
                or path.suffix.lower() not in {'.png', '.webp'} or not path.is_file()):
            raise ValueError('Invalid Codex atlas path')
        from PIL import Image
        if path.stat().st_size > 20 * 1024 * 1024:
            raise ValueError('Codex atlas exceeds 20 MiB')
        with Image.open(path) as image:
            if image.format not in {'PNG', 'WEBP'} or image.size != (1536, 1872) or getattr(image, 'n_frames', 1) != 1:
                raise ValueError('Codex atlas must be a static 1536x1872 PNG/WebP')
        states = {state: AtlasAsset(path, *CODEX_ROWS[row]) for state, row in CODEX_STATE_MAP.items()}
        states.update({state: AtlasAsset(path, *spec) for state, spec in CODEX_ROWS.items() if state not in states})
        self.logical_size = 160
        self.characters = [Character(key, name, states)]

    def character(self, key=None):
        return next((character for character in self.characters if character.id == key), self.characters[0])


class PetLibrary:
    """Merge installed local packs; never download or invent a character."""
    def __init__(self, folder):
        self.folder = Path(folder)
        self.logical_size = 160
        self.characters = []
        self.errors = []
        folders = [self.folder] if (self.folder / 'manifest.json').is_file() or (self.folder / 'pet.json').is_file() else (
            sorted(path for path in self.folder.iterdir() if path.is_dir())[:64] if self.folder.is_dir() else [])
        for path in folders:
            try:
                pack = AssetPack(path)
                for character in pack.characters:
                    if any(existing.id == character.id for existing in self.characters):
                        raise ValueError('Duplicate installed character id')
                    self.characters.append(character)
            except (OSError, ValueError, TypeError, KeyError):
                self.errors.append(path.name)

    def character(self, key=None):
        if not self.characters:
            raise ValueError('Chưa có bộ nhân vật thú cưng')
        return next((character for character in self.characters if character.id == key), self.characters[0])


def _rgba_frames(path, pixels, max_frames, byte_budget):
    """Decode GIF/WebP disposal through Pillow, retaining only bounded samples."""
    from PIL import Image, ImageOps
    path = Path(path)
    if path.suffix.lower() not in {'.webp', '.gif', '.png'} or path.stat().st_size > MAX_INPUT_BYTES:
        raise ValueError('Unsupported or oversized pet asset')
    if not isinstance(pixels, int) or not 64 <= pixels <= 384:
        raise ValueError('Invalid physical pet size')
    limit = min(MAX_FRAMES, max_frames, byte_budget // (pixels * pixels * 4))
    if limit < 1:
        raise ValueError('Pet frame exceeds cache budget')
    frames, durations = [], []
    with Image.open(path) as image:
        if image.format not in {'GIF', 'WEBP', 'PNG'} or image.width * image.height > MAX_SOURCE_PIXELS:
            raise ValueError('Invalid pet image dimensions/format')
        count = getattr(image, 'n_frames', 1)
        if not 1 <= count <= MAX_SOURCE_FRAMES or count * image.width * image.height > MAX_SOURCE_PIXEL_WORK:
            raise ValueError('Pet source has too many frames')
        stride = max(1, math.ceil(count / limit))
        total = 0
        for index in range(count):
            image.seek(index)
            # Animated WebP publishes this frame's duration only after load().
            # Loading also applies GIF/APNG disposal before selecting a sample.
            image.load()
            duration = image.info.get('duration', 100)
            duration = int(duration) if isinstance(duration, (int, float)) and math.isfinite(duration) else 100
            duration = max(1, min(5000, duration))
            total += duration
            if total > 120000:
                raise ValueError('Pet animation exceeds two minutes')
            if index % stride == 0:
                source = image.convert('RGBA')
                fitted = ImageOps.contain(source, (pixels, pixels), Image.Resampling.LANCZOS)
                canvas = Image.new('RGBA', (pixels, pixels))
                canvas.alpha_composite(fitted, ((pixels - fitted.width) // 2, (pixels - fitted.height) // 2))
                source.close()
                fitted.close()
                frames.append(canvas)
                durations.append(duration)
            else:
                durations[-1] += duration
    return frames, [max(MIN_FRAME_MS, duration) for duration in durations]


def decode_animation(path, pixels=160, max_frames=MAX_FRAMES, byte_budget=MAX_CACHE_BYTES):
    if isinstance(path, AtlasAsset):
        images, durations = _atlas_frames(path, pixels, byte_budget)
    else:
        images, durations = _rgba_frames(path, pixels, max_frames, byte_budget)
    frames = []
    try:
        for image, duration in zip(images, durations):
            # UpdateLayeredWindow requires premultiplied BGRA, not straight RGBA.
            premultiplied = image.convert('RGBa')
            raw = premultiplied.tobytes()
            premultiplied.close()
            bgra = bytearray(raw)
            bgra[0::4], bgra[2::4] = raw[2::4], raw[0::4]
            frames.append(Frame(bytes(bgra), duration))
        return Animation(pixels, pixels, tuple(frames))
    finally:
        for image in images:
            image.close()


def _atlas_frames(asset, pixels, byte_budget):
    from PIL import Image, ImageOps
    if (not isinstance(pixels, int) or not 64 <= pixels <= 384 or not 0 <= asset.row < 9
            or not 1 <= asset.count <= 8 or asset.count * pixels * pixels * 4 > byte_budget
            or asset.path.stat().st_size > 20 * 1024 * 1024):
        raise ValueError('Invalid Codex atlas row/budget')
    frames = []
    with Image.open(asset.path) as image:
        if (image.size != (1536, 1872) or image.format not in {'PNG', 'WEBP'}
                or getattr(image, 'n_frames', 1) != 1):
            raise ValueError('Codex atlas geometry changed')
        for column in range(asset.count):
            cell = image.crop((column * 192, asset.row * 208, (column + 1) * 192, (asset.row + 1) * 208)).convert('RGBA')
            fitted = ImageOps.contain(cell, (pixels, pixels), Image.Resampling.LANCZOS)
            canvas = Image.new('RGBA', (pixels, pixels))
            canvas.alpha_composite(fitted, ((pixels - fitted.width) // 2, (pixels - fitted.height) // 2))
            cell.close()
            fitted.close()
            frames.append(canvas)
    return frames, [max(MIN_FRAME_MS, asset.duration_ms)] * len(frames)


def prepare_asset(source, destination, pixels=160):
    """Build-time conversion only. TGS/WebM must first be converted externally."""
    destination = Path(destination)
    if destination.suffix.lower() not in {'.webp', '.png'}:
        raise ValueError('Prepared output must be WebP or PNG')
    frames, durations = _rgba_frames(source, pixels, MAX_FRAMES, MAX_CACHE_BYTES)
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.suffix.lower() == '.png':
            if len(frames) != 1:
                raise ValueError('Use WebP to preserve animation')
            frames[0].save(destination, format='PNG')
        else:
            frames[0].save(destination, format='WEBP', save_all=len(frames) > 1,
                           append_images=frames[1:], duration=durations, loop=0, lossless=True, method=4)
    finally:
        for image in frames:
            image.close()


class AnimationCache:
    def __init__(self, byte_budget=MAX_CACHE_BYTES):
        self.byte_budget = byte_budget
        self.items = OrderedDict()
        self.bytes = 0
        self.lock = threading.Lock()

    def load(self, path, pixels, motion=None):
        source = path.path if isinstance(path, AtlasAsset) else Path(path)
        stat = source.stat()
        row_key = (path.row, path.count, path.duration_ms) if isinstance(path, AtlasAsset) else None
        key = (str(source.resolve()), stat.st_size, stat.st_mtime_ns, pixels, row_key, motion)
        with self.lock:
            cached = self.items.get(key)
            if cached is not None:
                self.items.move_to_end(key)
                return cached
        animation = decode_animation(path, pixels, byte_budget=self.byte_budget)
        if motion and not isinstance(path, AtlasAsset):
            from pet_motion import animate_still
            animation = animate_still(animation, motion, self.byte_budget)
        with self.lock:
            existing = self.items.pop(key, None)
            if existing:
                self.bytes -= existing.nbytes
            while self.items and self.bytes + animation.nbytes > self.byte_budget:
                self.bytes -= self.items.popitem(last=False)[1].nbytes
            self.items[key] = animation
            self.bytes += animation.nbytes
        return animation


def activity_state(payload):
    """Use published status only; never read conversation bodies/private reasoning."""
    if not isinstance(payload, dict):
        return 'idle'
    explicit = payload.get('pet_state')
    explicit = {'blocked': 'failed', 'ready': 'done', 'needs_input': 'needs_attention'}.get(explicit, explicit) if isinstance(explicit, str) else None
    if explicit in STATES:
        return explicit
    if payload.get('pending') or payload.get('needs_attention'):
        return 'needs_attention'
    rows = payload.get('threads') or payload.get('sessions') or [payload]
    rows = rows if isinstance(rows, list) else []
    if any(row.get('status') in {'needs_attention', 'waiting_for_input', 'approval_required'} for row in rows if isinstance(row, dict)):
        return 'needs_attention'
    if any(row.get('status') in {'failed', 'blocked', 'error'} for row in rows if isinstance(row, dict)):
        return 'failed'
    if any(row.get('status') == 'ready' or (row.get('unread') and row.get('status') in {'done', 'completed'}) for row in rows if isinstance(row, dict)):
        return 'done'
    active = [row for row in rows if isinstance(row, dict) and row.get('status') == 'running']
    if active:
        return 'thinking' if any(row.get('mode') == 'thinking' or row.get('thinking') for row in active) else 'running'
    return 'done' if any(row.get('status') in {'done', 'completed'} for row in rows if isinstance(row, dict)) else 'idle'


class PetStateMachine:
    def __init__(self):
        self.last_state = 'idle'
        self.done_until = 0

    def update(self, payload, now=None):
        now = time.monotonic() if now is None else now
        state = activity_state(payload)
        if state == 'done' and self.last_state != 'done':
            self.done_until = now + 4
        self.last_state = state
        return 'idle' if state == 'done' and now >= self.done_until else state


class PetPreferences:
    def __init__(self, folder):
        self.path = Path(folder) / 'pet-settings.json'
        self.data = {}
        try:
            if self.path.stat().st_size < 8192:
                value = json.loads(self.path.read_text(encoding='utf-8'))
                if isinstance(value, dict) and value.get('version') == 1:
                    self.data = value
        except (OSError, ValueError, TypeError):
            pass

    def save(self, **values):
        # Merge launcher/API edits with the child's drag/topmost preferences.
        try:
            current = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(current, dict) and current.get('version') == 1:
                self.data.update(current)
        except (OSError, ValueError, TypeError):
            pass
        self.data.update(values, version=1)
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent, suffix='.tmp', delete=False) as output:
                temporary = output.name
                json.dump(self.data, output, separators=(',', ':'))
                output.flush()
            os.replace(temporary, self.path)
            return True
        except (OSError, ValueError, TypeError):
            return False
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)


# Explicit Win32 structures/prototypes prevent truncated pointers on 64-bit Python.
LRESULT = ctypes.c_ssize_t
WNDPROC = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HANDLE),
                ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG), ('biYPelsPerMeter', wintypes.LONG),
                ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [('header', BITMAPINFOHEADER), ('colors', wintypes.DWORD * 1)]


class BLEND(ctypes.Structure):
    _fields_ = [('op', ctypes.c_ubyte), ('flags', ctypes.c_ubyte), ('alpha', ctypes.c_ubyte), ('format', ctypes.c_ubyte)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [('hdc', wintypes.HDC), ('erase', wintypes.BOOL), ('rect', wintypes.RECT),
                ('restore', wintypes.BOOL), ('update', wintypes.BOOL), ('reserved', ctypes.c_ubyte * 32)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('flags', wintypes.DWORD), ('window', wintypes.HWND), ('hover', wintypes.DWORD)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT), ('work', wintypes.RECT), ('flags', wintypes.DWORD)]


def speech_placement(pet_rect, work_rect, panel_size, scale=1):
    """Anchor above the artwork; reverse the tail only when the top is crowded."""
    left, top, right, bottom = work_rect
    pet_left, pet_top, pet_right, pet_bottom = pet_rect
    width, height = panel_size
    margin, gap = round(6 * scale), round(5 * scale)
    center = (pet_left + pet_right) / 2
    x = min(max(round(center - width / 2), left + margin), max(left + margin, right - width - margin))
    head = pet_top + round((pet_bottom - pet_top) * .14)
    y, side = head - height - gap, 'bottom'
    if y < top + margin:
        y, side = pet_bottom + gap, 'top'
    y = min(max(y, top + margin), max(top + margin, bottom - height - margin))
    tail = min(max((center - x) / scale, 24), width / scale - 24)
    return x, y, side, tail


class Win32:
    def __init__(self):
        if os.name != 'nt':
            raise OSError('The native pet requires Windows')
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.gdi = ctypes.WinDLL('gdi32', use_last_error=True)
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        H, I, U, B, P = wintypes.HANDLE, ctypes.c_int, wintypes.UINT, wintypes.BOOL, ctypes.c_void_p
        def bind(dll, name, result, *arguments):
            function = getattr(dll, name)
            function.restype, function.argtypes = result, arguments
        for name, result, args in [
            ('RegisterClassW', wintypes.ATOM, (ctypes.POINTER(WNDCLASS),)),
            ('CreateWindowExW', H, (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, I, I, I, I, H, H, H, P)),
            ('DefWindowProcW', LRESULT, (H, U, wintypes.WPARAM, wintypes.LPARAM)),
            ('ShowWindow', B, (H, I)), ('IsWindow', B, (H,)), ('DestroyWindow', B, (H,)),
            ('SetTimer', ctypes.c_size_t, (H, ctypes.c_size_t, U, P)), ('KillTimer', B, (H, ctypes.c_size_t)),
            ('GetMessageW', I, (ctypes.POINTER(wintypes.MSG), H, U, U)),
            ('TranslateMessage', B, (ctypes.POINTER(wintypes.MSG),)), ('DispatchMessageW', LRESULT, (ctypes.POINTER(wintypes.MSG),)),
            ('PostQuitMessage', None, (I,)), ('PostMessageW', B, (H, U, wintypes.WPARAM, wintypes.LPARAM)),
            ('SendMessageW', LRESULT, (H, U, wintypes.WPARAM, wintypes.LPARAM)), ('ReleaseCapture', B, ()),
            ('GetDC', H, (H,)), ('ReleaseDC', I, (H, H)), ('GetWindowRect', B, (H, ctypes.POINTER(wintypes.RECT))),
            ('GetCursorPos', B, (ctypes.POINTER(wintypes.POINT),)), ('LoadCursorW', H, (H, P)),
            ('UpdateLayeredWindow', B, (H, H, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE), H,
                                      ctypes.POINTER(wintypes.POINT), wintypes.DWORD, ctypes.POINTER(BLEND), wintypes.DWORD)),
            ('SetWindowPos', B, (H, H, I, I, I, I, U)), ('CreatePopupMenu', H, ()),
            ('AppendMenuW', B, (H, U, ctypes.c_size_t, wintypes.LPCWSTR)),
            ('TrackPopupMenu', U, (H, U, I, I, I, H, P)), ('DestroyMenu', B, (H,)),
            ('SetForegroundWindow', B, (H,)), ('FindWindowW', H, (wintypes.LPCWSTR, wintypes.LPCWSTR)),
            ('FindWindowExW', H, (H, H, wintypes.LPCWSTR, wintypes.LPCWSTR)),
            ('GetWindowThreadProcessId', wintypes.DWORD, (H, ctypes.POINTER(wintypes.DWORD))),
            ('GetSystemMetrics', I, (I,)),
            ('SetWindowTextW', B, (H, wintypes.LPCWSTR)), ('GetWindowTextLengthW', I, (H,)),
            ('GetWindowTextW', I, (H, wintypes.LPWSTR, I)), ('SetFocus', H, (H,)), ('EnableWindow', B, (H, B))]:
            bind(self.user, name, result, *args)
        bind(self.gdi, 'CreateCompatibleDC', H, H)
        bind(self.gdi, 'CreateDIBSection', H, H, ctypes.POINTER(BITMAPINFO), U, ctypes.POINTER(P), H, wintypes.DWORD)
        bind(self.gdi, 'SelectObject', H, H, H)
        bind(self.gdi, 'DeleteObject', B, H)
        bind(self.gdi, 'DeleteDC', B, H)
        bind(self.gdi, 'CreateSolidBrush', H, wintypes.DWORD)
        bind(self.gdi, 'SetTextColor', wintypes.DWORD, H, wintypes.DWORD)
        bind(self.gdi, 'SetBkColor', wintypes.DWORD, H, wintypes.DWORD)
        bind(self.gdi, 'GetStockObject', H, I)
        bind(self.kernel, 'GetModuleHandleW', H, wintypes.LPCWSTR)
        bind(self.kernel, 'CreateMutexW', H, P, B, wintypes.LPCWSTR)
        bind(self.kernel, 'CloseHandle', B, H)
        bind(self.user, 'SystemParametersInfoW', B, U, U, P, U)
        bind(self.user, 'GetKeyState', ctypes.c_short, I)
        bind(self.user, 'SetWindowLongPtrW', ctypes.c_ssize_t, H, I, ctypes.c_ssize_t)
        bind(self.user, 'CallWindowProcW', LRESULT, P, H, U, wintypes.WPARAM, wintypes.LPARAM)
        bind(self.user, 'BeginPaint', H, H, ctypes.POINTER(PAINTSTRUCT))
        bind(self.user, 'EndPaint', B, H, ctypes.POINTER(PAINTSTRUCT))
        bind(self.user, 'GetClientRect', B, H, ctypes.POINTER(wintypes.RECT))
        bind(self.user, 'InvalidateRect', B, H, P, B)
        bind(self.user, 'SetWindowRgn', I, H, H, B)
        bind(self.user, 'TrackMouseEvent', B, ctypes.POINTER(TRACKMOUSEEVENT))
        bind(self.user, 'SetCapture', H, H)
        bind(self.user, 'DrawTextW', I, H, wintypes.LPCWSTR, I, ctypes.POINTER(wintypes.RECT), U)
        bind(self.user, 'MonitorFromWindow', H, H, wintypes.DWORD)
        bind(self.user, 'GetMonitorInfoW', B, H, ctypes.POINTER(MONITORINFO))
        bind(self.gdi, 'CreateRoundRectRgn', H, I, I, I, I, I, I)
        bind(self.gdi, 'CreatePolygonRgn', H, ctypes.POINTER(wintypes.POINT), I, I)
        bind(self.gdi, 'CombineRgn', I, H, H, H, I)
        bind(self.gdi, 'Polygon', B, H, ctypes.POINTER(wintypes.POINT), I)
        bind(self.gdi, 'CreatePen', H, I, I, wintypes.DWORD)
        bind(self.gdi, 'RoundRect', B, H, I, I, I, I, I, I)
        bind(self.gdi, 'Ellipse', B, H, I, I, I, I)
        bind(self.gdi, 'MoveToEx', B, H, I, I, P)
        bind(self.gdi, 'LineTo', B, H, I, I)
        bind(self.gdi, 'SetBkMode', I, H, I)
        bind(self.gdi, 'CreateFontW', H, I, I, I, I, I, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
             wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR)


class NativePet:
    FRAME_TIMER, STATE_TIMER, BUBBLE_TIMER, ASSET_READY, COMMAND_READY = 1, 2, 3, 0x8001, 0x8002

    def __init__(self, pack, settings_folder, state_supplier=None):
        self.pack = pack if isinstance(pack, (AssetPack, PetLibrary)) else AssetPack(pack)
        self.preferences = PetPreferences(settings_folder)
        saved_size = self.preferences.data.get('logical_size', self.pack.logical_size)
        self.logical_size = saved_size if isinstance(saved_size, int) and not isinstance(saved_size, bool) and 128 <= saved_size <= 192 else self.pack.logical_size
        self.character = self.pack.character(self.preferences.data.get('character'))
        self.topmost = self.preferences.data.get('topmost', True) is not False
        self.state_supplier = state_supplier
        self.command_supplier = None
        self.command_busy = False
        self.command_result = None
        self.last_action = None
        self.last_operation = None
        self.panel = None
        self.speech_toolbar = None
        self.toolbar_hover = self.toolbar_pressed = None
        self.controls = {}
        self.panel_mode = ''
        self.tray_rows = []
        self.tray_signature = None
        self.panel_brush = None
        self.edit_previous = None
        self.edit_composing = False
        self.panel_hover = None
        self.panel_pressed = None
        self.pressed_thread_id = None
        self.panel_scale = 1.0
        self.panel_status = ''
        self.panel_font = None
        self.panel_small_font = None
        self.tray_scroll = 0
        self.bubble = None
        self.bubble_tail_side, self.bubble_tail_x = 'bottom', 156
        self.pending_bubble = None
        self.bubble_seen = OrderedDict()
        self.activity_started = False
        self.machine = PetStateMachine()
        self.state = 'idle'
        self.motion = None
        self.drag_x = None
        self.reduced_motion = False
        self.reduced_motion_mode = self.preferences.data.get('reduced_motion', 'system')
        self.visible, self.closed = False, False
        self.external_stop = threading.Event()
        self.mutex_name = 'Local\\CodexCockpit.Pet.v1'
        self.hwnd = self.screen_dc = self.memory_dc = self.bitmap = self.old_bitmap = None
        self.bits = ctypes.c_void_p()
        self.bitmap_size = None
        self.animation = None
        self.pixels = self.logical_size
        self.started_at = 0
        self.last_frame = -1
        self.last_error = ''
        self.cache = AnimationCache()
        self.jobs = queue.Queue(maxsize=1)
        self.results = {}
        self.result_lock = threading.Lock()
        self.loader = None
        self.wanted = None
        self.state_busy = False
        self.api = None

    def _load(self):
        wanted = (self.character.asset(self.motion or self.state), self.pixels, self.motion or self.state)
        if wanted == self.wanted:
            return
        self.wanted = wanted
        try:
            dropped = self.jobs.get_nowait()
            if dropped == 'state':
                self.state_busy = False
        except queue.Empty:
            pass
        self.jobs.put_nowait(wanted)
        if self.loader is None:
            self.loader = threading.Thread(target=self._asset_worker, name='pet-assets', daemon=True)
            self.loader.start()

    def _asset_worker(self):
        while True:
            item = self.jobs.get()
            if item is None:
                return
            if item == 'state':
                try:
                    value, error = self.state_supplier(), ''
                except Exception:
                    value, error = {}, 'Không đọc được trạng thái'
                self.state_busy = False
                self._publish(None, value, error)
                if not self.closed and self.hwnd:
                    self.api.user.PostMessageW(self.hwnd, self.ASSET_READY, 0, 0)
                continue
            try:
                value, error = self.cache.load(*item), ''
            except Exception:
                value, error = None, 'Không đọc được ảnh thú cưng'
            self._publish(item, value, error)
            if not self.closed and self.hwnd:
                self.api.user.PostMessageW(self.hwnd, self.ASSET_READY, 0, 0)

    def _publish(self, wanted, value, error):
        # Keep only the newest state and newest decode, even if the UI is paused.
        with self.result_lock:
            self.results['asset' if wanted is not None else 'state'] = (wanted, value, error)

    def _poll_state(self):
        if not self.visible or self.state_busy or not self.state_supplier:
            return
        self.state_busy = True
        try:
            self.jobs.put_nowait('state')
        except queue.Full:
            self.state_busy = False
            return  # Character decoding takes priority; never queue an unbounded poll.

    def _timer(self, timer, duration=0):
        self.api.user.KillTimer(self.hwnd, timer)
        if duration and self.visible:
            self.api.user.SetTimer(self.hwnd, timer, max(MIN_FRAME_MS, int(duration)), None)

    def _draw(self):
        if not self.visible or self.animation is None:
            return
        animation = self.animation
        index, remaining = (0, 0) if self.reduced_motion else animation.frame_at(
            (time.monotonic() - self.started_at) * 1000, repeat=self.state == 'idle' or self.motion is not None)
        if index != self.last_frame:
            size = (animation.width, animation.height)
            if self.bitmap_size != size:
                self._free_bitmap()
                info = BITMAPINFO()
                info.header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                info.header.biWidth, info.header.biHeight = size[0], -size[1]
                info.header.biPlanes, info.header.biBitCount = 1, 32
                self.bitmap = self.api.gdi.CreateDIBSection(self.screen_dc, ctypes.byref(info), 0, ctypes.byref(self.bits), None, 0)
                if not self.bitmap:
                    raise ctypes.WinError(ctypes.get_last_error())
                self.old_bitmap = self.api.gdi.SelectObject(self.memory_dc, self.bitmap)
                self.bitmap_size = size
            ctypes.memmove(self.bits, animation.frames[index].bgra, animation.width * animation.height * 4)
            rect = wintypes.RECT()
            self.api.user.GetWindowRect(self.hwnd, ctypes.byref(rect))
            position, dimensions, source, blend = wintypes.POINT(rect.left, rect.top), wintypes.SIZE(*size), wintypes.POINT(0, 0), BLEND(0, 0, 255, 1)
            if not self.api.user.UpdateLayeredWindow(self.hwnd, self.screen_dc, ctypes.byref(position), ctypes.byref(dimensions),
                                                      self.memory_dc, ctypes.byref(source), 0, ctypes.byref(blend), 2):
                raise ctypes.WinError(ctypes.get_last_error())
            self.last_frame = index
        self._timer(self.FRAME_TIMER, remaining if len(animation.frames) > 1 and not self.reduced_motion else 0)

    def _motion_setting(self):
        if isinstance(self.reduced_motion_mode, str) and self.reduced_motion_mode in {'on', 'off'}:
            self.reduced_motion = self.reduced_motion_mode == 'on'
            return
        enabled = wintypes.BOOL(True)
        if self.api.user.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            self.reduced_motion = not bool(enabled.value)

    def _resize(self, logical_size):
        if not isinstance(logical_size, int) or isinstance(logical_size, bool) or not 128 <= logical_size <= 192:
            return
        self.logical_size = logical_size
        dpi_getter = getattr(self.api.user, 'GetDpiForWindow', None)
        dpi = dpi_getter(self.hwnd) if dpi_getter else 96
        self.pixels = max(128, min(384, round(logical_size * dpi / 96)))
        self._load()

    def _create_panel(self, instance):
        user = self.api.user
        self.panel_callback = WNDPROC(self._panel_proc)
        self.panel_brush = self.api.gdi.CreateSolidBrush(0x282828)
        cls = WNDCLASS(0, self.panel_callback, 0, 0, instance, None,
                       user.LoadCursorW(None, ctypes.c_void_p(32512)), self.panel_brush, None, WINDOW_CLASS + '.Controls')
        if not user.RegisterClassW(ctypes.byref(cls)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.toolbar_callback = WNDPROC(self._toolbar_proc)
        toolbar_class = WNDCLASS(0, self.toolbar_callback, 0, 0, instance, None,
                                user.LoadCursorW(None, ctypes.c_void_p(32512)), self.panel_brush, None,
                                WINDOW_CLASS + '.SpeechToolbar')
        if not user.RegisterClassW(ctypes.byref(toolbar_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.speech_toolbar = user.CreateWindowExW(0x80 | 0x08000000 | (8 if self.topmost else 0),
            WINDOW_CLASS + '.SpeechToolbar', 'Codex Cockpit Pet Toolbar', 0x80000000,
            0, 0, 132, 36, self.hwnd, None, instance, None)
        if not self.speech_toolbar:
            raise ctypes.WinError(ctypes.get_last_error())
        self.panel = user.CreateWindowExW(0x80 | (8 if self.topmost else 0), WINDOW_CLASS + '.Controls',
                                          'Codex Cockpit Quick Chat', 0x80000000,
                                          0, 0, 132, 36, self.hwnd, None, instance, None)
        dpi_getter = getattr(user, 'GetDpiForWindow', None)
        self.panel_scale = (dpi_getter(self.hwnd) / 96) if dpi_getter else 1.0
        scale = self.panel_scale
        self.panel_font = self.api.gdi.CreateFontW(-round(13 * scale), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, 'Segoe UI')
        self.panel_small_font = self.api.gdi.CreateFontW(-round(11 * scale), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, 'Segoe UI')
        self.controls['edit'] = user.CreateWindowExW(0, 'EDIT', '', 0x40000000 | 4 | 0x40 | 0x1000,
                                                     round(16 * scale), round(74 * scale), round(272 * scale), round(60 * scale),
                                                     self.panel, 104, instance, None)
        user.SendMessageW(self.controls['edit'], 0x30, self.panel_font, 1)
        user.SendMessageW(self.controls['edit'], 0xC5, 32000, 0)
        self.edit_callback = WNDPROC(self._edit_proc)
        self.edit_previous = user.SetWindowLongPtrW(self.controls['edit'], -4, ctypes.cast(self.edit_callback, ctypes.c_void_p).value)
        self._panel_layout('')

    def _edit_proc(self, hwnd, message, wparam, lparam):
        if message == 0x10D:
            self.edit_composing = True
        elif message == 0x10E:
            self.edit_composing = False
        if message in (0x100, 0x102) and wparam == 13 and not self.edit_composing and not (self.api.user.GetKeyState(0x10) & 0x8000):
            if message == 0x100:
                self.api.user.PostMessageW(self.panel, 0x111, 105, 0)
            return 0
        return self.api.user.CallWindowProcW(ctypes.c_void_p(self.edit_previous), hwnd, message, wparam, lparam)

    def _panel_layout(self, mode):
        if mode != 'bubble' and self.hwnd and self.api:
            self._timer(self.BUBBLE_TIMER)
        if not mode and self.pending_bubble:
            self.bubble, self.pending_bubble = self.pending_bubble, None
            mode = 'bubble'
        self.panel_mode = mode
        if not self.panel:
            return
        user = self.api.user
        user.ShowWindow(self.controls['edit'], 5 if mode == 'chat' else 0)
        self._position_panel()
        if self.visible:
            user.ShowWindow(self.panel, 4)
        if self.speech_toolbar:
            user.ShowWindow(self.speech_toolbar, 4 if self.visible and mode == 'bubble' else 0)
        if mode == 'chat':
            user.SetForegroundWindow(self.panel)
            user.SetFocus(self.controls['edit'])
        if mode == 'bubble':
            self._timer(self.BUBBLE_TIMER, 6000)
        self._invalidate_panel()

    def _invalidate_panel(self):
        if self.panel:
            self.api.user.InvalidateRect(self.panel, None, False)
        if self.speech_toolbar and self.panel_mode == 'bubble':
            self.api.user.InvalidateRect(self.speech_toolbar, None, False)

    def _panel_dimensions(self):
        if not self.panel_mode:
            return 132, 36
        if self.panel_mode == 'chat':
            return 312, 190
        if self.panel_mode == 'menu':
            return 240, 182
        if self.panel_mode == 'bubble':
            return 312, (100 if self.panel_status else 82) + 12
        return 312, max(112, 54 + min(4, len(self.tray_rows)) * 44 + (16 if len(self.tray_rows) > 4 else 0)) + (22 if self.panel_status else 0)

    def _position_panel(self):
        if not self.panel or not self.hwnd:
            return
        user = self.api.user
        rect = wintypes.RECT()
        user.GetWindowRect(self.hwnd, ctypes.byref(rect))
        scale = self.panel_scale
        logical_width, logical_height = self._panel_dimensions()
        height, width = round(logical_height * scale), round(logical_width * scale)
        left, top, screen_width, screen_height = (user.GetSystemMetrics(metric) for metric in (76, 77, 78, 79))
        monitor = user.MonitorFromWindow(self.hwnd, 2)
        info = MONITORINFO()
        info.size = ctypes.sizeof(MONITORINFO)
        if monitor and user.GetMonitorInfoW(monitor, ctypes.byref(info)):
            left, top = info.work.left, info.work.top
            screen_width, screen_height = info.work.right-left, info.work.bottom-top
        if self.panel_mode == 'bubble':
            x, y, self.bubble_tail_side, self.bubble_tail_x = speech_placement(
                (rect.left, rect.top, rect.right, rect.bottom),
                (left, top, left + screen_width, top + screen_height), (width, height), scale)
        else:
            x = min(max(rect.left + (rect.right - rect.left - width) // 2, left), left + max(0, screen_width - width))
            y = rect.bottom + 2
            if y + height > top + screen_height:
                y = max(top, rect.top - height - 2)
        user.SetWindowPos(self.panel, ctypes.c_void_p(-1 if self.topmost else -2), x, y, width, height, 0x10)
        radius = round((18 if not self.panel_mode else 16) * scale)
        body_top = round(12 * scale) if self.panel_mode == 'bubble' and self.bubble_tail_side == 'top' else 0
        body_bottom = height - round(12 * scale) if self.panel_mode == 'bubble' and self.bubble_tail_side == 'bottom' else height
        region = self.api.gdi.CreateRoundRectRgn(0, body_top, width + 1, body_bottom + 1, radius * 2, radius * 2)
        if region and self.panel_mode == 'bubble':
            center, span = round(self.bubble_tail_x * scale), round(9 * scale)
            base, tip = (body_bottom - 1, height) if self.bubble_tail_side == 'bottom' else (body_top + 1, 0)
            points = (wintypes.POINT * 3)(wintypes.POINT(center - span, base),
                                         wintypes.POINT(center, tip), wintypes.POINT(center + span, base))
            tail = self.api.gdi.CreatePolygonRgn(points, 3, 1)
            if tail:
                self.api.gdi.CombineRgn(region, region, tail, 2)
                self.api.gdi.DeleteObject(tail)
        if region and not user.SetWindowRgn(self.panel, region, True):
            self.api.gdi.DeleteObject(region)
        if self.speech_toolbar and self.panel_mode == 'bubble':
            toolbar_width, toolbar_height = round(132 * scale), round(36 * scale)
            toolbar_x = min(max(rect.left + (rect.right-rect.left-toolbar_width)//2, left), left+max(0, screen_width-toolbar_width))
            toolbar_y = rect.bottom + 2
            if toolbar_y + toolbar_height > top + screen_height:
                toolbar_y = max(top, rect.top-toolbar_height-2)
            if toolbar_x < x+width and toolbar_x+toolbar_width > x and toolbar_y < y+height and toolbar_y+toolbar_height > y:
                toolbar_x = rect.right + 6 if rect.right+6+toolbar_width <= left+screen_width else max(left, rect.left-toolbar_width-6)
                toolbar_y = min(max(rect.top+(rect.bottom-rect.top-toolbar_height)//2, top), top+max(0, screen_height-toolbar_height))
            user.SetWindowPos(self.speech_toolbar, ctypes.c_void_p(-1 if self.topmost else -2), toolbar_x, toolbar_y, toolbar_width, toolbar_height, 0x10)
            toolbar_region = self.api.gdi.CreateRoundRectRgn(0, 0, toolbar_width+1, toolbar_height+1, round(36*scale), round(36*scale))
            if toolbar_region and not user.SetWindowRgn(self.speech_toolbar, toolbar_region, True):
                self.api.gdi.DeleteObject(toolbar_region)

    def _tray(self, payload):
        rows = payload.get('activity', []) if isinstance(payload, dict) else []
        priority = {'needs_attention': 0, 'needs_input': 0, 'waiting_for_input': 0,
                    'blocked': 1, 'failed': 1, 'error': 1, 'ready': 2, 'done': 2,
                    'completed': 2, 'running': 3}
        rows = [row for row in rows if isinstance(row, dict) and isinstance(row.get('id'), str)
                and row.get('status') in priority][:64]
        rows.sort(key=lambda row: priority[row['status']])
        signature = tuple((row['id'], str(row.get('title', ''))[:120], row['status'], row.get('unread') is True, str(row.get('marker', ''))) for row in rows)
        if signature == self.tray_signature:
            return
        self.tray_signature, self.tray_rows = signature, rows
        self._observe_activity(rows)
        if not self.panel:
            return
        self.tray_scroll = min(self.tray_scroll, max(0, len(rows) - 4))
        if self.panel_mode == 'tray':
            self._position_panel()
        self._invalidate_panel()

    def _unread_count(self):
        return sum(row.get('unread') is True and row.get('status') in {'needs_attention', 'blocked', 'ready'} for row in self.tray_rows)

    def _observe_activity(self, rows):
        fresh = []
        for row in rows:
            if row.get('unread') is not True or row.get('status') not in {'needs_attention', 'blocked', 'ready'}:
                continue
            key = (row['id'], row['status'], str(row.get('marker') or row.get('title', '')))
            if key not in self.bubble_seen:
                self.bubble_seen[key] = None
                fresh.append(row)
        while len(self.bubble_seen) > 256:
            self.bubble_seen.popitem(last=False)
        if not self.activity_started:
            self.activity_started = True
            if not fresh:
                fresh = [row for row in rows if row.get('status') == 'running'][:1]
        if self.pending_bubble and not any(row['id'] == self.pending_bubble['id'] and row.get('unread') is True for row in rows):
            self.pending_bubble = None
        if fresh:
            # A new event may react once; repeated polling must not make the
            # pet dance for the entire duration of a job or unread question.
            if self.animation and not self.motion:
                self.started_at, self.last_frame = time.monotonic(), -1
                self._draw()
            if self.panel_mode in {'chat', 'tray', 'menu'} or not self.visible:
                self.pending_bubble = dict(fresh[0])
            else:
                self.bubble = dict(fresh[0])
                self.panel_status = ''
                self._panel_layout('bubble')
        elif self.panel_mode == 'bubble' and self.bubble and self.bubble.get('status') != 'running' and not any(row['id'] == self.bubble['id'] and row.get('unread') is True for row in rows):
            self.bubble = None
            self._panel_layout('')

    def _command(self, action):
        if self.command_busy or not self.command_supplier:
            return
        self.command_busy = True
        user = self.api.user
        if self.panel:
            self.panel_status = 'Đang gửi…' if action.get('action') == 'quick_chat' else 'Đang mở…'
            self._position_panel()
            self._invalidate_panel()
        if self.last_action != action or self.last_operation is None:
            self.last_action, self.last_operation = dict(action), str(uuid.uuid4())
        operation = self.last_operation
        def work():
            try:
                payload = {**action, 'operation_id': operation} if action.get('action') == 'quick_chat' else dict(action)
                result, error = self.command_supplier(payload), ''
            except Exception as exc:
                result, error = None, str(exc)[:160] or 'Chưa xác định kết quả. Kiểm tra hội thoại trước khi gửi lại.'
            self.command_result = (action, result, error)
            if not self.closed:
                user.PostMessageW(self.hwnd, self.COMMAND_READY, 0, 0)
        threading.Thread(target=work, name='pet-user-action', daemon=True).start()

    def _panel_proc(self, hwnd, message, wparam, lparam):
        try:
            if message == 0xF:
                self._paint_panel()
                return 0
            if message == 0x14:
                return 1
            if message in (0x133, 0x134, 0x135, 0x136, 0x138):
                self.api.gdi.SetTextColor(wparam, 0xEEEEEE)
                self.api.gdi.SetBkColor(wparam, 0x282828)
                return self.panel_brush or 0
            if message == 0x200:
                hit = self._panel_hit(lparam)
                if hit != self.panel_hover:
                    self.panel_hover = hit
                    self._invalidate_panel()
                tracking = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 2, hwnd, 0)
                self.api.user.TrackMouseEvent(ctypes.byref(tracking))
                return 0
            if message == 0x2A3:
                self.panel_hover = None
                self._invalidate_panel()
                return 0
            if message == 0x201:
                self.panel_pressed = self._panel_hit(lparam)
                self.pressed_thread_id = (self.tray_rows[self.panel_pressed[1]]['id']
                                          if isinstance(self.panel_pressed, tuple) and self.panel_pressed[0] == 'row' else None)
                self.api.user.SetCapture(hwnd)
                self._invalidate_panel()
                return 0
            if message == 0x202:
                hit = self._panel_hit(lparam)
                pressed, self.panel_pressed = self.panel_pressed, None
                thread_id, self.pressed_thread_id = self.pressed_thread_id, None
                self.api.user.ReleaseCapture()
                self._invalidate_panel()
                if hit == pressed:
                    self._activate_panel(('thread', thread_id) if thread_id else hit)
                return 0
            if message == 0x20A and self.panel_mode == 'tray':
                delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
                self.tray_scroll = min(max(0, len(self.tray_rows) - 4), max(0, self.tray_scroll + (-1 if delta > 0 else 1)))
                self._invalidate_panel()
                return 0
            if message == 0x111:  # WM_COMMAND
                identifier, notification = wparam & 0xFFFF, (wparam >> 16) & 0xFFFF
                if identifier == 101:
                    self._panel_layout('chat')
                elif identifier == 102:
                    self._panel_layout('' if self.panel_mode == 'tray' else 'tray')
                elif identifier == 103:
                    self._panel_layout('')
                elif identifier == 105 and not self.command_busy:
                    count = self.api.user.GetWindowTextLengthW(self.controls['edit'])
                    text = ctypes.create_unicode_buffer(min(count, 32000) + 1)
                    self.api.user.GetWindowTextW(self.controls['edit'], text, len(text))
                    if text.value.strip():
                        self._command({'action': 'quick_chat', 'text': text.value})
                elif identifier == 107 and notification in (1, 2):
                    index = self.api.user.SendMessageW(self.controls['tray'], 0x188, 0, 0)
                    if 0 <= index < len(self.tray_rows):
                        self._command({'action': 'open_thread', 'thread_id': self.tray_rows[index]['id']})
                return 0
            if message == 0x10:
                self._panel_layout('')
                return 0
        except Exception as error:
            self.last_error = type(error).__name__
        return self.api.user.DefWindowProcW(hwnd, message, wparam, lparam)

    def _toolbar_proc(self, hwnd, message, wparam, lparam):
        try:
            if message == 0xF:
                self._paint_panel(hwnd, '')
                return 0
            if message == 0x14:
                return 1
            if message == 0x21:
                return 3  # MA_NOACTIVATE: toolbar hover/click never steals focus.
            if message == 0x200:
                hit = self._panel_hit(lparam, '')
                if hit != self.toolbar_hover:
                    self.toolbar_hover = hit
                    if self.panel_mode == 'bubble':
                        self._timer(self.BUBBLE_TIMER)
                    self.api.user.InvalidateRect(hwnd, None, False)
                tracking = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 2, hwnd, 0)
                self.api.user.TrackMouseEvent(ctypes.byref(tracking))
                return 0
            if message == 0x2A3:
                self.toolbar_hover = None
                if self.panel_mode == 'bubble':
                    self._timer(self.BUBBLE_TIMER, 6000)
                self.api.user.InvalidateRect(hwnd, None, False)
                return 0
            if message == 0x201:
                self.toolbar_pressed = self._panel_hit(lparam, '')
                self.api.user.SetCapture(hwnd)
                self.api.user.InvalidateRect(hwnd, None, False)
                return 0
            if message == 0x202:
                hit = self._panel_hit(lparam, '')
                pressed, self.toolbar_pressed = self.toolbar_pressed, None
                self.api.user.ReleaseCapture()
                self.api.user.InvalidateRect(hwnd, None, False)
                if hit == pressed:
                    self._activate_panel(hit)
                return 0
        except Exception as error:
            self.last_error = type(error).__name__
        return self.api.user.DefWindowProcW(hwnd, message, wparam, lparam)

    def _panel_hit(self, lparam, mode=None):
        mode = self.panel_mode if mode is None else mode
        x = ctypes.c_short(lparam & 0xFFFF).value / self.panel_scale
        y = ctypes.c_short((lparam >> 16) & 0xFFFF).value / self.panel_scale
        if mode == 'menu':
            if 212 <= x <= 236 and 4 <= y <= 30:
                return 'dismiss'
            if 8 <= x <= 232 and 34 <= y < 170:
                return ('menu', int((y - 34) // 34))
            return None
        if mode == 'bubble':
            y -= 12 if self.bubble_tail_side == 'top' else 0
            return 'dismiss' if 280 <= x <= 312 and 0 <= y <= 30 else 'bubble' if 0 <= x <= 312 and 0 <= y <= (100 if self.panel_status else 82) else None
        width = 132 if not mode else 312
        start = (width - 132) / 2
        if 3 <= y <= 33:
            for index, name in enumerate(('pencil', 'bell', 'collapse')):
                if start + 6 + index * 42 <= x <= start + 42 + index * 42:
                    return name
        if mode == 'chat' and 266 <= x <= 298 and 146 <= y <= 180:
            return 'send'
        if mode == 'tray' and 8 <= x <= 304 and 44 <= y < 220:
            index = int((y - 44) // 44) + self.tray_scroll
            if index < len(self.tray_rows):
                return ('row', index)
        return None

    def _activate_panel(self, hit):
        if hit == 'dismiss':
            self.bubble = None
            self._panel_layout('')
        elif hit == 'bubble' and self.bubble and not self.command_busy:
            self._command({'action': 'open_thread', 'thread_id': self.bubble['id']})
        elif isinstance(hit, tuple) and hit[0] == 'menu':
            self._menu_action(hit[1])
        elif isinstance(hit, tuple) and hit[0] == 'thread' and not self.command_busy:
            self._command({'action': 'open_thread', 'thread_id': hit[1]})
        elif hit == 'pencil':
            self._panel_layout('' if self.panel_mode == 'chat' else 'chat')
        elif hit == 'bell':
            self._panel_layout('' if self.panel_mode == 'tray' else 'tray')
        elif hit == 'collapse':
            self._panel_layout('' if self.panel_mode else 'tray')
        elif hit == 'send':
            self.api.user.PostMessageW(self.panel, 0x111, 105, 0)
        elif isinstance(hit, tuple) and hit[0] == 'row' and not self.command_busy:
            self._command({'action': 'open_thread', 'thread_id': self.tray_rows[hit[1]]['id']})

    def _paint_panel(self, hwnd=None, mode=None):
        hwnd = self.panel if hwnd is None else hwnd
        mode = self.panel_mode if mode is None else mode
        user, gdi = self.api.user, self.api.gdi
        paint = PAINTSTRUCT()
        dc = user.BeginPaint(hwnd, ctypes.byref(paint))
        if not dc:
            return
        scale = self.panel_scale
        width, height = (132, 36) if mode == "" else self._panel_dimensions()
        hover = self.toolbar_hover if hwnd == self.speech_toolbar else self.panel_hover
        pressed = self.toolbar_pressed if hwnd == self.speech_toolbar else self.panel_pressed
        def point(value):
            return round(value * scale)
        def rounded(x, y, w, h, color, radius=10, stroke=None):
            brush = gdi.CreateSolidBrush(color)
            pen = gdi.CreatePen(0, max(1, point(1)), stroke if stroke is not None else color)
            previous_brush, previous_pen = gdi.SelectObject(dc, brush), gdi.SelectObject(dc, pen)
            gdi.RoundRect(dc, point(x), point(y), point(x+w), point(y+h), point(radius*2), point(radius*2))
            gdi.SelectObject(dc, previous_brush)
            gdi.SelectObject(dc, previous_pen)
            gdi.DeleteObject(brush)
            gdi.DeleteObject(pen)
        def lines(coords, color=0xD9D9D9, thickness=1.4):
            pen = gdi.CreatePen(0, max(1, point(thickness)), color)
            previous = gdi.SelectObject(dc, pen)
            for index, (x, y) in enumerate(coords):
                (gdi.MoveToEx(dc, point(x), point(y), None) if index == 0 else gdi.LineTo(dc, point(x), point(y)))
            gdi.SelectObject(dc, previous)
            gdi.DeleteObject(pen)
        def text(value, x, y, w, h, color=0xE7E7E7, small=False, center=False):
            previous = gdi.SelectObject(dc, self.panel_small_font if small else self.panel_font)
            gdi.SetBkMode(dc, 1)
            gdi.SetTextColor(dc, color)
            rectangle = wintypes.RECT(point(x), point(y), point(x+w), point(y+h))
            user.DrawTextW(dc, value, -1, ctypes.byref(rectangle), 0x20 | 0x4 | 0x8000 | (1 if center else 0))
            gdi.SelectObject(dc, previous)
        try:
            body_top = 12 if mode == 'bubble' and self.bubble_tail_side == 'top' else 0
            body_height = height - 12 if mode == 'bubble' else height
            rounded(0, body_top, width, body_height, 0x202020, 18 if not mode else 16, 0x383838)
            if mode == 'bubble':
                center = self.bubble_tail_x
                base, tip = (height - 13, height - 1) if self.bubble_tail_side == 'bottom' else (13, 0)
                points = (wintypes.POINT * 3)(wintypes.POINT(point(center - 9), point(base)),
                                             wintypes.POINT(point(center), point(tip)),
                                             wintypes.POINT(point(center + 9), point(base)))
                brush, pen = gdi.CreateSolidBrush(0x202020), gdi.CreatePen(0, max(1, point(1)), 0x383838)
                previous_brush, previous_pen = gdi.SelectObject(dc, brush), gdi.SelectObject(dc, pen)
                gdi.Polygon(dc, points, 3)
                gdi.SelectObject(dc, previous_brush)
                gdi.SelectObject(dc, previous_pen)
                gdi.DeleteObject(brush)
                gdi.DeleteObject(pen)
                lines([(center - 8, base), (center + 8, base)], 0x202020, 2)
            if mode in {'menu', 'bubble'}:
                close_x = width - 18
                lines([(close_x-3, body_top+11), (close_x+3, body_top+17)], 0x999999, 1)
                lines([(close_x+3, body_top+11), (close_x-3, body_top+17)], 0x999999, 1)
                if mode == 'menu':
                    text(self.panel_status or 'Tùy chọn pet', 14, 7, 190, 20, 0xA5A5A5, small=True)
                    size = {128: 'Nhỏ', 160: 'Vừa', 192: 'Lớn'}.get(self.logical_size, str(self.logical_size))
                    labels = ['Chọn nhân vật…', 'Kích thước: ' + size + '   ›', ('✓  ' if self.topmost else '') + 'Luôn ở trên', 'Ẩn pet']
                    for index, label in enumerate(labels):
                        y = 34 + index * 34
                        if hover == ('menu', index) or pressed == ('menu', index):
                            rounded(7, y, 226, 32, 0x3A3A3A if pressed else 0x303030, 8)
                        text(label, 17, y+4, 210, 25)
                elif self.bubble:
                    labels = {'needs_attention': 'Cần bạn trả lời', 'blocked': 'Có lỗi cần kiểm tra', 'ready': 'Đã hoàn tất', 'running': 'Đang làm'}
                    text(labels.get(self.bubble['status'], 'Hoạt động mới'), 15, body_top+10, 260, 22, 0xB8DBC9, small=True)
                    text(str(self.bubble.get('title') or 'Mở hội thoại để xem'), 15, body_top+37, 282, 27)
                    if self.panel_status:
                        text(self.panel_status, 15, body_top+73, 282, 17, 0xA5A5E2, small=True)
                return
            start = (width - 132) / 2
            for index, name in enumerate(('pencil', 'bell', 'collapse')):
                x = start + 6 + index * 42
                if hover == name or pressed == name:
                    rounded(x, 3, 36, 30, 0x414141 if pressed == name else 0x303030, 12)
                cx = x + 18
                if name == 'pencil':
                    lines([(cx-6, 23), (cx-5, 18), (cx+3, 10), (cx+7, 14), (cx-1, 22), (cx-6, 23)])
                    lines([(cx+1, 12), (cx+5, 16)])
                elif name == 'bell':
                    lines([(cx-7, 22), (cx-5, 19), (cx-5, 15), (cx-3, 12), (cx, 11), (cx+3, 12), (cx+5, 15), (cx+5, 19), (cx+7, 22), (cx-7, 22)])
                    lines([(cx-2, 25), (cx+2, 25)])
                    unread = self._unread_count()
                    if unread:
                        rounded(cx+3, 5, 13, 13, 0x9EDBC2, 7)
                        text(str(min(9, unread)), cx+3, 4, 13, 14, 0x17251F, small=True, center=True)
                else:
                    lines([(cx-5, 16 if not mode else 21), (cx, 21 if not mode else 16), (cx+5, 16 if not mode else 21)])
            if mode == 'chat':
                text('Chat mới · ngoài dự án', 14, 41, 282, 21, 0xBBBBBB, small=True)
                rounded(8, 64, 296, 76, 0x282828, 11)
                rounded(268, 146, 30, 30, 0xE8E8E8 if not self.command_busy else 0x676767, 15)
                lines([(283, 168), (283, 154), (278, 159)], 0x202020, 1.6)
                lines([(283, 154), (288, 159)], 0x202020, 1.6)
                text(self.panel_status or 'Enter để gửi · Shift+Enter xuống dòng', 12, 150, 246, 23, 0x999999, small=True)
            elif mode == 'tray':
                labels = {'needs_attention': 'Cần trả lời', 'blocked': 'Bị chặn', 'ready': 'Hoàn tất', 'running': 'Đang chạy'}
                colors = {'needs_attention': 0x9ECDEF, 'blocked': 0x9B9BE8, 'ready': 0x9EDBC2, 'running': 0xD2BBA5}
                if not self.tray_rows:
                    text('Chưa có hoạt động mới', 12, 90, 288, 30, 0x999999, center=True)
                for position, row in enumerate(self.tray_rows[self.tray_scroll:self.tray_scroll+4]):
                    y = 44 + position * 44
                    if hover == ('row', self.tray_scroll + position):
                        rounded(8, y, 296, 42, 0x303030, 9)
                    status = row['status']
                    rounded(18, y+18, 6, 6, colors.get(status, 0x999999), 3)
                    text(str(row.get('title') or row['id'])[:120], 34, y+3, 256, 20)
                    text(labels.get(status, status), 34, y+23, 256, 15, 0x999999, small=True)
                if len(self.tray_rows) > 4:
                    text(str(self.tray_scroll+1) + '–' + str(min(len(self.tray_rows), self.tray_scroll+4)) + ' / ' + str(len(self.tray_rows)), 12, 221, 288, 13, 0x777777, small=True, center=True)
                if self.panel_status:
                    text(self.panel_status, 12, height-23, 288, 18, 0xA5A5E2, small=True)
        finally:
            user.EndPaint(hwnd, ctypes.byref(paint))

    def _free_bitmap(self):
        if self.bitmap:
            if self.old_bitmap:
                self.api.gdi.SelectObject(self.memory_dc, self.old_bitmap)
            self.api.gdi.DeleteObject(self.bitmap)
        self.bitmap = self.old_bitmap = self.bitmap_size = None

    def _menu(self):
        self.panel_status = ''
        self._panel_layout('' if self.panel_mode == 'menu' else 'menu')

    def _menu_action(self, index):
        if index == 0:
            self._command({'action': 'open_settings', 'section': 'pet'})
        elif index == 1:
            sizes = (128, 160, 192)
            size = sizes[(sizes.index(self.logical_size) + 1) % 3] if self.logical_size in sizes else 160
            self.preferences.save(logical_size=size)
            self._resize(size)
            self._invalidate_panel()
        elif index == 2:
            self.topmost = not self.topmost
            self.api.user.SetWindowPos(self.hwnd, ctypes.c_void_p(-1 if self.topmost else -2), 0, 0, 0, 0, 1 | 2 | 0x10)
            self.preferences.save(topmost=self.topmost)
            self._position_panel()
            self._invalidate_panel()
        elif index == 3:
            self._panel_layout('')
            self.api.user.ShowWindow(self.hwnd, 0)

    def _window_proc(self, hwnd, message, wparam, lparam):
        try:
            if message == self.ASSET_READY:
                with self.result_lock:
                    results = list(self.results.values())
                    self.results.clear()
                for wanted, animation, error in results:
                    if wanted is None:
                        if self.visible and not error:
                            self._tray(animation)
                            config = animation.get('pet_config', {}) if isinstance(animation, dict) else {}
                            requested = config.get('character')
                            if requested and requested != self.character.id:
                                self.character = self.pack.character(requested)
                                self.wanted = None
                                self._load()
                            motion = config.get('reduced_motion', self.reduced_motion_mode)
                            if motion in {'system', 'on', 'off'} and motion != self.reduced_motion_mode:
                                self.reduced_motion_mode = motion
                                self._motion_setting()
                                self.last_frame = -1
                                self._draw()
                            size = config.get('logical_size', self.logical_size)
                            if size != self.logical_size:
                                self._resize(size)
                            state = self.machine.update(animation)
                            if state != self.state:
                                self.state = state
                                self._load()
                        continue
                    if wanted == self.wanted:
                        self.last_error = error
                        if animation:
                            self.animation, self.started_at, self.last_frame = animation, time.monotonic(), -1
                            self._draw()
                return 0
            if message == self.COMMAND_READY:
                self.command_busy = False
                action, result, error = self.command_result or ({}, None, 'Không nhận được kết quả')
                if self.panel:
                    self.panel_status = error or 'Đã gửi'
                    self._invalidate_panel()
                    if not error and action.get('action') == 'quick_chat':
                        self.api.user.SetWindowTextW(self.controls['edit'], '')
                if not error:
                    self.last_action, self.last_operation = None, None
                    if action.get('action') in {'open_thread', 'open_settings'}:
                        self.bubble = None
                        self.panel_status = ''
                        self._panel_layout('')
                elif self.panel:
                    self._position_panel()
                self._poll_state()
                return 0
            if message == 0x18:  # WM_SHOWWINDOW
                self.visible = bool(wparam)
                self._timer(self.FRAME_TIMER)
                self._timer(self.BUBBLE_TIMER, 6000 if self.visible and self.panel_mode == 'bubble' else 0)
                self._timer(self.STATE_TIMER, 1000 if self.state_supplier else 0)
                if self.visible:
                    self.last_frame = -1
                    self._draw()
                    self._position_panel()
                if self.panel:
                    self.api.user.ShowWindow(self.panel, 4 if self.visible else 0)
                    if self.speech_toolbar:
                        self.api.user.ShowWindow(self.speech_toolbar, 4 if self.visible and self.panel_mode == 'bubble' else 0)
                return 0
            if message == 3:  # WM_MOVE keeps the companion controls attached.
                self._position_panel()
                return 0
            if message == 0x113:  # WM_TIMER
                if not self.visible:
                    return 0
                if wparam == self.FRAME_TIMER:
                    self._draw()
                elif wparam == self.BUBBLE_TIMER:
                    self._timer(self.BUBBLE_TIMER)
                    self.bubble = None
                    self.panel_status = ''
                    self._panel_layout('')
                elif wparam == self.STATE_TIMER and self.state_supplier:
                    self._poll_state()
                return 0
            if message == 0x201:  # WM_LBUTTONDOWN: OS-native drag, no global hook.
                point = wintypes.POINT()
                self.api.user.GetCursorPos(ctypes.byref(point))
                self.api.user.ReleaseCapture()
                self.api.user.SendMessageW(hwnd, 0xA1, 2, (point.x & 0xFFFF) | ((point.y & 0xFFFF) << 16))
                return 0
            if message == 0x232:  # WM_EXITSIZEMOVE
                rect = wintypes.RECT()
                self.api.user.GetWindowRect(hwnd, ctypes.byref(rect))
                self.preferences.save(x=rect.left, y=rect.top)
                self.motion, self.drag_x = None, None
                self._load()
                return 0
            if message == 0x231:  # WM_ENTERSIZEMOVE
                rect = wintypes.RECT()
                self.api.user.GetWindowRect(hwnd, ctypes.byref(rect))
                self.drag_x = rect.left
                return 0
            if message == 0x216 and self.drag_x is not None:  # WM_MOVING
                rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                delta = rect.left - self.drag_x
                direction = 'running-right' if delta > 0 else 'running-left'
                if delta and direction in self.character.states and direction != self.motion:
                    self.motion = direction
                    self._load()
                self.drag_x = rect.left
                return 0
            if message == 0x205:
                self._menu()
                return 0
            if message == 0x2E0:  # WM_DPICHANGED
                dpi = wparam & 0xFFFF
                self.pixels = max(128, min(384, round(self.logical_size * dpi / 96)))
                self.panel_scale = dpi / 96
                self._position_panel()
                self._invalidate_panel()
                self._load()
                return 0
            if message == 0x1A:  # WM_SETTINGCHANGE: respect OS reduced animation.
                self._motion_setting()
                self.last_frame = -1
                self._draw()
                return 0
            if message == 2:  # WM_DESTROY
                self.visible, self.closed = False, True
                self._timer(self.FRAME_TIMER)
                self._timer(self.STATE_TIMER)
                self._timer(self.BUBBLE_TIMER)
                self.api.user.PostQuitMessage(0)
                return 0
        except Exception as error:
            self.last_error = type(error).__name__
            if self.hwnd:
                self._timer(self.FRAME_TIMER)
        return self.api.user.DefWindowProcW(hwnd, message, wparam, lparam)

    def run(self):
        """Only call from the dedicated pet process's main thread."""
        self.api = Win32()
        user, kernel = self.api.user, self.api.kernel
        mutex = kernel.CreateMutexW(None, False, self.mutex_name)
        if not mutex:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            existing = user.FindWindowW(WINDOW_CLASS, None)
            if existing:
                user.ShowWindow(existing, 4)
            kernel.CloseHandle(mutex)
            return 0
        try:
            awareness = getattr(user, 'SetProcessDpiAwarenessContext', None)
            if awareness:
                awareness.argtypes, awareness.restype = [ctypes.c_void_p], wintypes.BOOL
                awareness(ctypes.c_void_p(-4))
            dpi_getter = getattr(user, 'GetDpiForSystem', None)
            if dpi_getter:
                dpi_getter.restype, dpi_getter.argtypes = wintypes.UINT, []
                self.pixels = max(128, min(384, round(self.logical_size * dpi_getter() / 96)))
            instance = kernel.GetModuleHandleW(None)
            self.callback = WNDPROC(self._window_proc)
            cls = WNDCLASS(0, self.callback, 0, 0, instance, None, user.LoadCursorW(None, ctypes.c_void_p(32512)), None, None, WINDOW_CLASS)
            if not user.RegisterClassW(ctypes.byref(cls)):
                raise ctypes.WinError(ctypes.get_last_error())
            x = self.preferences.data.get('x', user.GetSystemMetrics(0) - self.pixels - 30)
            y = self.preferences.data.get('y', user.GetSystemMetrics(1) - self.pixels - 80)
            x, y = (value if isinstance(value, int) and -32768 <= value <= 32767 else 0 for value in (x, y))
            left, top, width, height = (user.GetSystemMetrics(metric) for metric in (76, 77, 78, 79))
            if width > 0 and height > 0:
                x = min(max(x, left), left + max(0, width - self.pixels))
                y = min(max(y, top), top + max(0, height - self.pixels))
            extended = 0x80000 | 0x80 | 0x08000000 | (8 if self.topmost else 0)
            self.hwnd = user.CreateWindowExW(extended, WINDOW_CLASS, 'Codex Cockpit Pet', 0x80000000,
                                             x, y, self.pixels, self.pixels, None, None, instance, None)
            if not self.hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            if self.external_stop.is_set():
                return 0
            window_dpi = getattr(user, 'GetDpiForWindow', None)
            if window_dpi:
                window_dpi.argtypes, window_dpi.restype = [wintypes.HWND], wintypes.UINT
                self.pixels = max(128, min(384, round(self.logical_size * window_dpi(self.hwnd) / 96)))
            self.screen_dc = user.GetDC(None)
            self.memory_dc = self.api.gdi.CreateCompatibleDC(self.screen_dc)
            if not self.screen_dc or not self.memory_dc:
                raise ctypes.WinError(ctypes.get_last_error())
            self._motion_setting()
            self._create_panel(instance)
            self._load()
            user.ShowWindow(self.hwnd, 4)
            message = wintypes.MSG()
            while True:
                result = user.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result == -1:
                    raise ctypes.WinError(ctypes.get_last_error())
                if result == 0:
                    break
                user.TranslateMessage(ctypes.byref(message))
                user.DispatchMessageW(ctypes.byref(message))
            return 0
        finally:
            self.closed = True
            if self.speech_toolbar and user.IsWindow(self.speech_toolbar):
                user.DestroyWindow(self.speech_toolbar)
            if self.panel and user.IsWindow(self.panel):
                user.DestroyWindow(self.panel)
            if self.hwnd and user.IsWindow(self.hwnd):
                user.DestroyWindow(self.hwnd)
            self._free_bitmap()
            if self.memory_dc:
                self.api.gdi.DeleteDC(self.memory_dc)
            if self.screen_dc:
                user.ReleaseDC(None, self.screen_dc)
            if self.panel_brush:
                self.api.gdi.DeleteObject(self.panel_brush)
            for font in (self.panel_font, self.panel_small_font):
                if font:
                    self.api.gdi.DeleteObject(font)
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                pass
            self.jobs.put_nowait(None)
            if self.loader:
                self.loader.join(timeout=1)
            kernel.CloseHandle(mutex)


def run_pet(asset_folder, settings_folder, state_supplier=None):
    return NativePet(asset_folder, settings_folder, state_supplier).run()


class PetManager:
    """Backend-owned lifecycle. No window, child or polling until enabled."""
    def __init__(self, root, folder, activity_provider=None, popen=subprocess.Popen):
        self.root, self.folder = Path(root), Path(folder)
        self.library = PetLibrary(self.root / 'pets')
        self.preferences = PetPreferences(self.folder)
        self.activity_provider = activity_provider or (lambda: {})
        self.popen = popen
        self.lock = threading.RLock()
        self.process = None
        self.port = None
        self.secret = None
        self.error = ''
        self.preview_cache = OrderedDict()
        self.preview_bytes = 0
        self._show_worker = None
        self._show_pending = False
        self._show_cancel = threading.Event()

    def config(self):
        preferences = PetPreferences(self.folder).data
        character = preferences.get('character')
        if self.library.characters:
            character = self.library.character(character).id
        else:
            character = None
        motion = preferences.get('reduced_motion', 'system')
        size = preferences.get('logical_size', 160)
        return {'enabled': preferences.get('enabled') is True, 'character': character,
                'logical_size': size if isinstance(size, int) and not isinstance(size, bool) and 128 <= size <= 192 else 160,
                'reduced_motion': motion if isinstance(motion, str) and motion in {'system', 'on', 'off'} else 'system'}

    def snapshot(self):
        with self.lock:
            if self.process is not None and self.process.poll() not in (None, 0):
                self.error = 'Cửa sổ thú cưng chưa khởi động được'
            return {**self.config(), 'running': self.process is not None and self.process.poll() is None,
                    'available': bool(self.library.characters), 'error': self.error,
                    'characters': [{'id': item.id, 'name': item.name,
                                    'thumbnail_url': '/api/control/pet/preview?id=' + quote(item.id, safe='')}
                                   for item in self.library.characters]}

    def preview(self, character_id):
        """Serve a small first-frame image from an exact installed ID only."""
        if not isinstance(character_id, str) or len(character_id) > 128:
            raise KeyError('Unknown pet')
        character = next((item for item in self.library.characters if item.id == character_id), None)
        if character is None:
            raise KeyError('Unknown pet')
        asset = character.asset('idle')
        source = asset.path if isinstance(asset, AtlasAsset) else Path(asset)
        source = source.resolve()
        if not source.is_relative_to((self.root / 'pets').resolve()) or not source.is_file():
            raise KeyError('Unknown pet')
        stat = source.stat()
        if stat.st_size > MAX_INPUT_BYTES:
            raise ValueError('Pet source is oversized')
        row = asset.row if isinstance(asset, AtlasAsset) else None
        key = (str(source), stat.st_size, stat.st_mtime_ns, row)
        with self.lock:
            cached = self.preview_cache.get(key)
            if cached is not None:
                self.preview_cache.move_to_end(key)
                return cached
        from PIL import Image, ImageOps
        with Image.open(source) as image:
            if image.format not in {'PNG', 'WEBP', 'GIF'} or image.width * image.height > MAX_SOURCE_PIXELS:
                raise ValueError('Invalid pet preview')
            image.seek(0)
            image.load()
            cell = image.crop((0, row * 208, 192, (row + 1) * 208)) if row is not None else image.copy()
            rgba = cell.convert('RGBA')
            fitted = ImageOps.contain(rgba, (160, 160), Image.Resampling.LANCZOS)
            canvas = Image.new('RGBA', (160, 160))
            canvas.alpha_composite(fitted, ((160 - fitted.width) // 2, (160 - fitted.height) // 2))
            output = io.BytesIO()
            canvas.save(output, format='PNG', optimize=False)
            value = output.getvalue()
            cell.close()
            rgba.close()
            fitted.close()
            canvas.close()
        with self.lock:
            if key not in self.preview_cache:
                while self.preview_cache and (len(self.preview_cache) >= 64 or self.preview_bytes + len(value) > 8 * 1024 * 1024):
                    self.preview_bytes -= len(self.preview_cache.popitem(last=False)[1])
                self.preview_cache[key] = value
                self.preview_bytes += len(value)
            return self.preview_cache[key]

    def attach(self, port):
        with self.lock:
            self.port = port
            if self.config()['enabled']:
                self._start()

    def _start(self):
        if self.process is not None and self.process.poll() is None:
            self.show()
            return
        if self.port is None:
            return
        if not self.library.characters:
            self.error = 'Chưa có bộ nhân vật thú cưng'
            return
        self.secret = secrets.token_urlsafe(32)
        environment = dict(os.environ)
        environment['CODEX_COCKPIT_PET_KEY'] = self.secret
        environment['CODEX_COCKPIT_PET_PORT'] = str(self.port)
        environment['CODEX_COCKPIT_PET_ASSETS'] = str(self.root / 'pets')
        environment['CODEX_COCKPIT_PET_SETTINGS'] = str(self.folder)
        environment['CODEX_COCKPIT_PET_OWNER'] = str(os.getpid())
        runner = Path(sys.executable)
        if not getattr(sys, 'frozen', False) and runner.name.lower() == 'python.exe':
            runner = runner.with_name('pythonw.exe')
        command = ([str(runner), '--pet'] if getattr(sys, 'frozen', False)
                   else [str(runner), str(self.root / 'pet.py'), '--pet'])
        try:
            self.process = self.popen(command, cwd=str(self.root), env=environment,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, close_fds=True,
                                      creationflags=0x08000000 if os.name == 'nt' else 0)
            self.error = ''
        except OSError:
            self.secret = None
            self.error = 'Không mở được thú cưng'

    def show(self):
        with self.lock:
            process = self.process
            if process is None:
                return
            if process.poll() is None and self._show_owned_window(process):
                self._show_pending = False
                return
            self._show_pending = True
            self._show_cancel.clear()
            self._queue_show_worker()

    def _show_owned_window(self, process):
        """Never activate another process's pet or a separate QA fixture."""
        if os.name != 'nt' or not isinstance(getattr(process, 'pid', None), int):
            return False
        user = Win32().user
        previous = None
        for _ in range(64):
            window = user.FindWindowExW(None, previous, WINDOW_CLASS, None)
            if not window:
                return False
            owner = wintypes.DWORD()
            user.GetWindowThreadProcessId(window, ctypes.byref(owner))
            if owner.value == process.pid:
                user.ShowWindow(window, 4)
                return True
            previous = window
        return False

    def _queue_show_worker(self):
        # Caller holds the manager lock. One bounded worker services all clicks;
        # no lifecycle polling remains after a show completes or is cancelled.
        if self._show_worker is not None and self._show_worker.is_alive():
            return
        self._show_worker = threading.Thread(target=self._await_show, name='pet-show', daemon=True)
        self._show_worker.start()

    def _await_show(self):
        deadline = time.monotonic() + 8
        restarted = False
        try:
            while time.monotonic() < deadline:
                with self.lock:
                    if not self._show_pending or self._show_cancel.is_set():
                        return
                    process = self.process
                    if process is None or not self.config()['enabled']:
                        self._show_pending = False
                        return
                    if process.poll() is not None:
                        # Process exit releases its singleton mutex. Start only
                        # now, once, never concurrently with the retiring child.
                        if restarted:
                            self._show_pending = False
                            self.error = 'Không mở được thú cưng'
                            return
                        self._start()
                        restarted = True
                        process = self.process
                    if process is not None and process.poll() is None and self._show_owned_window(process):
                        self._show_pending = False
                        return
                if self._show_cancel.wait(.04):
                    return
            with self.lock:
                self._show_pending = False
                self.error = 'Thú cưng chưa sẵn sàng. Hãy thử mở lại.'
        finally:
            with self.lock:
                self._show_worker = None
                if self._show_pending and not self._show_cancel.is_set():
                    self._queue_show_worker()

    def update(self, changes):
        if not isinstance(changes, dict) or set(changes) - {'enabled', 'character', 'reduced_motion', 'show', 'logical_size'}:
            raise ValueError('Thiết lập thú cưng không hợp lệ')
        if 'enabled' in changes and not isinstance(changes['enabled'], bool):
            raise ValueError('enabled phải là boolean')
        if 'show' in changes and changes['show'] is not True:
            raise ValueError('show phải là true')
        if 'character' in changes and (not isinstance(changes['character'], str) or changes['character'] not in {item.id for item in self.library.characters}):
            raise ValueError('Nhân vật không có trong bộ đã cài')
        if 'reduced_motion' in changes and (not isinstance(changes['reduced_motion'], str) or changes['reduced_motion'] not in {'system', 'on', 'off'}):
            raise ValueError('Chế độ chuyển động không hợp lệ')
        if 'logical_size' in changes and (not isinstance(changes['logical_size'], int) or isinstance(changes['logical_size'], bool) or not 128 <= changes['logical_size'] <= 192):
            raise ValueError('Kích thước phải từ 128 đến 192')
        with self.lock:
            if changes.get('enabled') and not self.library.characters:
                raise ValueError('Chưa có bộ nhân vật thú cưng')
            persisted = {key: value for key, value in changes.items() if key != 'show'}
            if persisted and not self.preferences.save(**persisted):
                raise OSError('Không lưu được thiết lập thú cưng')
            if self.config()['enabled']:
                self._start()
            else:
                self.stop()
            return self.snapshot()

    def activity(self, key):
        with self.lock:
            if not isinstance(key, str) or not self.secret or not hmac.compare_digest(key.encode(), self.secret.encode()):
                return None
            config = self.config()
        # Never return messages, prompts, tool arguments, account data or tokens.
        source = self.activity_provider()
        state = activity_state(source)
        activity = source.get('activity', []) if isinstance(source, dict) else []
        activity = [{'id': row['id'], 'title': str(row.get('title', ''))[:120], 'status': row['status'],
                     'unread': row.get('unread') is True, 'marker': str(row.get('marker', ''))[:256]}
                    for row in activity[:64] if isinstance(row, dict) and isinstance(row.get('id'), str) and len(row['id']) <= 128
                    and row.get('status') in {'needs_attention', 'blocked', 'ready', 'running'}] if isinstance(activity, list) else []
        payload = {'pet_state': state, 'pet_config': config, 'activity': []}
        size = len(json.dumps(payload).encode('utf-8'))
        for row in activity:
            addition = len(json.dumps(row).encode('utf-8')) + (2 if payload['activity'] else 0)
            if size + addition > MAX_ACTIVITY_BYTES:
                break
            payload['activity'].append(row)
            size += addition
        return payload

    def stop(self):
        """Runtime stop preserves the user's enabled preference for next launch."""
        with self.lock:
            self._show_pending = False
            self._show_cancel.set()
            process, self.process = self.process, None
            self.secret = None
            if process is None or process.poll() is not None:
                return
            try:
                process.terminate()
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            except OSError:
                pass


def _read_activity(response):
    raw = response.read(MAX_ACTIVITY_BYTES + 1)
    if len(raw) > MAX_ACTIVITY_BYTES:
        raise ValueError('Oversized pet state')
    return json.loads(raw)


def child_main():
    """Dedicated child entry; does not import server, webview or a CLI agent."""
    from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request
    from urllib.error import HTTPError
    key = os.environ.pop('CODEX_COCKPIT_PET_KEY', '')
    port = int(os.environ.pop('CODEX_COCKPIT_PET_PORT', '0'))
    assets = os.environ.pop('CODEX_COCKPIT_PET_ASSETS', '')
    settings = os.environ.pop('CODEX_COCKPIT_PET_SETTINGS', '')
    owner = int(os.environ.pop('CODEX_COCKPIT_PET_OWNER', '0'))
    if not 1 <= port <= 65535 or len(key) < 32 or not assets or not settings or owner < 1:
        return 2
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = build_opener(ProxyHandler({}), NoRedirect())
    failures = [0]
    pet = NativePet(PetLibrary(assets), settings)
    def fetch():
        try:
            request = Request('http://127.0.0.1:' + str(port) + '/api/control/pet/activity',
                              headers={'X-Cockpit-Pet': key})
            with opener.open(request, timeout=1) as response:
                value = _read_activity(response)
            failures[0] = 0
            return value
        except Exception:
            failures[0] += 1
            if failures[0] >= 3 and pet.hwnd:
                pet.api.user.PostMessageW(pet.hwnd, 0x10, 0, 0)
            return {}
    pet.state_supplier = fetch
    def command(action):
        request = Request('http://127.0.0.1:' + str(port) + '/api/control/pet/action',
                          data=json.dumps(action).encode('utf-8'),
                          headers={'X-Cockpit-Pet': key, 'Content-Type': 'application/json',
                                   'Origin': 'http://127.0.0.1:' + str(port)})
        try:
            with opener.open(request, timeout=12) as response:
                raw = response.read(8193)
                if len(raw) > 8192:
                    raise ValueError('Oversized pet action response')
                return json.loads(raw)
        except HTTPError as error:
            try:
                value = json.loads(error.read(8192))
                message = value.get('error') if isinstance(value, dict) else None
                if isinstance(message, str) and error.code < 500:
                    raise RuntimeError(message[:160]) from None
            except (ValueError, UnicodeError):
                pass
            raise RuntimeError('Chưa thực hiện được. Hãy mở ứng dụng chính để kiểm tra.') from None
        except Exception:
            message = ('Chưa xác định kết quả. Mở hội thoại để kiểm tra trước khi gửi lại.'
                       if action.get('action') == 'quick_chat' else 'Chưa mở được hội thoại. Hãy thử lại từ ứng dụng chính.')
            raise RuntimeError(message) from None
    pet.command_supplier = command
    # Wait on the owner process handle: no periodic orphan detector while hidden.
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes, kernel.WaitForSingleObject.restype = [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD
    kernel.CloseHandle.argtypes, kernel.CloseHandle.restype = [wintypes.HANDLE], wintypes.BOOL
    handle = kernel.OpenProcess(0x00100000, False, owner)
    if not handle:
        return 3
    def owner_exit():
        try:
            kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
            pet.external_stop.set()
            if pet.hwnd and not pet.closed:
                pet.api.user.PostMessageW(pet.hwnd, 0x10, 0, 0)
        finally:
            kernel.CloseHandle(handle)
    threading.Thread(target=owner_exit, name='pet-owner-exit', daemon=True).start()
    return pet.run()


if __name__ == '__main__':
    raise SystemExit(child_main() if sys.argv[1:] == ['--pet'] else 2)
