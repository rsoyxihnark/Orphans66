"""Generate Orphans66's tiny flat illustrations (deterministic, Pillow only).

Run: python -B tools/make_assets.py
Outputs: assets/logo.png, assets/logo-56.png, assets/empty.png, assets/orphans66.ico,
assets/arrow-up.png, assets/arrow-down.png
"""

from __future__ import annotations

import math
import os
import sys

sys.dont_write_bytecode = True

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")

CREAM = (255, 247, 238, 255)
CORAL = (226, 109, 79, 255)
CORAL_DARK = (201, 86, 58, 255)
CORAL_SOFT = (247, 205, 188, 255)
INK = (47, 42, 38, 255)
PEACH = (250, 232, 220, 255)
HONEY = (244, 205, 138, 255)
WHITE = (255, 255, 255, 255)
MUTED = (139, 126, 114, 255)


def heart_points(cx: float, cy: float, size: float, steps: int = 120) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    scale = size / 32.0
    for i in range(steps):
        t = 2 * math.pi * i / steps
        x = 16 * (math.sin(t) ** 3)
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * scale, cy - y * scale))
    return pts


def heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill) -> None:
    # Shift down slightly so the optic centre of the heart sits on (cx, cy).
    pts = heart_points(cx, cy + size * 0.07, size)
    draw.polygon(pts, fill=fill)


def sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    pts = []
    for i in range(8):
        ang = -math.pi / 2 + i * math.pi / 4
        rad = r if i % 2 == 0 else r * 0.28
        pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    draw.polygon(pts, fill=fill)


def render_logo(size: int) -> Image.Image:
    """Coral squircle, cream house, coral heart. Drawn huge, then downsampled."""

    s = 1024
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 36
    d.rounded_rectangle((m, m, s - m, s - m), radius=250, fill=CORAL)

    # soft highlight arc top-left
    d.ellipse((120, 40, 560, 320), fill=(236, 129, 101, 255))

    # chimney
    d.rounded_rectangle((626, 246, 718, 428), radius=20, fill=CORAL_DARK)
    # roof
    d.polygon([(176, 496), (512, 208), (848, 496)], fill=CREAM)
    d.rounded_rectangle((176, 466, 848, 510), radius=22, fill=CREAM)
    # body
    d.rounded_rectangle((268, 486, 756, 810), radius=46, fill=CREAM)
    # heart
    heart(d, 512, 648, 230, CORAL)
    # tiny window dots
    d.ellipse((620, 552, 660, 592), fill=(246, 205, 150, 255))

    return img.resize((size, size), Image.LANCZOS)


def render_empty(w: int = 300, h: int = 186) -> Image.Image:
    """A sleepy little orphanage house waiting for residents."""

    s = 4
    base_w, base_h = 420, 260
    img = Image.new("RGBA", (base_w * s, base_h * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def S(v: float) -> float:
        return v * s

    # ground blob
    d.ellipse((S(42), S(198), S(378), S(250)), fill=(246, 234, 221, 255))
    d.ellipse((S(84), S(208), S(336), S(240)), fill=(242, 224, 207, 255))

    # chimney (behind roof)
    d.rounded_rectangle((S(268), S(60), S(296), S(126)), radius=S(7), fill=CORAL_DARK)
    # roof
    d.polygon([(S(78), S(134)), (S(210), S(38)), (S(342), S(134))], fill=CORAL)
    d.rounded_rectangle((S(78), S(122), S(342), S(142)), radius=S(10), fill=CORAL)
    # body
    d.rounded_rectangle((S(102), S(128), S(318), S(222)), radius=S(14), fill=WHITE)
    d.rounded_rectangle((S(109), S(135), S(311), S(215)), radius=S(10), fill=(253, 243, 234, 255))

    # windows
    for wx in (138, 262):
        d.ellipse((S(wx - 13), S(156), S(wx + 13), S(182)), fill=(250, 222, 171, 255))
        d.line([(S(wx), S(156)), (S(wx), S(182))], fill=(253, 243, 234, 255), width=S(3))
        d.line([(S(wx - 13), S(169)), (S(wx + 13), S(169))], fill=(253, 243, 234, 255), width=S(3))

    # heart above door
    heart(d, S(210), S(164), S(26), CORAL)

    # door
    d.rounded_rectangle((S(190), S(186), S(230), S(222)), radius=S(6), fill=(240, 212, 188, 255))
    d.ellipse((S(220), S(202), S(226), S(208)), fill=(160, 126, 104, 255))

    # sparkles
    sparkle(d, S(352), S(62), S(13), HONEY)
    sparkle(d, S(66), S(84), S(9), CORAL_SOFT)
    sparkle(d, S(372), S(146), S(7), CORAL_SOFT)
    sparkle(d, S(44), S(160), S(6), HONEY)

    # tiny floating "z z z" to the right of the roof
    def zed(x: float, y: float, size: float, col) -> None:
        pts = [
            (S(x), S(y)), (S(x + size), S(y)),
            (S(x), S(y + size)), (S(x + size), S(y + size)),
        ]
        d.line(pts, fill=col, width=max(2, int(S(3.2))), joint="curve")

    zed(318, 44, 13, (190, 170, 154, 255))
    zed(342, 26, 16, (176, 154, 137, 255))

    return img.resize((w, h), Image.LANCZOS)


def render_arrow(direction: str, width: int = 13, height: int = 10, gap: int = 4) -> Image.Image:
    """Solid sort-indicator triangle, with a transparent gap on its left."""

    s = 8
    img = Image.new("RGBA", ((width + gap) * s, height * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    gx = gap * s
    ww = width * s
    if direction == "down":
        pts = [(gx, 0), (gx + ww, 0), (gx + ww / 2, height * s)]
    else:
        pts = [(gx + ww / 2, 0), (gx + ww, height * s), (gx, height * s)]
    d.polygon(pts, fill=MUTED)
    return img.resize((width + gap, height), Image.LANCZOS)


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    logo_256 = render_logo(256)
    logo_256.save(os.path.join(ASSETS, "logo.png"))
    render_logo(56).save(os.path.join(ASSETS, "logo-56.png"))
    render_empty().save(os.path.join(ASSETS, "empty.png"))
    render_arrow("up").save(os.path.join(ASSETS, "arrow-up.png"))
    render_arrow("down").save(os.path.join(ASSETS, "arrow-down.png"))
    ico_sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    logo_256.save(
        os.path.join(ASSETS, "orphans66.ico"),
        format="ICO",
        sizes=[(s, s) for s in ico_sizes],
    )
    print("assets written to", ASSETS)


if __name__ == "__main__":
    main()
