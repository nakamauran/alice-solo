"""v1.0.2 の修正: 保存先の分離・HUD のリアルタイム更新・チェック印。"""
import json
import os
import sys
import tempfile
from pathlib import Path

APPDATA = tempfile.mkdtemp()
os.environ["APPDATA"] = APPDATA
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alice_solo import config as C

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  OK   {name}")
    else:
        failed += 1
        print(f"  FAIL {name} {detail}")


print("== 保存先の分離 ==")
check("保存先は AliceSolo", C.DATA_DIR == Path(APPDATA) / "AliceSolo", C.DATA_DIR)
check("旧保存先は Alice", C.legacy_data_dir() == Path(APPDATA) / "Alice")
check("サーバ連携版と別フォルダ", C.DATA_DIR != C.legacy_data_dir())


def make_old(root: Path, solo: bool) -> Path:
    old = root / "Alice"
    (old / "self").mkdir(parents=True)
    cfg = {"weather_configured": True, "scale": 1.4} if solo else {"server_url": "x"}
    (old / "user_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    (old / "self" / "affinity.json").write_text('{"value": 55}', encoding="utf-8")
    (old / "server_only.json").write_text("{}", encoding="utf-8")
    return old


print("== 旧保存先からの引き継ぎ ==")
base = Path(tempfile.mkdtemp())
old = make_old(base, solo=True)
new = base / "AliceSolo"
check("Solo 版のデータなら写す", C.migrate_legacy_data(new, old) is True)
check("設定が写る", json.loads((new / "user_config.json").read_text())["scale"] == 1.4)
check("self/ が写る", (new / "self" / "affinity.json").is_file())
check("サーバ連携版のファイルは写さない", not (new / "server_only.json").exists())
check("旧フォルダは残す", (old / "user_config.json").is_file()
      and (old / "server_only.json").is_file())
check("2回目は何もしない", C.migrate_legacy_data(new, old) is False)

base2 = Path(tempfile.mkdtemp())
old2 = make_old(base2, solo=False)
(old2 / "self" / "affinity.json").unlink()
check("サーバ連携版だけなら写さない", C.migrate_legacy_data(base2 / "AliceSolo", old2) is False)
check("そのとき新フォルダも作らない", not (base2 / "AliceSolo").exists())

base3 = Path(tempfile.mkdtemp())
check("旧フォルダが無ければ何もしない",
      C.migrate_legacy_data(base3 / "AliceSolo", base3 / "Alice") is False)

print("== HUD のリアルタイム更新 ==")
from PySide6 import QtWidgets
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from alice_solo.ui.hud_window import HUDWindow


class LivePC:
    def __init__(self):
        self.cpu = 10.0
        self.measured = 0

    def measure(self):
        self.measured += 1
        return self.snapshot()

    def snapshot(self):
        return {"cpu": self.cpu, "mem": 50.0, "disk": 50.0,
                "diagnostics": {"cpu": True, "mem": True, "disk": True}}


class NoMedia:
    available = False


class FakeAffinity:
    value = 30.0
    tier = "guard"


pc = LivePC()
aff = FakeAffinity()
hud = HUDWindow(pc, NoMedia(), affinity=aff)
check("隠している間はタイマーが止まっている", not hud._live_timer.isActive())
hud.show()
app.processEvents()
check("出したらタイマーが動く", hud._live_timer.isActive())
check("出した瞬間に測り直す", pc.measured >= 1)
check("間隔は config.yaml の値", hud._live_timer.interval() == 2000,
      hud._live_timer.interval())

pc.cpu = 77.0
aff.value = 42.5
aff.tier = "accept"
hud._live_tick()
check("CPU の値が追従する", hud.gauges["cpu"].value.text() == "77%",
      hud.gauges["cpu"].value.text())
check("好感度が追従する", hud.affinity_gauge.value.text().startswith("42.5"),
      hud.affinity_gauge.value.text())

closed = []
hud.closed_by_user.connect(lambda: closed.append(True))
hud.close()
app.processEvents()
check("閉じたら知らせる", closed == [True])
check("閉じたらタイマーも止まる", not hud._live_timer.isActive())

print("== チェック印 ==")
from alice_solo.ui import theme as T
for name in T.PRESETS:
    css = T.build_stylesheet({k: v for k, v in T.PRESETS[name].items() if k != "label"})
    check(f"{name}: チェックボックスに印の画像", "QCheckBox::indicator:checked" in css
          and "image: url(" in css.split("QCheckBox::indicator:checked")[1].split("}")[0])
    check(f"{name}: メニューにも印の画像",
          "image: url(" in css.split("QMenu::indicator:checked")[1].split("}")[0])
mark = T._check_image("#123456")
check("印の PNG ができる", mark is not None and Path(mark).is_file(), mark)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
