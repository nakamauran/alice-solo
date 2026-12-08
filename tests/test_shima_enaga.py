"""シマエナガのパック（v1.0.3 追加）の検証。

- 台詞のキー構成が koyuki と同じで、件数が下回らない
- validate() がクリーン、差し込み変数は既知のものだけ、一人称の直書きなし
- 立ち絵は全差分で同じキャンバス、display_scale / pixel_art が効く
- 郵便受けはパック内の巣箱を使う
"""
import os, sys, re, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = tempfile.mkdtemp()
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import importlib
import yaml
import alice_solo.config as C; importlib.reload(C)

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  OK   {label} {extra}")
    else:    fail += 1; print(f"  FAIL {label} {extra}")

PACK = C.BUNDLED_CHARACTERS_DIR / "shima-enaga"
KOYUKI = C.BUNDLED_CHARACTERS_DIR / "koyuki"


def flat(node, path=""):
    if isinstance(node, list):
        return {path: node}
    out = {}
    for k, v in (node or {}).items():
        out.update(flat(v, f"{path}.{k}" if path else k))
    return out


print("== パックの形 ==")
check("layout.yaml がある", (PACK / "sprites" / "layout.yaml").exists())
check("character.yaml がある", (PACK / "character.yaml").exists())
ch = yaml.safe_load((PACK / "character.yaml").read_text(encoding="utf-8"))
check("表示名", ch.get("display_name") == "シマエナガ", ch.get("display_name"))
check("冬と雪が好き", ch["likes_base"]["weather.snow"] > 0
      and ch["likes_base"]["season.winter"] > 0
      and ch["likes_base"]["season.summer"] < 0)

print("== 台詞 ==")
mine = flat(yaml.safe_load((PACK / "phrases.yaml").read_text(encoding="utf-8")))
base = flat(yaml.safe_load((KOYUKI / "phrases.yaml").read_text(encoding="utf-8")))
check("koyuki と同じキー構成", set(mine) == set(base),
      sorted(set(mine) ^ set(base))[:5])
thin = [k for k in base if k in mine and len(mine[k]) < len(base[k])]
check("件数が koyuki を下回らない", not thin, thin[:5])
check("koyuki の台詞をそのまま流用していない（重複3割未満）",
      sum(len(set(mine[k]) & set(base.get(k, []))) for k in mine)
      < 0.3 * sum(len(v) for v in mine.values()))

from alice_solo.engine.phrase_pool import PhrasePool
pool = PhrasePool(PACK / "phrases.yaml")
w = pool.validate()
check("validate() がクリーン", not w, w.report() if w else "")

known = {"name", "me", "time", "weather", "temp", "song", "thing", "event",
         "weekday", "season", "day", "max", "min", "pop"}
lines = [s for v in mine.values() for s in v]
bad = [s for s in lines for v in re.findall(r"\{(\w+)\}", s) if v not in known]
check("差し込み変数は既知のものだけ", not bad, bad[:3])
check("一人称を直書きしない", not [s for s in lines if "わたし" in s or "ぼく" in s])
check("キー内に重複なし", all(len(set(v)) == len(v) for v in mine.values()))
check("1行は短文（45字以内）", all(len(s) <= 45 for s in lines),
      [s for s in lines if len(s) > 45][:3])

print("== 立ち絵 ==")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
app = QApplication.instance() or QApplication([])
from alice_solo.ui.sprite_compositor import SpriteCompositor

layout = yaml.safe_load((PACK / "sprites" / "layout.yaml").read_text(encoding="utf-8"))
files = {layout["base"]["file"], layout["talking_pose"]["file"]}
files |= {v["file"] for v in layout["special_pose"].values()}
files |= {v["file"] for v in layout["status_pose"].values()}
sizes = set()
for f in files:
    img = QImage(str(PACK / "sprites" / f))
    sizes.add((img.width(), img.height()))
check("全差分の素材がある", all((PACK / "sprites" / f).exists() for f in files))
check("全差分が同じキャンバス", sizes == {(587, 521)}, sizes)

comp = SpriteCompositor(PACK)
check("display_scale を読む", abs(comp.display_scale - 0.375) < 1e-9)
check("pixel_art を読む", comp.pixel_art is True)
pm = comp.pixmap("neutral")
check("小鳥の大きさで出る（高さ300〜400px）", 300 <= pm.height() <= 400, pm.size())
check("感情が変わっても大きさは同じ",
      comp.pixmap("sad").size() == pm.size() == comp.pixmap("neutral", talking=True).size())
check("happy_weak は happy.png", comp.resolve_file("happy_weak") == "happy.png")
check("angry は base", comp.resolve_file("angry") == "normal.png")
k = SpriteCompositor(KOYUKI)
check("koyuki は display_scale 1.0 のまま", k.display_scale == 1.0 and not k.pixel_art)

print("== display_scale の不正値 ==")
d = Path(tempfile.mkdtemp())
(d / "sprites").mkdir()
for v in ("abc", "0", "99"):
    (d / "sprites" / "layout.yaml").write_text(
        f'base: {{file: "x.png"}}\ndisplay_scale: "{v}"\n', encoding="utf-8")
    check(f"display_scale={v} は 1.0 に落ちる", SpriteCompositor(d).display_scale == 1.0)

print("== 郵便受け（巣箱） ==")
from alice_solo.ui.mailbox_window import MailboxIcon, resolve_icon, pack_is_pixel_art
check("パック内の巣箱を優先する",
      resolve_icon(PACK, "mailbox_empty.png") == PACK / "sprites" / "mailbox_empty.png")
check("koyuki は共通の郵便受け",
      resolve_icon(KOYUKI, "mailbox_empty.png") == C.ASSETS_DIR / "ui" / "mailbox_empty.png")
check("pixel_art を郵便受けも見る", pack_is_pixel_art(PACK) and not pack_is_pixel_art(KOYUKI))
icon = MailboxIcon(PACK, 1.0)
check("アイコンが出る", icon.available and icon.height() == 110, icon.size())
for f in ("mailbox_empty.png", "mailbox_unread.png"):
    img = QImage(str(PACK / "sprites" / f))
    corner = img.pixelColor(0, 0).alpha()
    check(f"{f} の背景は透過", corner == 0)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
