"""Join the twelve mechanism pages into one PDF for the host's marks.
Run: python -I join12.py  (from this folder)"""
from pathlib import Path
from PIL import Image

here = Path(__file__).resolve().parent
pages = [here.parent / "how-examples" / "eng-sheet" / "page-1.png"]
pages += sorted(here.glob("[0-9][0-9]-*/page-1.png"))
imgs = [Image.open(p).convert("RGB") for p in pages]
out = here / "twelve-mechanism-pages.pdf"
# US letter landscape: 11 x 8.5 in; the PNGs are drawn at that ratio.
imgs[0].save(out, save_all=True, append_images=imgs[1:], resolution=170)
for p in pages:
    print(p.parent.name)
print(out, len(imgs))
