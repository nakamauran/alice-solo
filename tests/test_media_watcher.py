"""v1.0.4: Now Playing の取得の見直し（偽の SMTC で確かめる）。"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alice_solo.services import media_watcher as mw

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  OK   {name}")
    else:
        failed += 1
        print(f"  FAIL {name} {detail}")


# ---------------------------------------------------------------- 偽の SMTC

class Playback:
    def __init__(self, status):
        self.playback_status = status


class Props:
    def __init__(self, title, artist):
        self.title = title
        self.artist = artist


class Session:
    def __init__(self, title, artist, status, app="app.exe"):
        self._props = Props(title, artist)
        self._status = status
        self.source_app_user_model_id = app

    def get_playback_info(self):
        return Playback(self._status)

    async def try_get_media_properties_async(self):
        return self._props


def make_manager(current, sessions, mode="ok"):
    class Mgr:
        def get_current_session(self):
            return current

        def get_sessions(self):
            if mode == "no_collections":
                raise TypeError("IVectorView を投影できない")
            return sessions

    class Cls:
        calls = 0

        @staticmethod
        async def request_async():
            Cls.calls += 1
            if mode == "error":
                raise OSError("一時的な失敗")
            if mode == "hang":
                await asyncio.sleep(60)
            return Mgr()

    return Cls


PAUSED, PLAYING = 5, 4

print("== 基本 ==")
s = Session("夜に駆ける", "YOASOBI", PLAYING)
w = mw.MediaWatcher(manager_cls=make_manager(s, [s]))
check("偽マネージャで使える", w.available)
info = w.poll()
check("曲名が取れる", info.get("title") == "夜に駆ける", info)
check("HUD 表示", w.display_text() == "YOASOBI - 夜に駆ける", w.display_text())

print("== 再生中のセッションを優先 ==")
paused = Session("止めた動画", "", PAUSED, "browser")
playing = Session("流れている曲", "歌手", PLAYING, "spotify")
w = mw.MediaWatcher(manager_cls=make_manager(paused, [paused, playing]))
info = w.poll()
check("いまのセッションが一時停止なら再生中を選ぶ", info.get("title") == "流れている曲", info)
check("どのアプリか分かる", info.get("app") == "spotify", info)

w = mw.MediaWatcher(manager_cls=make_manager(paused, [paused]))
w.poll()
check("一時停止しか無ければそれを出し、印を付ける",
      w.display_text() == "止めた動画（一時停止中）", w.display_text())

w = mw.MediaWatcher(manager_cls=make_manager(paused, [], mode="no_collections"))
check("列挙できなくても、いまのセッションは取れる",
      w.poll().get("title") == "止めた動画")

w = mw.MediaWatcher(manager_cls=make_manager(None, []))
check("セッションが無ければ空", w.poll() == {} and w.available)

e = Session("", "", PLAYING)
w = mw.MediaWatcher(manager_cls=make_manager(e, [e]))
check("曲名が空なら出さない", w.poll() == {} and w.display_text() == "")

print("== 失敗の扱い ==")
w = mw.MediaWatcher(manager_cls=make_manager(s, [s]))
w.poll()
w._manager_cls = make_manager(s, [s], mode="error")
info = w.poll()
check("1回の失敗では止めない", w.available, w.last_error)
check("失敗中は直前の曲を出し続ける", info.get("title") == "夜に駆ける", info)
check("失敗の理由が残る", "一時的な失敗" in w.last_error, w.last_error)
for _ in range(mw.MAX_FAILURES - 2):
    w.poll()
check(f"{mw.MAX_FAILURES - 1}回まではまだ使える", w.available)
w._manager_cls = make_manager(s, [s])
w.poll()
check("成功で数え直す", w._failures == 0 and not w.last_error)
w._manager_cls = make_manager(s, [s], mode="error")
for _ in range(mw.MAX_FAILURES):
    w.poll()
check(f"{mw.MAX_FAILURES}回続いたら止める", not w.available)
check("止まったら poll は空", w.poll() == {})

old = mw.FETCH_TIMEOUT_SEC
mw.FETCH_TIMEOUT_SEC = 0.05
w = mw.MediaWatcher(manager_cls=make_manager(s, [s], mode="hang"))
w.poll()
check("タイムアウトでは止めない", w.available and "返ってこなかった" in w.last_error,
      w.last_error)
mw.FETCH_TIMEOUT_SEC = old

w = mw.MediaWatcher(manager_cls=None)
w.available = True
w.backend = "alice_solo_no_such_module.media"
w.poll()
check("import できなければ即座に止める", not w.available and "読めない" in w.last_error,
      w.last_error)

print("== 有効・無効 ==")
w = mw.MediaWatcher(enabled=False)
check("無効にすると使わない", not w.available and w.backend is None)
if sys.platform != "win32":
    w = mw.MediaWatcher()
    check("Windows 以外では使わない", not w.available and w.backend is None)
check("enum でも int でも状態を読める",
      mw._status_int(4) == 4 and mw._status_int(None) is None)


class EnumLike:
    value = 4

    def __int__(self):
        raise TypeError


check("int() できない enum は value を読む", mw._status_int(EnumLike()) == 4)

print("== HUD ==")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from alice_solo.ui.hud_window import HUDWindow  # noqa: E402


class PC:
    def snapshot(self):
        return {"cpu": 10.0, "mem": 20.0, "disk": 30.0,
                "diagnostics": {"cpu": True, "mem": True, "disk": True}}


class FakeAffinity:
    value = 30.0
    tier = "guard"


w = mw.MediaWatcher(manager_cls=make_manager(s, [s]))
w.poll()
hud = HUDWindow(PC(), w, affinity=FakeAffinity())
hud.refresh()
check("HUD に曲名が出る", hud.np_text.text() == "YOASOBI - 夜に駆ける", hud.np_text.text())

w.available = False
w.last_error = "壊れた"
hud.refresh()
check("入っているのに取れなくなったら理由を残す",
      hud.np_text.text() == "取得できません" and hud.np_text.toolTip() == "壊れた")
hud.close()


class NoMedia:
    available = False


hud2 = HUDWindow(PC(), NoMedia(), affinity=FakeAffinity())
check("入っていなければ欄ごと隠す", hud2.np_title.isHidden())
hud2.close()

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
