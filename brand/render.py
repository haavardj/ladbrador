"""Render the brand SVGs to the PNG sizes Home Assistant uses, and copy
the icon and logos into the integration's own brand/ folder, where Home
Assistant 2026.3 and newer picks them up.

Needs Google Chrome and Pillow. Run from this folder:  python render.py
Icon: square, 256 and 512 px. Logos: trimmed, 128 and 256 px high.
Badge (README image): 256 and 512 px. Transparent background throughout.
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE / "png"
INTEGRATION_BRAND = HERE.parent / "custom_components" / "ladbrador" / "brand"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
SCALE = 4


def rasterise(svg: Path, width: int, height: int) -> Image.Image:
    """Render svg at SCALE x its size with a transparent background."""
    w, h = width * SCALE, height * SCALE
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        shot = Path(tmp) / "shot.png"
        page.write_text(
            "<!doctype html><html><body style='margin:0;background:transparent'>"
            f"<img src='{svg.as_uri()}' width='{w}' height='{h}' style='display:block'>"
            "</body></html>",
            encoding="utf-8",
        )
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
             "--default-background-color=00000000", f"--window-size={w},{h}",
             f"--screenshot={shot}", page.as_uri()],
            check=True, capture_output=True,
        )
        return Image.open(shot).convert("RGBA").copy()


def save_height(img: Image.Image, height: int, name: str) -> None:
    width = round(img.width * height / img.height)
    img.resize((width, height), Image.LANCZOS).save(OUT / name, optimize=True)
    print(f"{name}: {width}x{height}")


OUT.mkdir(exist_ok=True)
for stem in ("icon", "badge"):
    img = rasterise(HERE / f"{stem}.svg", 256, 256)
    save_height(img, 256, f"{stem}.png")
    save_height(img, 512, f"{stem}@2x.png")
for stem in ("logo", "dark_logo"):
    img = rasterise(HERE / f"{stem}.svg", 1000, 256)
    img = img.crop(img.getbbox())  # trim transparent margins
    save_height(img, 128, f"{stem}.png")
    save_height(img, 256, f"{stem}@2x.png")

# The integration ships the icon and logos itself. The icon works on dark
# backgrounds as it is, so there is no dark_icon.
INTEGRATION_BRAND.mkdir(exist_ok=True)
for stem in ("icon", "logo", "dark_logo"):
    for name in (f"{stem}.png", f"{stem}@2x.png"):
        shutil.copyfile(OUT / name, INTEGRATION_BRAND / name)
print(f"copied icon and logos to {INTEGRATION_BRAND.relative_to(HERE.parent)}")
