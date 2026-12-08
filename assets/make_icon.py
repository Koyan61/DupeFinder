"""Draws the Dupe Finder icon: icon-master.png, icon.png and icon.ico.

Two identical photo cards on a blue tile; the copy behind is coral.
Needs Pillow. Run:  python assets/make_icon.py
"""

import os

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
MASTER = 3840
SIZE = MASTER * 2          # drawn at double size, then reduced, for smooth edges
K = SIZE / 1024            # all measurements below are on a 1024 grid

TILE_TOP, TILE_BOTTOM = (92, 112, 240), (44, 54, 160)
CARD = 440


def u(value):
    return int(round(value * K))


def gradient(top, bottom):
    ramp = Image.linear_gradient("L").resize((SIZE, SIZE))
    return Image.composite(Image.new("RGB", (SIZE, SIZE), bottom), Image.new("RGB", (SIZE, SIZE), top), ramp)


def hill(draw, points, colour):
    points = [(u(x), u(y)) for x, y in points]
    draw.polygon(points, fill=colour)
    draw.line(points + points[:2], fill=colour, width=u(34), joint="curve")


def card(body, sky, sun, far, near):
    side = u(CARD)
    layer = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle([0, 0, side - 1, side - 1], radius=u(76), fill=body)

    picture = Image.new("RGBA", (side, side), sky)
    draw = ImageDraw.Draw(picture)
    draw.ellipse([u(266), u(96), u(354), u(184)], fill=sun)
    hill(draw, [(10, 430), (150, 222), (290, 430)], far)
    hill(draw, [(170, 430), (296, 276), (430, 430)], near)
    window = Image.new("L", (side, side), 0)
    ImageDraw.Draw(window).rounded_rectangle([u(44), u(44), side - u(44), side - u(44)], radius=u(42), fill=255)
    layer.paste(picture, (0, 0), window)
    return layer


def place(canvas, layer, centre, shadow=0.0):
    x = u(centre[0]) - layer.width // 2
    y = u(centre[1]) - layer.height // 2
    if shadow:
        small = layer.getchannel("A").resize((layer.width // 8, layer.height // 8))
        pad = u(80) // 8
        soft = Image.new("L", (small.width + 2 * pad, small.height + 2 * pad), 0)
        soft.paste(small, (pad, pad))
        soft = soft.filter(ImageFilter.GaussianBlur(u(26) / 8)).resize((layer.width + u(160), layer.height + u(160)))
        dark = Image.new("RGBA", soft.size, (16, 20, 70, 0))
        dark.putalpha(soft.point(lambda v: int(v * shadow)))
        canvas.alpha_composite(dark, (x - u(80), y - u(80) + u(18)))
    canvas.alpha_composite(layer, (x, y))


def main():
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tile = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(tile).rounded_rectangle([u(40), u(40), u(984), u(984)], radius=u(216), fill=255)
    canvas.paste(gradient(TILE_TOP, TILE_BOTTOM), (0, 0), tile)

    copy = card(body=(255, 124, 102), sky=(236, 94, 76), sun=(255, 176, 160), far=(255, 150, 132), near=(255, 196, 184))
    copy = copy.rotate(10, resample=Image.BICUBIC, expand=True)
    place(canvas, copy, (404, 408), shadow=0.30)

    original = card(body=(255, 255, 255), sky=(222, 232, 255), sun=(255, 196, 77), far=(120, 140, 245), near=(58, 72, 190))
    place(canvas, original, (606, 604), shadow=0.45)

    master = canvas.resize((MASTER, MASTER), Image.LANCZOS)
    master.save(os.path.join(HERE, "icon-master.png"), optimize=True)
    master.resize((512, 512), Image.LANCZOS).save(os.path.join(HERE, "icon.png"), optimize=True)
    master.save(os.path.join(HERE, "icon.ico"),
                sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    main()
