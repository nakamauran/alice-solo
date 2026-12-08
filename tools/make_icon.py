#!/usr/bin/env python3
"""アプリのアイコン（.ico / .png）を作る。

元はシマエナガパックの巣箱（郵便受けの空の絵）。キャラクターに
依存しない絵なので、どのパックを使っていても違和感がない。
このアイコンは次の3か所で使われる。
  - インストーラ（alice-solo.iss の SetupIconFile）
  - exe とタスクバー（alice-solo.spec の icon）
  - 窓のタイトルバー（main.py の app.setWindowIcon）

ドット絵なので、縮小は「整数倍で間引いてから LANCZOS で詰める」二段にする。
いきなり小さくすると線が消え、NEAREST だけだと小サイズで形が崩れるため。

使い方:
    python tools/make_icon.py [--preview]
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "characters" / "shima-enaga" / "sprites" / "mailbox_empty.png"
OUT_ICO = ROOT / "assets" / "ui" / "app_icon.ico"
OUT_PNG = ROOT / "assets" / "ui" / "app_icon.png"

SIZES = (16, 24, 32, 48, 64, 128, 256)

# 正方形にしたときの上下左右の余白（一辺に対する割合）
PAD_RATIO = 0.04


def to_square(im: Image.Image) -> Image.Image:
    """中身を切り出し、透明の余白で正方形にして中央に置く。"""
    box = im.getchannel("A").getbbox()
    if box is None:
        side = max(im.size)
        return Image.new("RGBA", (side, side), (0, 0, 0, 0))
    body = im.crop(box)
    side = int(max(body.size) * (1 + PAD_RATIO * 2))
    out = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    out.alpha_composite(body, ((side - body.width) // 2, (side - body.height) // 2))
    return out


def downscale(im: Image.Image, size: int) -> Image.Image:
    """ドット絵を崩さずに縮める。"""
    work = im
    # まず整数倍で間引く（ドットの格子を保つ）
    while work.width // 2 >= size:
        work = work.resize((work.width // 2, work.height // 2), Image.NEAREST)
    return work.resize((size, size), Image.LANCZOS)


def main() -> int:
    if not SRC.exists():
        print(f"元の画像がありません: {SRC}", file=sys.stderr)
        return 1

    square = to_square(Image.open(SRC).convert("RGBA"))
    print(f"元の画像: {SRC.name} -> {square.size}")

    OUT_ICO.parent.mkdir(parents=True, exist_ok=True)
    frames = [downscale(square, s) for s in SIZES]
    frames[-1].save(OUT_PNG)
    # Pillow は最大サイズの画像から各サイズを作るので、256 を渡して sizes で指定する
    frames[-1].save(OUT_ICO, format="ICO", sizes=[(s, s) for s in SIZES],
                    append_images=frames[:-1])
    print(f"書き出し: {OUT_ICO} ({OUT_ICO.stat().st_size // 1024}KB)")
    print(f"          {OUT_PNG}")

    if "--preview" in sys.argv:
        pad = 8
        width = sum(s + pad for s in SIZES) + pad
        sheet = Image.new("RGBA", (width, 256 + pad * 2), (45, 45, 55, 255))
        x = pad
        for s, f in zip(SIZES, frames):
            sheet.alpha_composite(f, (x, pad + (256 - s) // 2))
            x += s + pad
        out = ROOT / "docs" / "icon_preview.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.convert("RGB").save(out)
        print(f"見本: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
