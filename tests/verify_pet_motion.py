from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from PIL import Image, ImageDraw
from pet import decode_animation, AnimationCache
from pet_motion import animate_still, pose, turn_scale, PERIOD_MS

assert turn_scale(74) > 0 and turn_scale(75) < 0 and turn_scale(80) < 0
assert turn_scale(180) == -1 and turn_scale(286) > 0
assert min(pose('done', index / 100)[1] for index in range(101)) < -.12
idle_poses = [pose('idle', index / 100) for index in range(101)]
assert all(x == 0 and angle == 0 and sx == 1 for x, y, sx, sy, angle in idle_poses)
assert all(-.003 <= y <= 0 and 1 <= sy <= 1.006 for x, y, sx, sy, angle in idle_poses)
assert len(set(idle_poses)) > 20, 'Idle still breathes gently rather than freezing'
assert pose('idle', 0) == pose('idle', 1) == (0, 0, 1, 1, 0)
# Expressive event/working states retain their existing choreography.
assert min(pose('thinking', index / 100)[2] for index in range(101)) < -.9
assert min(pose('running', index / 100)[1] for index in range(101)) <= -.085
assert min(pose('needs_attention', index / 100)[1] for index in range(101)) < -.09
with tempfile.TemporaryDirectory() as folder:
    image = Image.new('RGBA', (96, 96), (255, 130, 40, 200))
    ImageDraw.Draw(image).line((16, 12, 78, 84), fill=(60, 80, 255, 200), width=5)
    path = Path(folder) / 'fixture.png'
    image.save(path)
    static = decode_animation(path, 128)
    untouched_animated = type(static)(static.width, static.height, static.frames * 2)
    assert animate_still(untouched_animated, 'idle', 8 * 1024 * 1024) is untouched_animated
    for state in PERIOD_MS:
        animation = animate_still(static, state, 8 * 1024 * 1024)
        assert 2 <= len(animation.frames) <= 32 and animation.nbytes <= 8 * 1024 * 1024
        assert len({frame.bgra for frame in animation.frames}) > (1 if state == 'idle' else 5)
        assert all(frame.duration_ms >= 42 for frame in animation.frames)
        assert animation.frames[0].bgra == animation.frames[-1].bgra, 'Loop endpoints must retain a neutral pose'
        if state == 'idle':
            assert sum(frame.duration_ms for frame in animation.frames) >= 8000
            bounds = []
            for frame in animation.frames:
                with Image.frombytes('RGBa', (128, 128), frame.bgra, 'raw', 'BGRa').convert('RGBA') as view:
                    bounds.append(view.getbbox())
            assert max(box[1] for box in bounds) - min(box[1] for box in bounds) <= 2
            assert max(box[3] for box in bounds) - min(box[3] for box in bounds) <= 1
        for frame in animation.frames:
            assert all(max(frame.bgra[i:i+3]) <= frame.bgra[i+3] for i in range(0, len(frame.bgra), 4))
            with Image.frombytes('RGBa', (128, 128), frame.bgra, 'raw', 'BGRa').convert('RGBA') as view:
                box = view.getbbox()
                assert box and min(box[:2]) > 0 and max(box[2:]) < 128, 'Jump/rotation must stay inside the transparent canvas'
    cache = AnimationCache()
    first = cache.load(path, 128, 'done')
    assert cache.load(path, 128, 'done') is first
    assert cache.load(path, 128, 'thinking') is not first and cache.bytes <= cache.byte_budget
print('PASS calm anchored idle breathing; expressive active motion, neutral endpoints, source animation preservation, alpha/clipping and 8MiB cache bounds')
