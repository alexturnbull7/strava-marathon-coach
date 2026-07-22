"""Generate the app icon for the Strava API registration.

Renders at 4x then downsamples for smooth anti-aliased edges.
    ./.venv/bin/python assets/make_icon.py
Outputs assets/app-icon-512.png (and -124.png).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent
S = 512            # final size
SS = 4             # supersample factor
W = S * SS         # working size

# Palette — energetic amber -> coral (running/sunrise, distinct from Strava).
TOP = (255, 160, 44)
BOT = (255, 74, 94)
WHITE = (255, 255, 255)


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def gradient(size, top, bot):
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        c = lerp(top, bot, y / (size - 1))
        for x in range(size):
            px[x, y] = c
    return g


def thick_segment(draw, p1, p2, width, fill):
    """A line with round caps (faked via end circles)."""
    draw.line([p1, p2], fill=fill, width=width)
    r = width / 2
    for (x, y) in (p1, p2):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)


def draw_runner(draw, k):
    """Dynamic running figure in WHITE. k scales the 1000-unit design to W."""
    def P(x, y):
        return (x * k, y * k)

    limb = int(58 * k)
    arm = int(46 * k)

    # Head
    hx, hy, hr = 585, 250, 78
    draw.ellipse([P(hx - hr / 1, hy - hr / 1)[0], P(hx, hy)[1] - hr * k,
                  P(hx, hy)[0] + hr * k, P(hx, hy)[1] + hr * k], fill=WHITE)

    # Torso
    shoulder = P(560, 360)
    hip = P(470, 560)
    thick_segment(draw, shoulder, hip, limb, WHITE)

    # Front leg (forward, driving up)
    knee_f = P(600, 585)
    ankle_f = P(690, 545)
    thick_segment(draw, hip, knee_f, limb, WHITE)
    thick_segment(draw, knee_f, ankle_f, limb, WHITE)

    # Back leg (kicked back, bent)
    knee_b = P(410, 690)
    ankle_b = P(300, 700)
    thick_segment(draw, hip, knee_b, limb, WHITE)
    thick_segment(draw, knee_b, ankle_b, limb, WHITE)

    # Front arm (bent forward)
    elbow_f = P(650, 415)
    hand_f = P(645, 320)
    thick_segment(draw, shoulder, elbow_f, arm, WHITE)
    thick_segment(draw, elbow_f, hand_f, arm, WHITE)

    # Back arm (bent back)
    elbow_b = P(455, 430)
    hand_b = P(380, 505)
    thick_segment(draw, shoulder, elbow_b, arm, WHITE)
    thick_segment(draw, elbow_b, hand_b, arm, WHITE)

    # Motion streaks
    streak_w = int(26 * k)
    for i, (y, x0, x1) in enumerate([(360, 120, 300), (440, 90, 340),
                                     (525, 140, 320)]):
        thick_segment(draw, P(x0, y), P(x1, y), streak_w, WHITE)


def main():
    base = gradient(W, TOP, BOT)
    draw = ImageDraw.Draw(base)
    k = W / 1000
    draw_runner(draw, k)

    # "SUB 3" wordmark along the bottom.
    font = ImageFont.truetype(
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf", int(96 * k))
    text = "SUB 3"
    tb = draw.textbbox((0, 0), text, font=font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    draw.text(((W - tw) / 2 - tb[0], int(830 * k) - tb[1]),
              text, font=font, fill=WHITE)

    # Round the corners.
    mask = rounded_mask(W, int(W * 0.22))
    icon = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    icon.paste(base, (0, 0), mask)

    out512 = icon.resize((S, S), Image.LANCZOS)
    out512.save(ASSETS / "app-icon-512.png")
    out512.resize((124, 124), Image.LANCZOS).save(ASSETS / "app-icon-124.png")
    print("wrote", ASSETS / "app-icon-512.png", "and app-icon-124.png")


if __name__ == "__main__":
    main()
