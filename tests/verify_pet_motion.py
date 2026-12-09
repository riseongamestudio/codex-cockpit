from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from PIL import Image
from pet import decode_animation, AnimationCache
from pet_motion import animate_still, pose, turn_scale, PERIOD_MS

assert turn_scale(74) > 0 and turn_scale(75) < 0 and turn_scale(80) < 0
assert turn_scale(180) == -1 and turn_scale(286) > 0
assert min(pose('done', index / 100)[1] for index in range(101)) < -.12
assert min(pose('idle', index / 100)[2] for index in range(101)) < -.95
with tempfile.TemporaryDirectory() as folder:
    image = Image.new('RGBA', (96, 96), (255, 130, 40, 200))
    path = Path(folder) / 'fixture.png'
    image.save(path)
    static = decode_animation(path, 128)
    for state in PERIOD_MS:
        animation = animate_still(static, state, 8 * 1024 * 1024)
        assert 2 <= len(animation.frames) <= 32 and animation.nbytes <= 8 * 1024 * 1024
        assert len({frame.bgra for frame in animation.frames}) > 5
        assert all(frame.duration_ms >= 42 for frame in animation.frames)
        for frame in animation.frames:
            assert all(max(frame.bgra[i:i+3]) <= frame.bgra[i+3] for i in range(0, len(frame.bgra), 4))
            with Image.frombytes('RGBa', (128, 128), frame.bgra, 'raw', 'BGRa').convert('RGBA') as view:
                box = view.getbbox()
                assert box and min(box[:2]) > 0 and max(box[2:]) < 128, 'Jump/rotation must stay inside the transparent canvas'
    cache = AnimationCache()
    first = cache.load(path, 128, 'done')
    assert cache.load(path, 128, 'done') is first
    assert cache.load(path, 128, 'thinking') is not first and cache.bytes <= cache.byte_budget
print('PASS creative motion: jump anticipation/landing, 75-degree flip, cached poses, neutral first frame, alpha/clipping and 8MiB bounds')
