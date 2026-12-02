"""Uygulama ve eklenti simgelerini üretir (icon.ico, icon.png, extension/icons/*.png).

Kullanım:  python tools/make_icons.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from hizliindir.main_window import app_icon  # noqa: E402
from PIL import Image  # noqa: E402

icon = app_icon()
os.makedirs(os.path.join(ROOT, "extension", "icons"), exist_ok=True)
for s in (16, 32, 48, 128):
    icon.pixmap(s, s).save(os.path.join(ROOT, "extension", "icons", f"icon{s}.png"))
big = os.path.join(ROOT, "icon.png")
icon.pixmap(256, 256).save(big)
Image.open(big).save(os.path.join(ROOT, "icon.ico"),
                     sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("Simgeler oluşturuldu.")
