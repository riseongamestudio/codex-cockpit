"""Small UI transforms for still stickers. Artwork is never regenerated.

Build bounded premultiplied frames on the asset worker once per state/size.
The window message loop only copies cached bytes; hidden/reduced-motion timers
remain controlled by NativePet. Original animated assets keep their animation.
"""
import math


PERIOD_MS = {'idle': 2200, 'running': 840, 'thinking': 2400,
             'needs_attention': 1800, 'done': 1200, 'failed': 2400,
             'running-left': 840, 'running-right': 840}


def pose(state, phase):
    """Return (horizontal offset, vertical offset, x/y scale, rotation degrees)."""
    wave = math.sin(math.tau * phase)
    breath = (1 - math.cos(math.tau * phase)) / 2
    if state in {'running', 'running-left', 'running-right'}:
        return .012 * wave, -.022 * breath, 1 + .015 * wave, 1 - .012 * wave, 2.6 * wave
    if state == 'thinking':
        return .004 * wave, -.006 * breath, 1 + .008 * breath, 1 - .004 * breath, 2.1 * wave
    if state == 'needs_attention':
        # A short double nudge followed by rest; less distracting than a loop
        # that shakes constantly while a decision is waiting.
        nudge = math.sin(math.tau * phase * 3) * math.sin(math.pi * min(1, phase / .45)) if phase < .45 else 0
        return .014 * nudge, -.008 * abs(nudge), 1 + .012 * abs(nudge), 1 + .012 * abs(nudge), 3 * nudge
    if state == 'done':
        jump = math.sin(math.pi * min(1, phase / .65)) if phase < .65 else 0
        return 0, -.055 * jump, 1 - .012 * jump, 1 + .025 * jump, 2 * wave * jump
    if state == 'failed':
        return 0, .009 * breath, 1 + .008 * breath, 1 - .018 * breath, -1.5 * breath
    return 0, -.005 * breath, 1 + .006 * breath, 1 + .012 * breath, .35 * wave


def animate_still(animation, state, byte_budget):
    if len(animation.frames) != 1 or state not in PERIOD_MS:
        return animation
    from PIL import Image
    width, height = animation.width, animation.height
    count = min(24, byte_budget // (width * height * 4))
    count = min(count, max(2, PERIOD_MS[state] // 42))
    if count < 2:
        return animation
    # Decode as premultiplied alpha, then unpremultiply before transforming.
    source = Image.frombytes('RGBa', (width, height), animation.frames[0].bgra, 'raw', 'BGRa').convert('RGBA')
    duration = max(42, round(PERIOD_MS[state] / count))
    frames = []
    try:
        for index in range(count):
            x, y, sx, sy, angle = pose(state, index / count)
            radians = math.radians(angle)
            cosine, sine = math.cos(radians), math.sin(radians)
            # Padding accommodates the motion without clipping the original.
            sx, sy = .91 * sx, .91 * sy
            a, b = cosine / sx, sine / sx
            d, e = -sine / sy, cosine / sy
            cx, cy = width / 2, height / 2
            tx, ty = cx + x * width, cy + y * height
            affine = (a, b, cx - a * tx - b * ty, d, e, cy - d * tx - e * ty)
            with source.transform((width, height), Image.Transform.AFFINE, affine,
                                  resample=Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0)) as image:
                with image.convert('RGBa') as premultiplied:
                    raw = premultiplied.tobytes('raw', 'BGRa')
                frames.append(type(animation.frames[0])(raw, duration))
        return type(animation)(width, height, tuple(frames))
    finally:
        source.close()
