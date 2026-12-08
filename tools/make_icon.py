"""Иконка приложения из логотипа (tools/logo-icon.png — logo.png в фиолетовых тонах)."""
import sys
from pathlib import Path

from PIL import Image

src = Path(__file__).with_name("logo-icon.png")
out = Path(sys.argv[1] if len(sys.argv) > 1 else "kami.ico")
img = Image.open(src).convert("RGBA")
img.resize((256, 256), Image.LANCZOS).save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                                                       (128, 128), (256, 256)])
print(out)
