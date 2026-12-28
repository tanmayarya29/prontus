"""Makes the short film and the link previews out of the pictures tests/shots.py took: python site/pictures.py (needs Pillow and the
font Inter). It crops, scales and lays out; it never draws a part of the app.

It uses up docs/shots/frames, so run it once after the workflow has taken new pictures."""

import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SHOTS = Path(__file__).resolve().parent.parent / "docs" / "shots"
FONTS = Path(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/fonts/opentype/inter")
CLOTH, INK, SOFT = (220, 236, 234), (20, 32, 31), (62, 80, 78)
FILM = (960, 640)


def palette(image: Image.Image) -> Image.Image:
    """256 colors, with room kept for the few strong ones: they cover so little that they would come out grey otherwise."""
    colors = image.getcolors(image.width * image.height)
    strong = [c for _, c in colors if max(c) - min(c) > 60]
    out = image.quantize(192, method=Image.Quantize.MEDIANCUT).getpalette()[:192 * 3]
    if strong:
        patch = Image.new("RGB", (len(strong), 1))
        patch.putdata(strong)
        out += patch.quantize(64, method=Image.Quantize.MEDIANCUT).getpalette()[:64 * 3]
    holder = Image.new("P", (1, 1))
    holder.putpalette(out)
    return holder


def small(image: Image.Image) -> Image.Image:
    image = image.convert("RGB")
    return image.quantize(palette=palette(image), dither=Image.Dither.NONE)


def film() -> None:
    """The window, then three scenes. A name is a frame, the number how long it stays, in milliseconds."""
    scenes = [("voice-00", 500), *((f"voice-{n:02d}", 260) for n in (1, 2, 3)), ("voice-04", 700), ("voice-10", 60), ("voice-14", 1900),
              *((f"plan-{n:02d}", 60) for n in range(3, 30, 3)), ("plan-30", 500), ("plan-40", 700), ("plan-41", 700), ("plan-42", 700), ("plan-43", 500),
              ("plan-50", 2400), *((f"ask-{n:02d}", 70) for n in range(3, 15, 3)), ("ask-15", 500), ("ask-50", 2600)]
    pictures = [Image.open(SHOTS / "frames" / f"{name}.png").convert("RGB").resize(FILM, Image.LANCZOS) for name, _ in scenes]
    window = Image.open(SHOTS / "window-home.png").convert("RGB")
    last = Image.new("RGB", FILM, window.getpixel((4, 4)))
    window = window.resize((round(window.width * FILM[1] / window.height), FILM[1]), Image.LANCZOS)
    last.paste(window, ((FILM[0] - window.width) // 2, 0))
    pictures.insert(0, last)  # first, because it is all that shows where a film does not play
    # One palette for the whole film, so that nothing flickers between scenes.
    strip = Image.new("RGB", (FILM[0], FILM[1] * 4))
    for n, at in enumerate((0, 6, 22, len(pictures) - 1)):
        strip.paste(pictures[at], (0, n * FILM[1]))
    shared = palette(strip)
    frames = [p.quantize(palette=shared, dither=Image.Dither.NONE) for p in pictures]
    frames[0].save(SHOTS / "demo.gif", save_all=True, append_images=frames[1:], duration=[2200] + [t for _, t in scenes], loop=0, optimize=True)


def preview(name: str, wide: int, high: int) -> None:
    """The logo and the promise on the left, the real window on the right, running out of the picture."""
    out = Image.new("RGB", (wide, high), CLOTH)
    window = Image.open(SHOTS / "window-home.png").convert("RGB")
    out.paste(window.getpixel((4, 4)), (0, 0, wide, high))
    window = window.resize((round(window.width * 0.56), round(window.height * 0.56)), Image.LANCZOS)
    out.paste(window, (wide - 670, (high - 470) // 2 - 22))
    ink = ImageDraw.Draw(out)
    font = {k: ImageFont.truetype(str(FONTS / f), size) for k, (f, size) in {
        "name": ("InterDisplay-SemiBold.otf", 34), "big": ("InterDisplay-SemiBold.otf", 62), "text": ("Inter-Regular.otf", 24)}.items()}
    logo = Image.open(SHOTS.parent / "icon.png").convert("RGBA").resize((60, 60), Image.LANCZOS)
    top = high // 2 - 190
    out.paste(logo, (72, top), logo)
    ink.text((148, top + 30), "Prontus", INK, font["name"], anchor="lm")
    ink.multiline_text((70, top + 96), "Say it, and your\nMac does it.", INK, font["big"], spacing=14)
    ink.multiline_text((72, top + 276), "Open source voice control for Mac.\nOffline first. English, Hindi, Hinglish.", SOFT, font["text"], spacing=12)
    small(out).save(SHOTS / name, optimize=True)


def main() -> None:
    film()
    shutil.rmtree(SHOTS / "frames")
    preview("social-github.png", 1280, 640)
    preview("social.png", 1200, 630)
    for path in SHOTS.glob("*.png"):
        image = Image.open(path)
        if image.mode != "P":
            small(image.resize((1600, round(image.height * 1600 / image.width)), Image.LANCZOS) if image.width > 1600 else image).save(path, optimize=True)


if __name__ == "__main__":
    main()
