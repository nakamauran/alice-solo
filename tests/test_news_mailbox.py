"""新聞の未完成部分の修正（v1.0.3）の検証。通信はしない。

- 日付別の新聞ファイル（news_YYYY-MM-DD.html）と today_news.html の両方を書く
- path_for() / is_fresh() は朝5時境の「今日」で判定する
- 郵便受けの新聞の投函から、その日の新聞を開ける（ボタン・ダブルクリック）
- 本文に見出しが入る
- 配達時刻は config.yaml の news.hour を見る
- 古い日付別ファイルは郵便受けの保持期間で消える
"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = tempfile.mkdtemp()
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from datetime import datetime
import importlib
import alice_solo.config as C; importlib.reload(C)

import alice_solo.services.news_service as NS
from alice_solo.services.news_service import NewsService, headlines, parse_feed

ok = fail = 0
def check(label, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  OK   {label} {extra}")
    else:    fail += 1; print(f"  FAIL {label} {extra}")

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>記事{n}A</title><link>https://example.com/{n}a</link></item>
<item><title>記事{n}B</title><link>https://example.com/{n}b</link></item>
<item><title>記事{n}C</title><link>https://example.com/{n}c</link></item>
</channel></rss>"""


class FakeResp:
    def __init__(self, text):
        self.content = text.encode("utf-8")
        self.text = text
        self.encoding = "utf-8"
    def raise_for_status(self):
        pass


def fake_get(url, timeout=None):
    n = "1" if url.endswith("1") else "2"
    return FakeResp(RSS.format(n=n))


print("== parse_feed: バイト列も読める ==")
got = parse_feed(RSS.format(n="1").encode("utf-8"), 5)
check("UTF-8 のバイト列", len(got) == 3 and got[0]["title"] == "記事1A", got)
sjis = ('<?xml version="1.0" encoding="Shift_JIS"?><rss><channel>'
        '<item><title>日本語の見出し</title></item></channel></rss>').encode("cp932")
got = parse_feed(sjis, 5)
check("XML 宣言の文字コードに従う", got and got[0]["title"] == "日本語の見出し", got)

print("== headlines: 各欄から順番に拾う ==")
secs = [("A", [{"title": "a1"}, {"title": "a2"}, {"title": "a3"}]),
        ("B", [{"title": "b1"}])]
check("交互に並ぶ", headlines(secs, 4) == ["a1", "b1", "a2", "a3"], headlines(secs, 4))
check("上限で止まる", len(headlines(secs, 2)) == 2)
check("足りなければあるだけ", headlines(secs, 10) == ["a1", "b1", "a2", "a3"])
check("空なら空", headlines([], 5) == [])

print("== build: 日付別と today_news.html の両方 ==")
NS.requests.get = fake_get
d = Path(tempfile.mkdtemp())
out = d / "today_news.html"
n = NewsService([{"label": "一", "url": "u1"}, {"label": "二", "url": "u2"}],
                out_path=out)
NOW = datetime.now().replace(hour=10, minute=0)
from alice_solo.engine.self_engine import store
day = store.today_key(NOW)
check("build 成功", n.build(NOW) is True)
check("日付別ファイルができる", (d / f"news_{day}.html").exists())
check("today_news.html もできる", out.exists())
check("見出しが控えられる", n.last_headlines[:2] == ["記事1A", "記事2A"],
      n.last_headlines)
check("path_for(今日) は日付別", n.path_for(day) == d / f"news_{day}.html")
check("is_fresh", n.is_fresh(NOW))
check("別の日は None", n.path_for("2000-01-01") is None)

print("== 深夜（朝5時前）は前日ぶん扱い ==")
check("today_key が5時境", store.today_key(datetime(2026, 12, 9, 3, 0)) == "2026-12-08")

print("== 互換: 日付別が無くても today_news.html を使う ==")
d2 = Path(tempfile.mkdtemp())
legacy = d2 / "today_news.html"
legacy.write_text("x", encoding="utf-8")
n2 = NewsService([], out_path=legacy)
check("今日書いた today_news.html を見つける", n2.path_for() == legacy)
check("フィード0件なら build は False", n2.build(NOW) is False)

print("== purge: 保持期間より古いものを消す ==")
for k in ("2000-01-01", day):
    (d / f"news_{k}.html").write_text("x", encoding="utf-8")
removed = n.purge(days=30, now=NOW)
check("古いものは消える", not (d / "news_2000-01-01.html").exists(), removed)
check("今日のものは残る", (d / f"news_{day}.html").exists())

print("== 配達時刻（main.news_due / news_body） ==")
from alice_solo import main as M
orig = C.app_value
C.app_value = lambda path, fb=None: 7 if path == "news.hour" else orig(path, fb)
check("news.hour=7 なら 7時に配る", M.news_due(datetime(2026, 12, 8, 7, 0)))
check("6時はまだ", not M.news_due(datetime(2026, 12, 8, 6, 59)))
C.app_value = lambda path, fb=None: 2 if path == "news.hour" else orig(path, fb)
check("5時前は配らない（前日扱い）", not M.news_due(datetime(2026, 12, 8, 3, 0)))
C.app_value = lambda path, fb=None: "壊れ" if path == "news.hour" else orig(path, fb)
check("壊れた値は既定9時", not M.news_due(datetime(2026, 12, 8, 8, 0))
      and M.news_due(datetime(2026, 12, 8, 9, 0)))
C.app_value = orig
body = M.news_body(["見出し1", "見出し2"])
check("本文に見出しが入る", "・見出し1" in body and "・見出し2" in body, body)
check("開き方の案内がある", "新聞を開く" in body)
check("見出し無しでも案内だけ出る", "新聞を開く" in M.news_body([]))

print("== 郵便受け: 新聞の投函から開ける ==")
from PySide6.QtWidgets import QApplication
from PySide6 import QtCore, QtGui
app = QApplication.instance() or QApplication([])
from alice_solo.db.local_store import LocalStore
from alice_solo.ui.mailbox_window import MailboxWindow

db = LocalStore(Path(tempfile.mkdtemp()) / "t.db")
db.put_inbox("news", day, "新聞が届きました", body)
db.put_inbox("news", "2000-01-01", "新聞が届きました", "古い")
db.put_inbox("timer", "t1", "タイマー", "終わり")

opened = []
QtGui.QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url) or True)
w = MailboxWindow(db, news_path=n.path_for)

def select(source, key):
    for i in range(w.list.count()):
        data = w.list.item(i).data(QtCore.Qt.UserRole) or {}
        if data.get("source") == source and data.get("dedupe_key") == key:
            w.list.setCurrentRow(i)
            return w.list.item(i)
    return None

check("未選択ではボタンは押せない", not w.btn_news.isEnabled())
select("timer", "t1")
check("新聞以外では押せない", not w.btn_news.isEnabled())
select("news", "2000-01-01")
check("ファイルが無い日は押せない", not w.btn_news.isEnabled())
check("理由がツールチップに出る", "残っていません" in w.btn_news.toolTip())
item = select("news", day)
check("今日の新聞なら押せる", w.btn_news.isEnabled())
w.btn_news.click()
check("ボタンで開く", opened and opened[-1].toLocalFile().endswith(f"news_{day}.html"),
      opened[-1:] if opened else None)
w.list.itemDoubleClicked.emit(item)
check("ダブルクリックでも開く", len(opened) == 2)
check("本文に見出しが出る", "・見出し1" in w.body.toPlainText())
w2 = MailboxWindow(db)
select_w2 = w2.list
check("news_path 無しでも落ちない", not w2.btn_news.isEnabled())

print("== 配信元の組み直し（Yahoo!ニュース） ==")
cfg = C.load_app_config()
feeds = (cfg.get("news") or {}).get("feeds") or []
urls = [f.get("url", "") for f in feeds]
check("NHK を使っていない", not any("nhk" in u for u in urls), urls)
check("Yahoo!ニュースのトピックス", urls and all(u.startswith("https://news.yahoo.co.jp/rss/topics/") for u in urls))
check("欄に名前がある", all(f.get("label") for f in feeds))
check("配信元の表記がある", (cfg.get("news") or {}).get("credit") == "Yahoo!ニュース")

DUP = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>共通の記事</title><link>https://news.yahoo.co.jp/pickup/1?source=rss</link></item>
<item><title>{n}だけの記事1</title><link>https://news.yahoo.co.jp/pickup/{n}1?source=rss</link></item>
<item><title>{n}だけの記事2</title><link>https://news.yahoo.co.jp/pickup/{n}2?source=rss</link></item>
<item><title>{n}だけの記事3</title><link>https://news.yahoo.co.jp/pickup/{n}3?source=rss</link></item>
</channel></rss>"""
NS.requests.get = lambda url, timeout=None: FakeResp(DUP.format(n=url[-1]))
d3 = Path(tempfile.mkdtemp())
n3 = NewsService([{"label": "主要", "url": "ua"}, {"label": "国内", "url": "ub"}],
                 out_path=d3 / "today_news.html")
orig2 = C.app_value
C.app_value = lambda path, fb=None: {"news.max_items": 6, "news.credit": "Yahoo!ニュース"}.get(path, orig2(path, fb))
check("build 成功", n3.build(NOW) is True)
C.app_value = orig2
page = (d3 / f"news_{day}.html").read_text(encoding="utf-8")
check("同じ記事は1回だけ", page.count("共通の記事") == 1)
check("後の欄は次の記事で埋まる", page.count("bだけの記事") == 3, page.count("bだけの記事"))
check("先の欄に残る", page.index("共通の記事") < page.index("国内"))
check("配信元が末尾に出る", "配信元：Yahoo!ニュース" in page)
from alice_solo.services.news_service import render_html
check("配信元が空なら出さない", "配信元" not in render_html([("x", [{"title": "t"}])], NOW))

print("== 新聞のデザイン ==")
pg = render_html([("主要", [{"title": "見出しA", "link": "https://e.com/a"}]),
                  ("IT", [{"title": "見出しB", "link": ""}])],
                 datetime(2026, 12, 8, 12, 40), credit="Yahoo!ニュース")
check("曜日つきの日付", "2026年12月8日（火）" in pg)
check("取得時刻", "12:40 取得" in pg)
check("欄ごとのカード", pg.count('<section class="sec">') == 2)
check("リンクは新しいタブで開く", 'target="_blank" rel="noopener"' in pg)
check("リンク無しはただの文字", "<span>見出しB</span>" in pg)
check("文字は18px", "font-size: 18px" in pg)
check("暗いテーマに対応", "prefers-color-scheme: dark" in pg)
check("外部のファイルを読まない", "http" not in pg.split("<body")[0])

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
