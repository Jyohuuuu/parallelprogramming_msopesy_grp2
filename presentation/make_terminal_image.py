"""Render a fault-test log (fault_test_log.txt) as a terminal-style image for slide 11.

Usage:
    python make_terminal_image.py <fault_test_log.txt> [output.png]

The log text is drawn as-is (no lines added or edited); fault and recovery
lines are coloured so they stand out on the slide.
"""

import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1444, 1020
MONO = "C:/Windows/Fonts/consola.ttf"
MONO_B = "C:/Windows/Fonts/consolab.ttf"
BG = (12, 12, 12)
FG = (204, 204, 204)
TITLE_BG = (31, 36, 214)
COLOURS = [  # first match wins
    ("FAULT DETECTED", (255, 95, 95), True),
    ("WORKER TIMEOUT", (255, 95, 95), True),
    (">>>", (255, 200, 60), True),
    ("Reassigned", (255, 200, 60), True),
    ("PASS", (90, 230, 120), True),
    ("All tasks done", (90, 230, 120), True),
    ("Images per worker node", (120, 200, 255), True),
    ("STARTING", (120, 200, 255), False),
]


def style(line):
    for key, colour, bold in COLOURS:
        if key in line:
            return colour, bold
    return FG, False


def main():
    log = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent / "fault_run.png"
    lines = [l.rstrip() for l in log.read_text(encoding="utf-8").splitlines() if l.strip()]

    title_h = 64
    pad = 26
    size = 30
    while True:
        font = ImageFont.truetype(MONO, size)
        bold = ImageFont.truetype(MONO_B, size)
        step = round(size * 1.32)
        widest = max(font.getlength("$ python3 run_fault_test.py"),
                     *(bold.getlength(l) for l in lines))
        if widest <= W - 2 * pad and title_h + pad + step * (len(lines) + 1) <= H - pad:
            break
        size -= 1

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, title_h], fill=TITLE_BG)
    d.text((pad, title_h // 2), "root@master: ~/msopesy", font=ImageFont.truetype(MONO_B, 30),
           fill="white", anchor="lm")
    y = title_h + pad
    d.text((pad, y), "$ python3 run_fault_test.py", font=bold, fill=(90, 230, 120))
    y += step
    for line in lines:
        colour, is_bold = style(line)
        d.text((pad, y), line, font=bold if is_bold else font, fill=colour)
        y += step
    img.save(out)
    print("wrote", out, f"(font {size}px, {len(lines)} lines)")


if __name__ == "__main__":
    main()
