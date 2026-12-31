"""말의 리듬: 문장마다 빠르기·높이·크기·쉼을 다르게 해서 한결같이 읽는 느낌을 없앤다 (docs/VOICE.md).
① plan: 글을 보고 문장의 역할(첫마디·질문·반전·짧은 한마디·결론)을 정한다 ② widen: 억양의 폭을 넓힌다(음색은 그대로)
③ spread: 억양이 얼마나 살아 있는지 재서 여러 번 읽은 것 중 나은 것을 고른다."""
from __future__ import annotations

import difflib, re

import numpy as np
from numba import njit
from scipy.signal import butter, resample_poly, sosfiltfilt

TURN = re.compile(r"^(그런데|근데|하지만|다만|반대로|사실|진짜|문제는|정작|여기서|그럼|그렇다면|대신)")
CLOSE = re.compile(r"^(그래서|결국|즉|정리하면|한마디로)")
LIMIT = {"tempo": (.9, 1.08), "pitch": (-1.2, 1.6), "db": (-1.0, 2.0), "before": (0, .5), "after": (.12, .55)}


def plan(scenes: list[dict]) -> list[list[dict]]:
    """장면마다 문장별 {tempo 빠르기 배율, pitch 반음, db 크기, before 앞 쉼, after 뒤 쉼}. before/after 는 초."""
    out = []; last = len(scenes) - 1
    for i, x in enumerate(scenes):
        row = []; n = len(x["say"])
        for j, t in enumerate(x["say"]):
            t = t.strip(); size = len(re.sub(r"\W", "", t)); end = j == n - 1
            w = {"tempo": 1.0, "pitch": 0.0, "db": 0.0, "before": 0.0, "after": .3 if end else .2}
            if i == 0: w.update(tempo=1.02, pitch=1.0, db=1.2)  # 첫마디는 힘 있게
            elif x["type"] in ("flow", "list", "timeline", "bars") and size > 20: w.update(tempo=1.04)  # 차례로 풀어 가는 말은 가볍게
            elif not TURN.match(t) and j % 2 and size > 20: w.update(tempo=1.02, pitch=-.6)  # 덧붙이는 말은 낮고 빠르게
            if TURN.match(t) and (i or j): w["before"] += .22; w["tempo"] -= .03; w["pitch"] += .9; w["db"] += .8  # 반전 앞에서 한 박자 쉰다
            if t.endswith("?"): w["pitch"] += .6; w["after"] += .22  # 묻고 나서 생각할 틈
            elif size <= 12: w["tempo"] -= .07; w["db"] += .8; w["after"] += .1  # 짧은 한마디는 또박또박
            if CLOSE.match(t) or (i == last and end): w["tempo"] -= .05; w["pitch"] -= .5; w["before"] += .12  # 결론은 천천히 낮게
            row.append({k: round(min(max(v, LIMIT[k][0]), LIMIT[k][1]), 3) for k, v in w.items()})
        out.append(row)
    return out


def gentle(ways: list[list[dict]]) -> list[list[dict]]:
    """가공을 거의 하지 않을 때: 문장마다 높이 ±0.6반음, 빠르기 ±3% 안에서만 달리한다 (쉼과 크기는 그대로)."""
    return [[{**w, "pitch": round(min(.6, max(-.6, w["pitch"] * .5)), 3), "tempo": round(min(1.03, max(.97, w["tempo"])), 3)} for w in r] for r in ways]


@njit
def _yin(x, lo, hi, hop, w):
    n = max(0, (len(x) - w - hi) // hop); f = np.zeros(n)
    for i in range(n):
        a = i * hop; nd = np.ones(hi + 1); c = 0.0
        for t in range(1, hi + 1):
            d = 0.0
            for j in range(0, w, 2):
                q = x[a + j] - x[a + j + t]; d += q * q
            c += d; nd[t] = d * t / (c + 1e-9)
        for t in range(lo, hi):
            if nd[t] < .15:
                while t + 1 < hi and nd[t + 1] < nd[t]: t += 1
                p, q, r = nd[t - 1], nd[t], nd[t + 1]; f[i] = 16000 / (t + .5 * (p - r) / (p - 2 * q + r + 1e-9)); break
    return f


def track(a: np.ndarray, sr: int) -> np.ndarray:
    """0.01초마다의 목소리 높이(Hz). 울림이 없는 곳은 0."""
    m = a.mean(1) if a.ndim > 1 else a; x = resample_poly(m, 16000, sr).astype(np.float64)
    if len(x) < 2000:
        return np.zeros(0)
    f = _yin(x, 40, 230, 160, 640); e = np.array([np.sqrt((x[i * 160:i * 160 + 640] ** 2).mean()) for i in range(len(f))])
    if len(f): f[e <= max(.1 * e.max(), 1e-4)] = 0
    v = f > 0
    if v.sum() > 5:  # 한 옥타브 잘못 잡힌 값은 버린다
        s = 12 * np.log2(np.where(v, f, 1)); f[v & (np.abs(s - np.median(s[v])) > 9)] = 0
    return f


def spread(a: np.ndarray, sr: int) -> float:
    """억양의 폭: 목소리 높이의 표준편차(반음). 차분한 낭독은 2 안팎, 생기 있는 말은 3 안팎."""
    f = track(a, sr); s = 12 * np.log2(f[f > 0]) if len(f) else np.zeros(0)
    return float(s.std()) if len(s) > 10 else 0.0


def stress(lines: list[str], hl: list[str], words: list[dict], norm, most=2) -> list[tuple[float, float]]:
    """힘주어 읽을 낱말(화면에서 노랗게 칠하는 말)의 (시작, 끝) 초. words 는 받아쓰기가 알려 준 낱말별 시각."""
    heard, at = "", []
    for w in words:
        t = norm(w["word"])
        for i in range(len(t)): at.append((w["start"] + (w["end"] - w["start"]) * i / len(t), w["start"] + (w["end"] - w["start"]) * (i + 1) / len(t)))
        heard += t
    said, spans = "", []
    for l in lines:
        t, got = norm(l), 0
        for h in hl:
            q = norm(h); i = t.find(q) if len(q) > 1 else -1
            if i >= 0 and got < most: spans.append((len(said) + i, len(said) + i + len(q))); got += 1
        said += t
    link = {}
    for b in difflib.SequenceMatcher(None, said, heard, autojunk=False).get_matching_blocks():
        for k in range(b.size): link[b.a + k] = b.b + k
    out = []
    for s, e in sorted(set(spans)):
        k = [link[i] for i in range(s, e) if i in link]
        if len(k) >= (e - s) * .6 and .12 < at[max(k)][1] - at[min(k)][0] < 1.6: out.append((at[min(k)][0], at[max(k)][1]))
    return out


def contour(n: int, cut: list[tuple[float, float]], pitch: list[float], hot: list[tuple[float, float]], up=2.0) -> np.ndarray:
    """0.01초마다 더할 높이(반음): 문장의 역할별 높이 + 문장 첫머리는 높게 끝은 낮게 + 힘주는 낱말의 봉우리."""
    t = np.arange(n) * .01 + .02; g = np.zeros(n)
    for (s, e), p in zip(cut, pitch):
        m = (t >= s) & (t <= e); g[m] = p + .7 - 1.4 * (t[m] - s) / max(.5, e - s)
    for s, e in hot:  # 뒷부분을 천천히 내려 뚝 끊기지 않게
        g += up * np.clip(np.minimum((t - s + .06) / .1, (e + .1 - t) / .16), 0, 1)
    return g


def bend(a: np.ndarray, sr: int, goal: float, most=1.35, fall=.5, limit=1.6) -> np.ndarray:
    """억양을 부드럽게 키운다: 테이프 속도를 조금씩 바꾸듯 읽는 자리를 휜다. 소리를 조각내 붙이지 않아 기계음이 생기지 않는다.
    문장 하나씩. 가운데 높이는 그대로, 높은 곳은 조금 더 높게·낮은 곳은 낮게, 문장 첫머리는 fall 반음 높게 끝은 낮게. 길이는 몇 % 안에서만 달라진다."""
    f = track(a, sr); v = f > 0
    if goal <= 0 or v.sum() < 20: return a
    x = a if a.ndim > 1 else a[:, None]; N = len(x); s = 12 * np.log2(f[v]); at = np.flatnonzero(v); k = min(most, max(1., goal / (s.std() + 1e-6)))
    g = np.interp(np.arange(len(f)), at, (s - np.median(s)) * (k - 1)) + fall * (1 - 2 * np.arange(len(f)) / len(f))
    w = np.hanning(17); g = np.convolve(np.pad(np.clip(g, -limit, limit), 8, mode="edge"), w / w.sum(), "valid")
    tm = (np.arange(len(f)) * 160 + 380) / 16000 * sr; step = 2 ** (np.interp(np.arange(N), tm, g) / 12)  # 원래 자리마다의 재생 속도
    when = np.r_[0, np.cumsum(1 / step)[:-1]]; pos = np.interp(np.arange(int(when[-1])), when, np.arange(N)) * 4; y = resample_poly(x, 4, 1, axis=0); i = np.minimum(pos.astype(np.int64), len(y) - 2); r = (pos - i)[:, None]
    out = (y[i] * (1 - r) + y[i + 1] * r).astype(np.float32); return out if a.ndim > 1 else out[:, 0]


def widen(a: np.ndarray, sr: int, k: float, most=3.0, lift: np.ndarray | None = None) -> np.ndarray:
    """높은 곳은 더 높게, 낮은 곳은 더 낮게 (TD-PSOLA: 성대 한 번 떨림씩 떼어 간격만 바꾸므로 음색과 길이는 그대로)."""
    f = track(a, sr); v = f > 0
    if (k <= 1.001 and lift is None) or v.sum() < 20:
        return a
    x = a if a.ndim > 1 else a[:, None]; N = len(x); tm = (np.arange(len(f)) * 160 + 320 + 60) / 16000 * sr  # 구간 가운데
    s = np.zeros(len(f)); s[v] = 12 * np.log2(f[v]); mid = np.median(s[v]); up = np.where(v, np.clip((s - mid) * (k - 1), -most, most), 0.)
    if lift is not None: up[v] += np.interp(np.arange(len(f)), np.arange(len(lift)), lift)[v]
    # 소리가 이어지는 구간 안에서만 부드럽게
    ed = np.flatnonzero(np.diff(np.r_[0, v.astype(int), 0])); runs = [(p, q) for p, q in zip(ed[::2], ed[1::2]) if q - p >= 4]
    low = sosfiltfilt(butter(2, 700, fs=sr, output="sos"), x.mean(1)); marks, T, R = [], [], []
    def rest(b, e):  # 울림이 없는 곳은 일정 간격, 그대로
        g = int(.005 * sr); q = np.arange(b, e, g); marks.extend(q); T.extend([g] * len(q)); R.extend([1.] * len(q))
    cur = 0
    for p, q in runs:
        b, e = int(max(cur, tm[p] - .005 * sr)), int(min(N - 1, tm[q - 1] + .005 * sr)); u = np.convolve(np.pad(up[p:q], 2, mode="edge"), np.ones(5) / 5, "valid")
        rest(cur, b); per = lambda t: sr / np.interp(t, tm[p:q], f[p:q])
        c = b + int(np.argmax(low[b:b + int(per(b)) + 1]))
        while c < e:
            t = per(c); marks.append(c); T.append(t); R.append(2 ** (np.interp(c, tm[p:q], u) / 12)); w = int(t * .15) + 1; n = int(c + t)
            if n + w >= N: break
            c = n - w + int(np.argmax(low[n - w:n + w + 1]))
        cur = max(cur, min(int(c), N - 1))
    rest(cur, N); marks = np.array(marks, float); T = np.array(T, float); R = np.array(R)
    out = np.zeros_like(x, dtype=np.float64); ws = np.zeros(N); t = 0.
    while t < N:
        i = int(np.searchsorted(marks, t)); i = min(i, len(marks) - 1)
        if i and t - marks[i - 1] < marks[i] - t: i -= 1
        h = int(T[i]); m = int(marks[i]); d = int(round(t)); L = min(h, m, d); Z = min(h, N - m, N - d)
        if L + Z > 1:
            w = .5 + .5 * np.cos(np.pi * np.arange(-L, Z) / h); out[d - L:d + Z] += x[m - L:m + Z] * w[:, None]; ws[d - L:d + Z] += w
        t += max(8., T[i] / R[i])
    out /= np.maximum(ws, .35)[:, None]
    return (out if a.ndim > 1 else out[:, 0]).astype(np.float32)
