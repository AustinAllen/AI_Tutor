"""Generate the academyEX Copilot logo lockup and favicon from the official mark.

- Reads academyex-logo.svg (the official academyEX wordmark, viewBox 0 0 153 32,
  drawn with fill="currentColor" so it recolours via the `color` property).
- Produces academyex-copilot-logo.svg: the academyEX mark in near-black next to a
  "Copilot" wordmark in academyEX brand orange, separated by a gold divider.
- Produces favicon.png: a small brand badge (orange field, white "C") for the tab.
"""
import re
from PIL import Image, ImageDraw, ImageFont

ORANGE = "#ff6100"
GOLD = "#e2b104"
INK = "#111111"

# --- 1. Extract the inner paths of the official academyEX wordmark -------------
src = open("academyex-logo.svg", encoding="utf-8").read()
inner = src[src.index(">", src.index("<svg")) + 1 : src.rindex("</svg>")]
inner = re.sub(r"<title>.*?</title>", "", inner, flags=re.S).strip()

# The wordmark occupies x:0..153 in a 32-high canvas. Lay the product wordmark to
# its right, after a gold divider.
LOGO_W = 153
DIV_X = 165
TEXT_X = 178
TOTAL_W = 300
HEIGHT = 32

def lockup(mark_color):
    """Build the combined lockup with the academyEX mark in `mark_color`."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{TOTAL_W}" height="{HEIGHT}" viewBox="0 0 {TOTAL_W} {HEIGHT}" fill="none" role="img" aria-label="academyEX Copilot">
  <title>academyEX Copilot</title>
  <!-- Official academyEX wordmark (currentColor -> mark colour) -->
  <g color="{mark_color}">
    {inner}
  </g>
  <!-- Gold divider -->
  <rect x="{DIV_X}" y="5" width="2" height="22" rx="1" fill="{GOLD}"/>
  <!-- Product wordmark -->
  <text x="{TEXT_X}" y="23" font-family="'EduFavorit','Segoe UI',Helvetica,Arial,sans-serif" font-size="22" font-weight="600" letter-spacing="-0.2" fill="{ORANGE}">Copilot</text>
</svg>
"""

# Light variant (ink mark) for white/light backgrounds — used by the app.
open("academyex-copilot-logo.svg", "w", encoding="utf-8").write(lockup(INK))
# Dark variant (white mark) for dark backgrounds — e.g. GitHub dark-mode README.
open("academyex-copilot-logo-dark.svg", "w", encoding="utf-8").write(lockup("#ffffff"))
print("wrote academyex-copilot-logo.svg and academyex-copilot-logo-dark.svg")

# --- 2. Favicon badge: orange rounded square with a white "C" ------------------
S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=56, fill=ORANGE)


def load_font(size):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


font = load_font(170)
text = "C"
box = d.textbbox((0, 0), text, font=font)
tw, th = box[2] - box[0], box[3] - box[1]
d.text(((S - tw) / 2 - box[0], (S - th) / 2 - box[1]), text, font=font, fill="#ffffff")
img.save("favicon.png")
print("wrote favicon.png", img.size)
