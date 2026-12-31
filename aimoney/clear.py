"""또렷한 목소리 (docs/VOICE.md): 자음이 들어 있는 높은 소리가 모자라면 웅얼거리게 들린다. 사람 말의 평균 음색에 맞춰 모자란 만큼만 채운다.
① reference: 견본 녹음의 잡음을 줄이고 음색을 바로잡는다(엔진은 견본의 먹먹함까지 닮는다) ② voice: 완성된 내레이션을 한 번 더 고르고, 'ㅅ·ㅊ' 이 쏘지 않게 누르고, 작은 말끝을 살린다."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, firwin2, oaconvolve, sosfiltfilt, welch

from .core import FFMPEG

# 사람 말의 장시간 평균 음색 (Byrne 외 1994, 남성, 1/3 옥타브 dB)
F = np.array([80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000])
SPEECH = np.array([43.5, 54.4, 57.7, 56.8, 60.2, 60.3, 59.0, 62.1, 62.1, 60.5, 56.8, 53.7, 53.0, 52.0, 48.7, 48.1, 46.8, 45.6, 44.5, 44.3, 43.7, 43.4])


def tone(a: np.ndarray, sr: int) -> np.ndarray:
    """말하는 부분만 모은 1/3 옥타브 음색(dB)."""
    x = a.mean(1) if a.ndim > 1 else a; h = sr // 50; n = len(x) // h
    if n < 25: return np.full(len(F), -120.0)
    e = np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1)); v = x[:n * h].reshape(n, h)[e > e.max() * .05].ravel()
    f, p = welch(v, sr, nperseg=min(8192, len(v)))
    return np.array([10 * np.log10(p[(f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-14) for c in F])


def curve(a: np.ndarray, sr: int, up=9.0, down=-5.0, k=.8) -> np.ndarray:
    """평균 음색과의 차이를 메우는 보정값(dB). 전부가 아니라 k 만큼만, 한도 안에서 → 본인 목소리의 색은 남는다."""
    b = tone(a, sr)
    if b.max() < -100: return np.zeros(len(F))
    d = SPEECH - b; m = (F >= 160) & (F <= 2000); w = 10 ** (b[m] / 10); d -= np.average(d[m], weights=w / w.sum() + .02)
    return np.clip(np.convolve(np.pad(d, 1, mode="edge"), [.25, .5, .25], "valid") * k, down, np.minimum(up, np.interp(F, [6300, 8000, 10000], [up, up * .6, up * .4])))  # 아주 높은 곳은 자음보다 쉭쉭거리는 잡음이 많다


def apply(a: np.ndarray, g: np.ndarray, sr: int) -> np.ndarray:
    h = firwin2(2047, np.r_[0, 60, F, 14000, sr / 2] / (sr / 2), 10 ** (np.r_[-30, min(0, g[0]) - 6, g, g[-1] * .5, 0] / 20))
    x = a if a.ndim > 1 else a[:, None]; y = np.stack([oaconvolve(x[:, c], h)[1023:1023 + len(x)] for c in range(x.shape[1])], 1)
    return (y if a.ndim > 1 else y[:, 0]).astype(np.float32)


def _env(x: np.ndarray, sr: int, ms: float) -> np.ndarray:
    n = max(1, int(sr * ms / 1000)); return np.sqrt(np.maximum(np.convolve(x ** 2, np.ones(n) / n, "same"), 1e-12))


def soften(a: np.ndarray, sr: int, over=6.0) -> np.ndarray:
    """치찰음 누르기: 5~10kHz 가 평소보다 over dB 넘게 튀는 순간만 그만큼 낮춘다."""
    x = a if a.ndim > 1 else a[:, None]; hi = sosfiltfilt(butter(2, [5000, 10000], "bandpass", fs=sr, output="sos"), x, axis=0)
    e = _env(hi.mean(1), sr, 8); act = e[e > e.max() * .02]
    if not len(act): return a
    lim = np.sqrt((act ** 2).mean()) * 10 ** (over / 20); g = np.minimum(1, lim / e); n = int(sr * .004); g = np.convolve(np.pad(g, n // 2, mode="edge"), np.ones(n) / n, "same")[n // 2:n // 2 + len(g)]
    y = x - hi * (1 - g[:, None]); return (y if a.ndim > 1 else y[:, 0]).astype(np.float32)


def steady(a: np.ndarray, sr: int, ratio=.35, most=5.0) -> np.ndarray:
    """작게 지나가는 말끝·조사를 살린다: 문장의 평소 크기와의 차이를 ratio 만큼 줄인다 (최대 ±most dB, 쉼은 키우지 않는다)."""
    m = a.mean(1) if a.ndim > 1 else a; e = _env(m, sr, 60); top = np.percentile(e, 90); lv = 20 * np.log10(e / (top + 1e-9) + 1e-9)
    if top < 1e-4: return a
    mid = np.median(lv[lv > -25]); g = np.clip((mid - lv) * ratio, -most, most); g = np.where(lv < -25, np.clip((lv + 40) / 15, 0, 1) * min(most, (mid + 25) * ratio), g)
    g = 10 ** (_smooth(g, int(sr * .03)) / 20); return (a * (g[:, None] if a.ndim > 1 else g)).astype(np.float32)


def _smooth(g: np.ndarray, n: int) -> np.ndarray:
    c = np.cumsum(np.pad(g, (n, n), mode="edge")); return ((c[2 * n - 1:] - np.r_[0, c[:-2 * n]]) / (2 * n))[:len(g)]


def reference(src: str, sr=48000) -> str:
    """견본의 또렷한 판. 원본 옆에 한 번만 만들고, 원본이 바뀌면 다시 만든다."""
    s = Path(src); out = s.with_name(s.stem + "_clear.wav")
    if out.exists() and out.stat().st_mtime >= s.stat().st_mtime: return str(out)
    r = subprocess.run([str(FFMPEG), "-loglevel", "error", "-i", str(s), "-af", "highpass=f=70,afftdn=nr=14:nf=-42:tn=1", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, check=True, timeout=120)
    a = np.frombuffer(r.stdout, np.float32); a = apply(a, curve(a, sr), sr); tmp = out.with_suffix(".part.wav")
    sf.write(tmp, a * .7 / (np.abs(a).max() + 1e-9), sr, subtype="PCM_16"); tmp.replace(out); return str(out)
