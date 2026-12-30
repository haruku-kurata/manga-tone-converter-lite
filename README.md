# 漫画トーン変換 無料Lite版（manga-tone-converter-lite）

写真や3Dレンダーを、白黒漫画の背景原稿（線画＋網点トーン＋ベタ）に変換する、
ローカルで動く小さな道具です。画像は外部に送信されません。

向いている対象は、街路・建築・小物・3Dレンダーの背景です。
細部が密集した室内（本棚など）と顔のアップは不得意です。
変換結果は背景の下絵として使う想定で、そのまま完成原稿になる保証はありません。

![変換前後](cover-lite.png)

## 無料でできること

- standardプリセット、等倍出力、1枚ずつの変換（`manga_convert_lite.py`）
- 出力は合成＋線画PNG（二値、600dpi情報付き）
- 同梱の `manga_convert.py` には、フォルダ一括・倍率指定・層分離PSDの処理も含まれます。
  CLIを使える人は、そのまま試せます。

## 有料版について

有料版（980円上限の目安、未発売）は、機能を囲い込むものではありません。
出す場合は、CLIを使わない人向けの導入のしやすさ、固定トーンの品質、
日本語手引き、Windowsでの実動作確認といった「手間と品質の差」で判断できる形にします。
その差が実証できなければ、本編制作は止めます（14日判定: 2027-01-09以降）。

## 使い方

必要なもの: Python 3.10以上、Pillow、NumPy

```
pip install pillow numpy
python manga_convert_lite.py photo.jpg -o out
```

Windowsでは、Pythonインストール時に「Add python.exe to PATH」にチェックを入れ、
`py -m pip install pillow numpy` を一度実行したあと、
画像ファイルを `convert_lite.bat` にドラッグ＆ドロップしてください。
結果は `manga_out` フォルダに出ます。

## 利用条件

- 変換した画像は商用・同人を問わず自由に利用できます。クレジット表記は不要です。
- この道具自体の再配布・転売は禁止です（`LICENSE.txt` 参照）。
- サポートはREADMEの範囲で完結します。個別対応は行いません。

## 配布

無料Lite版はBOOTHでも配布しています: https://small-server-ops.booth.pm/items/9519385

## 関連ツール

- 同人誌 入稿前チェックツール 無料Lite版: PNG原稿フォルダを全ページ一括で検査し、寸法・解像度・色混入・欠番などを一覧化します。https://small-server-ops.booth.pm/items/9572818
