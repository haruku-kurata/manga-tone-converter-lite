#!/usr/bin/env python3
"""写真・3Dレンダーを白黒漫画原稿（線画＋網点トーン＋ベタ）へ一括変換する道具。

依存: Python 3.10+, Pillow, NumPy（いずれも一般的な配布物）。
設計方針:
- 同じプリセットをフォルダ全体に適用し、コマ間でトーン濃度が揃うこと
  （画像ごとの自動正規化をしない。固定しきい値で階調を切る）
- 出力は線画 / トーン / ベタ / 合成を分離し、描画ソフトで直せること
- 網点は45度のAMスクリーンで、印刷解像度（dpi）と線数（lpi）から決めること
- ローカル完結（画像を外部へ送らない）
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter


# ---------------------------------------------------------------- presets
@dataclass
class Preset:
    name: str
    # 階調の切り分け（0=黒, 1=白）。上から順に (下限, 網点濃度%)。
    # 下限未満の最暗部はベタになる。
    bands: list[tuple[float, float]]
    beta_below: float          # これ未満はベタ（真っ黒）
    line_threshold: float      # 線抽出の感度（小さいほど線が増える）
    line_width: int            # 線の太さ（出力解像度での膨張回数）
    lpi: float                 # 網点の線数
    gamma: float = 1.0
    smooth_radius: float = 2.0
    min_line_area: int = 24    # これ未満の線の塊はノイズとして除去


PRESETS: dict[str, Preset] = {
    # 標準: 背景・3Dレンダー・実写真向け。トーン3段＋ベタ。
    # 実写真は3Dレンダーより暗部が多く、そのままではベタに潰れるため、
    # 固定ガンマで持ち上げてから切る（画像ごとの自動正規化はしないので
    # コマ間の濃さは揃ったまま）。2026-12-26 実写真3枚で調整。
    "standard": Preset(
        name="standard",
        bands=[(0.82, 0.0), (0.68, 10.0), (0.54, 24.0), (0.44, 42.0)],
        beta_below=0.11, line_threshold=0.05, line_width=0, lpi=60.0,
        gamma=1.25, min_line_area=32,
    ),
    # 淡い: 少女漫画・日常シーン向け。ベタ少なめ、網点細かめ
    "light": Preset(
        name="light",
        bands=[(0.86, 0.0), (0.72, 10.0), (0.58, 22.0), (0.46, 38.0)],
        beta_below=0.12, line_threshold=0.08, line_width=0, lpi=70.0,
        gamma=1.30, min_line_area=64,
    ),
    # 濃い: 劇画・夜景向け。ベタ多め、線太め
    "dark": Preset(
        name="dark",
        bands=[(0.74, 8.0), (0.56, 25.0), (0.42, 45.0), (0.30, 65.0)],
        beta_below=0.24, line_threshold=0.055, line_width=1, lpi=55.0,
        gamma=1.05, min_line_area=48,
    ),
    # 線画のみ: トーンなし（自分でトーンを貼る人向け）
    "lineonly": Preset(
        name="lineonly",
        bands=[(0.0, 0.0)],
        beta_below=-1.0, line_threshold=0.05, line_width=1, lpi=60.0,
    ),
}


# ---------------------------------------------------------------- pipeline
def load_luminance(path: Path, scale: int) -> tuple[np.ndarray, tuple[int, int]]:
    img = Image.open(path).convert("RGB")
    orig_size = img.size
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale),
                         Image.LANCZOS)
    arr = np.asarray(img).astype(np.float32) / 255.0
    # Rec.709 輝度
    lum = arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    return lum, orig_size


def edge_preserving_smooth(lum: np.ndarray, radius: float) -> np.ndarray:
    """質感を潰して面の階調を平らにする。

    半分に縮小して強いメディアンを掛けてから戻すことで、
    ノイズ由来の階調境界のざらつき（トーンのまだら）を抑える。
    """
    # 半分に縮小してからメディアンを掛ける（全解像度だと遅く、
    # 階調を平らにする目的では結果はほぼ変わらない）
    h, w = lum.shape
    img = Image.fromarray((lum * 255).astype(np.uint8))
    img = img.resize((max(w // 2, 1), max(h // 2, 1)), Image.BILINEAR)
    img = img.filter(ImageFilter.MedianFilter(size=5))
    img = img.filter(ImageFilter.GaussianBlur(radius=radius))
    img = img.resize((w, h), Image.BILINEAR)
    return np.asarray(img).astype(np.float32) / 255.0


def extract_lines(lum: np.ndarray, preset: Preset) -> np.ndarray:
    """XDoG＋勾配で輪郭線を抽出する。戻り値は bool（True=線）。"""
    # 実写真の質感（葉・本の背・レンガ等）対策は、しきい値と
    # min_line_area の調整で行う（メディアン前処理は遅い割に差が小さかった）
    img = Image.fromarray((lum * 255).astype(np.uint8))
    g1 = np.asarray(img.filter(ImageFilter.GaussianBlur(0.8)),
                    dtype=np.float32) / 255.0
    g2 = np.asarray(img.filter(ImageFilter.GaussianBlur(2.4)),
                    dtype=np.float32) / 255.0
    xdog = g1 - 0.98 * g2  # 輪郭で負に振れる

    gy, gx = np.gradient(g1)
    grad = np.hypot(gx, gy)

    # 適応しきい値: 輪郭が密集する場所ほど感度を下げる。
    # 密集室内で線同士が潰れて黒面になるのを防ぐ。
    # 密度は縮小→拡大の平滑化で求める（固定規則なのでコマ間でも揃う）。
    h, w = lum.shape
    dens_img = Image.fromarray(
        ((grad > preset.line_threshold) * 255).astype(np.uint8))
    dens = np.asarray(
        dens_img.resize((max(w // 16, 1), max(h // 16, 1)),
                        Image.BILINEAR).resize((w, h), Image.BILINEAR),
        dtype=np.float32) / 255.0
    thresh = preset.line_threshold * (1.0 + 0.8 * dens)

    lines = (xdog < -thresh * 0.35) | (grad > thresh)

    # 細線化: 勾配方向の極大だけを残し、太い線の芯だけにする
    horiz = np.abs(gx) >= np.abs(gy)
    keep_h = np.ones_like(lines)
    keep_h[:, 1:-1] = (grad[:, 1:-1] >= grad[:, :-2]) & \
                      (grad[:, 1:-1] >= grad[:, 2:])
    keep_v = np.ones_like(lines)
    keep_v[1:-1, :] = (grad[1:-1, :] >= grad[:-2, :]) & \
                      (grad[1:-1, :] >= grad[2:, :])
    lines &= np.where(horiz, keep_h, keep_v)

    # 強い輪郭（しきい値の2倍超）は、後で疎な場所だけ太くする。
    # v2は細線化で線が弱くなりすぎた（街路の線面積率1.9%）ため、
    # 車・建物の主輪郭に主張を戻す。密集部で太くすると潰れるので
    # 局所密度が低い場所に限る（2026-12-29 第2ラウンド）。
    strong = lines & (grad > thresh * 2.0)

    # 小さい塊（質感ノイズ）を除去
    labeled, n = label_components(lines)
    if n:
        sizes = np.bincount(labeled.ravel(), minlength=n + 1)
        keep = sizes >= preset.min_line_area
        keep[0] = False
        lines = keep[labeled]
        strong &= lines
    lines |= dilate(strong) & (dens < 0.35)

    for _ in range(preset.line_width):
        lines = dilate(lines)
    return lines


def label_components(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """8近傍の連結成分ラベリング（行ランレングス＋Union-Find）。

    SciPy依存をなくすための自前実装。戻り値は (ラベル配列, 成分数)。
    ラベル番号は根の番号で、欠番がありうる。
    """
    h, w = mask.shape
    parent = [0]

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    labels = np.zeros((h, w), dtype=np.int32)
    prev_runs: list[tuple[int, int, int]] = []
    for y in range(h):
        row = mask[y]
        d = np.diff(row.astype(np.int8))
        starts = np.flatnonzero(d == 1) + 1
        ends = np.flatnonzero(d == -1) + 1
        if row[0]:
            starts = np.concatenate(([0], starts))
        if row[-1]:
            ends = np.concatenate((ends, [w]))
        cur: list[tuple[int, int, int]] = []
        pi = 0
        for s, e in zip(starts.tolist(), ends.tolist()):
            lab_id: int | None = None
            while pi < len(prev_runs) and prev_runs[pi][1] < s - 1:
                pi += 1
            j = pi
            while j < len(prev_runs) and prev_runs[j][0] <= e:
                other = prev_runs[j][2]
                if lab_id is None:
                    lab_id = other
                else:
                    ra, rb = find(lab_id), find(other)
                    if ra != rb:
                        parent[max(ra, rb)] = min(ra, rb)
                j += 1
            if lab_id is None:
                lab_id = len(parent)
                parent.append(lab_id)
            labels[y, s:e] = lab_id
            cur.append((s, e, lab_id))
        prev_runs = cur
    roots = np.array([find(i) for i in range(len(parent))], dtype=np.int32)
    return roots[labels], len(parent) - 1


def dilate(mask: np.ndarray) -> np.ndarray:
    """3x3膨張を1回。"""
    out = mask.copy()
    out[1:, :] |= mask[:-1, :]
    out[:-1, :] |= mask[1:, :]
    out[:, 1:] |= mask[:, :-1]
    out[:, :-1] |= mask[:, 1:]
    out[1:, 1:] |= mask[:-1, :-1]
    out[1:, :-1] |= mask[:-1, 1:]
    out[:-1, 1:] |= mask[1:, :-1]
    out[:-1, :-1] |= mask[1:, 1:]
    return out


def screentone(shape: tuple[int, int], coverage: np.ndarray,
               dpi: float, lpi: float) -> np.ndarray:
    """45度AM網点。coverage は 0..1 の濃度マップ。戻り値 bool（True=黒点）。"""
    h, w = shape
    cell = max(dpi / lpi, 2.0)  # 網点1マスのピクセル数
    # 45度回転座標でのマス中心からの距離^2 を1回だけ作る。
    # u は (x+y)、v は (y-x) だけに依存するので、全面の座標配列は作らない。
    k = np.float32(np.cos(np.pi / 4) / cell)
    xs = np.arange(w, dtype=np.float32)[None, :]
    ys = np.arange(h, dtype=np.float32)[:, None]
    u = (xs + ys) * k
    u -= np.round(u)
    np.abs(u, out=u)
    u *= u
    v = (ys - xs) * k
    v -= np.round(v)
    np.abs(v, out=v)
    v *= v
    u += v
    dist2 = u
    # 濃度→半径^2（面積比 = pi*r^2）のしきい値を256段LUTで引く。
    # coverage は工程上 uint8/255 に量子化済みなので、この引き方は正確。
    # 濃度50%超は白点が残る形になるよう反転する。
    levels = np.arange(256, dtype=np.float32) / 255.0
    lut = np.where(levels <= 0.5, levels, 1.0 - levels) / np.pi
    idx = np.rint(coverage * 255).astype(np.uint8)
    dots = dist2 < lut[idx]
    dots ^= coverage > 0.5
    dots &= coverage > 0
    return dots


def tone_layers(lum: np.ndarray, preset: Preset,
                dpi: float) -> tuple[np.ndarray, np.ndarray]:
    """(トーン bool, ベタ bool) を返す。階調は固定しきい値で切る。"""
    flat = edge_preserving_smooth(lum, preset.smooth_radius)
    if preset.gamma != 1.0:
        flat = np.clip(flat, 0, 1) ** (1.0 / preset.gamma)

    coverage = np.zeros_like(flat)
    bands = sorted(preset.bands, key=lambda b: -b[0])
    for i, (floor, density) in enumerate(bands):
        ceil = bands[i - 1][0] if i > 0 else 1.01
        mask = (flat >= floor) & (flat < ceil)
        coverage[mask] = density / 100.0
    # 最下段より暗い部分（ベタ未満でない範囲）は最濃トーン
    if bands:
        darkest_floor, darkest_density = bands[-1]
        mask = (flat < darkest_floor) & (flat >= preset.beta_below)
        coverage[mask] = max(darkest_density, 45.0) / 100.0 \
            if darkest_density > 0 else 0.0

    # 空・壁など平坦で明るい面のトーン抑制:
    # 局所の明暗差が小さい明部は、階調上トーン帯でも白く抜く。
    # 固定規則なので画像ごとの正規化にはならず、コマ間の濃さは揃う。
    h0, w0 = flat.shape
    small = Image.fromarray((flat * 255).astype(np.uint8)).resize(
        (max(w0 // 8, 1), max(h0 // 8, 1)), Image.BILINEAR)
    local_mean = np.asarray(small.resize((w0, h0), Image.BILINEAR),
                            dtype=np.float32) / 255.0
    local_var = np.asarray(
        Image.fromarray(
            (((flat - local_mean) ** 2) * 255).astype(np.uint8)).resize(
            (max(w0 // 8, 1), max(h0 // 8, 1)), Image.BILINEAR).resize(
            (w0, h0), Image.BILINEAR), dtype=np.float32) / 255.0
    flat_area = local_var < 0.0012
    coverage[flat_area & (flat > 0.72)] = 0.0
    cap = flat_area & (flat > 0.60)
    coverage[cap] = np.minimum(coverage[cap], 0.10)

    beta = flat < preset.beta_below
    # 階調マップのまだら（ノイズで境界を跨いだ点）をメディアンで均す。
    # 半分に縮小して処理し、細部を潰しすぎないようにする。
    h, w = coverage.shape
    cov_img = Image.fromarray((coverage * 255).astype(np.uint8))
    cov_small = cov_img.resize((max(w // 2, 1), max(h // 2, 1)),
                               Image.NEAREST)
    cov_small = cov_small.filter(ImageFilter.MedianFilter(size=5))
    coverage = np.asarray(cov_small.resize((w, h), Image.NEAREST),
                          dtype=np.float32) / 255.0
    beta_img = Image.fromarray((beta * 255).astype(np.uint8))
    beta_small = beta_img.resize((max(w // 2, 1), max(h // 2, 1)),
                                 Image.NEAREST)
    beta_small = beta_small.filter(ImageFilter.MedianFilter(size=5))
    beta = np.asarray(beta_small.resize((w, h), Image.NEAREST)) > 127
    tone = screentone(flat.shape, coverage, dpi, preset.lpi) & ~beta
    return tone, beta


# ---------------------------------------------------------------- PSD出力
def _pascal_string(s: str, pad_to: int = 4) -> bytes:
    raw = s.encode("ascii", "replace")[:255]
    out = bytes([len(raw)]) + raw
    while len(out) % pad_to:
        out += b"\x00"
    return out


def write_psd(path: Path, layers: list[tuple[str, np.ndarray]]) -> None:
    """レイヤー付きPSD（グレースケール・無圧縮）を書く最小実装。

    layers: (名前, uint8配列)。下から順に渡す。
    互換性のため合成画像（merged）も含める。
    """
    h, w = layers[0][1].shape
    # 合成: 乗算（白地に黒を重ねる）
    merged = np.full((h, w), 255, dtype=np.uint16)
    for _, arr in layers:
        merged = merged * arr.astype(np.uint16) // 255
    merged = merged.astype(np.uint8)

    def packbits(row: np.ndarray) -> bytes:
        # ラン境界をNumPyで一括検出し、ラン単位でだけPythonループを回す
        # （1バイトずつ回す旧実装がPSD書き出しの主ボトルネックだった）
        n = len(row)
        if n == 0:
            return b""
        bounds = np.flatnonzero(np.diff(row)) + 1
        starts = np.concatenate(([0], bounds))
        ends = np.concatenate((bounds, [n]))
        out = bytearray()
        pos = 0

        def emit_literal(s: int, e: int) -> None:
            while s < e:
                chunk = e - s
                if chunk > 128:
                    chunk = 128
                out.append(chunk - 1)
                out.extend(row[s:s + chunk].tobytes())
                s += chunk

        # 長いラン（>=3）だけをPythonで回し、その間はリテラルとして一括で出す。
        # 網点行のように短いランが続く行でもループ回数が増えない。
        long_runs = np.flatnonzero((ends - starts) >= 3)
        for idx in long_runs.tolist():
            s, e = int(starts[idx]), int(ends[idx])
            if s > pos:
                emit_literal(pos, s)
            run = e - s
            while run >= 3:
                chunk = run if run <= 128 else 128
                # 128で割った余りが1〜2にならないよう調整する
                if run - chunk in (1, 2):
                    chunk -= 3 - (run - chunk)
                out += bytes([257 - chunk, int(row[s])])
                run -= chunk
            pos = e - run
        if pos < n:
            emit_literal(pos, n)
        return bytes(out)

    def channel_data(arr: np.ndarray) -> bytes:
        rows = [packbits(arr[y]) for y in range(arr.shape[0])]
        counts = b"".join(struct.pack(">H", len(r)) for r in rows)
        return struct.pack(">H", 1) + counts + b"".join(rows)  # 1=RLE

    layer_records = b""
    layer_images = b""
    for name, arr in layers:
        data = channel_data(arr)
        layer_records += struct.pack(">iiii", 0, 0, h, w)
        layer_records += struct.pack(">H", 1)                    # チャンネル数
        layer_records += struct.pack(">hI", 0, len(data))        # id, 長さ
        layer_records += b"8BIM" + b"norm"                      # ブレンド
        layer_records += bytes([255, 0, 0, 0])                  # 不透明度等
        extra = struct.pack(">I", 0) + struct.pack(">I", 0)      # マスク/合成範囲
        extra += _pascal_string(name)
        layer_records += struct.pack(">I", len(extra)) + extra
        layer_images += data

    layer_info = struct.pack(">h", len(layers)) + layer_records + layer_images
    if len(layer_info) % 2:
        layer_info += b"\x00"
    layer_mask = struct.pack(">I", len(layer_info)) + layer_info
    layer_mask += struct.pack(">I", 0)  # グローバルレイヤーマスクなし

    out = b"8BPS" + struct.pack(">H", 1) + b"\x00" * 6
    out += struct.pack(">H", 1)              # チャンネル数（グレー）
    out += struct.pack(">II", h, w)
    out += struct.pack(">HH", 8, 1)          # 8bit, グレースケール
    out += struct.pack(">I", 0)              # カラーモードデータ
    out += struct.pack(">I", 0)              # 画像リソース
    out += struct.pack(">I", len(layer_mask)) + layer_mask
    out += channel_data(merged)
    path.write_bytes(out)


# ---------------------------------------------------------------- main処理
@dataclass
class Result:
    src: str
    size: list[int]
    seconds: float
    outputs: list[str] = field(default_factory=list)


def convert_one(src: Path, out_dir: Path, preset: Preset, scale: int,
                dpi: float, psd: bool, lite: bool = False) -> Result:
    t0 = time.perf_counter()
    lum, orig = load_luminance(src, scale)
    lines = extract_lines(lum, preset)
    tone, beta = tone_layers(lum, preset, dpi)

    def to_img(mask: np.ndarray) -> np.ndarray:
        return np.where(mask, 0, 255).astype(np.uint8)

    composite = lines | tone | beta
    stem = src.stem
    outputs = []
    # Lite版は合成＋線画のみ（トーン/ベタ層とPSDは有料版）
    layers_out = [("line", lines), ("manga", composite)] if lite else \
        [("line", lines), ("tone", tone), ("beta", beta),
         ("manga", composite)]
    for suffix, mask in layers_out:
        p = out_dir / f"{stem}_{suffix}.png"
        # 二値PNGで保存（印刷原稿として正しく、保存も速い）
        Image.fromarray(to_img(mask), mode="L").convert("1").save(
            p, dpi=(dpi, dpi))
        outputs.append(p.name)
    if psd:
        p = out_dir / f"{stem}.psd"
        write_psd(p, [("tone", to_img(tone)), ("beta", to_img(beta)),
                      ("line", to_img(lines))])
        outputs.append(p.name)
    return Result(src=src.name, size=[lum.shape[1], lum.shape[0]],
                  seconds=round(time.perf_counter() - t0, 3),
                  outputs=outputs)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="写真・3Dレンダーを白黒漫画原稿へ一括変換")
    ap.add_argument("input", help="入力画像、または画像フォルダ")
    ap.add_argument("-o", "--out", default="manga_out", help="出力フォルダ")
    ap.add_argument("-p", "--preset", default="standard",
                    choices=sorted(PRESETS), help="プリセット")
    ap.add_argument("--scale", type=int, default=2,
                    help="出力倍率（印刷向けに拡大。既定2倍）")
    ap.add_argument("--dpi", type=float, default=600.0,
                    help="出力解像度dpi（網点の細かさに影響。既定600）")
    ap.add_argument("--no-psd", action="store_true",
                    help="PSDレイヤー出力をしない")
    ap.add_argument("--lite", action="store_true",
                    help="無料Lite版モード（standardのみ・等倍・PSDなし・"
                         "合成＋線画のみ・1枚ずつ）")
    args = ap.parse_args(argv)

    src = Path(args.input)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.lite:
        # Liteの制限はここで固定する（引数で上書きできない）
        args.preset = "standard"
        args.scale = 1
        args.no_psd = True
        if src.is_dir():
            print("Lite版は1枚ずつの変換です。フォルダ一括・プリセット全種・"
                  "2倍出力・PSD層分離は有料版の機能です。", file=sys.stderr)
            return 2
    preset = PRESETS[args.preset]

    if src.is_dir():
        targets = sorted(p for p in src.iterdir()
                         if p.suffix.lower() in {".png", ".jpg", ".jpeg",
                                                 ".webp", ".bmp"})
    else:
        targets = [src]
    if not targets:
        print("対象画像がありません", file=sys.stderr)
        return 1

    results = []
    for p in targets:
        r = convert_one(p, out_dir, preset, args.scale, args.dpi,
                        psd=not args.no_psd, lite=args.lite)
        results.append(r)
        print(f"{r.src}: {r.size[0]}x{r.size[1]}px {r.seconds}s "
              f"-> {', '.join(r.outputs)}")
    (out_dir / "report.json").write_text(
        json.dumps({"edition": "lite" if args.lite else "full",
                    "preset": preset.name, "scale": args.scale,
                    "dpi": args.dpi,
                    "results": [r.__dict__ for r in results]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    total = sum(r.seconds for r in results)
    print(f"完了: {len(results)}枚 合計{total:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
