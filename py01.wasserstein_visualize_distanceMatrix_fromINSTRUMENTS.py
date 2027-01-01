#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
距離行列 -> ヒートマップ（PNG + SVG）

距離行列スクリプト（wav群 -> Wasserstein距離行列）と設定を揃えた可視化スクリプト。

WASSERSTEIN_MODE = ""  : L1, L2, lbL1, lbL2 の全モードを順に処理する
WASSERSTEIN_MODE = "L1" 等 : 指定モードのみ

入力 : {OUT_DIR_PREFIX}_{mode}[_f0-{LOG_F0_HZ}Hz]/distance_matrix_raw.csv
出力 : {COLORMAP_DIR_PREFIX}_{mode}[_f0-{LOG_F0_HZ}Hz]/
         distance_matrix_selected.csv
         distance_matrix_selected_heatmap.png
         distance_matrix_selected_heatmap.svg

並び順・グループ名は距離行列の行名（"group/filename"）だけから決める。
file_info.csv は行名との照合（古いファイルとの取り違え検出）にのみ使う。
"""

import os
import sys
import traceback

import numpy as np
import pandas as pd

import matplotlib.pyplot as plt


# ==================================================
# 設定（距離行列スクリプトと共通）
# ==================================================

# "" : L1, L2, lbL1, lbL2 の全モード
# "L1" / "L2" / "lbL1" / "lbL2" : 指定モードのみ
WASSERSTEIN_MODE = ""

ALL_MODES = ["L1", "L2", "lbL1", "lbL2"]

LOG_F0_HZ = 20.0

# 距離行列スクリプトの OUT_DIR_PREFIX と同じ値にする
OUT_DIR_PREFIX = "./distanceMatrix"

# ヒートマップの出力先
COLORMAP_DIR_PREFIX = "./colormap"

TARGET_DIRS = [
    "picc",
    "fl",
    "fl_lip-tight",
    "altofl",
    "bassfl",
    "kbfl",
    "ob",
    "ob-zuleger",
    "ob-triebert",
    "ci",
    "ci-zuleger",
    "ci",
    "cl-inEs",
    "cl-inEs_alternativefingerings",
    "cl-inB",
    "cl-inA",
    "basscl",
    "fg",
    "hr_tube-F",
    "hr_tube-B",
    "hr_bell-cuivre_tube-F",
    "hr_bell-cuivre_tube-B",
    "hr_bell-straightMute_tube-F",
    "hr_bell-straightMute_tube-B",
    "hr_bell-gestopftMute_tube-F",
    "hr_bell-gestopftMute_tube-B",
    "hr-natural_hand-open_tube-B-basso-1",
    "hr-natural_hand-open_tube-B-basso-2",
    "hr-natural_hand-open_tube-C-basso",
    "hr-natural_hand-open_tube-Des",
    "hr-natural_hand-open_tube-D",
    "hr-natural_hand-open_tube-Es",
    "hr-natural_hand-open_tube-E",
    "hr-natural_hand-open_tube-F",
    "hr-natural_hand-open_tube-Ges",
    "hr-natural_hand-open_tube-G",
    "hr-natural_hand-open_tube-As",
    "hr-natural_hand-open_tube-A",
    "hr-natural_hand-open_tube-B-alto",
    "hr-natural_hand-open_tube-C-alto",
    "hr-natural_hand-halfopen_tube-B-basso",
    "hr-natural_hand-close_tube-B-basso",
    "tp_in-C",
    "tp_in-B",
    "tp_in-C_bell-straightMute",
    "tp_in-B_bell-straightMute",
    "tenortrb",
    "tenortrb_mute-straight",
    "basstrb",
    "basstrb_mute-straight",
    "basstrb_mute-straightMetal",
    "basstrb_mute-cup",
    "basstrb_mute-harmonNOstemOPENED",
    "basstrb_mute-harmonNOstemCLOSED",
    "basstrb_mute-harmonStemmedOPENED",
    "basstrb_mute-harmonStemmedCLOSED",
    "basstrb_mute-bucket",
    "basstrb_tube-F",
    "basstrb_tube-F_mute-harmonNOstemOPENED",
    "basstrb_tube-F_mute-harmonNOstemCLOSED",
    "basstrb_tube-F_mute-straightMetal",
    "basstrb_tube-F_mute-bucket",
    "basstrb_tube-Ges",
    "basstrb_tube-D",
    "va",
    "gauss_sigma-002.5%",
    "gauss_FWHM-wholetone",
    "gauss_FWHM-halftone",
    "gauss_FWHM-quartertone",
    "gauss_FWHM-eighthtone",
    "gauss_FWHM-sixteenthtone",
]


# ==================================================
# 表示するグループ
#
# [] なら距離行列に含まれる全グループ
#
# 例：
# DISPLAY_GROUPS = ["bassfl"]
#
# DISPLAY_GROUPS = [
#     "bassfl",
#     "gauss_sigma-002.5%"
# ]
# ==================================================

DISPLAY_GROUPS = [
    "picc",
    "fl",
    "fl_lip-tight",
    "altofl",
    "bassfl",
    "kbfl",
    "ob",
    "ob-zuleger",
    "ob-triebert",
    "ci",
    "ci-zuleger",
    "cl-inEs",
    "cl-inEs_alternativefingerings",
    "cl-inB",
    "cl-inA",
    "basscl",
    "fg",
    "hr_tube-F",
    "hr_tube-B",
    "hr_bell-cuivre_tube-F",
    "hr_bell-cuivre_tube-B",
    "hr_bell-straightMute_tube-F",
    "hr_bell-straightMute_tube-B",
    "hr_bell-gestopftMute_tube-F",
    "hr_bell-gestopftMute_tube-B",
    "hr-natural_hand-open_tube-B-basso-1",
    "hr-natural_hand-open_tube-B-basso-2",
    "hr-natural_hand-open_tube-C-basso",
    "hr-natural_hand-open_tube-Des",
    "hr-natural_hand-open_tube-D",
    "hr-natural_hand-open_tube-Es",
    "hr-natural_hand-open_tube-E",
    "hr-natural_hand-open_tube-F",
    "hr-natural_hand-open_tube-Ges",
    "hr-natural_hand-open_tube-G",
    "hr-natural_hand-open_tube-As",
    "hr-natural_hand-open_tube-A",
    "hr-natural_hand-open_tube-B-alto",
    "hr-natural_hand-open_tube-C-alto",
    "hr-natural_hand-halfopen_tube-B-basso",
    "hr-natural_hand-close_tube-B-basso",
    "tp_in-C",
    "tp_in-B",
    "tp_in-C_bell-straightMute",
    "tp_in-B_bell-straightMute",
    "tenortrb",
    "tenortrb_mute-straight",
    "basstrb",
    "basstrb_mute-straight",
    "basstrb_mute-straightMetal",
    "basstrb_mute-cup",
    "basstrb_mute-harmonNOstemOPENED",
    "basstrb_mute-harmonNOstemCLOSED",
    "basstrb_mute-harmonStemmedOPENED",
    "basstrb_mute-harmonStemmedCLOSED",
    "basstrb_mute-bucket",
    "basstrb_tube-F",
    "basstrb_tube-F_mute-harmonNOstemOPENED",
    "basstrb_tube-F_mute-harmonNOstemCLOSED",
    "basstrb_tube-F_mute-straightMetal",
    "basstrb_tube-F_mute-bucket",
    "basstrb_tube-Ges",
    "basstrb_tube-D",
    "va",
    # "gauss_sigma-002.5%",
    # "gauss_FWHM-wholetone",
    # "gauss_FWHM-halftone",
    # "gauss_FWHM-quartertone",
    # "gauss_FWHM-eighthtone",
    "gauss_FWHM-sixteenthtone",
]


# ==================================================
# 表示する個別音源
#
# [] なら個別指定なし
#
# group_name/filename の形式で指定する。
#
# 例：
#
# DISPLAY_FILES = [
#     "bassfl/fl000_C3.wav",
#     "bassfl/fl001_Cis3.wav"
# ]
#
# グループ指定と併用可能。
# ==================================================

DISPLAY_FILES = [
]


# ==================================================
# ヒートマップ設定
# ==================================================

SHOW_HEATMAP_VALUES = False
NUMBER_FONTSIZE = 10

# True  : 個別ファイル名を表示
# False : サブディレクトリ名（group_name）を表示
SHOW_FILE_NAMES = False

FILE_NAME_FONTSIZE = None
GROUP_NAME_FONTSIZE = 10

# グループの境目に線を引く
SHOW_GROUP_SEPARATORS = False
GROUP_SEPARATOR_COLOR = "white"
GROUP_SEPARATOR_LINEWIDTH = 0.5

COLORMAP = "viridis"
FIGSIZE = (12, 10)
PNG_DPI = 300

# True : 画面にも表示する（単一モード実行時のみ。全モード実行時は表示しない）
SHOW_PLOT = True


# ==================================================
# モード名の解釈（距離行列スクリプトと同じ規則）
# ==================================================

def parse_wasserstein_mode(mode):

    mode_lower = mode.lower()

    order = 2 if "2" in mode_lower else 1
    use_log_axis = mode_lower.startswith("lb")

    return order, use_log_axis


_MODE_ALIASES = {
    "l1": "L1",
    "l2": "L2",
    "lbl1": "lbL1",
    "lbl2": "lbL2",
    "lb1": "lbL1",
    "lb2": "lbL2",
}


def canonical_mode(mode):

    key = str(mode).strip().lower()

    # 旧形式 "lbL2_f0-20Hz" のようなディレクトリ名由来の指定も受け付ける
    key = key.split("_f0")[0]

    if key not in _MODE_ALIASES:
        raise ValueError(
            f"Unknown WASSERSTEIN_MODE {mode!r}. "
            f"Use \"\" or one of {ALL_MODES}."
        )

    return _MODE_ALIASES[key]


def modes_to_run():

    if str(WASSERSTEIN_MODE).strip() == "":
        return list(ALL_MODES)

    return [canonical_mode(WASSERSTEIN_MODE)]


def mode_suffix(mode):

    _, use_log = parse_wasserstein_mode(mode)

    return f"_f0-{LOG_F0_HZ:g}Hz" if use_log else ""


def distance_dir_for_mode(mode):

    return f"{OUT_DIR_PREFIX}_{mode}{mode_suffix(mode)}"


def colormap_dir_for_mode(mode):

    return f"{COLORMAP_DIR_PREFIX}_{mode}{mode_suffix(mode)}"


# ==================================================
# ヘルパー
# ==================================================

def group_of(name):

    return name.split("/", 1)[0]


def tick_kwargs(fontsize):

    return {} if fontsize is None else {"fontsize": fontsize}


def check_file_info(dist_dir, all_names):
    """
    file_info.csv が距離行列と同じ実行のものか確認する。
    食い違っていれば、並びがずれる原因になるのでエラーにする。
    """

    path = os.path.join(dist_dir, "file_info.csv")

    if not os.path.exists(path):
        print(f"NOTE: {path} not found; skipping consistency check.")
        return

    info = pd.read_csv(path)

    if "relative_name" not in info.columns:
        print(
            "NOTE: file_info.csv has no relative_name column; "
            "skipping consistency check."
        )
        return

    info = info.sort_values("index")

    info_names = info["relative_name"].astype(str).tolist()

    if info_names != list(all_names):

        raise RuntimeError(
            "file_info.csv does not match distance_matrix_raw.csv "
            f"({len(info_names)} vs {len(all_names)} files, or different "
            "order). They come from different runs. Re-run the distance "
            "matrix script so that both are regenerated together."
        )


def check_matrix(D, mode):

    if D.shape[0] != D.shape[1]:
        raise RuntimeError(f"Distance matrix is not square: {D.shape}")

    if not np.all(np.isfinite(D)):
        raise RuntimeError("Distance matrix contains NaN/inf.")

    diag_max = float(np.max(np.abs(np.diag(D))))

    if diag_max > 1e-9:
        print(
            f"WARNING [{mode}]: diagonal is not zero "
            f"(max |D_ii| = {diag_max:.3e})."
        )

    scale = max(float(np.max(np.abs(D))), 1e-300)
    asym = float(np.max(np.abs(D - D.T)))

    if asym > 1e-7 * scale:
        print(
            f"WARNING [{mode}]: matrix is not symmetric "
            f"(max |D - D^T| = {asym:.3e})."
        )


def group_runs(selected_names):
    """
    表示行列上で同じグループが連続している区間を返す。
    [(group_name, start, end)]  start/end は表示行列内の位置（両端含む）
    """

    runs = []

    for pos, name in enumerate(selected_names):

        g = group_of(name)

        if runs and runs[-1][0] == g:
            runs[-1][2] = pos
        else:
            runs.append([g, pos, pos])

    return [tuple(r) for r in runs]


# ==================================================
# 1つのモードを描画
# ==================================================

def run_mode(mode, show):

    dist_dir = distance_dir_for_mode(mode)
    matrix_csv = os.path.join(dist_dir, "distance_matrix_raw.csv")
    out_dir = colormap_dir_for_mode(mode)

    print()
    print("#" * 60)
    print(f"# Mode: {mode}")
    print(f"#   input : {matrix_csv}")
    print(f"#   output: {out_dir}")
    print("#" * 60)

    if not os.path.exists(matrix_csv):
        raise FileNotFoundError(matrix_csv)

    os.makedirs(out_dir, exist_ok=True)

    # ----------------------------------------------
    # 距離行列読み込み
    # ----------------------------------------------

    df = pd.read_csv(matrix_csv, index_col=0)

    all_names = [str(n) for n in df.index.tolist()]

    if [str(c) for c in df.columns] != all_names:
        raise RuntimeError(
            "Row names and column names of the distance matrix differ."
        )

    D = df.values.astype(float)

    N = len(all_names)

    print("Total files =", N)

    check_matrix(D, mode)
    check_file_info(dist_dir, all_names)

    # ----------------------------------------------
    # グループ一覧（行名から取得）
    # ----------------------------------------------

    all_groups = [group_of(n) for n in all_names]

    available_groups = []

    for g in all_groups:
        if g not in available_groups:
            available_groups.append(g)

    print()
    print("Available groups:")

    for g in available_groups:
        print(f"  {g}: {all_groups.count(g)} files")

    # ----------------------------------------------
    # 表示対象の決定
    # ----------------------------------------------

    if len(DISPLAY_GROUPS) == 0:
        selected_groups = list(available_groups)
    else:
        selected_groups = list(DISPLAY_GROUPS)

    for g in selected_groups:

        if g not in available_groups:

            raise ValueError(
                f"Unknown group: {g}\n"
                f"Available groups: {available_groups}"
            )

    name_set = set(all_names)

    for filename in DISPLAY_FILES:

        if filename not in name_set:

            raise ValueError(
                f"Unknown file: {filename}\n"
                "Check the row names of distance_matrix_raw.csv."
            )

    group_set = set(selected_groups)
    file_set = set(DISPLAY_FILES)

    # 元の距離行列の順序を維持して並べる
    selected_indices = [
        i
        for i, name in enumerate(all_names)
        if all_groups[i] in group_set or name in file_set
    ]

    if len(selected_indices) == 0:
        raise RuntimeError("No files selected.")

    selected_names = [all_names[i] for i in selected_indices]

    D_selected = D[np.ix_(selected_indices, selected_indices)]

    n_sel = len(selected_names)

    print()
    print("Selected files =", n_sel)
    print()
    print("Selected groups:")

    for g in selected_groups:

        count = sum(1 for n in selected_names if group_of(n) == g)

        print(f"  {g}: {count} files")

    if len(DISPLAY_FILES) > 0:

        print()
        print("Individually selected files:")

        for filename in DISPLAY_FILES:
            print(f"  {filename}")

    # ----------------------------------------------
    # 選択された距離行列のCSV保存
    # ----------------------------------------------

    df_selected = pd.DataFrame(
        D_selected,
        index=selected_names,
        columns=selected_names
    )

    selected_csv_path = os.path.join(
        out_dir,
        "distance_matrix_selected.csv"
    )

    df_selected.to_csv(selected_csv_path)

    print()
    print("Selected distance matrix saved:")
    print(selected_csv_path)

    # ----------------------------------------------
    # ヒートマップ
    #
    # imshow: i番目のセルの中心が座標 i になる。
    # 目盛りもすべて座標 i（グループなら区間の中央）に置く。
    # ----------------------------------------------

    fig, ax = plt.subplots(figsize=FIGSIZE)

    im = ax.imshow(
        D_selected,
        cmap=COLORMAP,
        interpolation="nearest",
        aspect="equal"
    )

    cbar = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("Distance")

    if SHOW_HEATMAP_VALUES:

        for i in range(n_sel):
            for j in range(n_sel):

                ax.text(
                    j,
                    i,
                    f"{D_selected[i, j]:.0f}",
                    ha="center",
                    va="center",
                    color="red",
                    fontsize=NUMBER_FONTSIZE
                )

    if SHOW_FILE_NAMES:

        ticks = np.arange(n_sel)

        ax.set_xticks(ticks)
        ax.set_xticklabels(
            selected_names,
            rotation=45,
            ha="right",
            **tick_kwargs(FILE_NAME_FONTSIZE)
        )

        ax.set_yticks(ticks)
        ax.set_yticklabels(
            selected_names,
            rotation=0,
            **tick_kwargs(FILE_NAME_FONTSIZE)
        )

    else:

        runs = group_runs(selected_names)

        centers = [(s + e) / 2 for _, s, e in runs]
        labels = [g for g, _, _ in runs]

        ax.set_xticks(centers)
        ax.set_xticklabels(
            labels,
            rotation=45,
            ha="right",
            **tick_kwargs(GROUP_NAME_FONTSIZE)
        )

        ax.set_yticks(centers)
        ax.set_yticklabels(
            labels,
            rotation=0,
            **tick_kwargs(GROUP_NAME_FONTSIZE)
        )

    if SHOW_GROUP_SEPARATORS:

        for _, s, _ in group_runs(selected_names)[1:]:

            edge = s - 0.5

            ax.axhline(
                edge,
                color=GROUP_SEPARATOR_COLOR,
                linewidth=GROUP_SEPARATOR_LINEWIDTH
            )
            ax.axvline(
                edge,
                color=GROUP_SEPARATOR_COLOR,
                linewidth=GROUP_SEPARATOR_LINEWIDTH
            )

    ax.set_title(f"Distance Matrix ({mode})")
    ax.set_xlabel("Files")
    ax.set_ylabel("Files")

    fig.tight_layout()

    # ----------------------------------------------
    # 保存（PNG + SVG）
    # ----------------------------------------------

    base = os.path.join(out_dir, "distance_matrix_selected_heatmap")

    png_path = base + ".png"
    svg_path = base + ".svg"

    fig.savefig(png_path, dpi=PNG_DPI)
    fig.savefig(svg_path)

    print()
    print("Distance matrix heatmap saved:")
    print(png_path)
    print(svg_path)

    if show:
        plt.show()

    plt.close(fig)

    return {
        "mode": mode,
        "out_dir": out_dir,
        "n_files": n_sel,
    }


# ==================================================
# メイン
# ==================================================

def main():

    modes = modes_to_run()

    print()
    print("Modes to run: " + ", ".join(modes))

    show = SHOW_PLOT and len(modes) == 1

    results = []
    failures = []

    for mode in modes:

        try:

            results.append(run_mode(mode, show))

        except Exception as e:

            print()
            print(
                f"!!! Mode {mode} FAILED: "
                f"{type(e).__name__}: {e}"
            )

            if len(modes) == 1:
                raise

            traceback.print_exc()

            failures.append((mode, e))

    print()
    print("=" * 60)
    print(
        "Completed."
        if not failures
        else "Finished WITH FAILURES."
    )
    print("=" * 60)

    for r in results:

        print(
            f"  {r['mode']:<5} OK    "
            f"{r['n_files']:>6} files  {r['out_dir']}"
        )

    for mode, e in failures:

        print(
            f"  {mode:<5} FAILED "
            f"{type(e).__name__}: {e}"
        )

    if failures:
        sys.exit(1)


if __name__ == "__main__":

    main()
