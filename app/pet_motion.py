"""Expressive cached UI transforms for still stickers. Artwork is preserved.

Build bounded premultiplied frames on the asset worker once per state/size.
The window message loop only copies cached bytes; hidden/reduced-motion timers
remain controlled by NativePet. Original animated assets keep their animation.
"""
import math


PERIOD_MS = {'idle': 4400, 'running': 920, 'thinking': 1900,
             'needs_attention': 1500, 'done': 1650, 'failed': 1600,
             'running-left': 920, 'running-right': 920}


def _ease(value):
    value = max(0, min(1, value))
    return value * value * (3 - 2 * value)


def turn_scale(degrees):
    """Narrow toward the edge, flip at 75 degrees, then expand the reverse."""
    angle = degrees % 360
    facing = -1 if 75 <= angle <= 285 else 1
    return facing * max(.16, abs(math.cos(math.radians(angle))))


def _jump(phase):
    """Anticipation, airborne arc, squash on landing, and spring recovery."""
    if phase < .15:
        squash = math.sin(math.pi * phase / .15)
        return .045 * squash, 1 + .12 * squash, 1 - .13 * squash
    if phase < .72:
        flight = (phase - .15) / .57
        return -.13 * math.sin(math.pi * flight), 1 - .055 * math.sin(math.pi * flight), 1 + .08 * math.sin(math.pi * flight)
    landing = math.sin(math.pi * (phase - .72) / .28) * (1 - (phase - .72) / .28)
    return .035 * landing, 1 + .12 * landing, 1 - .12 * landing


def pose(state, phase):
    """Return (horizontal offset, vertical offset, x/y scale, rotation degrees)."""
    wave = math.sin(math.tau * phase)
    breath = (1 - math.cos(math.tau * phase)) / 2
    if state in {'running', 'running-left', 'running-right'}:
        stride = phase * 2 % 1
        hop = math.sin(math.pi * stride)
        facing = -1 if state == 'running-left' else 1
        return .055 * wave, -.085 * hop, facing * (1 - .045 * hop), 1 + .065 * hop, 7 * wave
    if state == 'thinking':
        # Look over one shoulder, come back, then tilt the other way.
        yaw = 160 * math.sin(math.pi * min(1, phase / .8)) ** 2 if phase < .8 else 0
        return .018 * wave, -.018 * breath, turn_scale(yaw), 1 + .025 * breath, 7 * wave
    if state == 'needs_attention':
        local = phase * 2 % 1
        y, sx, sy = _jump(local)
        envelope = math.sin(math.pi * phase)
        return .028 * wave, .72 * y, sx, sy, 11 * wave * envelope
    if state == 'done':
        y, sx, sy = _jump(phase)
        yaw = 360 * _ease((phase - .2) / .5)
        return .025 * wave, y, sx * turn_scale(yaw), sy, 12 * wave * breath
    if state == 'failed':
        shake = math.sin(math.tau * phase * 3) * math.sin(math.pi * phase)
        return .028 * shake, .025 * breath, 1 + .035 * breath, 1 - .08 * breath, -8 * breath + 4 * shake
    # Idle is a resting posture, not another performance loop. Keep the bottom
    # edge anchored while the artwork breathes; no yaw, hopping or lateral sway.
    return 0, -.003 * breath, 1, 1 + .006 * breath, 0


def animate_still(animation, state, byte_budget):
    if len(animation.frames) != 1 or state not in PERIOD_MS:
        return animation
    from PIL import Image
    width, height = animation.width, animation.height
    count = min(32, byte_budget // (width * height * 4))
    count = min(count, max(2, PERIOD_MS[state] // 42))
    if count < 2:
        return animation
    # Decode as premultiplied alpha, then unpremultiply before transforming.
    source = Image.frombytes('RGBa', (width, height), animation.frames[0].bgra, 'raw', 'BGRa').convert('RGBA')
    duration = max(42, round(PERIOD_MS[state] / count))
    frames = []
    try:
        for index in range(count):
            # Endpoints are the neutral pose; reduced motion holds frame zero.
            x, y, sx, sy, angle = pose(state, index / (count - 1))
            radians = math.radians(angle)
            cosine, sine = math.cos(radians), math.sin(radians)
            # Padding accommodates the motion without clipping the original.
            sx, sy = .78 * sx, .78 * sy
            extent_x = (abs(sx * cosine) + abs(sy * sine)) / 2
            extent_y = (abs(sx * sine) + abs(sy * cosine)) / 2
            fit = min(1, (.48 - abs(x)) / extent_x, (.48 - abs(.04 + y)) / extent_y)
            sx, sy = sx * fit, sy * fit
            a, b = cosine / sx, sine / sx
            d, e = -sine / sy, cosine / sy
            cx, cy = width / 2, height / 2
            tx, ty = cx + x * width, cy + (.04 + y) * height
            affine = (a, b, cx - a * tx - b * ty, d, e, cy - d * tx - e * ty)
            with source.transform((width, height), Image.Transform.AFFINE, affine,
                                  resample=Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0)) as image:
                with image.convert('RGBa') as premultiplied:
                    raw = premultiplied.tobytes('raw', 'BGRa')
                hold = duration
                if index in {0, count - 1}:
                    hold += {'idle': 2400, 'thinking': 1000, 'needs_attention': 1600,
                             'done': 450, 'failed': 1300}.get(state, 0)
                frames.append(type(animation.frames[0])(raw, hold))
        return type(animation)(width, height, tuple(frames))
    finally:
        source.close()
