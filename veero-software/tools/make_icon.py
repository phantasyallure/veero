"""Regenerates assets/veero.ico from assets/veero-mark.png (the Veero V-eye logo).   python tools/make_icon.py"""
from pathlib import Path
from PIL import Image

assets = Path(__file__).resolve().parent.parent / "assets"
img = Image.open(assets / "veero-mark.png").convert("RGBA")
out = assets / "veero.ico"
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", out)
