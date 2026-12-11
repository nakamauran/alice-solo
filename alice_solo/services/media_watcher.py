"""再生中の曲。Windows SMTC。仕様書 v2.0 §6.4。

OS が認識しているメディアセッション（Spotify・ブラウザ・iTunes 等）から
曲名とアーティスト名を読むだけ。再生・停止・スキップの操作はしない。

v1.0.4 の見直し:
- 使えるかどうかは find_spec で「入っているか」だけを見る。実際の import は
  ワーカースレッドで行う。winrt は import したスレッドを MTA に初期化するので、
  UI スレッド（Qt が STA にする）で import しない。
- 1度転んだら永久に止めていたのをやめた。タイムアウトや一時的な失敗は
  数え、MAX_FAILURES 回続いたら止める。import できない等の致命的な失敗だけ
  即座に止める。
- 「いまのセッション」が一時停止中で、別アプリが再生中のことがある
  （ブラウザで止めて Spotify で流す等）。再生中のセッションを優先する。

Windows 10 1809 未満では API 自体が無く、Mac / Linux にも無い。
例外を利用者に見せないこと。
"""
from __future__ import annotations

import asyncio
import importlib
import importlib.util
import sys
import threading

# SMTC の取得が返ってこないときの上限。UI を固めないためのもの。
FETCH_TIMEOUT_SEC = 5.0
# 一時的な失敗がこの回数続いたら諦める
MAX_FAILURES = 5
# GlobalSystemMediaTransportControlsSessionPlaybackStatus.PLAYING
_PLAYING = 4

# 先に winrt（ビルド済みホイールがある）、次に winsdk
_BACKENDS = (
    "winrt.windows.media.control",
    "winsdk.windows.media.control",
)

_tls = threading.local()


def _find_backend() -> str | None:
    """入っているバインディングの名前。import はしない。"""
    for name in _BACKENDS:
        try:
            if importlib.util.find_spec(name) is not None:
                return name
        except (ImportError, ValueError, AttributeError):
            continue
    return None


def _ensure_com() -> None:
    """このスレッドを MTA で COM 初期化する（1スレッド1回）。

    QThreadPool のスレッドは使い回され、30秒で入れ替わる。どのスレッドで
    呼ばれても WinRT を呼べるようにしておく。失敗しても続ける
    （既に別モードで初期化済みなら、そのまま使えることが多い）。
    """
    if sys.platform != "win32" or getattr(_tls, "com_ready", False):
        return
    try:
        import ctypes
        COINIT_MULTITHREADED = 0x0
        ctypes.windll.ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
    except Exception:
        pass
    _tls.com_ready = True


def _status_int(status) -> int | None:
    if status is None:
        return None
    try:
        return int(status)
    except (TypeError, ValueError):
        value = getattr(status, "value", None)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None


def _is_playing(session) -> bool:
    try:
        playback = session.get_playback_info()
    except Exception:
        return False
    return _status_int(getattr(playback, "playback_status", None)) == _PLAYING


class _Fatal(Exception):
    """二度と試しても無駄な失敗（バインディングが壊れている等）。"""


class MediaWatcher:
    def __init__(self, enabled: bool = True, manager_cls=None):
        """manager_cls はテスト用。渡すとそれを SMTC のマネージャとして使う。"""
        self.available = False
        self.backend: str | None = None
        self.last_error = ""
        self._manager_cls = manager_cls
        self._last: dict = {}
        self._fetching = False
        self._failures = 0

        if not enabled:
            self.last_error = "config.yaml の media.enabled が false"
            return
        if manager_cls is not None:
            self.backend = "injected"
            self.available = True
            return
        if sys.platform != "win32":
            self.last_error = "Windows 以外では使えない"
            return
        self.backend = _find_backend()
        self.available = self.backend is not None
        if not self.available:
            self.last_error = ("winrt-Windows.Media.Control が入っていない"
                               "（pip install -r requirements.txt）")

    # ------------------------------------------------------------ 準備

    def _manager(self):
        """マネージャのクラス。初回はここで import する（呼び出し側のスレッドで）。"""
        if self._manager_cls is None:
            try:
                mod = importlib.import_module(self.backend)
                self._manager_cls = (
                    mod.GlobalSystemMediaTransportControlsSessionManager)
            except Exception as e:     # ImportError・DLL 読み込み失敗など
                raise _Fatal(f"{self.backend} を読めない: {e}") from e
        return self._manager_cls

    # ------------------------------------------------------------ 取得

    def _fetch_sync(self) -> dict:
        """1回取る。ワーカー側でイベントループを作る。

        戻り値は {"ok": bool, "fatal": bool, "info": dict, "error": str}。
        例外は外に出さない（結果の振り分けは _apply() でやる）。
        """
        _ensure_com()
        try:
            manager_cls = self._manager()
            info = asyncio.run(asyncio.wait_for(
                self._fetch(manager_cls), timeout=FETCH_TIMEOUT_SEC))
            return {"ok": True, "fatal": False, "info": info or {}, "error": ""}
        except _Fatal as e:
            return {"ok": False, "fatal": True, "info": {}, "error": str(e)}
        except asyncio.TimeoutError:
            return {"ok": False, "fatal": False, "info": {},
                    "error": f"{FETCH_TIMEOUT_SEC:.0f}秒で返ってこなかった"}
        except Exception as e:
            return {"ok": False, "fatal": False, "info": {},
                    "error": f"{type(e).__name__}: {e}"}

    def _apply(self, result) -> dict:
        """取得結果を控えに反映し、失敗を数える。"""
        if not isinstance(result, dict):
            result = {"ok": False, "fatal": False, "info": {},
                      "error": "結果が辞書でない"}
        if result.get("ok"):
            self._failures = 0
            self.last_error = ""
            self._last = result.get("info") or {}
            return self._last
        self.last_error = result.get("error", "")
        if result.get("fatal"):
            self.available = False
        else:
            self._failures += 1
            if self._failures >= MAX_FAILURES:
                self.available = False
        # 一時的な失敗のときは、直前の曲を出し続ける
        return self._last

    def poll(self) -> dict:
        """いま流れている曲。取れなければ空の辞書（失敗時は直前の控え）。

        同期版（ブロッキングする）。UI スレッドからは使わず、
        代わりに poll_async() を使うこと。tools/check_media.py 用。
        """
        if not self.available:
            return {}
        if self._fetching:
            return self._last
        self._fetching = True
        try:
            return self._apply(self._fetch_sync())
        finally:
            self._fetching = False

    def poll_async(self, on_done=None, on_fail=None):
        """ワーカー経由で曲を取る。UI スレッドをブロックしない。

        取得が始まれば Task を返し、終わったら on_done(info) を呼ぶ。
        利用できない・取得中のときは None を返す（その場合は手元の控えを使う）。
        """
        if not self.available:
            return None
        if self._fetching:
            return None
        # worker.py は PySide6 を引くので、ここで遅延 import する。
        # （このモジュール自体は PySide6 無しでも import できるままにする）
        from .worker import run_async

        self._fetching = True

        def _done(result) -> None:
            self._fetching = False
            info = self._apply(result)
            if on_done is not None:
                on_done(info)

        def _fail(e) -> None:
            # _fetch_sync は例外を出さないので、ここに来るのは想定外のとき
            self._fetching = False
            self._apply({"ok": False, "fatal": False, "info": {},
                         "error": str(e)})
            if on_fail is not None:
                on_fail(e)

        return run_async(self._fetch_sync, on_done=_done, on_fail=_fail)

    @staticmethod
    def _pick_session(manager):
        """再生中のセッションを優先する。無ければ OS の「いまのセッション」。"""
        try:
            current = manager.get_current_session()
        except Exception:
            current = None
        try:
            sessions = list(manager.get_sessions() or [])
        except Exception:
            # winrt-Windows.Foundation.Collections が無いと列挙できない
            sessions = []
        for s in ([current] if current is not None else []) + sessions:
            if s is not None and _is_playing(s):
                return s
        if current is not None:
            return current
        return sessions[0] if sessions else None

    async def _fetch(self, manager_cls) -> dict:
        manager = await manager_cls.request_async()
        session = self._pick_session(manager)
        if session is None:
            return {}
        props = await session.try_get_media_properties_async()
        if props is None:
            return {}
        title = (getattr(props, "title", "") or "").strip()
        if not title:
            return {}
        return {
            "title": title,
            "artist": (getattr(props, "artist", "") or "").strip(),
            "playing": _is_playing(session),
            "app": (getattr(session, "source_app_user_model_id", "") or ""),
        }

    # ------------------------------------------------------------ 参照

    def now_playing(self) -> dict:
        """最後に取れた曲。topics.py はこれを見る。"""
        if not self._last or not self._last.get("title"):
            return {}
        return self._last

    def display_text(self) -> str:
        """HUD 用の1行。取れていなければ空。"""
        info = self.now_playing()
        if not info:
            return ""
        text = info["title"]
        if info.get("artist"):
            text = f"{info['artist']} - {text}"
        if not info.get("playing", True):
            text += "（一時停止中）"
        return text
