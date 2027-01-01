#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wav群 -> スペクトル分布 -> 1次元Wasserstein距離行列

L1 / lbL1:
    従来どおりCDF差の絶対値を積分してW1を計算する。

L2 / lbL2:
    離散スペクトル分布の分位点関数を用いてW2を厳密に計算する。
    CDF差のL2ノルムではない。

W2の計算では、2つの離散分布の累積確率境界をマージし、
分位点関数の差の二乗を全区間で積分する。
確率点のサンプリングや近似は行わない。

キャッシュ・途中再開・原子的保存・自己検証の仕組みは従来版を維持する。
"""

import os
import sys
import csv
import json
import time
import hashlib
import datetime
import shutil
import traceback

import numpy as np
import librosa
from scipy.spatial.distance import cdist

try:
    from numba import njit, prange, set_num_threads
except ImportError:
    njit = None
    prange = range
    set_num_threads = None


# ==================================================
# 設定
# ==================================================

ROOT_DIR = os.path.expanduser("./wav/")
TARGET_SR = 96000

# "" : L1, L2, lbL1, lbL2 の全モード
# "L1" / "L2" / "lbL1" / "lbL2" : 指定モードのみ
WASSERSTEIN_MODE = ""

ALL_MODES = ["L1", "L2", "lbL1", "lbL2"]

LOG_F0_HZ = 20.0

OUT_DIR_PREFIX = "./distanceMatrix"
SPECTRA_CACHE_ROOT = "./spectra_cache"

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

KEYWORD = ""

NORMALIZE_DISTANCE_MATRIX = False
REBUILD_CACHE = False
EXPORT_SPECTRA_NPY = False
PRUNE_UNUSED_SPECTRA = True

# 一度に保持するスペクトル本数
CDF_BLOCK_SIZE = 16

# W2計算に使うNumbaスレッド数
# CPU負荷が高すぎる場合は1～2に下げる。
W2_NUMBA_THREADS = 4

# 距離キャッシュ保存間隔[秒]
CHECKPOINT_SECONDS = 120

# WAVから再計算して検証するファイル数
VERIFY_FILES = 6


# ==================================================
# 内部定数
# ==================================================

CODE_VERSION = 3
SPECTRUM_VERSION = 3
TMP_MARK = ".tmp-"


# ==================================================
# Numba: 厳密な離散W2
# ==================================================

if njit is not None:

    @njit(parallel=True, cache=False)
    def pairwise_w2(A, B, x, ii, jj):
        """
        指定された分布ペアについて厳密な離散W2を計算する。

        A: (n_a, L) の確率質量配列
        B: (n_b, L) の確率質量配列
        x: (L,) の支持点座標
        ii, jj: AとBの行インデックス

        離散分布の分位点関数は、確率区間上で区分定数である。
        2つの分布の累積確率境界をマージして、

            W2^2 = integral_0^1 |Q_A(u) - Q_B(u)|^2 du

        を全区間について厳密に計算する。
        """

        n_pairs = len(ii)
        L = A.shape[1]

        result = np.empty(n_pairs, dtype=np.float64)

        for pair in prange(n_pairs):

            a = A[ii[pair]]
            b = B[jj[pair]]

            i = 0
            j = 0

            # 現在のビンまでの累積確率
            ca = a[0]
            cb = b[0]

            # 直前に積分した確率位置
            u = 0.0
            cost = 0.0

            while i < L and j < L:

                end = min(ca, cb)
                mass = end - u

                delta = x[i] - x[j]
                cost += mass * delta * delta

                u = end

                # ca, cbのうち、境界に到達した側だけ進める。
                # 両者が同じ境界なら両方進める。
                if ca <= end:

                    i += 1

                    if i < L:
                        ca += a[i]
                    else:
                        ca = 1.0

                if cb <= end:

                    j += 1

                    if j < L:
                        cb += b[j]
                    else:
                        cb = 1.0

            result[pair] = np.sqrt(max(cost, 0.0))

        return result


# ==================================================
# 原子的な書き込み
# ==================================================

def _fsync_dir(directory):

    try:
        fd = os.open(directory or ".", os.O_RDONLY)
    except OSError:
        return

    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write(path, writer, text=False):

    path = os.path.abspath(path)
    directory = os.path.dirname(path)

    os.makedirs(directory, exist_ok=True)

    tmp = f"{path}{TMP_MARK}{os.getpid()}"

    try:

        if text:

            with open(tmp, "w", encoding="utf-8", newline="") as f:
                writer(f)
                f.flush()
                os.fsync(f.fileno())

        else:

            with open(tmp, "wb") as f:
                writer(f)
                f.flush()
                os.fsync(f.fileno())

        os.replace(tmp, path)

    except BaseException:

        try:
            os.remove(tmp)
        except OSError:
            pass

        raise

    _fsync_dir(directory)


def atomic_save_npy(path, array):

    atomic_write(
        path,
        lambda f: np.save(f, array, allow_pickle=False)
    )


def atomic_save_json(path, obj):

    atomic_write(
        path,
        lambda f: json.dump(obj, f, ensure_ascii=False, indent=2),
        text=True
    )


def _pid_alive(pid):

    if pid == os.getpid():
        return True

    if os.name != "posix":
        return True

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True

    return True


def cleanup_stale_tmp(directory):

    removed = 0

    if not os.path.isdir(directory):
        return

    for dirpath, _, filenames in os.walk(directory):

        for filename in filenames:

            if TMP_MARK not in filename:
                continue

            pid_text = filename.rsplit(TMP_MARK, 1)[1]

            if not pid_text.isdigit():
                continue

            if _pid_alive(int(pid_text)):
                continue

            try:
                os.remove(os.path.join(dirpath, filename))
                removed += 1
            except OSError:
                pass

    if removed:
        print(f"Removed {removed} stale temp file(s) in {directory}")


# ==================================================
# パス判定 / SHA256
# ==================================================

def is_path_inside(path, directory):

    path = os.path.abspath(path)
    directory = os.path.abspath(directory)

    try:
        return os.path.commonpath([path, directory]) == directory
    except ValueError:
        return False


def compute_sha256(file_path, chunk_size=1024 * 1024):

    sha256 = hashlib.sha256()

    with open(file_path, "rb") as f:

        while True:

            chunk = f.read(chunk_size)

            if not chunk:
                break

            sha256.update(chunk)

    return sha256.hexdigest()


# ==================================================
# Wasserstein mode解析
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


def out_dir_for_mode(mode):

    _, use_log = parse_wasserstein_mode(mode)

    suffix = f"_f0-{LOG_F0_HZ:g}Hz" if use_log else ""

    return f"{OUT_DIR_PREFIX}_{mode}{suffix}"


# ==================================================
# スペクトル計算
# ==================================================

def compute_spectrum_distribution(file_path):

    y, sr = librosa.load(file_path, sr=None)

    if sr != TARGET_SR:

        y = librosa.resample(
            y,
            orig_sr=sr,
            target_sr=TARGET_SR
        )

    y = np.asarray(y, dtype=np.float64)

    spectrum = np.abs(np.fft.rfft(y))

    spectrum += 1e-12

    spectrum /= np.sum(spectrum, dtype=np.float64)

    return spectrum


# ==================================================
# スペクトルキャッシュ
# ==================================================

def spectra_dir():

    return os.path.join(
        SPECTRA_CACHE_ROOT,
        f"sr{TARGET_SR}_v{SPECTRUM_VERSION}"
    )


def spectrum_path(sha):

    return os.path.join(
        spectra_dir(),
        sha[:2],
        sha + ".npy"
    )


class CorruptSpectrum(Exception):

    def __init__(self, sha, name, reason):

        super().__init__(f"{name} ({sha[:12]}...): {reason}")

        self.sha = sha
        self.name = name
        self.reason = reason


def ensure_spectra(current_files, current_sha256):

    todo = {}
    unique = set()

    for item in current_files:

        sha = current_sha256[item["relative_name"]]
        unique.add(sha)

        if sha not in todo and not os.path.exists(spectrum_path(sha)):
            todo[sha] = item

    print()
    print(
        f"Spectra: reused {len(unique) - len(todo)}, "
        f"to compute {len(todo)}"
    )

    for k, (sha, item) in enumerate(todo.items(), 1):

        spectrum = compute_spectrum_distribution(item["path"])

        atomic_save_npy(
            spectrum_path(sha),
            spectrum.astype(np.float32)
        )

        del spectrum

        if k % 10 == 0 or k == len(todo):

            print(
                f"\r  spectra: {k}/{len(todo)}",
                end="",
                flush=True
            )

    if todo:
        print()


def validate_spectra(current_files, current_sha256):

    lengths = {}
    bad = []
    seen = set()

    for item in current_files:

        name = item["relative_name"]
        sha = current_sha256[name]

        if sha in seen:
            continue

        seen.add(sha)

        try:

            arr = np.load(
                spectrum_path(sha),
                mmap_mode="r",
                allow_pickle=False
            )

            if arr.ndim != 1 or arr.dtype != np.float32:
                raise ValueError("unexpected shape/dtype")

            lengths.setdefault(int(arr.shape[0]), []).append(name)

            del arr

        except Exception:

            bad.append(sha)

    return lengths, bad


def load_cdf_rows(
    indices,
    current_shas,
    current_names,
    spectrum_len,
    weight,
    k0=0
):
    """
    W1用。指定ファイルのCDFを返す。
    k0 > 0 のときは低域を捨て、残りを総和1に再正規化する。
    """

    width = spectrum_len - k0

    out = np.empty((len(indices), width), dtype=np.float64)

    scratch = np.empty(spectrum_len, dtype=np.float64) if k0 > 0 else None

    for k, gi in enumerate(indices):

        gi = int(gi)

        sha = current_shas[gi]
        name = current_names[gi]

        try:
            row = np.load(spectrum_path(sha), allow_pickle=False)
        except (OSError, ValueError, EOFError) as e:
            raise CorruptSpectrum(sha, name, f"cannot read: {e}")

        if row.shape != (spectrum_len,):
            raise CorruptSpectrum(sha, name, f"bad shape {row.shape}")

        if k0 == 0:

            np.cumsum(row, dtype=np.float64, out=out[k])
            end = out[k, -1]

        else:

            np.cumsum(row, dtype=np.float64, out=scratch)
            end = scratch[-1]

        if not (0.99 < end < 1.01):
            raise CorruptSpectrum(sha, name, f"CDF end = {end!r}")

        if k0 > 0:

            base = scratch[k0 - 1]
            kept = end - base

            if not kept > 1e-6:
                raise CorruptSpectrum(
                    sha,
                    name,
                    f"almost no energy above f0 (kept mass {kept!r})"
                )

            np.subtract(scratch[k0:], base, out=out[k])
            out[k] /= kept

        out[k] *= weight

    return out


def load_probability_rows(
    indices,
    current_shas,
    current_names,
    spectrum_len,
    k0=0
):
    """
    W2用。スペクトルを離散確率質量として読み込む。
    k0以降のビンを残し、総和1に再正規化する。
    """

    width = spectrum_len - k0

    out = np.empty((len(indices), width), dtype=np.float64)

    for k, gi in enumerate(indices):

        gi = int(gi)

        sha = current_shas[gi]
        name = current_names[gi]

        try:
            row = np.load(spectrum_path(sha), allow_pickle=False)
        except (OSError, ValueError, EOFError) as e:
            raise CorruptSpectrum(sha, name, f"cannot read: {e}")

        if row.shape != (spectrum_len,):
            raise CorruptSpectrum(sha, name, f"bad shape {row.shape}")

        p = np.asarray(row[k0:], dtype=np.float64)

        if not np.all(np.isfinite(p)) or np.any(p < 0):
            raise CorruptSpectrum(sha, name, "invalid probability values")

        total = np.sum(p, dtype=np.float64)

        if not total > 1e-12:
            raise CorruptSpectrum(
                sha, name, f"invalid probability mass: {total}"
            )

        out[k] = p / total

    return out


# ==================================================
# 距離キャッシュ状態
# ==================================================

def save_state(path, shas, D, valid, fingerprint):

    def writer(f):

        np.savez(
            f,
            shas=np.array(shas, dtype="U64"),
            D=D,
            valid=valid,
            fingerprint=np.array(json.dumps(fingerprint, sort_keys=True))
        )

    atomic_write(path, writer)


def load_state(path, fingerprint):

    if not os.path.exists(path):
        return None

    try:

        with np.load(path, allow_pickle=False) as z:

            saved_fp = json.loads(str(z["fingerprint"]))
            shas = [str(s) for s in z["shas"]]
            D = np.array(z["D"], dtype=np.float64)
            valid = np.array(z["valid"], dtype=bool)

    except Exception as e:

        print(f"WARNING: ignoring unreadable distance_state.npz: {e}")
        return None

    if saved_fp != fingerprint:

        print(
            "NOTE: distance_state.npz was made with different settings; "
            "ignored."
        )
        print(f"  saved  : {saved_fp}")
        print(f"  current: {fingerprint}")

        return None

    n = len(shas)

    if D.shape != (n, n) or valid.shape != (n, n):

        print("WARNING: distance_state.npz has inconsistent shapes; ignored.")
        return None

    valid &= valid.T
    valid &= np.isfinite(D)

    return shas, D, valid


def build_initial_matrices(current_shas, prior):

    n = len(current_shas)

    D = np.zeros((n, n), dtype=np.float64)
    valid = np.zeros((n, n), dtype=bool)

    if prior is not None:

        prior_shas, prior_D, prior_valid = prior

        prior_index = {}

        for i, sha in enumerate(prior_shas):
            prior_index.setdefault(sha, i)

        new_idx = []
        old_idx = []

        for i, sha in enumerate(current_shas):

            j = prior_index.get(sha)

            if j is not None:
                new_idx.append(i)
                old_idx.append(j)

        if new_idx:

            ni = np.asarray(new_idx, dtype=np.int64)
            oi = np.asarray(old_idx, dtype=np.int64)

            D[np.ix_(ni, ni)] = prior_D[np.ix_(oi, oi)]
            valid[np.ix_(ni, ni)] = prior_valid[np.ix_(oi, oi)]

    # SHA256が同一なら距離は0
    _, codes = np.unique(
        np.asarray(current_shas),
        return_inverse=True
    )

    same = codes[:, None] == codes[None, :]

    D[same] = 0.0
    valid[same] = True

    valid &= valid.T
    D[~valid] = 0.0

    return D, valid


# ==================================================
# W1距離計算
# ==================================================

def compute_missing_distances(
    D,
    valid,
    current_shas,
    current_names,
    spectrum_len,
    weight,
    k0,
    metric,
    state_path,
    fingerprint
):

    n = len(current_shas)
    block = CDF_BLOCK_SIZE

    total = int(np.count_nonzero(~valid)) // 2

    if total == 0:

        print("  all distances are already cached.")
        return 0

    print(f"  W1 pairs to compute: {total}")

    done = 0
    t_start = time.time()
    t_ckpt = t_start

    try:

        for bi in range(0, n, block):

            ei = min(bi + block, n)

            row_missing = ~valid[bi:ei, bi:].all(axis=1)

            if not row_missing.any():
                continue

            need_rows = np.flatnonzero(row_missing)

            row_pos = np.full(ei - bi, -1, dtype=np.int64)
            row_pos[need_rows] = np.arange(len(need_rows))

            cdf_i = load_cdf_rows(
                bi + need_rows,
                current_shas,
                current_names,
                spectrum_len,
                weight,
                k0
            )

            for bj in range(bi, n, block):

                ej = min(bj + block, n)

                missing = ~valid[bi:ei, bj:ej]

                if bj == bi:
                    missing = np.triu(missing, 1)

                if not missing.any():
                    continue

                rows = np.flatnonzero(missing.any(axis=1))
                cols = np.flatnonzero(missing.any(axis=0))

                a = cdf_i[row_pos[rows]]

                if bj == bi:

                    pos = row_pos[cols]

                    if (pos < 0).any():
                        raise RuntimeError(
                            "internal error: asymmetric validity mask"
                        )

                    b = cdf_i[pos]

                else:

                    b = load_cdf_rows(
                        bj + cols,
                        current_shas,
                        current_names,
                        spectrum_len,
                        weight,
                        k0
                    )

                sub = cdist(a, b, metric=metric)

                ii, jj = np.nonzero(missing)

                values = sub[
                    np.searchsorted(rows, ii),
                    np.searchsorted(cols, jj)
                ]

                gi = bi + ii
                gj = bj + jj

                D[gi, gj] = values
                D[gj, gi] = values

                valid[gi, gj] = True
                valid[gj, gi] = True

                done += len(ii)

                del a, b, sub

            del cdf_i

            elapsed = time.time() - t_start
            rate = done / elapsed if elapsed > 0 else 0.0
            eta = (total - done) / rate if rate > 0 else float("nan")

            print(
                f"\r  W1 distances: {done}/{total} "
                f"({100.0 * done / total:5.1f}%) "
                f"ETA {eta / 60:6.1f} min   ",
                end="",
                flush=True
            )

            if time.time() - t_ckpt >= CHECKPOINT_SECONDS:

                save_state(
                    state_path,
                    current_shas,
                    D,
                    valid,
                    fingerprint
                )

                t_ckpt = time.time()

    except BaseException:

        try:
            save_state(state_path, current_shas, D, valid, fingerprint)
        except Exception:
            pass

        raise

    print()

    return done


# ==================================================
# W2距離計算
# ==================================================

def compute_missing_w2_distances(
    D,
    valid,
    current_shas,
    current_names,
    spectrum_len,
    k0,
    coordinates,
    state_path,
    fingerprint
):
    """
    未計算ペアの厳密な離散W2を計算する。

    1つのペアについて、2つの累積確率列を同時に走査する。
    走査区間ごとに分位点関数は定数なので、区間長×座標差の二乗を加算する。
    """

    n = len(current_shas)
    block = CDF_BLOCK_SIZE

    total = int(np.count_nonzero(~valid)) // 2

    if total == 0:

        print("  all distances are already cached.")
        return 0

    print(f"  exact W2 pairs to compute: {total}")

    done = 0
    t_start = time.time()
    t_ckpt = t_start

    try:

        for bi in range(0, n, block):

            ei = min(bi + block, n)

            A = load_probability_rows(
                np.arange(bi, ei),
                current_shas,
                current_names,
                spectrum_len,
                k0
            )

            for bj in range(bi, n, block):

                ej = min(bj + block, n)

                missing = ~valid[bi:ei, bj:ej]

                if bj == bi:
                    missing = np.triu(missing, 1)

                if not missing.any():
                    continue

                ii, jj = np.nonzero(missing)

                if bj == bi:

                    B = A

                else:

                    B = load_probability_rows(
                        np.arange(bj, ej),
                        current_shas,
                        current_names,
                        spectrum_len,
                        k0
                    )

                values = pairwise_w2(
                    A,
                    B,
                    coordinates,
                    ii.astype(np.int64),
                    jj.astype(np.int64)
                )

                gi = bi + ii
                gj = bj + jj

                D[gi, gj] = values
                D[gj, gi] = values

                valid[gi, gj] = True
                valid[gj, gi] = True

                done += len(ii)

                del B, values

                elapsed = time.time() - t_start
                rate = done / elapsed if elapsed > 0 else 0.0
                eta = (total - done) / rate if rate > 0 else float("nan")

                print(
                    f"\r  W2 distances: {done}/{total} "
                    f"({100.0 * done / total:5.1f}%) "
                    f"ETA {eta / 60:6.1f} min   ",
                    end="",
                    flush=True
                )

                if time.time() - t_ckpt >= CHECKPOINT_SECONDS:

                    save_state(
                        state_path,
                        current_shas,
                        D,
                        valid,
                        fingerprint
                    )

                    t_ckpt = time.time()

            del A

    except BaseException:

        try:
            save_state(state_path, current_shas, D, valid, fingerprint)
        except Exception:
            pass

        raise

    print()

    return done


# ==================================================
# 自己検証
# ==================================================

def reference_w2(spec_a, spec_b, coordinates, k0):
    """
    Numbaを使わない独立したW2参照計算。
    離散分布の累積確率境界をPythonでマージする。
    """

    a = np.asarray(spec_a[k0:], dtype=np.float64).copy()
    b = np.asarray(spec_b[k0:], dtype=np.float64).copy()

    a /= np.sum(a, dtype=np.float64)
    b /= np.sum(b, dtype=np.float64)

    L = len(a)

    i = 0
    j = 0

    ca = a[0]
    cb = b[0]

    u = 0.0
    cost = 0.0

    while i < L and j < L:

        end = min(ca, cb)
        mass = end - u

        delta = coordinates[i] - coordinates[j]
        cost += mass * delta * delta

        u = end

        if ca <= end:

            i += 1

            if i < L:
                ca += a[i]
            else:
                ca = 1.0

        if cb <= end:

            j += 1

            if j < L:
                cb += b[j]
            else:
                cb = 1.0

    return float(np.sqrt(max(cost, 0.0)))


def reference_w1(spec_a, spec_b, use_log, df, dx_eff, k0):

    sa = np.asarray(spec_a, dtype=np.float64)[k0:]
    sb = np.asarray(spec_b, dtype=np.float64)[k0:]

    # k0>0では低域を捨てた後に再正規化する。
    if k0 > 0:

        sa = sa / np.sum(sa)
        sb = sb / np.sum(sb)

    fa = np.cumsum(sa)
    fb = np.cumsum(sb)

    diff = np.abs(fa - fb)

    if use_log:
        return float(np.sum(diff * dx_eff))

    return float(np.sum(diff) * df)


def verify_random_files(
    current_files,
    current_shas,
    D,
    order,
    use_log,
    df,
    dx_eff,
    k0,
    coordinates
):

    n = len(current_files)
    k = min(VERIFY_FILES, n)

    if k <= 0:
        return

    rng = np.random.default_rng()

    picked = sorted(
        int(i) for i in rng.choice(n, size=k, replace=False)
    )

    print()
    print(f"Verifying {k} random file(s) against fresh WAV computation...")

    fresh = {}

    for i in picked:

        spec = compute_spectrum_distribution(
            current_files[i]["path"]
        ).astype(np.float32)

        cached = np.load(
            spectrum_path(current_shas[i]),
            allow_pickle=False
        )

        err = float(
            np.sum(
                np.abs(
                    spec.astype(np.float64)
                    - cached.astype(np.float64)
                )
            )
        )

        if err > 1e-5:

            raise RuntimeError(
                "VERIFY FAILED: cached spectrum differs from fresh "
                f"computation: {current_files[i]['relative_name']} "
                f"(L1 diff {err:.3e}). Set REBUILD_CACHE=True."
            )

        fresh[i] = spec

    others = [i for i in range(n) if i not in fresh]

    if others:

        extra = rng.choice(
            others,
            size=min(10, len(others)),
            replace=False
        )

    else:

        extra = []

    checked = 0
    worst = 0.0

    def check(i, j, spec_i, spec_j):

        nonlocal checked, worst

        if order == 2:

            ref = reference_w2(
                spec_i,
                spec_j,
                coordinates,
                k0
            )

        else:

            ref = reference_w1(
                spec_i,
                spec_j,
                use_log,
                df,
                dx_eff,
                k0
            )

        got = float(D[i, j])

        err = abs(ref - got)
        rel = err / max(abs(ref), 1e-300)

        worst = max(worst, rel)
        checked += 1

        if err > max(1e-12, abs(ref) * 1e-7):

            raise RuntimeError(
                "VERIFY FAILED: "
                f"D[{current_files[i]['relative_name']}, "
                f"{current_files[j]['relative_name']}] = {got!r}, "
                f"recomputed = {ref!r}"
            )

    for a_pos, i in enumerate(picked):

        for j in picked[a_pos + 1:]:

            check(i, j, fresh[i], fresh[j])

        for j in extra:

            j = int(j)

            other = np.load(
                spectrum_path(current_shas[j]),
                allow_pickle=False
            )

            check(i, j, fresh[i], other)

    print(
        f"  OK: {checked} pair(s) match "
        f"(worst relative error {worst:.2e})"
    )


# ==================================================
# 出力
# ==================================================

def write_matrix_csv(path, names, matrix):

    def writer(f):

        w = csv.writer(f)

        w.writerow([""] + names)

        for i in range(len(names)):

            w.writerow(
                [names[i]]
                + np.asarray(matrix[i], dtype=np.float64).tolist()
            )

    atomic_write(path, writer, text=True)


def export_spectra_npy(path, current_shas, spectrum_len):

    n = len(current_shas)

    def writer(f):

        header = {
            "descr": np.lib.format.dtype_to_descr(np.dtype("<f4")),
            "fortran_order": False,
            "shape": (n, spectrum_len),
        }

        np.lib.format.write_array_header_1_0(f, header)

        for k, sha in enumerate(current_shas):

            row = np.load(spectrum_path(sha), allow_pickle=False)

            f.write(
                np.ascontiguousarray(row, dtype="<f4").tobytes()
            )

            if (k + 1) % 100 == 0 or k + 1 == n:

                print(
                    f"\r  spectra.npy: {k + 1}/{n}",
                    end="",
                    flush=True
                )

    atomic_write(path, writer)

    print()


def link_or_copy_spectra_npy(path, current_shas, spectrum_len, ctx):

    path = os.path.abspath(path)
    src = ctx.get("spectra_npy_src")

    if src and os.path.exists(src) and os.path.abspath(src) != path:

        tmp = f"{path}{TMP_MARK}{os.getpid()}"

        try:

            if os.path.exists(tmp):
                os.remove(tmp)

            os.link(src, tmp)
            os.replace(tmp, path)

            _fsync_dir(os.path.dirname(path))

            print("  spectra.npy: hard-linked from an earlier mode")

            return

        except OSError:

            try:
                os.remove(tmp)
            except OSError:
                pass

        try:

            def copier(f):

                with open(src, "rb") as g:
                    shutil.copyfileobj(g, f, 16 * 1024 * 1024)

            atomic_write(path, copier)

            print("  spectra.npy: copied from an earlier mode")

            return

        except OSError:
            pass

    export_spectra_npy(path, current_shas, spectrum_len)

    ctx["spectra_npy_src"] = path


# ==================================================
# 共通準備
# ==================================================

def prepare_inputs(modes):

    out_dirs = [out_dir_for_mode(m) for m in modes]
    out_abs_list = [os.path.abspath(d) for d in out_dirs]

    for d in out_dirs:

        os.makedirs(d, exist_ok=True)
        cleanup_stale_tmp(d)

    if os.path.isdir(SPECTRA_CACHE_ROOT):
        cleanup_stale_tmp(SPECTRA_CACHE_ROOT)

    if REBUILD_CACHE:

        print()
        print(
            "REBUILD_CACHE=True: discarding cached spectra "
            "and distance states."
        )

        if os.path.isdir(spectra_dir()):
            shutil.rmtree(spectra_dir())

        for d in out_dirs:

            state = os.path.join(d, "distance_state.npz")

            if os.path.exists(state):
                os.remove(state)

        print(
            "If interrupted, set REBUILD_CACHE=False and rerun "
            "to resume from saved progress."
        )

    # WAV探索
    current_files = []

    for group_name in TARGET_DIRS:

        group_dir = os.path.join(ROOT_DIR, group_name)

        if not os.path.isdir(group_dir):

            print(f"WARNING: directory not found: {group_dir}")
            continue

        filenames = sorted(
            fn
            for fn in os.listdir(group_dir)
            if fn.lower().endswith(".wav")
        )

        for filename in filenames:

            file_path = os.path.join(group_dir, filename)

            if any(is_path_inside(file_path, o) for o in out_abs_list):
                continue

            if KEYWORD and KEYWORD not in filename:
                continue

            current_files.append({
                "group_name": group_name,
                "filename": filename,
                "relative_name": f"{group_name}/{filename}",
                "path": file_path,
            })

    if not current_files:
        raise RuntimeError("No WAV files were found.")

    N = len(current_files)

    current_names = [
        item["relative_name"] for item in current_files
    ]

    print()
    print(f"Current WAV files: {N}")
    print()
    print("Calculating SHA256...")

    current_sha256 = {}

    for i, item in enumerate(current_files):

        current_sha256[item["relative_name"]] = compute_sha256(
            item["path"]
        )

        if (i + 1) % 50 == 0 or i + 1 == N:

            print(
                f"\r  SHA256: {i + 1}/{N}",
                end="",
                flush=True
            )

    print()

    current_shas = [
        current_sha256[name] for name in current_names
    ]

    ensure_spectra(current_files, current_sha256)

    lengths, bad = validate_spectra(
        current_files,
        current_sha256
    )

    if bad:

        print(
            f"WARNING: {len(bad)} cached spectrum file(s) unreadable; "
            "recomputing."
        )

        for sha in bad:

            try:
                os.remove(spectrum_path(sha))
            except OSError:
                pass

        ensure_spectra(current_files, current_sha256)

        lengths, bad = validate_spectra(
            current_files,
            current_sha256
        )

        if bad:
            raise RuntimeError(
                f"{len(bad)} spectrum file(s) could not be created."
            )

    if len(lengths) != 1:

        lines = []

        for length, names in sorted(lengths.items()):

            lines.append(
                f"  length {length}: {len(names)} file(s), "
                f"e.g. {', '.join(names[:3])}"
            )

        raise RuntimeError(
            "Spectrum lengths differ. All WAV files must have the same "
            "length after resampling.\n"
            + "\n".join(lines)
        )

    L = next(iter(lengths))

    print()
    print(f"Spectrum length: {L}")

    freqs = np.linspace(
        0,
        TARGET_SR / 2,
        L,
        dtype=np.float64
    )

    df = float(freqs[1] - freqs[0]) if L > 1 else 1.0

    return {
        "current_files": current_files,
        "current_names": current_names,
        "current_sha256": current_sha256,
        "current_shas": current_shas,
        "N": N,
        "L": L,
        "freqs": freqs,
        "df": df,
    }


# ==================================================
# 1つのモードを実行
# ==================================================

def run_mode(ctx, mode):

    t_mode = time.time()

    order, use_log = parse_wasserstein_mode(mode)

    current_files = ctx["current_files"]
    current_names = ctx["current_names"]
    current_sha256 = ctx["current_sha256"]
    current_shas = ctx["current_shas"]

    N = ctx["N"]
    L = ctx["L"]
    freqs = ctx["freqs"]
    df = ctx["df"]

    out_dir = out_dir_for_mode(mode)

    os.makedirs(out_dir, exist_ok=True)

    p_state = os.path.join(out_dir, "distance_state.npz")
    p_raw_npy = os.path.join(out_dir, "distance_matrix_raw.npy")
    p_raw_csv = os.path.join(out_dir, "distance_matrix_raw.csv")
    p_norm_npy = os.path.join(out_dir, "distance_matrix_normalized.npy")
    p_norm_csv = os.path.join(out_dir, "distance_matrix_normalized.csv")
    p_spectra_npy = os.path.join(out_dir, "spectra.npy")
    p_freqs = os.path.join(out_dir, "freqs.npy")
    p_file_info = os.path.join(out_dir, "file_info.csv")
    p_group_info = os.path.join(out_dir, "group_info.csv")
    p_sha_json = os.path.join(out_dir, "sha256_cache.json")
    p_display = os.path.join(out_dir, "display_groups.json")
    p_manifest = os.path.join(out_dir, "export_manifest.json")

    print()
    print("#" * 60)
    print(f"# Mode: {mode}    ->  {out_dir}")
    print("#" * 60)

    # 周波数座標
    if use_log:

        if not LOG_F0_HZ > 0:
            raise ValueError("LOG_F0_HZ must be > 0.")

        k0 = max(
            1,
            int(np.searchsorted(freqs, LOG_F0_HZ, side="left"))
        )

        if L - k0 < 2:
            raise ValueError(
                "LOG_F0_HZ is too high: fewer than 2 bins remain."
            )

        coordinates = np.log2(
            freqs[k0:] / LOG_F0_HZ
        )

        dx_eff = np.diff(coordinates)
        dx_eff = np.append(dx_eff, dx_eff[-1])

        w = dx_eff

        print(
            f"Log axis: x = log2(f / {LOG_F0_HZ:g} Hz); "
            f"dropping bins 0..{k0 - 1}, "
            f"using {L - k0}/{L} bins"
        )

    else:

        k0 = 0
        coordinates = freqs
        dx_eff = None
        w = df

    # W1は従来のCDF積分方式。
    # W2は確率質量配列と座標を直接使う。
    weight = w if order == 1 else None

    # ------------------------------------------------
    # fingerprint
    # ------------------------------------------------

    fingerprint = {
        "code_version": CODE_VERSION,
        "target_sr": TARGET_SR,
        "order": order,
        "log_axis": bool(use_log),
        "spectrum_len": int(L),
    }

    if order == 2:

        # 旧L2はCDFのL2距離だったため、このキーの有無で区別する。
        fingerprint["distance_definition"] = (
            "exact_discrete_quantile_w2_v1"
        )

    if use_log:

        fingerprint["log_f0_hz"] = float(LOG_F0_HZ)
        fingerprint["log_k0"] = int(k0)

    prior = (
        None
        if REBUILD_CACHE
        else load_state(p_state, fingerprint)
    )

    D, valid = build_initial_matrices(
        current_shas,
        prior
    )

    reused_pairs = (
        int(np.count_nonzero(valid)) - N
    ) // 2

    print()
    print("Distance matrix:")
    print(f"  reused pairs (cache / identical content): {reused_pairs}")

    # ------------------------------------------------
    # 距離計算
    # ------------------------------------------------

    new_pairs = 0

    for attempt in range(2):

        try:

            if order == 1:

                new_pairs = compute_missing_distances(
                    D,
                    valid,
                    current_shas,
                    current_names,
                    L,
                    weight,
                    k0,
                    "cityblock",
                    p_state,
                    fingerprint
                )

            else:

                new_pairs = compute_missing_w2_distances(
                    D,
                    valid,
                    current_shas,
                    current_names,
                    L,
                    k0,
                    coordinates,
                    p_state,
                    fingerprint
                )

            break

        except CorruptSpectrum as e:

            print()
            print(f"WARNING: corrupt spectrum cache: {e}")

            if attempt == 1:
                raise

            try:
                os.remove(spectrum_path(e.sha))
            except OSError:
                pass

            ensure_spectra(
                current_files,
                current_sha256
            )

    if not valid.all():
        raise RuntimeError(
            "internal error: some distances were not computed"
        )

    save_state(
        p_state,
        current_shas,
        D,
        valid,
        fingerprint
    )

    # ------------------------------------------------
    # 自己検証
    # ------------------------------------------------

    verify_random_files(
        current_files,
        current_shas,
        D,
        order,
        use_log,
        df,
        dx_eff,
        k0,
        coordinates
    )

    # ------------------------------------------------
    # 出力
    # ------------------------------------------------

    print()
    print("Writing outputs...")

    atomic_save_npy(p_freqs, freqs)

    atomic_save_npy(p_raw_npy, D)

    write_matrix_csv(
        p_raw_csv,
        current_names,
        D
    )

    # file_info / group_info
    file_info_rows = []

    for i, item in enumerate(current_files):

        file_info_rows.append({
            "index": i,
            "group_index": -1,
            "group_name": item["group_name"],
            "filename": item["filename"],
            "relative_name": item["relative_name"],
            "path": item["path"],
        })

    group_info_rows = []

    for group_index, group_name in enumerate(TARGET_DIRS):

        indices = [
            i
            for i, item in enumerate(current_files)
            if item["group_name"] == group_name
        ]

        if not indices:
            continue

        group_info_rows.append({
            "group_index": group_index,
            "group_name": group_name,
            "size": len(indices),
            "start": min(indices),
            "end": max(indices),
        })

        for i in indices:
            file_info_rows[i]["group_index"] = group_index

    def write_dict_csv(path, rows, columns):

        def writer(f):

            w_ = csv.DictWriter(
                f,
                fieldnames=columns
            )

            w_.writeheader()
            w_.writerows(rows)

        atomic_write(path, writer, text=True)

    write_dict_csv(
        p_file_info,
        file_info_rows,
        [
            "index",
            "group_index",
            "group_name",
            "filename",
            "relative_name",
            "path"
        ]
    )

    write_dict_csv(
        p_group_info,
        group_info_rows,
        [
            "group_index",
            "group_name",
            "size",
            "start",
            "end"
        ]
    )

    atomic_save_json(
        p_sha_json,
        current_sha256
    )

    if not os.path.exists(p_display):

        atomic_save_json(
            p_display,
            [
                {
                    "group_name": row["group_name"],
                    "group_index": row["group_index"],
                }
                for row in group_info_rows
            ]
        )

    if NORMALIZE_DISTANCE_MATRIX:

        d_min = float(np.min(D))
        d_max = float(np.max(D))

        if d_max == d_min:
            normalized = np.zeros_like(D)
        else:
            normalized = (D - d_min) / (d_max - d_min)

        atomic_save_npy(
            p_norm_npy,
            normalized
        )

        write_matrix_csv(
            p_norm_csv,
            current_names,
            normalized
        )

        del normalized

    if EXPORT_SPECTRA_NPY:

        link_or_copy_spectra_npy(
            p_spectra_npy,
            current_shas,
            L,
            ctx
        )

    digest = hashlib.sha256(
        "\n".join(
            f"{name}\t{sha}"
            for name, sha in zip(current_names, current_shas)
        ).encode("utf-8")
    ).hexdigest()

    atomic_save_json(
        p_manifest,
        {
            "complete": True,
            "finished_at": datetime.datetime.now().isoformat(
                timespec="seconds"
            ),
            "n_files": N,
            "spectrum_bins": int(L),
            "wasserstein_mode": mode,
            "fingerprint": fingerprint,
            "files_digest": digest,
            "spectra_npy_exported": bool(EXPORT_SPECTRA_NPY),
        }
    )

    elapsed = time.time() - t_mode

    print()
    print(
        f"[{mode}] completed: {N} files, "
        f"reused {reused_pairs} pairs, "
        f"computed {new_pairs} pairs, "
        f"{elapsed / 60:.1f} min"
    )

    print(f"  Raw NPY        : {p_raw_npy}")
    print(f"  Raw CSV        : {p_raw_csv}")
    print(f"  File info      : {p_file_info}")
    print(f"  Group info     : {p_group_info}")
    print(f"  Distance state : {p_state}")

    return {
        "mode": mode,
        "out_dir": out_dir,
        "reused_pairs": reused_pairs,
        "new_pairs": new_pairs,
        "elapsed": elapsed,
    }


# ==================================================
# 未使用スペクトルキャッシュの整理
# ==================================================

def report_unused_spectra(ctx, prune_allowed):

    keep = {
        spectrum_path(sha)
        for sha in ctx["current_shas"]
    }

    unused = []

    if os.path.isdir(spectra_dir()):

        for dirpath, _, filenames in os.walk(spectra_dir()):

            for filename in filenames:

                path = os.path.join(dirpath, filename)

                if filename.endswith(".npy") and path not in keep:
                    unused.append(path)

    if not unused:
        return

    if PRUNE_UNUSED_SPECTRA and prune_allowed:

        for path in unused:

            try:
                os.remove(path)
            except OSError:
                pass

        print(
            f"Pruned {len(unused)} unused cached spectrum file(s)."
        )

    else:

        print(
            f"NOTE: {len(unused)} cached spectrum file(s) are not used "
            "by the current file set."
        )


# ==================================================
# メイン
# ==================================================

def main():

    started = time.time()

    modes = modes_to_run()

    print()
    print("Modes to run: " + ", ".join(modes))

    # W2を実行する場合だけNumbaを要求する。
    if any(parse_wasserstein_mode(m)[0] == 2 for m in modes):

        if njit is None:

            raise RuntimeError(
                "L2 / lbL2 require Numba. Install it with:\n"
                "  python -m pip install numba"
            )

        set_num_threads(W2_NUMBA_THREADS)

        print(
            f"Numba W2 threads: {W2_NUMBA_THREADS}"
        )

    ctx = prepare_inputs(modes)

    results = []
    failures = []

    if len(modes) == 1:

        results.append(
            run_mode(ctx, modes[0])
        )

    else:

        for mode in modes:

            try:

                results.append(
                    run_mode(ctx, mode)
                )

            except Exception as e:

                print()
                print(
                    f"!!! Mode {mode} FAILED: "
                    f"{type(e).__name__}: {e}"
                )

                traceback.print_exc()

                failures.append((mode, e))

    report_unused_spectra(
        ctx,
        prune_allowed=not failures
    )

    print()
    print("=" * 60)
    print(
        "Completed."
        if not failures
        else "Finished WITH FAILURES."
    )
    print("=" * 60)

    print(f"Files                 : {ctx['N']}")
    print(f"Spectrum bins         : {ctx['L']}")

    for r in results:

        print(
            f"  {r['mode']:<5} OK    "
            f"reused {r['reused_pairs']:>9}  "
            f"new {r['new_pairs']:>9}  "
            f"{r['elapsed'] / 60:6.1f} min  "
            f"{r['out_dir']}"
        )

    for mode, e in failures:

        print(
            f"  {mode:<5} FAILED "
            f"{type(e).__name__}: {e}"
        )

    print(f"Spectra cache         : {spectra_dir()}")
    print(
        f"Elapsed (total)       : "
        f"{(time.time() - started) / 60:.1f} min"
    )

    print()

    if failures:

        print(
            "Re-run the script: finished modes are reused, "
            "and failed modes resume from their saved progress."
        )

        sys.exit(1)


if __name__ == "__main__":

    main()
