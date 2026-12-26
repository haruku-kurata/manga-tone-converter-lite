# 漫画トーン変換 無料Lite版（manga-tone-converter-lite）

写真や3Dレンダーを、白黒漫画の背景原稿（線画＋網点トーン＋ベタ）に変換する、
ローカルで動く小さな道具です。画像は外部に送信されません。

Convert photos and 3D renders into black-and-white manga background line art
with halftone screentone, locally in Python. Keywords: manga, screentone,
halftone, line art, background, doujin, comic.

向いている対象は、街路・建築・小物・3Dレンダーの背景です。
細部が密集した室内（本棚など）と顔のアップは不得意です。
変換結果は背景の下絵として使う想定で、そのまま完成原稿になる保証はありません。

![変換前後](cover-lite.png)

## 無料Lite版の制限

- standardプリセットのみ、等倍出力、1枚ずつ
- 出力は合成＋線画PNG（二値、600dpi情報付き）
- フォルダ一括・プリセット全種・2倍出力・層分離PSDは有料版（980円予定、未発売）の機能です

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

## 見本

`samples/` に、パブリックドメイン写真の変換前後を同梱しています。
入手元とライセンスは `SAMPLE_LICENSES.md` を参照してください。

## 利用条件

- 変換した画像は商用・同人を問わず自由に利用できます。クレジット表記は不要です。
- この道具自体の再配布・転売は禁止です（`LICENSE.txt` 参照）。
- サポートはREADMEの範囲で完結します。個別対応は行いません。

## 配布

無料Lite版はBOOTHでも配布しています: https://small-server-ops.booth.pm/items/9519385
