"""新聞。RSS を取って HTML を1枚作る。仕様書 v2.0 §6.2。

外部ライブラリ（feedparser 等）は使わず、標準の xml.etree で読む。
RSS 2.0 と Atom の両方を最小限だけ扱う。
失敗したら黙る。郵便受けに「届かなかった」とは積まない。

保存は日付ごとに1枚（news/news_YYYY-MM-DD.html、朝5時境の「今日」）。
郵便受けの古い投函からも、その日の新聞を開けるようにするため。
today_news.html も同じ中身で書く（topics の「届いてるよ」判定が見る）。
"""
from __future__ import annotations

import html
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests

from .. import config as C
from ..engine.self_engine import store

DATED_PREFIX = "news_"

_ATOM = "{http://www.w3.org/2005/Atom}"


def _text(node, *names) -> str:
    for n in names:
        found = node.find(n)
        if found is not None and (found.text or "").strip():
            return (found.text or "").strip()
    return ""


def _link(node) -> str:
    found = node.find("link")
    if found is not None:
        if (found.text or "").strip():
            return (found.text or "").strip()
        href = found.get("href")
        if href:
            return href
    found = node.find(f"{_ATOM}link")
    if found is not None and found.get("href"):
        return found.get("href")
    return ""


_DECL = re.compile(rb"^\s*<\?xml[^>]*?encoding=[\"']([A-Za-z0-9_.:-]+)[\"'][^>]*\?>")


def _fromstring(xml_text: str | bytes):
    """XML を読む。expat が知らない文字コード（Shift_JIS 等）は
    Python 側で文字列にしてから、宣言を外して読み直す。"""
    try:
        return ET.fromstring(xml_text)
    except (ET.ParseError, ValueError):
        if not isinstance(xml_text, bytes):
            raise
    m = _DECL.match(xml_text)
    if not m:
        raise ET.ParseError("unknown encoding")
    try:
        text = xml_text[m.end():].decode(m.group(1).decode("ascii"), "replace")
    except LookupError as e:
        raise ET.ParseError(str(e))
    return ET.fromstring(text)


def parse_feed(xml_text: str | bytes, limit: int) -> list[dict]:
    """RSS/Atom から [{title, link}] を取り出す。壊れていたら空。"""
    try:
        root = _fromstring(xml_text)
    except (ET.ParseError, ValueError):
        return []

    items = root.findall(".//item")
    if not items:
        items = root.findall(f".//{_ATOM}entry")

    out: list[dict] = []
    for it in items[:limit]:
        title = _text(it, "title", f"{_ATOM}title")
        if not title:
            continue
        out.append({"title": title, "link": _link(it)})
    return out


class NewsService:
    def __init__(self, feeds: list[dict] | None = None,
                 out_path: Path | None = None):
        self.feeds = feeds or []
        self.out_path = Path(out_path) if out_path else C.NEWS_HTML
        # 最後に作った新聞の見出し（郵便受けの本文に使う）
        self.last_headlines: list[str] = []

    # ------------------------------------------------------------ 場所

    def dated_path(self, day_key: str) -> Path:
        """その日（today_key 形式）の新聞の置き場所。"""
        return self.out_path.parent / f"{DATED_PREFIX}{day_key}.html"

    def path_for(self, day_key: str | None = None) -> Path | None:
        """その日の新聞のファイル。無ければ None。

        日付別のファイルを優先し、無ければ today_news.html が
        その日に書かれたものかを見る（日付別保存より前の版との互換）。
        """
        day_key = day_key or store.today_key()
        dated = self.dated_path(day_key)
        if dated.exists():
            return dated
        if self.out_path.exists():
            try:
                mtime = datetime.fromtimestamp(self.out_path.stat().st_mtime)
            except OSError:
                return None
            if store.today_key(mtime) == day_key:
                return self.out_path
        return None

    # ------------------------------------------------------------ 判定

    def is_fresh(self, now: datetime | None = None) -> bool:
        """今日ぶん（朝5時境）が既に生成済みか。"""
        now = now or datetime.now()
        return self.path_for(store.today_key(now)) is not None

    # ------------------------------------------------------------ 取得

    def build(self, now: datetime | None = None) -> bool:
        """通信する。UIスレッドから直接呼ばないこと。1件も取れなければ False。"""
        now = now or datetime.now()
        sections: list[tuple[str, list[dict]]] = []
        max_items = int(C.app_value("news.max_items", C.NEWS_MAX_ITEMS))
        timeout = C.app_value("news.timeout_sec", C.NEWS_TIMEOUT_SEC)
        per_feed = max(1, max_items // max(1, len(self.feeds)))
        # 主要欄と国内欄のように、同じ記事が複数の欄に載ることがある。
        # 先に出た欄に残し、後の欄からは外す（そのぶん後の欄は次の記事で埋める）
        seen: set[str] = set()

        for feed in self.feeds:
            url = feed.get("url")
            if not url:
                continue
            try:
                r = requests.get(url, timeout=timeout)
                r.raise_for_status()
                # RSS は XML 宣言で文字コードを持つので、バイト列のまま
                # 渡して ElementTree に判定させる（requests の推測より確実）
                entries = parse_feed(r.content, per_feed * 3)
            except Exception:
                entries = []
            fresh = []
            for e in entries:
                key = _dedupe_key(e)
                if key in seen:
                    continue
                seen.add(key)
                fresh.append(e)
            entries = fresh[:per_feed]
            if entries:
                sections.append((feed.get("label", ""), entries))

        if not sections:
            return False

        page = render_html(sections, now,
                           credit=str(C.app_value("news.credit", "") or ""))
        day = store.today_key(now)
        for path in (self.dated_path(day), self.out_path):
            if not _write_atomic(path, page):
                return False
        self.last_headlines = headlines(sections)
        self.purge(now=now)
        return True

    # ------------------------------------------------------------ 掃除

    def purge(self, days: int | None = None, now: datetime | None = None) -> int:
        """古い日付別の新聞を消す。期限は郵便受けの保持期間に合わせる。"""
        if days is None:
            days = int(C.app_value("inbox.retention_days",
                                   C.INBOX_RETENTION_DAYS))
        today = store.today_key(now)
        removed = 0
        try:
            files = list(self.out_path.parent.glob(f"{DATED_PREFIX}*.html"))
        except OSError:
            return 0
        for f in files:
            key = f.stem[len(DATED_PREFIX):]
            dist = store.day_distance(key, today)
            if dist > days:
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed


def _write_atomic(path: Path, text: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    except OSError:
        return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False


def _dedupe_key(entry: dict) -> str:
    """重複判定の鍵。リンクのクエリ（?source=rss 等）は欄ごとに違うので外す。"""
    link = (entry.get("link") or "").split("?", 1)[0].rstrip("/")
    return link or entry.get("title", "")


def headlines(sections: list[tuple[str, list[dict]]], limit: int = 5) -> list[str]:
    """各欄から順番に1本ずつ拾って、見出しを最大 limit 本並べる。"""
    out: list[str] = []
    depth = 0
    while len(out) < limit:
        added = False
        for _label, entries in sections:
            if depth < len(entries):
                out.append(entries[depth]["title"])
                added = True
                if len(out) >= limit:
                    break
        if not added:
            break
        depth += 1
    return out


_WEEKDAYS = "月火水木金土日"

# 新聞のスタイル。アプリの「明るい」配色に合わせ、OS が暗いテーマなら
# 「夜」の配色にする。外部のフォントや画像は読まない（ローカルで完結）。
_STYLE = """
:root {
  --bg: #fffaf7; --card: #ffffff; --text: #5f4d45; --sub: #a08a80;
  --line: #f1b7a8; --soft: #ffe5d8; --hover: #ffd9e0; --num: #e8a594;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #2b2624; --card: #352e2b; --text: #f5ebe6; --sub: #b8a69e;
    --line: #7a5a52; --soft: #4a3a35; --hover: #5a4038; --num: #c98a78;
  }
}
* { box-sizing: border-box; }
html { font-size: 18px; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font-family: "Yu Gothic UI", "Yu Gothic", Meiryo, sans-serif;
  line-height: 1.6;
}
.paper { max-width: 1120px; margin: 0 auto; padding: 40px 32px 56px; }
.mast {
  text-align: center; padding-bottom: 18px; margin-bottom: 28px;
  border-bottom: 3px double var(--line);
}
.mast h1 {
  margin: 0; font-size: 2rem; letter-spacing: 0.3em; font-weight: 700;
  font-family: "Yu Mincho", "YuMincho", "Hiragino Mincho ProN", serif;
}
.mast .date { margin-top: 6px; font-size: 1.05rem; }
.mast .fetched { margin-top: 2px; font-size: 0.85rem; color: var(--sub); }
.grid {
  display: grid; gap: 22px;
  grid-template-columns: repeat(auto-fit, minmax(440px, 1fr));
}
.sec {
  background: var(--card); border: 1px solid var(--soft); border-radius: 14px;
  padding: 18px 22px 14px; box-shadow: 0 1px 3px rgba(95, 77, 69, 0.06);
}
.sec h2 {
  margin: 0 0 10px; padding-bottom: 8px; font-size: 1.15rem;
  border-bottom: 2px solid var(--line);
}
.sec ol { list-style: none; margin: 0; padding: 0; }
.sec li {
  display: flex; gap: 12px; align-items: baseline;
  padding: 9px 4px; border-bottom: 1px dashed var(--soft);
}
.sec li:last-child { border-bottom: none; }
.sec .n {
  flex: none; width: 1.6em; text-align: right;
  font-weight: 700; color: var(--num);
}
.sec a { color: var(--text); text-decoration: none; border-radius: 4px; }
.sec a:hover { background: var(--hover); text-decoration: underline; }
.sec a:visited { color: var(--sub); }
.credit {
  margin-top: 30px; text-align: center; font-size: 0.85rem; color: var(--sub);
}
"""


def render_html(sections: list[tuple[str, list[dict]]], now: datetime,
                credit: str = "") -> str:
    """新聞の HTML を1枚作る。欄ごとにカードにし、広い画面では2列に並べる。

    リンクは新しいタブで開く（新聞のページを残したまま記事を読めるように）。
    """
    cards = []
    for label, entries in sections:
        items = []
        for i, e in enumerate(entries, 1):
            title = html.escape(e["title"])
            link = html.escape(e.get("link") or "")
            body = (f'<a href="{link}" target="_blank" rel="noopener">{title}</a>'
                    if link else title)
            items.append(f'<li><span class="n">{i}</span><span>{body}</span></li>')
        cards.append(
            f'<section class="sec"><h2>{html.escape(label)}</h2>'
            f'<ol>{"".join(items)}</ol></section>'
        )

    date = f"{now.year}年{now.month}月{now.day}日（{_WEEKDAYS[now.weekday()]}）"
    foot = (f'<p class="credit">配信元：{html.escape(credit)}（見出しとリンクのみ）</p>'
            if credit else "")
    return (
        "<!DOCTYPE html>\n"
        '<html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>今日の新聞 {now:%Y-%m-%d}</title>"
        f"<style>{_STYLE}</style></head>"
        '<body><main class="paper">'
        '<header class="mast"><h1>今日の新聞</h1>'
        f'<div class="date">{date}</div>'
        f'<div class="fetched">{now:%H:%M} 取得</div></header>'
        f'<div class="grid">{"".join(cards)}</div>'
        f"{foot}"
        "</main></body></html>"
    )
