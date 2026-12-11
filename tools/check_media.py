#!/usr/bin/env python3
"""Now Playing（再生中の曲）が取れるかを調べる。

HUD に曲名が出ないときに実行する。何が足りないかを表示する。

    .venv\\Scripts\\python.exe tools\\check_media.py

音楽やブラウザの動画を再生した状態で実行すること。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alice_solo.services import media_watcher as mw  # noqa: E402

PACKAGES = (
    "winrt.runtime",
    "winrt.windows.foundation",
    "winrt.windows.foundation.collections",
    "winrt.windows.media.control",
    "winsdk.windows.media.control",
)


def main() -> int:
    print(f"Python   : {sys.version.split()[0]} ({sys.executable})")
    print(f"Platform : {sys.platform}")
    print()
    print("== バインディング ==")
    for name in PACKAGES:
        try:
            found = importlib.util.find_spec(name) is not None
        except Exception:
            found = False
        print(f"  {'あり' if found else 'なし'}  {name}")
    print()

    watcher = mw.MediaWatcher(enabled=True)
    print(f"使うもの : {watcher.backend or '(なし)'}")
    if not watcher.available:
        print(f"使えない : {watcher.last_error}")
        print("\n→ pip install -r requirements.txt を実行してから、もう一度。")
        return 1

    print("\n== 取得 ==")
    info = watcher.poll()
    if watcher.last_error:
        print(f"失敗     : {watcher.last_error}")
        return 1
    if not info:
        print("セッションなし（何も再生していないか、アプリが SMTC に出していない）")
        return 0
    print(f"アプリ   : {info.get('app', '')}")
    print(f"曲名     : {info.get('title', '')}")
    print(f"アーティスト: {info.get('artist', '')}")
    print(f"再生中   : {info.get('playing')}")
    print(f"HUD 表示 : {watcher.display_text()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
