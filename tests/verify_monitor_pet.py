"""Headless pet fixtures only. No HWND, GDI surface, input hook or HTTP runtime."""
import ctypes
import json
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / 'app'
sys.path.insert(0, str(ROOT))
import pet

def invalid(action):
    try:
        action()
    except (ValueError, OSError):
        return
    raise AssertionError('invalid asset accepted')

def until(predicate):
    end = time.monotonic() + 3
    while not predicate():
        if time.monotonic() >= end:
            raise AssertionError('fixture worker timeout')
        time.sleep(.005)

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    static = root / 'static.png'
    image = Image.new('RGBA', (64, 64), (200, 100, 50, 128))
    image.save(static)
    image.close()
    animation = pet.decode_animation(static, 64)
    assert len(animation.frames) == 1 and animation.width == animation.height == 64
    assert animation.frames[0].bgra[:4] == bytes((25, 50, 100, 128)), 'BGRA must be premultiplied'
    assert len(animation.frames[0].bgra) == 64 * 64 * 4
    gif = root / 'animated.gif'
    frames = [Image.new('RGBA', (96, 80), (index, 255 - index, 80, 255)) for index in range(250)]
    frames[0].save(gif, save_all=True, append_images=frames[1:], loop=0, duration=40, disposal=2)
    for frame in frames:
        frame.close()
    start = time.perf_counter()
    bounded = pet.decode_animation(gif, 128, byte_budget=256 * 1024)
    decode_ms = (time.perf_counter() - start) * 1000
    assert len(bounded.frames) == 4 and bounded.nbytes == 256 * 1024
    assert bounded.duration_ms == 10000, 'sampling must retain grouped source durations'
    assert all(frame.duration_ms >= pet.MIN_FRAME_MS for frame in bounded.frames)
    assert bounded.frames[0].bgra[:4] == bytes(4), 'aspect fitting preserves transparent padding'
    prepared = root / 'prepared.webp'
    pet.prepare_asset(gif, prepared, pixels=128)
    webp = pet.decode_animation(prepared, 128)
    assert 1 < len(webp.frames) <= pet.MAX_FRAMES and webp.nbytes <= pet.MAX_CACHE_BYTES
    assert 10000 <= webp.duration_ms < 10000 + pet.MIN_FRAME_MS
    varied = root / 'varied.webp'
    varied_frames = [Image.new('RGBA', (64, 64), color) for color in [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)]]
    varied_frames[0].save(varied, format='WEBP', save_all=True, append_images=varied_frames[1:], duration=[80, 160, 240], lossless=True)
    for frame in varied_frames:
        frame.close()
    assert [frame.duration_ms for frame in pet.decode_animation(varied, 64).frames] == [80, 160, 240], 'animated WebP must load before reading each duration'
    invalid(lambda: pet.prepare_asset(gif, root / 'lost-animation.png', pixels=128))
    invalid(lambda: pet.decode_animation(static, 400))
    unsupported = root / 'unsupported.tgs'
    unsupported.write_bytes(b'fixture')
    invalid(lambda: pet.decode_animation(unsupported))
    cache = pet.AnimationCache(byte_budget=256 * 1024)
    first = cache.load(gif, 128)
    assert cache.load(gif, 128) is first
    cache.load(static, 128)
    assert cache.bytes <= cache.byte_budget and len(cache.items) == 1
    manifest = {'version': 1, 'logical_size': 160, 'characters': [
        {'id': 'fixture-only', 'name': 'Headless fixture (not a shipped character)',
         'states': {'idle': 'static.png', 'running': 'animated.gif'}}]}
    (root / 'manifest.json').write_text(json.dumps(manifest))
    pack = pet.AssetPack(root)
    assert pack.character().asset('thinking') == static
    assert pack.character().asset('running') == gif
    manifest['characters'][0]['states']['idle'] = '../outside.png'
    (root / 'manifest.json').write_text(json.dumps(manifest))
    invalid(lambda: pet.AssetPack(root))
    manifest['characters'][0]['states']['idle'] = 'static.png'
    (root / 'manifest.json').write_text(json.dumps(manifest))
    assert pet.activity_state({'pending': [{}], 'threads': [{'status': 'running'}]}) == 'needs_attention'
    assert pet.activity_state({'threads': [{'status': 'running', 'mode': 'thinking'}]}) == 'thinking'
    assert pet.activity_state({'threads': [{'status': 'running'}]}) == 'running'
    assert pet.activity_state({'sessions': [{'status': 'completed'}]}) == 'done'
    assert pet.activity_state({'threads': [{'status': 'idle'}]}) == 'idle'
    assert pet.activity_state({'threads': [{'status': 'running'}, {'status': 'blocked'}]}) == 'failed'
    assert pet.activity_state({'threads': [{'status': 'running'}, {'status': 'completed', 'unread': True}]}) == 'done'
    assert pet.activity_state({'pet_state': {}}) == 'idle'
    atlas_folder = root / 'codex-atlas'
    atlas_folder.mkdir()
    atlas = Image.new('RGBA', (1536, 1872))
    painter = ImageDraw.Draw(atlas)
    for row, count in pet.CODEX_ROWS.values():
        for column in range(count):
            painter.rectangle((column * 192, row * 208, (column + 1) * 192 - 1, (row + 1) * 208 - 1), fill=(row * 20, column * 20, 100, 128))
    atlas.save(atlas_folder / 'spritesheet.png')
    atlas.close()
    atlas_manifest = {'id': 'headless-atlas-fixture', 'displayName': 'Fixture only',
                      'description': 'Synthetic test pixels, not a character.', 'spritesheetPath': 'spritesheet.png'}
    (atlas_folder / 'pet.json').write_text(json.dumps(atlas_manifest))
    codex = pet.AssetPack(atlas_folder / 'pet.json')
    assert len(codex.characters) == 1
    atlas_cache = pet.AnimationCache()
    attention = atlas_cache.load(codex.character().asset('needs_attention'), 128)
    assert len(attention.frames) == 6
    center = (64 * 128 + 64) * 4
    assert attention.frames[0].bgra[center:center+4] == bytes((50, 0, 60, 128)), 'row 6 waiting must be cropped, not the full atlas'
    assert len(atlas_cache.load(codex.character().asset('running-right'), 128).frames) == 8
    assert len(atlas_cache.load(codex.character().asset('done'), 128).frames) == 4
    assert atlas_cache.load(codex.character().asset('thinking'), 128) is atlas_cache.load(codex.character().asset('review'), 128)
    assert atlas_cache.bytes <= pet.MAX_CACHE_BYTES
    atlas_manifest['spritesheetPath'] = '../static.png'
    (atlas_folder / 'pet.json').write_text(json.dumps(atlas_manifest))
    invalid(lambda: pet.AssetPack(atlas_folder))
    machine = pet.PetStateMachine()
    assert machine.update({'status': 'completed'}, 10) == 'done'
    assert machine.update({'status': 'completed'}, 13.9) == 'done'
    assert machine.update({'status': 'completed'}, 14) == 'idle'
    assert machine.update({'status': 'running'}, 15) == 'running'
    assert machine.update({'status': 'completed'}, 16) == 'done'
    timeline = pet.Animation(1, 1, (pet.Frame(bytes(4), 50), pet.Frame(bytes(4), 100)))
    assert timeline.frame_at(0)[0] == 0 and timeline.frame_at(50)[0] == 1
    assert timeline.frame_at(150)[0] == 0 and timeline.frame_at(1500000)[0] == 0
    start_cpu = time.process_time()
    for index in range(10000):
        bounded.frame_at(index * 100)
    schedule_cpu_ms = (time.process_time() - start_cpu) * 1000
    instance = pet.NativePet(root, root / 'settings')
    instance.animation = animation
    instance.api = object()
    instance._draw()  # Hidden: must return before consulting any Win32 function.
    calls = []
    instance.hwnd = 1
    instance.api = SimpleNamespace(user=SimpleNamespace(
        KillTimer=lambda *args: calls.append(('kill', args)),
        SetTimer=lambda *args: calls.append(('set', args))))
    instance._timer(instance.FRAME_TIMER, 1)
    assert not any(call[0] == 'set' for call in calls), 'hidden pet must have no active timer'
    instance.visible = True
    instance._timer(instance.FRAME_TIMER, 1)
    assert calls[-1][0] == 'set' and calls[-1][1][2] >= pet.MIN_FRAME_MS
    # A slow status supplier runs off the caller thread and cannot queue more polls.
    gate = threading.Event()
    polled = []
    def supplier():
        polled.append(threading.get_ident())
        gate.wait(2)
        return {'pet_state': 'running'}
    instance.state_supplier = supplier
    instance.api.user.PostMessageW = lambda *args: None
    instance.loader = threading.Thread(target=instance._asset_worker, daemon=True)
    instance.loader.start()
    caller = threading.get_ident()
    for _ in range(30):
        instance._poll_state()
    until(lambda: bool(polled))
    assert len(polled) == 1 and polled[0] != caller and instance.jobs.qsize() <= 1
    instance.visible = False
    instance._poll_state()
    gate.set()
    until(lambda: not instance.state_busy)
    instance.closed = True
    instance.jobs.put(None)
    instance.loader.join(2)
    assert not instance.loader.is_alive()
    for index in range(100):
        instance._publish(None, {'pet_state': 'idle', 'index': index}, '')
        instance._publish(('asset', index), animation, '')
    assert len(instance.results) == 2, 'paused UI must not retain an unbounded result queue'
    # Mock the exact GDI blit sequence: one reusable DIB, then unselect/delete.
    buffers, blits, handles = [], [], []
    def create_dib(dc, info_pointer, usage, bits_pointer, section, offset):
        header = ctypes.cast(info_pointer, ctypes.POINTER(pet.BITMAPINFO)).contents.header
        assert header.biHeight < 0 and header.biBitCount == 32
        buffer = ctypes.create_string_buffer(header.biWidth * -header.biHeight * 4)
        buffers.append(buffer)
        ctypes.cast(bits_pointer, ctypes.POINTER(ctypes.c_void_p)).contents.value = ctypes.addressof(buffer)
        return 100 + len(buffers)
    def rect(hwnd, pointer):
        value = ctypes.cast(pointer, ctypes.POINTER(pet.wintypes.RECT)).contents
        value.left, value.top = 10, 20
        return 1
    def blit(*args):
        blits.append(ctypes.string_at(instance.bits, 4))
        return 1
    instance.api = SimpleNamespace(
        user=SimpleNamespace(KillTimer=lambda *args: None, SetTimer=lambda *args: None,
                             GetWindowRect=rect, UpdateLayeredWindow=blit),
        gdi=SimpleNamespace(CreateDIBSection=create_dib,
                            SelectObject=lambda *args: handles.append(('select', args)) or 55,
                            DeleteObject=lambda *args: handles.append(('delete', args)) or 1))
    instance.visible = True
    instance.screen_dc, instance.memory_dc = 1, 2
    instance.animation = animation
    instance.started_at, instance.last_frame = time.monotonic(), -1
    instance._draw()
    instance.last_frame = -1
    instance._draw()
    assert len(buffers) == 1 and len(blits) == 2 and blits[0] == bytes((25, 50, 100, 128))
    instance._free_bitmap()
    instance._free_bitmap()
    assert [call[0] for call in handles] == ['select', 'select', 'delete']
    timer_calls = []
    instance.api.user.SetTimer = lambda *args: timer_calls.append(args)
    instance.animation = pet.Animation(64, 64, (animation.frames[0], animation.frames[0]))
    instance.reduced_motion, instance.last_frame = True, -1
    instance._draw()
    assert not timer_calls, 'OS reduced motion must keep an animated source still'
    instance.reduced_motion, instance.last_frame = False, -1
    instance._draw()
    assert timer_calls and timer_calls[-1][2] >= pet.MIN_FRAME_MS
    instance._free_bitmap()
    # Drag animation selects contract rows without hooks or changing task state.
    dragging = pet.NativePet(codex, root / 'drag-settings')
    dragging.hwnd = 2
    requested = []
    dragging._load = lambda: requested.append(dragging.motion or dragging.state)
    dragging.api = SimpleNamespace(user=SimpleNamespace(GetWindowRect=rect))
    dragging.drag_x = 10
    moving = pet.wintypes.RECT(30, 0, 100, 100)
    dragging._window_proc(2, 0x216, 0, ctypes.addressof(moving))
    assert dragging.motion == 'running-right'
    moving.left = 20
    dragging._window_proc(2, 0x216, 0, ctypes.addressof(moving))
    assert dragging.motion == 'running-left'
    dragging._window_proc(2, 0x232, 0, 0)
    assert dragging.motion is None and requested[-1] == 'idle'
    preferences = pet.PetPreferences(root / 'settings')
    assert preferences.save(character='fixture-only', topmost=False, x=-100, y=200)
    assert pet.PetPreferences(root / 'settings').data['character'] == 'fixture-only'
    assert not list((root / 'settings').glob('*.tmp'))
    if sys.platform == 'win32':
        api = pet.Win32()  # Bind functions only; creates no window/DC/timer/hook.
        assert ctypes.sizeof(pet.BITMAPINFOHEADER) == 40 and ctypes.sizeof(pet.BLEND) == 4
        assert ctypes.sizeof(pet.WNDCLASS) == (72 if ctypes.sizeof(ctypes.c_void_p) == 8 else 40)
        assert api.user.UpdateLayeredWindow.restype == pet.wintypes.BOOL
    result = {'fixture_source_frames': 250, 'bounded_frames': len(bounded.frames),
              'bounded_bgra_bytes': bounded.nbytes, 'frame_cache_budget_bytes': pet.MAX_CACHE_BYTES,
              'fixture_decode_ms': round(decode_ms, 3),
              'schedule_10000_calls_cpu_ms': round(schedule_cpu_ms, 3),
              'minimum_frame_interval_ms': pet.MIN_FRAME_MS,
              'hidden_active_frame_timers': 0, 'native_windows_created': 0,
              'production_processes_started': 0}
    print(json.dumps(result))
    Path(__file__).with_name('pet-headless-profile.json').write_text(json.dumps(result, indent=2))
print('PASS pet headless: GIF/WebP/PNG, premultiplied alpha, bounded sampling/cache, states, hidden timers, off-thread coalesced status, Win32 ABI, preferences.')
