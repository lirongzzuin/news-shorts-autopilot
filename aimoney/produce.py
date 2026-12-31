"""대본 → 음성 → 자막 시각 → 믹싱 → 화면 렌더 → 검수."""
from __future__ import annotations

import difflib, html, json, os, re, shutil, subprocess, time, urllib.parse
from pathlib import Path

import numpy as np
import soundfile as sf

from . import clear, kotext, media, music as bgm, prosody, voice
from .core import BLENDER, CFG, DATA, FFMPEG, LOGS, ROOT, SSD, Stop, ff, load, log, run

SR = 48000
WHISPER = "mlx-community/whisper-large-v3-turbo"
LETTER = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "에이 비 씨 디 이 에프 지 에이치 아이 제이 케이 엘 엠 엔 오 피 큐 알 에스 티 유 브이 더블유 엑스 와이 지".split()))
WORDS = {"OpenAI": "오픈에이아이", "ChatGPT": "챗지피티", "NVIDIA": "엔비디아", "Nvidia": "엔비디아", "Anthropic": "앤트로픽", "Claude": "클로드", "Google": "구글", "Gemini": "제미나이", "Apple": "애플", "Meta": "메타",
         "Microsoft": "마이크로소프트", "Tesla": "테슬라", "Amazon": "아마존", "Intel": "인텔", "FOMC": "에프오엠씨", "CUDA": "쿠다", "GB": "기가바이트", "TB": "테라바이트", "MB": "메가바이트", "GPU": "지피유", "CPU": "씨피유", "NPU": "엔피유", "HBM": "에이치비엠", "ETF": "이티에프", "NASDAQ": "나스닥", "bp": "베이시스포인트"}

TIDY = False  # 읽기 다듬기(영어 글자 뒤를 띄지 않는다 + 문장 안에서 멈칫한 무음 줄이기). 데모채널만 켠다(__main__). 자매 채널은 기본값 그대로 (docs/VOICE.md 2027-01-01)
READ: dict[str, str] = {}  # 이 편에서만 쓰는 숫자 읽기 (editor.readings 가 문맥을 보고 바로잡은 것): {"20대": "스무 대"}


def spoken(t: str) -> str:
    for k, v in READ.items():
        t = re.sub(rf"(?<![\d.,]){re.escape(k)}(?![가-힣])", v, t)
    t = re.sub(r"(?<!\d)([23])D(?![A-Za-z])", lambda m: {"2": "투디", "3": "쓰리디"}[m[1]], t)
    t = re.sub(r"(\d)\s?(GW|MW|kW|W|V|nm)(?![A-Za-z])", lambda m: f"{m[1]} {kotext.UNITS[m[2]]}", t)
    t = re.sub(r"(?<=\d)(?=[A-Z])", " ", t)
    for k, v in WORDS.items():
        t = t.replace(k, v)
    t = re.sub(r"%\s?p\b|%포인트", "퍼센트포인트", t)
    t = re.sub(r"\$\s?([\d,.]+\s?[조억만]*)", r"\1 달러", t)
    t = re.sub(r"([A-Z])(?=\d)", r"\1 ", t); t = re.sub(r"([A-Z])(?=[가-힣])", "\\1\x00" if TIDY else r"\1 ", t)  # 'D램' 을 '디 램' 으로 넘기면 '디…램' 으로 끊어 읽는다 → 붙여서 넘긴다
    t = re.sub(r"\b[A-Z]{1,6}\b", lambda m: "".join(LETTER[c] for c in m[0]), t).replace("\x00", "")
    return kotext.spoken(t)


def wav(src, start=None, dur=None) -> np.ndarray:
    """아무 소리 파일 → 48k 스테레오 float."""
    a = (["-ss", str(start)] if start is not None else []) + (["-t", str(dur)] if dur else [])
    r = subprocess.run([str(FFMPEG), "-loglevel", "error", *a, "-i", str(src), "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if r.returncode:
        raise RuntimeError(f"소리 읽기 실패 {src}: {r.stderr[-200:]}")
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2).copy()


_tts = None


def speak(text: str, out: Path) -> float:
    """문장 하나 → 앞뒤 무음을 잘라 낸 wav, 길이."""
    global _tts
    if _tts is None:
        import supertonic
        _tts = supertonic.TTS(model="supertonic-3")
    v = CFG["voice"]
    y, _ = _tts.synthesize(spoken(text), _tts.get_voice_style(v["name"]), lang="ko", total_steps=12, speed=v["speed"], silence_duration=0.12)
    raw = out.with_suffix(".raw.wav"); _tts.save_audio(y, str(raw))
    a = wav(raw); raw.unlink()
    lv = np.abs(a).max(1); on = np.where(lv > .012)[0]
    if not len(on):
        raise RuntimeError(f"음성이 비었어요: {text}")
    a = a[max(0, on[0] - int(.03 * SR)):on[-1] + int(.09 * SR)]
    n = int(.012 * SR); a[:n] *= np.linspace(0, 1, n)[:, None]; a[-n:] *= np.linspace(1, 0, n)[:, None]
    sf.write(out, a, SR, subtype="PCM_16")
    return len(a) / SR


def clean(a: np.ndarray) -> np.ndarray:
    a = a.copy(); n = min(int(.012 * SR), len(a) // 4); a[:n] *= np.linspace(0, 1, n)[:, None]; a[-n:] *= np.linspace(1, 0, n)[:, None]
    return a


def act(a: np.ndarray, cut: list[tuple[int, int]], lines: list[str], ways: list[dict], hot=()) -> list[np.ndarray]:
    """이어 읽은 소리 → 문장별 소리. 억양 폭을 목표까지 넓히고, 문장의 역할과 힘주는 낱말(hot, 초)에 맞게 높낮이를 만든다."""
    v = CFG["voice"]; goal = v.get("spread", 0)
    if goal and (now := prosody.spread(a, SR)):
        lift = prosody.contour(len(a) * 100 // SR, [(s / SR, e / SR) for s, e in cut], [w["pitch"] for w in ways], hot, v.get("stress", 2.0))
        a = prosody.widen(a, SR, max(1.0, min(v.get("widen_max", 1.3), goal / now)), 4.0, lift)
        for s, e in hot:  # 높이와 함께 크기도 조금
            i, j = max(0, int((s - .03) * SR)), min(len(a), int((e + .03) * SR)); n = min(int(.05 * SR), (j - i) // 2)
            if n > 0: g = np.ones(j - i); g[:n] = np.linspace(0, 1, n); g[-n:] = np.linspace(1, 0, n); a[i:j] *= (1 + .16 * g)[:, None]
    part = (lambda y: prosody.bend(y, SR, v["bend"])) if v.get("bend") and not goal else (lambda y: y)
    return [clean(voice.finish(voice.shape(part(a[s:e]), SR, v.get("pitch", 0), v.get("tempo", 1.0) * w["tempo"]), SR, l)) for (s, e), l, w in zip(cut, lines, ways)]


def lively(a: np.ndarray, cut: list[tuple[int, int]], home: list | None) -> tuple[float, float]:
    """읽은 소리의 점수와 높이: 문장 안 억양이 살아 있을수록 좋고(3.6반음까지만), 앞 장면들과 높이가 1반음 넘게 다르면 깎는다(딴사람처럼 들리지 않게)."""
    s = [min(3.6, prosody.spread(a[b:e], SR)) for b, e in cut]; f = prosody.track(a, SR); f = f[f > 0]; mid = float(np.median(12 * np.log2(f))) if len(f) > 20 else 0.
    return float(np.mean(s)) - (max(0., abs(mid - float(np.median(home))) - 1) if home and mid else 0.), mid


def speak_scene(lines: list[str], base: Path, ways: list[dict] | None = None, hl=(), takes=1, home: list | None = None) -> list[tuple[Path, float]]:
    """한 장면의 문장들 → [(wav, 길이)]. 이어 읽혀 자연스럽게, 틀리면 다시, 그래도 안 되면 기본 음성.
    맨 뒤에 voice.TAIL 을 붙여 읽히고 잘라 낸다 (안 그러면 마지막 글자가 중간에 끊긴다).
    takes 가 2 이상이면 바르게 읽은 것을 그만큼 모아 가장 생기 있는 것을 고른다(소리를 가공하지 않고 높낮이를 살린다). home 은 지금까지 고른 목소리의 높이들."""
    files = [base.with_name(f"{base.name}_{j}.wav") for j in range(len(lines))]; ways = ways or [{"pitch": 0, "tempo": 1}] * len(lines); way = dict(zip(files, ways))
    if CFG["voice"]["engine"] == "qwen" and voice.start():
        raw = base.with_name(base.name + ".raw.wav")
        for part in ([lines, files], *([[[l], [f]] for l, f in zip(lines, files)] if len(lines) > 1 else [])):
            ls, fs = part; ok = False; best = None; good = []; n = sum(len(re.sub(r"\s", "", spoken(l))) for l in ls)
            for seed, temp in ((7, None), (21, None), (42, .6), (99, .3), (123, .3)):  # 뒤로 갈수록 차분하게(잘못 읽기가 줄어든다)
                try:
                    said = [spoken(l) for l in [*ls, voice.TAIL]]
                    voice.read(" ".join(said), raw, seed, temp)
                    a = wav(raw); cut = voice.split(a, SR, [len(x) for x in said])
                    if not cut:
                        log(f"음성 다시: {base.name} 문장 경계 없음"); continue
                    cut = cut[:-1]; a = a[:cut[-1][1]]
                    if TIDY:
                        a, cut, cutn = voice.tighten(a, SR, cut, ls)
                        if cutn >= .15: log(f"멈칫한 쉼 줄임: {base.name} {cutn:.1f}초")
                    pace = n / ((cut[-1][1] - cut[0][0]) / SR)
                    seg = transcribe(a, "ko", True); heard = "".join(x["text"] for x in seg); d = voice.differs(" ".join(ls), heard, spoken)
                    if takes > 1 and d <= .08 and 3.5 < pace < 11.5:
                        good.append((*lively(a, cut, home), a, cut))
                        if len(good) >= takes: break
                        continue
                    if d <= .08 and 3.5 < pace < 11.5:
                        hot = prosody.stress(ls, list(hl), [w for x in seg for w in x["words"]], lambda t: voice.norm(t, spoken))
                        for f, y in zip(fs, act(a, cut, ls, [way[f] for f in fs], hot)): sf.write(f, y, SR, subtype="PCM_16")
                        ok = True; break
                    if len(ls) == 1 and 3.5 < pace < 11.5 and (not best or d < best[0]): best = (d, a[cut[0][0]:cut[0][1]])
                    log(f"음성 다시: {base.name} 차이 {d:.0%}, 빠르기 {pace:.1f}")
                except (RuntimeError, OSError) as e:
                    log(f"음성 엔진 오류: {e}")
                    if not voice.start(): break
            if good:
                _, mid, a, cut = max(good, key=lambda g: g[0]); ok = True
                if home is not None: home.append(mid)
                for f, y in zip(fs, act(a, cut, ls, [way[f] for f in fs])): sf.write(f, y, SR, subtype="PCM_16")
            if ok and len(ls) == len(lines):
                break
            if not ok and len(ls) == 1:
                if best and best[0] <= .3:  # 영상 중간에 목소리가 바뀌는 것보다 낫다. 받아쓰기 쪽이 틀린 경우도 많다(낯선 낱말)
                    sf.write(fs[0], act(best[1], [(0, len(best[1]))], ls, [way[fs[0]]])[0], SR, subtype="PCM_16"); log(f"가장 나은 음성 사용(차이 {best[0]:.0%}): {ls[0][:30]}")
                else:
                    log(f"기본 음성으로: {ls[0][:30]}"); speak(ls[0], fs[0])
        raw.unlink(missing_ok=True)
    return [(f, len(wav(f)) / SR if f.exists() else speak(l, f)) for l, f in zip(lines, files)]


def steady_pitch(clips: list[tuple[Path, float]], ways: list[dict], free=1.2, most=4.0) -> list[float]:
    """한 편 안에서 문장마다 딴사람처럼 들리지 않게: 목소리 높이가 '한 편의 가운데 + 그 문장의 역할'에서 free 반음 넘게 벗어난 만큼만 되돌린다.
    문장 안의 억양은 그대로다. 되돌린 뒤의 어긋남(반음)을 돌려준다."""
    A = []
    for (f, _), w in zip(clips, ways):
        a = wav(f); tr = prosody.track(a, SR); v = tr[tr > 0]; A.append((f, a, len(tr), float(np.median(12 * np.log2(v))) - w["pitch"] if len(v) > 20 else None))
    known = [x[3] for x in A if x[3] is not None]; mid = float(np.median(known)) if known else 0.; left = []
    for f, a, n, s in A:
        if s is None: continue
        off = s - mid; fix = float(-np.sign(off) * min(abs(off) - free, most)) if abs(off) > free else 0.
        if abs(fix) >= .2: sf.write(f, prosody.widen(a, SR, 1.0, 4.0, np.full(n, fix)), SR, subtype="PCM_16")
        left.append(round(off + fix, 2))
    return left


def chunks(text: str, limit=17) -> list[str]:
    """자막 한 화면 분량으로 나눈다 (낱말·쉼표 경계, 너무 짧은 꼬리는 앞에 붙임)."""
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > limit:
            out.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
        if cur.endswith((",", ".", "?", "!")) and len(cur) >= 7:
            out.append(cur); cur = ""
    if cur:
        out.append(cur)
    if len(out) > 1 and len(out[-1]) < 5 and len(out[-2]) + len(out[-1]) < limit + 4:
        out[-2:] = [out[-2] + " " + out[-1]]
    for i in range(1, len(out)):  # '합니다' 처럼 토막만 남으면 앞 화면의 마지막 말을 데려온다
        while len(out[i]) < 7 and " " in out[i - 1] and not out[i - 1].endswith((",", ".", "?", "!")) and len(out[i - 1].rsplit(" ", 1)[0]) >= 5:
            out[i - 1], w = out[i - 1].rsplit(" ", 1); out[i] = w + " " + out[i]
    return out


def mark(text: str, hl: list[str]) -> str:
    t = html.escape(text.rstrip(".,"))
    for w in sorted({html.escape(h.strip()) for h in hl if len(h.strip()) > 1}, key=len, reverse=True):
        if w in t and "<b>" not in t:
            t = t.replace(w, f"<b>{w}</b>", 1)
    return t


SYNC = ("flow", "list", "timeline", "bars", "calendar", "versus")
_num = lambda t: set(re.findall(r"\d+(?:\.\d+)?", t.replace(",", "")))
def _keys(x: dict) -> set[str]:
    """이 항목을 가리키는 말: 숫자, 두 글자 넘는 낱말, 조사를 뗀 꼴."""
    t = " ".join(str(x.get(k) or "") for k in ("head", "value", "text")); w = re.findall(r"[가-힣A-Za-z]{2,}", t)
    return _num(t) | set(w) | {a[:-1] for a in w if len(a) > 2}
def _in(k: str, text: str) -> bool:
    return bool(re.search(rf"(?<![\d.]){re.escape(k)}(?!\d)", text)) if k[0].isdigit() else k in text


def cues(x: dict, caps: list[tuple[float, str]], dur: float) -> dict:
    """소리와 움직임을 한 시계에 맞춘다 (docs/MOTION.md): 말이 그 항목에 닿을 때 항목이 나오고(at), 말이 큰 숫자에 닿을 때 숫자가 한 번 눌린다(hit).
    caps = [(장면 시작부터 몇 초, 자막 html)]. 맞는 말을 못 찾은 항목은 앞뒤 사이에 고르게 놓고, 무엇이든 끝나기 1.4초 전에는 다 나와 있다."""
    said = [(t, html.unescape(re.sub(r"<[^>]+>", "", c)).replace(",", ""), c) for t, c in caps]; last = max(.15, dur - 1.4); its = x.get("items") or []
    if x["type"] in SYNC and its:
        keys = [_keys(i) for i in its]; m, prev = [.15], .15
        for n in range(1, len(its)):
            own = keys[n] - set().union(*(k for j, k in enumerate(keys) if j != n))  # 다른 항목에도 있는 말로는 찾지 않는다
            m.append(next((t for t, c, _ in said if prev <= t <= last and any(_in(k, c) for k in own)), None)); prev = m[n] or prev
        at = [.15]
        for n in range(1, len(its)):
            if m[n] is None:
                j = next((j for j in range(n + 1, len(its)) if m[j] is not None), None); left = (j or len(its)) - n
                v = at[-1] + (m[j] - at[-1]) / (left + 1) if j else at[-1] + min(1.7, max(.35, (last - at[-1]) / left))
                if x["type"] == "versus": v = .35  # 견주는 두 칸은 맞는 말이 없으면 처음부터 함께 보인다
            else: v = m[n]
            at.append(round(min(max(v, at[-1] + .35), max(last, at[-1] + .35)), 2))
        return {"at": at}
    if x["type"] == "stat":
        ok = [(t, c, h) for t, c, h in said if .9 <= t <= last]; nums = _num(str(x.get("value") or ""))
        hit = next((t for t, c, _ in ok if any(_in(k, c) for k in nums)), None) or next((t for t, _, h in ok if "<b>" in h), None)
        return {"hit": round(hit, 2)} if hit else {}
    return {}


def timeline(ep: dict, work: Path, clip: dict | None, long: bool) -> dict:
    """음성을 만들고 장면·자막 시각을 정한다."""
    vo = work / "vo"; vo.mkdir(exist_ok=True)
    for f in vo.glob("*.wav"): f.unlink(missing_ok=True)
    limit = 26 if long else 15
    t, caps, parts, scenes, sfx = 0.12, [], [], [], []; ways = prosody.plan(ep["scenes"]); rest = CFG["voice"].get("rest", 9.); quiet = 9.
    takes = CFG["voice"].get("takes", 1); home = []; ways = prosody.gentle(ways) if takes > 1 else ways
    said = {i: speak_scene(x["say"], vo / f"{i:02d}", ways[i], x.get("hl", []), takes, home) for i, x in enumerate(ep["scenes"]) if x["type"] != "clip"}
    if CFG["voice"].get("same") and said: steady_pitch([c for i in said for c in said[i]], [w for i in said for w, _ in zip(ways[i], said[i])], CFG["voice"]["same"])
    for i, x in enumerate(ep["scenes"]):
        s = {**x, "start": 0.0 if i == 0 else round(t, 3)}
        c0 = len(caps)
        if x["type"] == "clip":
            t += .15
            parts.append({"file": str(clip["audio"]), "at": t, "clip": True})
            for a, b, ko in clip["lines"]:
                caps.append({"t0": round(t + a, 3), "t1": round(t + b, 3), "html": html.escape(ko), "speech": True})
            t += clip["seconds"] + .2
        else:
            for text, w, (f, d) in zip(x["say"], ways[i], said[i]):
                t += max(0., min(w["before"], rest - quiet)) if parts else w["before"]  # 앞 문장 뒤의 쉼과 합쳐 rest 초를 넘지 않게
                parts.append({"file": str(f), "at": t, "text": text, "db": w["db"]})
                cs = chunks(text, limit); share = [len(re.sub(r"\s", "", spoken(c))) + 1.2 for c in cs]; u = t
                for c, k in zip(cs, share):
                    dt = d * k / sum(share)
                    caps.append({"t0": round(u, 3), "t1": round(u + dt, 3), "html": mark(c, x.get("hl", []))}); u += dt
                t += d + w["after"]; quiet = w["after"]
        t = max(t, s["start"] + {"outro": 3.2, "model": 6.5}.get(x["type"], 1.6))
        s["end"] = round(t, 3); s.pop("say", None); scenes.append(s)
        if x["type"] != "clip": s.update(cues(x, [(c["t0"] - s["start"], c["html"]) for c in caps[c0:]], t - s["start"]))
        if i:
            sfx.append((s["start"] - .08, "whoosh", .22))
        n = len(x.get("items", []))
        if x["type"] in ("stat", "hook"): sfx.append((s["start"] + .2, "dundun" if i == 0 else "pop", .4))
        if s.get("hit"): sfx.append((s["start"] + s["hit"], "tick", .3))
        elif x["type"] == "model":
            n = len(json.loads(p.read_text(encoding="utf-8"))["labels"]) if (p := SSD / "model" / "1920x1080" / x.get("model", "") / "parts.json").exists() else 0
            sfx += [(s["start"] + 2.1 + k * min(1.7, max(.35, max(1, t - s["start"] - 2.2) * .72 / max(1, n))), "tick", .3) for k in range(n)]
        elif x["type"] in ("flow", "list", "timeline", "bars", "calendar"):
            sfx += [(s["start"] + a, "tick", .3) for a in s.get("at", [])]  # 항목이 나오는 그 순간에 (player.js 와 같은 시각)
    voice.stop()
    dur = round(t + .35, 3); scenes[-1]["end"] = dur
    for a, b in zip(caps, caps[1:]):  # 짧은 틈은 메워 깜빡임을 없앤다
        if 0 < b["t0"] - a["t1"] < .35: a["t1"] = b["t0"]
    return {"duration": dur, "scenes": scenes, "captions": caps, "voice": parts, "sfx": sfx}


def flow(tl: dict) -> str:
    """말의 흐름 기록: 잘되는 쇼츠는 말하는 시간 84~94%, 가장 긴 쉼 0.9초 안쪽 (docs/VOICE.md)."""
    v = [(x["at"], x["at"] + len(wav(x["file"])) / SR) for x in tl["voice"]]; gap = max([b[0] - a[1] for a, b in zip(v, v[1:])] or [0])
    return f"말하는 시간 {sum(b - a for a, b in v) / tl['duration']:.0%}, 가장 긴 쉼 {gap:.1f}초"


def chapters(tl: dict) -> list[tuple[int, str]]:
    """유튜브 목차: 0초부터, 10초 이상 간격."""
    out = []
    for x in tl["scenes"]:
        if x.get("chapter") and (not out or x["start"] - out[-1][0] >= 10): out.append((int(x["start"]), x["chapter"]))
    return out


def even(x: np.ndarray) -> np.ndarray:
    """곡 안에서 크기가 들쭉날쭉한 것을 천천히 고르게 (조용한 도입부가 안 들리거나 갑자기 커져 말을 덮지 않게, 최대 ±8dB)."""
    h = SR // 2; n = len(x) // h
    if n < 6:
        return x
    p = (x[:n * h] ** 2).mean(1).reshape(n, h).mean(1); p = np.convolve(np.pad(p, 3, mode="edge"), np.ones(7) / 7, "valid")
    g = np.clip(np.sqrt(np.median(p) / (p + 1e-9)) ** .8, .4, 2.5)
    return (x * np.interp(np.arange(len(x)), (np.arange(n) + .5) * h, g)[:, None]).astype(np.float32)


def duck(e: np.ndarray, under: float, calm=False) -> np.ndarray:
    """0.01초마다 말소리가 있는지(e) → 음악 크기(배)."""
    env = np.zeros(len(e)); g = 1.0; back, top, up = (60, .4, .01) if calm else (2, .6, .02)
    for i in range(len(e)):
        tgt = under if e[max(0, i - back):i + 18].any() else top
        g += (tgt - g) * (.12 if tgt < g else up); env[i] = g
    return env


def mix(tl: dict, music: list[tuple[float, str]], out: Path, calm=False, polish=None) -> None:
    """calm: 짧은 쉼에서는 음악을 낮춘 채로 두고(쉼마다 출렁이지 않게), 길게 쉴 때만 천천히 올린다. polish: 완성된 목소리의 음색 보정(None 이면 설정의 clear)."""
    N = int(tl["duration"] * SR); vo = np.zeros((N, 2), np.float32); fx = np.zeros_like(vo)
    def put(dst, a, at, g=1.0):
        i = max(0, int(at * SR)); a = a[:max(0, N - i)]; dst[i:i + len(a)] += a * g
    def level(a, db=-19.0):  # 말소리 크기를 고르게
        loud = a[np.abs(a).max(1) > .02]
        return a * min(8, 10 ** (db / 20) / (np.sqrt((loud ** 2).mean()) + 1e-9)) if len(loud) else a
    says = [(v, wav(v["file"])) for v in tl["voice"]]; mine = [a for v, a in says if not v.get("clip")]
    fix = clear.curve(np.concatenate(mine), SR, k=.5) if (CFG["voice"].get("clear") if polish is None else polish) and mine else None  # 한 편 전체를 같은 값으로 (문장마다 음색이 달라지지 않게)
    for v, a in says:
        if fix is not None and not v.get("clip"): a = clear.steady(clear.soften(clear.apply(a, fix, SR), SR), SR)
        put(vo, level(a, -19.0 + v.get("db", 0)), v["at"])
    cache = {}
    for at, n, g in tl["sfx"]:
        if n not in cache: cache[n] = wav(ROOT / "assets" / "sfx" / f"{n}.wav")
        put(fx, cache[n], at, g * .5)
    m = np.zeros_like(vo); cuts = [t for t, _ in music]; fade = int(1.5 * SR)
    for (_, name), (t0, t1) in zip(music, zip(cuts, [*cuts[1:], tl["duration"]])):  # 롱폼은 묶음이 바뀔 때 곡도 바뀐다
        a, b = int(t0 * SR), min(N, int(t1 * SR) + fade); x = wav(bgm.track(name), 0, (b - a) / SR + 25)
        st = np.where(np.abs(x).max(1) > .03)[0]; x = x[st[0] if len(st) else 0:]
        while len(x) < b - a: x = np.concatenate([x, x])
        x = even(x[:b - a]); x *= 10 ** (-20 / 20) / (np.sqrt((x ** 2).mean()) + 1e-9)
        if a: x[:fade] *= np.linspace(0, 1, fade)[:, None]
        if b < N: x[-fade:] *= np.linspace(1, 0, fade)[:, None]
        m[a:b] += x
    hop = 480; e = np.abs(vo).max(1)[:N // hop * hop].reshape(-1, hop).max(1) > .015  # 말할 때 음악을 낮춘다
    env = duck(e, CFG["voice"].get("under", .27), calm)
    env = np.interp(np.arange(N), np.arange(len(env)) * hop, env)[:, None]
    f = np.ones(N); k = int(1.2 * SR); f[-k:] = np.linspace(1, 0, k); f[:4800] = np.linspace(0, 1, 4800)
    a = vo + fx + m * env * f[:, None]
    raw = out.with_suffix(".mix.wav"); sf.write(raw, a, SR, subtype="FLOAT")
    lu = "loudnorm=I=-14:TP=-1.5:LRA=11"
    r = subprocess.run([str(FFMPEG), "-hide_banner", "-i", str(raw), "-af", lu + ":print_format=json", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    d = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    ff("-i", raw, "-af", f"{lu}:measured_I={d['input_i']}:measured_TP={d['input_tp']}:measured_LRA={d['input_lra']}:measured_thresh={d['input_thresh']}:offset={d['target_offset']}:linear=true,alimiter=limit=0.84:level=false", "-ar", str(SR), out)
    raw.unlink()


def transcribe(a: np.ndarray, lang: str, words=False) -> list[dict]:
    import mlx_whisper
    from scipy.signal import resample_poly
    r = mlx_whisper.transcribe(resample_poly(a.mean(1), 1, 3).astype(np.float32), path_or_hf_repo=WHISPER, language=lang, condition_on_previous_text=False, word_timestamps=words)
    return [{"start": s["start"], "end": s["end"], "text": s["text"].strip(), "words": s.get("words", [])} for s in r["segments"] if s["text"].strip()]


def voice_check(tl: dict) -> float:
    """만든 음성을 다시 받아써서 대본과 맞는지 (말 건너뜀·발음 사고 찾기). 0=똑같음."""
    v = [x for x in tl["voice"] if not x.get("clip")]
    gap = np.zeros((int(.3 * SR), 2), np.float32)
    heard = "".join(s["text"] for s in transcribe(np.concatenate([y for x in v for y in (wav(x["file"]), gap)]), "ko"))
    n = lambda t: re.sub(r"[^가-힣]", "", spoken(t))
    return 1 - difflib.SequenceMatcher(None, n(" ".join(x["text"] for x in v)), n(heard), autojunk=False).ratio()


BG_MATE = {"chip": ["server", "globe"], "network": ["server", "chip"], "coin": ["globe", "bars"], "bars": ["globe", "chip"], "globe": ["bars", "network"], "server": ["network", "chip"]}


PROMISE = "매일 아침 7시 · 밤 9시 새 영상"  # 다시 올 이유. config [slots] 와 같아야 한다 (시험이 확인)
BACK = ("hook", "stat", "flow", "versus", "bars", "quote", "list", "timeline", "chart", "calendar", "outro")


def cover_pic(name: str, W: int, H: int) -> dict | None:
    """표지·첫 화면에 깔 그림: 인물 이름, 자료사진 이름, 3D 장면 이름 가운데 하나."""
    if name in CFG["people"] and (p := media.vetted(CFG["people"][name])):
        return {"image": (SSD / p["path"]).as_uri(), "kind": "person", "credit": "자료사진: " + p["credit"], "note": f"사진 {name}: {p['credit']} {p['page']} (크기 조정)"}
    if p := media.library().get(name):
        return {"image": (SSD / p["path"]).as_uri(), "kind": "photo", "credit": "자료사진: " + p["credit"], "note": f"자료사진: {p['credit']} {p['page']} (크기 조정)"}
    if (f := SSD / "model" / f"{W}x{H}" / (name or "-") / "0120.jpg").exists():
        return {"image": f.as_uri(), "kind": "model", "credit": "", "note": ""}
    return None


def soft(work: Path, uri: str) -> str:
    """띠 뒤에 깔 흐린 그림. 프레임마다 흐리게 만들면 느려서 아주 작은 그림을 한 번만 만들어 늘려 쓴다."""
    src = Path(urllib.parse.unquote(uri.removeprefix("file://"))); d = work / "soft"; d.mkdir(exist_ok=True); f = d / (re.sub(r"\W+", "_", src.stem)[-50:] + ".jpg")
    if not f.exists(): ff("-i", src, "-vf", "scale=-2:200,crop=min(iw\\,112):200,gblur=sigma=9,scale=540:-2:flags=bicubic", "-frames:v", "1", "-q:v", "3", f)
    return f.as_uri()


def source_line(names: list[str], tail: str, long: bool) -> str:
    """화면 아래 '자료: …' 한 줄. 쇼츠는 760px 한 줄에 들어갈 만큼만 적고 나머지는 '외 N곳' (두 줄이 되면 사진 출처와 겹친다. 2026-12-30 매체 5곳짜리 편)."""
    wide = lambda t: sum(1 if ord(c) > 0x2E7F else .56 for c in t); room = (60 if long else 27.5) - wide(tail); keep = names[:1]
    for n in names[1:6]:
        if wide(" · ".join([*keep, n])) + (wide(" 외 9곳") if len(keep) + 1 < len(names) else 0) > room: break
        keep.append(n)
    return " · ".join(keep) + (f" 외 {len(names) - len(keep)}곳" if len(names) > len(keep) else "") + tail


def render(ep: dict, tl: dict, work: Path, charts: dict, src: list[dict], long: bool, board=(), clip=None, no_photo=()) -> dict:
    W, H = (1920, 1080) if long else (1080, 1920)
    day = max(x["at"] for x in src)[:10].replace("-", ".")
    names = list(dict.fromkeys(x["outlet"] for x in src if x["id"] not in ("board", "agenda")))
    credit_src = source_line(names, "" if src[0].get("ever") else f" ({day})", long)
    credits, scenes = [], []
    for n, s in enumerate(tl["scenes"]):
        s = {k: v for k, v in s.items() if v not in (None, "")}
        s["source"] = credit_src
        if n == 0 and s["type"] == "hook" and 0 not in no_photo and (c := cover_pic(ep.get("cover", ""), W, H)):  # 첫 화면이 곧 쇼츠의 표지다
            s["image"], s["kind"], s["credit"] = c["image"], c["kind"], c["credit"]
            if c["note"]: credits.append(c["note"])
        if s.get("pic") and (n not in no_photo or (n == 0 and ep.get("cover"))) and s["type"] in BACK and "image" not in s and (p := media.library().get(s["pic"])):  # 글자 장면 뒤에 깔 사진
            s["back"], s["backcredit"] = (SSD / p["path"]).as_uri(), "자료사진: " + p["credit"]; credits.append(f"자료사진: {p['credit']} {p['page']} (크기 조정)")
        if s.get("pic2") and n not in no_photo and not long and (s.get("back") or s.get("image") or s["type"] in ("image", "photo", "quote")) and (p := media.library().get(s["pic2"])):  # 장면 가운데에서 그림을 한 번 더 바꾼다
            s["back2"], s["back2credit"] = (SSD / p["path"]).as_uri(), "자료사진: " + p["credit"]; credits.append(f"자료사진: {p['credit']} {p['page']} (크기 조정)")
        if s["type"] in ("photo", "quote"):
            p = media.vetted(CFG["people"][s["speaker"]]) if s.get("speaker") in CFG["people"] and n not in no_photo else None
            if p:
                s["person"] = True; s["image"], s["credit"] = (SSD / p["path"]).as_uri(), "자료사진: " + p["credit"]; credits.append(f"사진 {s['speaker']}: {p['credit']} {p['page']} (크기 조정)")
            elif s["type"] == "photo":  # 쓸 수 있는 사진이 없으면 글자 장면으로
                s.update(type="hook", value=s["speaker"], label=s.get("label", ""))
            if s["type"] == "photo": s["label"] = " · ".join(x for x in (s["speaker"], s.get("label")) if x)
        elif s["type"] == "image":
            p = None if n in no_photo else media.library().get(s["search"])
            if p:
                s.update(type="photo", image=(SSD / p["path"]).as_uri(), credit="자료사진: " + p["credit"]); credits.append(f"자료사진: {p['credit']} {p['page']} (크기 조정)")
            else:
                s.update(type="hook", value=s["label"], label="")
        elif s["type"] == "model":
            d = SSD / "model" / f"{W}x{H}" / s["model"]
            if (d / ".done").exists():
                s.update(dir=d.as_uri(), frames=int((d / ".done").read_text()), parts=json.loads((d / "parts.json").read_text(encoding="utf-8")))
            else:
                s.update(type="hook", value=s.get("label") or "", label="")
        elif s["type"] == "chart":
            c = charts[s["chart"]]; s.update({k: c[k] for k in ("points", "value", "fmt", "note")}); s["label"] = c["label"]; s["source"] = c["source"]; credits.append("차트 자료: " + c["source"])
        elif s["type"] == "clip":
            s.update(dir=Path(clip["dir"]).as_uri(), frames=clip["frames"], credit=clip["credit"], speaker=f"{clip['person']} · {clip['date']}"); credits.append(f"영상: {clip['title']} / {clip['credit']} {clip['page']} (일부 발췌, 한국어 자막 추가)")
        elif s["type"] == "board":
            s.update(rows=list(board), source="언론에 보도된 종가를 모아 계산 · ECB · 미 재무부", note="직전 주 마지막 종가와 비교")
        elif s["type"] == "calendar":
            s["note"] = "한국 시각 · 일정은 바뀔 수 있어요"
        elif s["type"] == "outro":
            if not long: s["promise"] = PROMISE
            s["note"] = "정보 전달용 영상이며 투자 권유가 아닙니다.\n투자 판단과 책임은 본인에게 있습니다."
        if not long:
            for a, b in (("image", "blur"), ("back", "backblur"), ("back2", "back2blur")):
                if s.get(a): s[b] = soft(work, s[a])
        scenes.append(s)
    bgs = [{"dir": b.as_uri(), "frames": int((b / ".done").read_text())} for b in (SSD / "bg" / f"{W}x{H}" / k for k in [ep["background"], *BG_MATE[ep["background"]]]) if (b / ".done").exists()]
    r = {"width": W, "height": H, "fps": CFG["video"]["fps"], "duration": tl["duration"], "theme": ep["theme"], "chip": ep["chip"], "title_lines": ep["title_lines"], "scenes": scenes, "captions": tl["captions"], "bgs": bgs}
    (work / "render.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return {"credits": list(dict.fromkeys(credits)), "render": r}


def thumb(ep: dict, r: dict, work: Path, board) -> Path:
    """롱폼 표지 1280x720: 화면 가득 그림 하나 + 아래 굵은 두 줄 + 작은 근거 띠 (docs/RESEARCH.md 8장)."""
    d = work / "thumb"; d.mkdir(exist_ok=True); names = [ep.get("cover")]
    for t in ("quote", "photo", "model"):  # 대본이 고른 그림이 없으면 영상에 나오는 인물 → 3D 장면
        names += [x.get("speaker") or x.get("model") for x in ep["scenes"] if x["type"] == t]
    pic = next((c for n in names if n and (c := cover_pic(n, 1920, 1080))), None)
    if not pic:
        pic = next(({"image": s["image"], "kind": "photo", "credit": s.get("credit", "")} for s in r["scenes"] if s["type"] == "photo" and s.get("image")), {})
    top = max((x for x in board if x["change"].endswith("%")), key=lambda x: abs(x["pct"]), default=None)
    sc = {"type": "thumb", "lines": ep["thumb"], "tag": ep.get("thumb_tag", ""), "row": top, **{k: pic.get(k) for k in ("image", "kind", "credit")}, "start": 0, "end": 3}
    (d / "render.json").write_text(json.dumps({**{k: r[k] for k in ("fps", "theme", "chip", "bgs")}, "width": 1280, "height": 720, "duration": 3, "title_lines": ["", ""], "scenes": [sc], "captions": []}, ensure_ascii=False), encoding="utf-8")
    node(d, "--shots", d / "out", "2.5", timeout=120)
    return d / "out" / "s00.jpg"


def node(*args, timeout=3600) -> str:
    n = shutil.which("node") or str(sorted((Path.home() / ".nvm/versions/node").glob("*/bin/node"))[-1])
    return run([n, ROOT / "web" / "render.mjs", *args], timeout=timeout).stdout


def shots(work: Path, r: dict) -> list[Path]:
    """장면마다 다 나온 순간의 정지 화면 (검수용) + 첫 화면."""
    ts = [round(min(s["end"] - .32, s["start"] + max(1.2, (s["end"] - s["start"]) * .92)), 2) for s in r["scenes"]]
    two = [i for i, s in enumerate(r["scenes"]) if s.get("back2")]; ts += [round(r["scenes"][i]["start"] + (r["scenes"][i]["end"] - r["scenes"][i]["start"]) * .25, 2) for i in two]  # 그림이 바뀌는 장면은 첫 그림도 본다 (s05a.jpg)
    d = work / "shots"; shutil.rmtree(d, ignore_errors=True)
    info = json.loads(node(work, "--shots", d, ",".join(map(str, ts)), timeout=300).splitlines()[0])
    for k, i in enumerate(two): (d / f"s{len(r['scenes']) + k:02d}.jpg").rename(d / f"s{i:02d}a.jpg")
    small = [{"at": ts[i], "shot": i, "text": "장면 전체", "part": "scene", "why": f"내용이 많아 글씨가 {k:.0%} 로 작아짐"} for i, k in enumerate(info["scale"]) if k < .6]
    (d / "fit.json").write_text(json.dumps(info.get("bad", []) + small, ensure_ascii=False), encoding="utf-8")
    return sorted(d.glob("s*.jpg"))  # ._ 로 시작하는 exFAT 숨김 파일 제외


def misfit(work: Path) -> list[dict]:
    """기종에 따라 잘리거나 앱 버튼에 가려질 글자 (player.js 의 audit 이 모든 장면·자막에서 잰 것) → 화면 검수와 같은 모양."""
    bad = load(work / "shots" / "fit.json", [])
    if bad: log("잘릴 수 있는 글자: " + " / ".join(f"{b['at']}초 '{b['text']}' {b['why']}" for b in bad)[:300])
    return [{"file": f"s{b['shot']:02d}.jpg", "kind": "layout", "what": f"'{b['text']}' {b['why']}"} for b in bad if b["part"] in ("scene", "model")]


def finish(work: Path, r: dict, out: Path) -> None:
    v = work / "v.mp4"
    log(node(work, v, FFMPEG, CFG["video"]["workers"]).strip().splitlines()[-1])
    part = out.with_name(out.stem + ".part.mp4")
    ff("-i", v, "-i", work / "a.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", part)
    part.replace(out); v.unlink()


def qa(out: Path, r: dict) -> list[str]:
    """완성 파일을 실제로 끝까지 풀어 보고 검사한다."""
    p = subprocess.run([str(FFMPEG), "-hide_banner", "-nostats", "-i", str(out), "-vf", "scale=270:-2,blackdetect=d=0.6:pix_th=0.06,freezedetect=n=0.0003:d=4", "-af", "silencedetect=n=-45dB:d=1.5,ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, timeout=900)
    t, e = p.stderr, []
    if p.returncode or re.search(r"Error|corrupt|Invalid data", t): e.append("파일이 깨짐")
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", t); sec = int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]) if d else 0
    if abs(sec - r["duration"]) > .5: e.append(f"길이가 다름 {sec:.1f}/{r['duration']:.1f}")
    if f"{r['width']}x{r['height']}" not in t: e.append("화면 크기가 다름")
    if "black_start" in t: e.append("검은 화면 구간")
    if "freeze_start" in t: e.append("멈춘 화면 구간")
    if "silence_start" in t: e.append("소리 없는 구간")
    I = re.findall(r"I:\s+(-?[\d.]+) LUFS", t); pk = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", t)
    if not I or abs(float(I[-1]) + 14) > 1.5: e.append(f"음량 {I[-1] if I else '?'} LUFS")
    if pk and float(pk[-1]) > -.5: e.append(f"최대 소리 {pk[-1]} dB")
    return e


def fetch_clip(c: dict, work: Path) -> dict:
    """클립 원본을 SSD 로 받고 소리를 받아쓴다."""
    f = work / "clip.webm"
    run(["/usr/bin/curl", "-sfL", "-m", "900", "-A", "news-digest-reader/1.0", "-o", f, c["url"]], timeout=930) if str(c["url"]).startswith("http") else shutil.copy(c["url"], f)
    return {**c, "file": f, "segs": transcribe(wav(f), "en")}


def cut_clip(c: dict, sg: dict, work: Path) -> dict:
    a, b = c["segs"][sg["first"]]["start"], c["segs"][sg["last"]]["end"]
    a, b = max(0, a - .1), b + .15
    if not 8 <= b - a <= 40: raise Stop(f"고른 구간 길이가 맞지 않아요 ({b - a:.0f}초)")
    d = work / "clip"; d.mkdir(exist_ok=True)
    ff("-ss", a, "-t", b - a, "-i", c["file"], "-vf", f"fps={CFG['video']['fps']},scale=1280:-2", "-q:v", "4", d / "%05d.jpg")
    au = work / "clip.wav"; sf.write(au, wav(c["file"], a, b - a), SR, subtype="PCM_16")
    ko = {x["i"]: x["ko"] for x in sg["lines"]}
    lines = [(max(0, c["segs"][i]["start"] - a), c["segs"][i]["end"] - a, ko[i]) for i in range(sg["first"], sg["last"] + 1) if ko.get(i)]
    return {**c, "dir": d, "frames": len(list(d.glob("[0-9]*.jpg"))), "audio": au, "seconds": b - a, "lines": lines, "ko": " ".join(x[2] for x in lines)}
