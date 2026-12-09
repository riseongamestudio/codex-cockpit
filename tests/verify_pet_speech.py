"""Speech placement follows the pet and stays inside the current work area."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from pet import speech_placement, Animation, Frame

animation = Animation(1, 1, (Frame(bytes(4), 50), Frame(bytes(4), 50)))
assert animation.frame_at(75, repeat=False)[0] == 1
assert animation.frame_at(100, repeat=False) == (0, 0)
assert animation.frame_at(100000, repeat=False) == (0, 0), 'Event reaction settles; it cannot loop while the job remains running'
assert animation.frame_at(175)[0] == 1, 'Idle or deliberate dragging may still loop'

for scale in (1, 1.25, 1.5, 2):
    width, height = round(312 * scale), round(94 * scale)
    pet = (900, 700, 900 + round(160 * scale), 700 + round(160 * scale))
    x, y, side, tail = speech_placement(pet, (0, 0, 2560, 1400), (width, height), scale)
    assert side == 'bottom' and y + height < pet[1] + .14 * (pet[3] - pet[1])
    assert abs(x + tail * scale - (pet[0] + pet[2]) / 2) <= 1
    moved = tuple(value + (125 if i % 2 == 0 else -75) for i, value in enumerate(pet))
    next_x, next_y, _, _ = speech_placement(moved, (0, 0, 2560, 1400), (width, height), scale)
    assert next_x - x == 125 and next_y - y == -75
    for rect in ((0, 1000, 160, 1160), (2400, 1000, 2560, 1160), (-1900, 600, -1740, 760)):
        work = (-1920, 0, 0, 1080) if rect[0] < 0 else (0, 0, 2560, 1400)
        x, y, _, tail = speech_placement(rect, work, (width, height), scale)
        assert work[0] <= x and x + width <= work[2] and work[1] <= y and y + height <= work[3]
        assert 24 <= tail <= width / scale - 24
    _, y, side, _ = speech_placement((900, 0, 1060, 160), (0, 0, 2560, 1400), (width, height), scale)
    assert side == 'top' and y > 160, 'Top-edge fallback reverses the pointer instead of clipping the bubble'

print('PASS pet speech: above-head anchor, pointer tracks drag, work-area clamps, top-edge fallback and 100-200% DPI')
