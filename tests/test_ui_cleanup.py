"""見た目の整理（v1.0.3）の検証。

- チャット・メモ・日記の入力欄に案内文（プレースホルダー）を出さない
- アプリのアイコンは巣箱から作ったもので、.ico に全サイズが入っている
"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = tempfile.mkdtemp()
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import importlib
import alice_solo.config as C; importlib.reload(C)

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  OK   {label} {extra}")
    else:    fail += 1; print(f"  FAIL {label} {extra}")

print("== 入力欄の案内文 ==")
from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from alice_solo.db.local_store import LocalStore
from alice_solo.ui.chat_window import ChatWindow
from alice_solo.ui.notes_window import NotesWindow
from alice_solo.ui.diary_window import DiaryWindow

db = LocalStore(Path(tempfile.mkdtemp()) / "t.db")
chat = ChatWindow("テスト")
check("チャットの入力欄", chat.input.placeholderText() == "", chat.input.placeholderText())
notes = NotesWindow(db)
check("メモのタイトル", notes.title.placeholderText() == "", notes.title.placeholderText())
check("メモの内容", notes.body.placeholderText() == "", notes.body.placeholderText())
diary = DiaryWindow(db)
check("日記", diary.editor.placeholderText() == "", diary.editor.placeholderText())

print("== アプリのアイコン ==")
# Pillow は必須の依存に入っていないので、確認は Qt だけで行う
from PySide6.QtGui import QImage, QImageReader
src_text = (_ROOT / "tools" / "make_icon.py").read_text(encoding="utf-8")
check("元の画像は巣箱", '"shima-enaga"' in src_text and '"mailbox_empty.png"' in src_text)
check("元の画像がある",
      (C.BUNDLED_CHARACTERS_DIR / "shima-enaga" / "sprites" / "mailbox_empty.png").exists())
ico_path = C.ASSETS_DIR / "ui" / "app_icon.ico"
reader = QImageReader(str(ico_path))
sizes = []
for i in range(reader.imageCount()):
    reader.jumpToImage(i)
    img = reader.read()
    sizes.append(img.width())
check(".ico に全サイズ", sorted(sizes) == [16, 24, 32, 48, 64, 128, 256], sizes)
png = QImage(str(C.ASSETS_DIR / "ui" / "app_icon.png"))
check("png は 256px 正方形", png.width() == 256 and png.height() == 256)
check("背景は透過", png.pixelColor(0, 0).alpha() == 0)
# 巣箱の木の色（茶系）が多いこと。旧アイコン（こゆきの顔）との取り違え防止
opaque = brown = 0
for y in range(0, 256, 4):
    for x in range(0, 256, 4):
        c = png.pixelColor(x, y)
        if c.alpha() > 200:
            opaque += 1
            if c.red() > c.green() > c.blue() and c.red() - c.blue() > 60:
                brown += 1
check("茶系の巣箱", opaque and brown > opaque * 0.4, f"{brown}/{opaque}")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
