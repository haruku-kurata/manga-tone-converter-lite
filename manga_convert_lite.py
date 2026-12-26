#!/usr/bin/env python3
"""漫画原稿コンバーター 無料Lite版の起動ファイル。

Lite版の制限: standardプリセットのみ / 等倍出力 / PSDなし /
合成＋線画PNGのみ / 1枚ずつ。
フォルダ一括・プリセット全種・2倍出力・PSD層分離は有料版の機能です。
"""
import sys

from manga_convert import main

if __name__ == "__main__":
    raise SystemExit(main(["--lite", *sys.argv[1:]]))
