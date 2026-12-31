"""내레이션 목소리. Qwen3-TTS(Apache-2.0)에 견본 녹음을 주어 읽힌다.
견본은 채널 주인 본인의 목소리(secrets/voice/owner/ref.wav + ref.txt, 본인이 쓰라고 한 것. 2026-12-23)이고, 없으면 합성 음성 견본(assets/voice/narrator.wav)이다.
다른 사람의 목소리는 흉내 내지 않는다. [voice] pitch(반음)·tempo 로 높이와 빠르기를 조금 바꾼다. 장면의 문장들을 이어서 읽혀 억양이 자연스럽고, 받아쓰기로 확인해 틀리면 다시 만든다.
세 번 틀리거나 엔진이 없으면 같은 음색의 Supertonic 으로 읽는다."""
import difflib, json, os, re, subprocess, threading
from pathlib import Path

import numpy as np

from . import clear
from .core import CFG, FFMPEG, ROOT, log

PY = Path.home() / "filmcraft/.venv-voice/bin/python"
MODEL = "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit"
REF_TEXT = "오늘 아침에 커피를 마시면서 뉴스를 봤는데요, 생각보다 재미있는 소식이 많더라고요. 그래서 하나씩 천천히 이야기해 볼게요."
TAIL = "자, 그러면 다음 이야기로 넘어가 보겠습니다."  # 엔진은 맨 끝 글자를 내다 말고 끝낸다. 버릴 문장을 뒤에 붙여 읽히고 잘라 내면 진짜 마지막 문장이 온전하다
_w = None


def _read(p, limit: int) -> dict:
    """작업자의 답 한 줄. limit 초 안에 답이 없으면 작업자를 끝낸다 (무인 실행이 멈추지 않게)."""
    t = threading.Timer(limit, p.kill); t.start()
    try:
        for line in p.stdout:
            if line.startswith("{"):
                return json.loads(line)
    finally:
        t.cancel()
    raise RuntimeError("음성 엔진이 응답하지 않음")


def start() -> bool:
    global _w
    if _w and _w.poll() is None:
        return True
    try:
        _w = subprocess.Popen([str(PY), "-B", str(ROOT / "aimoney/voice_worker.py"), MODEL], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env={**os.environ, "HF_HUB_OFFLINE": "1"})
        return bool(_read(_w, 120).get("ready"))
    except Exception as e:  # noqa: BLE001
        log(f"자연 음성 엔진을 켜지 못함 → 기본 음성: {e}"); stop(); return False


def stop() -> None:
    global _w
    if _w:
        _w.kill(); _w.wait(); _w = None


def reference() -> tuple[str, str]:
    d = ROOT / "secrets/voice" / CFG["voice"].get("ref", "")
    if CFG["voice"].get("ref") and (d / "ref.wav").exists() and (d / "ref.txt").exists():
        wav = str(d / "ref.wav")
        if CFG["voice"].get("clear_ref"):
            try:
                wav = clear.reference(wav)
            except Exception as e:  # noqa: BLE001 - 보정에 실패해도 원래 견본으로 만든다
                log(f"견본 보정 실패 → 원래 견본: {e}"[:160])
        return wav, (d / "ref.txt").read_text(encoding="utf-8").strip()
    return str(ROOT / "assets/voice/narrator.wav"), REF_TEXT


def read(text: str, out: Path, seed: int, temperature: float | None = None) -> None:
    v = CFG["voice"]; wav, txt = reference()
    _w.stdin.write(json.dumps({"text": text, "out": str(out), "ref_audio": wav, "ref_text": txt, "seed": seed, "temperature": temperature or v["temperature"], "top_p": v.get("top_p", .9)}) + "\n"); _w.stdin.flush()
    r = _read(_w, 90)
    if not r["ok"]:
        raise RuntimeError(r["error"])


def shape(a: np.ndarray, sr: int, pitch: float, tempo: float) -> np.ndarray:
    """높이(반음)는 재생 속도로 올리고, 빠르기는 따로 맞춘다."""
    k = 2 ** (pitch / 12)
    if abs(k - 1) < .001 and abs(tempo - 1) < .001:
        return a
    x = a if a.ndim > 1 else a[:, None]; c = x.shape[1]
    r = subprocess.run([str(FFMPEG), "-loglevel", "error", "-f", "f32le", "-ar", str(sr), "-ac", str(c), "-i", "-", "-af", f"apad=pad_dur=0.2,asetrate={sr * k:.0f},aresample={sr},atempo={tempo / k:.4f}", "-f", "f32le", "-"], input=x.astype(np.float32).tobytes(), capture_output=True, check=True, timeout=120)
    y = np.frombuffer(r.stdout, np.float32).reshape(-1, c); n = min(len(y), int(len(x) / tempo) + int(.01 * sr))
    return (y[:n] if a.ndim > 1 else y[:n, 0]).copy()


def norm(t: str, spoken) -> str:
    return re.sub(r"[^가-힣a-z0-9]", "", spoken(t).lower())


def differs(want: str, heard: str, spoken) -> float:
    return 1 - difflib.SequenceMatcher(None, norm(want, spoken), norm(heard, spoken), autojunk=False).ratio()


def split(a: np.ndarray, sr: int, weights: list[float]) -> list[tuple[int, int]] | None:
    """이어 읽은 소리에서 문장 경계(쉼)를 찾는다 → [(시작, 끝)]. 분명한 쉼이 없으면 None."""
    h = sr // 100; lv = np.abs(a).max(1) if a.ndim > 1 else np.abs(a)
    q = np.array([lv[i:i + h].max() for i in range(0, len(lv) - h, h)]) < .02
    on = np.where(~q)[0]
    if not len(on):
        return None
    first, last = on[0], on[-1]; gaps, i = [], first
    while i < last:
        if q[i]:
            j = i
            while j < last and q[j]: j += 1
            if j - i >= 12: gaps.append((i, j))
            i = j
        i += 1
    cuts, total, acc = [], sum(weights), 0
    for w in weights[:-1]:
        acc += w; want = first + (last - first) * acc / total
        near = [g for g in gaps if abs((g[0] + g[1]) / 2 - want) < (last - first) * .2 and (not cuts or g[0] > cuts[-1][1])]
        if not near:
            return None
        cuts.append(max(near, key=lambda g: (g[1] - g[0]) - abs((g[0] + g[1]) / 2 - want) * .25))
    st = [first] + [c[1] for c in cuts]; en = [c[0] for c in cuts] + [last + 1]
    return [(max(0, s * h - int(.03 * sr)), min(len(a), e * h + int(.08 * sr))) for s, e in zip(st, en)]


def tighten(a: np.ndarray, sr: int, cut: list[tuple[int, int]], lines: list[str], short=.28, long=.4) -> tuple[np.ndarray, list[tuple[int, int]], float]:
    """문장 안에서 말이 멈칫한 무음을 줄인다 ("멈춘…… 그 값이", 2026-12-31 저녁 쇼츠). 쉼표 같은 부호가 있는 만큼은 긴 쉼(long 초)을, 나머지는 short 초까지만 남긴다.
    무음의 가운데만 덜어 내므로 말소리는 그대로다. → (소리, 문장 경계, 덜어 낸 초)"""
    h = sr // 100; lv = np.abs(a).max(1) if a.ndim > 1 else np.abs(a); drop = []
    for (s, e), text in zip(cut, lines):
        q = [lv[i:i + h].max() < .02 for i in range(s, e - h, h)]; on = [i for i, v in enumerate(q) if not v]; runs = []; i = on[0] if on else len(q)
        while on and i < on[-1]:
            if q[i]:
                j = i
                while q[j]: j += 1
                runs.append((i, j)); i = j
            i += 1
        marks = len(re.findall(r"[,·…:;—~]|\s-\s", text.strip()[:-1]))
        for k, (i, j) in enumerate(sorted(runs, key=lambda r: r[0] - r[1])):
            keep = int((long if k < marks else short) * sr)
            if (j - i) * h > keep + h: drop.append((s + i * h + keep // 2, s + j * h - keep // 2))
    if not drop:
        return a, cut, 0.
    a = a.copy(); drop.sort(); f = int(.006 * sr); parts, at = [], 0
    for x, y in drop:
        ramp = np.linspace(1, 0, f); a[x - f:x] *= ramp[:, None] if a.ndim > 1 else ramp; a[y:y + f] *= ramp[::-1, None] if a.ndim > 1 else ramp[::-1]
        parts.append(a[at:x]); at = y
    parts.append(a[at:]); move = lambda p: p - sum(min(p, y) - x for x, y in drop if x < p)
    return np.concatenate(parts), [(move(s), move(e)) for s, e in cut], sum(y - x for x, y in drop) / sr


def ending(a: np.ndarray, sr: int, target: float) -> tuple[int, int, float] | None:
    """마지막 글자의 모음 구간 (시작, 끝)과 늘릴 배율. 이미 충분히 길거나 찾지 못하면 None."""
    m = np.abs(a).max(1) if a.ndim > 1 else np.abs(a); h = sr // 200
    lv = np.array([np.sqrt((m[i:i + 2 * h] ** 2).mean()) for i in range(0, len(m) - 2 * h, h)])
    on = np.where(lv > lv.max() * .07)[0]
    if not len(on) or on[-1] < 40:
        return None
    e = on[-1]; w = lv[max(0, e - 60):e + 1]; k = len(w) - 1 - int(np.argmax(w[-26:][::-1]))  # 끝 0.13초 안의 봉우리
    k0 = k
    while k > 0 and w[k - 1] > w[k0] * .5: k -= 1  # 봉우리 앞쪽 'ㄷ' 의 골까지
    d = (len(w) - 1 - k) * h / sr
    if not .05 < d < .13: d = .09  # 'ㄷ' 의 골이 또렷하지 않으면 끝 0.09초만
    return (e - int(d * sr / h)) * h, e * h, min(1.9, target / d)


def stretch(a: np.ndarray, sr: int, s: int, e: int, k: float) -> np.ndarray:
    """a[s:e] 만 높이는 그대로 두고 k 배로 늘린다 (WSOLA: 파형이 이어지는 자리를 찾아 겹쳐 붙인다)."""
    n, tol = int(.024 * sr) // 2 * 2, int(.007 * sr); hop = n // 2; win = np.hanning(n + 1)[:n]
    x = a if a.ndim > 1 else a[:, None]; mono = x.mean(1); L = int((e - s) * k) // hop * hop
    out = np.zeros((L + n, x.shape[1])); prev = s
    for q in range(0, L + 1, hop):
        want = s + int(q / k); p = want
        if q:  # 앞 조각이 이어졌을 소리와 가장 닮은 자리
            ref = mono[prev + hop:prev + hop + n]; best = -2.0
            for c in range(max(0, want - tol), min(len(mono) - n, want + tol), 2):
                y = mono[c:c + n]; v = float(ref[:len(y)] @ y[:len(ref)]) / (np.linalg.norm(ref) * np.linalg.norm(y) + 1e-9)
                if v > best: best, p = v, c
        g = x[p:p + n]; out[q:q + len(g)] += g * win[:len(g), None]; prev = p
    out = out[:L + hop]; out[:hop] += x[s:s + hop] * (1 - win[:hop, None])  # 시작은 원래 소리에서 이어지고, 끝은 마지막 조각 뒤를 그대로 잇는다
    r = np.concatenate([x[:s], out, x[prev + hop:]])
    return r if a.ndim > 1 else r[:, 0]


def finish(a: np.ndarray, sr: int, text: str) -> np.ndarray:
    """'~다' 로 끝나는 문장의 마지막 '다' 를 조금 길게 (채널 주인 요청: '다아' 처럼 또렷하게)."""
    t = CFG["voice"].get("ending", 0)
    if not t or not re.search(r"다[.!\"'”’]*$", text.strip()):
        return a
    r = ending(a, sr, t)
    return stretch(a, sr, *r) if r else a
