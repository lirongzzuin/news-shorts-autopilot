"""배경 음악: 분위기 여덟 가지에서 내용에 맞는 곡을, 오래 안 쓴 것부터.
곡은 모두 Kevin MacLeod (incompetech.com, CC BY 4.0, 상업 이용 가능). 고른 과정은 docs/RESEARCH.md 10."""
from __future__ import annotations

import random, re
from pathlib import Path

from .core import DATA, SSD, Stop, load

MEAN = {"tense": "급락·위기·규제·사고처럼 불안한 소식", "mystery": "'왜 그럴까' 숨은 이유를 파헤치는 이야기, 의혹·해킹", "tech": "칩·AI·데이터센터의 원리와 새 기술 설명",
        "drive": "급등·신기록·치열한 경쟁처럼 속도감 있는 소식", "epic": "수십조 원 투자·국가 전략·판이 바뀌는 큰 이야기", "calm": "기초 설명, 연금·대출·물가처럼 차분히 짚는 이야기",
        "bright": "내게 도움이 되는 소식, 회복·개선·기회", "groove": "기업인·회사 이야기, 가볍고 재미있는 화제"}
MUSIC = {
    "tense": ["Lightless Dawn", "Ossuary 6 - Air", "The Complex", "Stay the Course", "Invariance", "Simplex", "Crypto", "I Can Feel it Coming", "Constance"],
    "mystery": ["Impact Prelude", "Rising Tide", "Half Mystery", "Twisting", "Unwritten Return", "Secrets of the Schoolyard", "Ossuary 7 - Resolve", "Phantom from Space"],
    "tech": ["Deep Haze", "Dispersion Relation", "Electrodoodle", "Voltaic", "Ether Vox", "Beauty Flow", "Limit 70", "Tech Live", "Screen Saver", "Special Spotlight", "Space 1990-B", "Killing Time"],
    "drive": ["Newer Wave", "Raving Energy", "Laser Groove", "EDM Detection Mode", "Delightful D", "Nonstop", "Neon Laser Horizon", "Getting it Done", "Brain Dance", "Ethernight Club", "Realizer"],
    "epic": ["Industrial Cinematic", "Crossing the Chasm", "Undaunted", "The Lift", "Stormfront", "Motherlode", "Fearless First", "Urban Gauntlet", "Exit the Premises"],
    "calm": ["Floating Cities", "Chill Wave", "Digital Lemonade", "Clean Soul", "Study And Relax", "Late Night Radio", "Eternity", "Universal", "Almost New", "Vibing Over Venus"],
    "bright": ["Inspired", "Wallpaper", "Montauk Point", "Fretless", "Carpe Diem", "Odyssey", "Nowhere Land", "On My Way", "Brightly Fancy", "Groundwork", "Loopster"],
    "groove": ["Werq", "Funky Chunk", "ZigZag", "Your Call", "Miami Viceroy", "Backbay Lounge", "Lobby Time", "Disco Lounge", "Poppers and Prosecco"],
}
NEAR = {"tense": "mystery", "mystery": "tense", "tech": "calm", "drive": "epic", "epic": "drive", "calm": "tech", "bright": "groove", "groove": "bright"}


def track(n: str) -> Path:
    return SSD / "music" / (re.sub(r"[^a-z0-9_]", "", n.lower().replace(" ", "_")) + ".mp3")


def used() -> list[str]:
    return [m for h in load(DATA / "episodes.json", []) for m in ([h["music"]] if isinstance(h.get("music"), str) else h.get("music") or [])]


def recent(n=4) -> str:
    """지난 편들의 분위기 (대본 작가에게 알려 주는 말)."""
    of = {t: k for k, v in MUSIC.items() for t in v}
    return ", ".join(of[m] for m in used()[-n:] if m in of) or "없음"


def pick(mood: str, taken=(), past: list[str] | None = None) -> str:
    """분위기에 맞는 곡 가운데 한 번도 안 쓴 것, 없으면 가장 오래전에 쓴 것."""
    past = used() if past is None else past; last = {m: i for i, m in enumerate(past)}
    for names in (MUSIC.get(mood, []), MUSIC.get(NEAR.get(mood, ""), []), [n for v in MUSIC.values() for n in v]):
        if ok := [n for n in names if n not in taken and track(n).exists()]:
            random.shuffle(ok); return min(ok, key=lambda n: last.get(n, -1))
    raise Stop("배경 음악 파일이 SSD 에 없어요")


def sections(mood: str, tl: dict, long: bool) -> list[tuple[float, str]]:
    """[(시작 시각, 분위기)]. 쇼츠는 한 곡, 롱폼은 묶음(chapter)의 분위기를 따라 바뀐다. 한 곡은 45초 넘게, 같은 분위기여도 150초가 지나면 새 곡."""
    out = [(0.0, mood)]
    for x in tl["scenes"][1:] if long else []:
        if x.get("chapter"):
            m = x.get("bgm") or out[-1][1]; gone = x["start"] - out[-1][0]
            if gone >= (45 if m != out[-1][1] else 150) and tl["duration"] - x["start"] >= 30: out.append((x["start"], m))
    if long and tl["scenes"][0].get("bgm"): out[0] = (0.0, tl["scenes"][0]["bgm"])
    return out


def plan(mood: str, tl: dict, long: bool) -> list[tuple[float, str]]:
    """[(시작 시각, 곡)]"""
    out = []
    for t, m in sections(mood, tl, long): out.append((t, pick(m, [n for _, n in out])))
    return out
