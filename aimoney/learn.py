"""올린 뒤의 분석: 같은 나이의 조회수·시청 유지율 기록 → 규칙 하나씩 시험(적용/미적용 번갈아) → 효과 있을 때만 남긴다. 기획은 docs/IMPROVE.md"""
from __future__ import annotations

import math, random, re, statistics as st
from datetime import datetime, timedelta, timezone

from .core import CFG, DATA, load, log, notify, save

METRICS, BOOK = DATA / "metrics.json", DATA / "playbook.json"
MARKS = (24, 72, 168)              # 공개 뒤 몇 시간의 조회수끼리 비교할지
NEED, ARM, KEEP, WORSE, MOST = 10, 10, .65, .35, 6   # 시작에 필요한 쇼츠 수 · 시험 한쪽 편수 · 남기는 기준 · 조회수가 이만큼 나쁘면 버림 · 규칙 최대 개수
SLOTS = ("morning", "evening")     # 매일 올라가는 쇼츠에서만 시험한다
DEEP = 100                         # 조회 100회가 안 되면 시청 유지율을 비교에 쓰지 않는다


# --- 1. 기록 -----------------------------------------------------------------------------------
def age(rec: dict, now: datetime) -> float:
    return (now - datetime.fromisoformat(rec["at"].replace("Z", "+00:00"))).total_seconds() / 3600


def views_at(rec: dict, hours: float) -> int | None:
    """공개 hours 시간 뒤의 조회수. 앞뒤 기록 사이를 로그 눈금으로 잇는다. 아직 그 나이가 아니거나 앞뒤 기록이 너무 멀면 None."""
    a = [(0.0, 0)] + [(x[0], x[1]) for x in rec.get("snap", [])]
    for (h0, v0), (h1, v1) in zip(a, a[1:]):
        if h0 <= hours <= h1:
            if h1 - h0 > max(14, hours * .35): return None
            k = (hours - h0) / max(h1 - h0, 1e-9)
            return round(math.expm1(math.log1p(v0) * (1 - k) + math.log1p(v1) * k))
    return None


def collect() -> None:
    """공개된 영상의 숫자를 기록한다 (하루 5번 기사 모을 때 + 만들기 직전). 조회수 1단위, 시청 유지율은 별도 API."""
    from .collect import yt
    eps = [h for h in load(DATA / "episodes.json", []) if h.get("video", {}).get("id")][-50:]; m = load(METRICS, {}); now = datetime.now(timezone.utc)
    if not eps:
        return
    for i in yt("videos", part="snippet,statistics", id=",".join(h["video"]["id"] for h in eps))["items"]:  # 비공개 영상은 오지 않는다
        r = m.setdefault(i["id"], {"snap": []}); r["at"] = i["snippet"]["publishedAt"]; s = i["statistics"]; a = round(age(r, now), 2)
        r["now"] = int(s.get("viewCount", 0))
        if a <= MARKS[-1] + 24 and (not r["snap"] or a - r["snap"][-1][0] >= .5):
            r["snap"].append([a, r["now"], int(s.get("likeCount", 0)), int(s.get("commentCount", 0))])
    save(METRICS, m)
    try:
        watch(eps, m, now); save(METRICS, m)
    except Exception as e:  # noqa: BLE001 - 유지율은 없어도 제작과 조회수 기록은 계속
        log(f"시청 유지율 기록 건너뜀: {e}"[:160])


def watch(eps: list[dict], m: dict, now: datetime) -> None:
    """유튜브 분석: 평균 시청 비율과 구간별 유지율. 결과는 1~3일 늦게 나온다. 하루 한 번, 공개 8일까지."""
    from googleapiclient.discovery import build
    from . import publish
    ids = [h["video"]["id"] for h in eps if (r := m.get(h["video"]["id"])) and 20 < age(r, now) < MARKS[-1] + 48 and now.strftime("%F") != r.get("watched")]
    if not ids:
        return
    api = build("youtubeAnalytics", "v2", credentials=publish.credentials(), cache_discovery=False)
    def ask(**q):
        r = api.reports().query(ids="channel==MINE", startDate=(now - timedelta(days=12)).strftime("%F"), endDate=now.strftime("%F"), **q).execute()
        c = [x["name"] for x in r["columnHeaders"]]; return [dict(zip(c, x)) for x in r.get("rows", [])]
    got = {x["video"]: x for x in ask(dimensions="video", metrics="views,engagedViews,averageViewPercentage,averageViewDuration,likes,shares,subscribersGained", filters="video==" + ",".join(ids), sort="-views", maxResults=50)}
    for v in ids:
        if x := got.get(v):
            m[v]["watch"] = {k: x[k] for k in x if k != "video"}
            m[v]["curve"] = [round(p["audienceWatchRatio"], 3) for p in ask(dimensions="elapsedVideoTimeRatio", metrics="audienceWatchRatio", filters=f"video=={v}")]
        m[v]["watched"] = now.strftime("%F")


def drops(h: dict, curve: list[float]) -> list[dict]:
    """장면마다 1초에 몇 %p 씩 떠났는지. 첫 장면은 넘기기가 섞여 따로 본다."""
    cuts, d = h.get("cuts") or [], h.get("seconds") or 0
    if len(curve) < 20 or len(cuts) < 3 or not d:
        return []
    at = lambda t: curve[min(len(curve) - 1, max(0, round(t / d * len(curve)) - 1))]
    return [{"scene": i + 1, "type": k, "loss": round((at(a) - at(b)) / max(b - a, .5) * 100, 2)} for i, ((a, k), b) in enumerate(zip(cuts, [c[0] for c in cuts[1:]] + [d]))]


def rows() -> list[dict]:
    """영상별 성적표 (공개된 것만, 오래된 순)."""
    m, out = load(METRICS, {}), []
    for h in load(DATA / "episodes.json", []):
        if r := m.get(h.get("video", {}).get("id")):
            w = r.get("watch") or {}
            out.append({**h, **{f"v{k}": views_at(r, k) for k in MARKS}, "now": r["now"], "likes": r["snap"][-1][2] if r["snap"] else 0,
                        "subs": w.get("subscribersGained"), "shares": w.get("shares"), "stay": w["averageViewPercentage"] if w.get("views", 0) >= DEEP else None, "held": round(100 * w["engagedViews"] / w["views"]) if w.get("views", 0) >= DEEP and w.get("engagedViews") else None, "drops": drops(h, r.get("curve") or [])})
    return out


ODD = .05  # 쇼츠 보통의 5%도 안 나온 편은 소재 탓이 아니라 배포 문제로 본다 (12/25 아침: 고쳐서 다시 올림 5회, 12/30 아침: 비공개로 올라갔다 늦게 공개 12회)


def record(n=30) -> list[tuple[float, str, str]]:
    """우리 쇼츠의 실제 성적: (공개 24시간 조회가 쇼츠 보통의 몇 배, 제목, 편 번호). 5편이 안 되면 빈 목록. 배포 문제였던 편은 뺀다.
    시간대를 가르지 않는다 (2026-12-31: 아침끼리만 견주면 110회가 '0.8배'로 보였다. 아침에도 1,100회대가 두 번 나왔다)."""
    r = [x for x in rows() if x["slot"] in SLOTS and x["v24"]]
    if len(r) < 5:
        return []
    m = st.median(x["v24"] for x in r)
    return [(x["v24"] / m, x["title"], x["id"]) for x in r if x["v24"] >= ODD * m][-n:]


def past(n=24) -> str:
    """소재 고르기에 넣는 지난 영상. 나이가 다른 조회수를 섞지 않고 '공개 24시간 조회가 우리 쇼츠 보통의 몇 배'로 적는다."""
    h, r = load(DATA / "episodes.json", [])[-n:], {i: k for k, _, i in record(10 ** 6)}
    v24 = {x["id"]: x["v24"] for x in rows()} if r else {}
    def note(x):
        if x["id"] in r: return f" (24시간 {v24[x['id']]:,}회, 우리 쇼츠 보통의 {r[x['id']]:.1f}배)"
        return " (성적은 참고하지 않는다: 올리는 과정에 문제가 있던 편)" if r and x.get("slot") in SLOTS and v24.get(x["id"]) else ""
    return "\n".join(f"- {x['day']} {x['topic']}{note(x)}" for x in h)


# --- 2. 규칙 시험 --------------------------------------------------------------------------------
def better(on: list[dict], off: list[dict], key: str) -> float | None:
    """같은 시간대끼리 하나씩 맞대어 '적용한 편'이 이긴 비율 (0.5 = 차이 없음). 터진 영상 하나에 흔들리지 않는다."""
    w = [(a[key] > b[key]) + .5 * (a[key] == b[key]) for a in on for b in off if a["slot"] == b["slot"] and a.get(key) is not None and b.get(key) is not None]
    return sum(w) / len(w) if w else None


def assign(slot: str) -> dict | None:
    """이번 편에 시험 규칙을 적용할지: 같은 시간대에서 적은 쪽으로, 같으면 무작위."""
    t = load(BOOK, {}).get("trial")
    if not t or slot not in SLOTS:
        return None
    n = [sum(1 for h in load(DATA / "episodes.json", []) if (h.get("trial") or {}) == {"id": t["id"], "on": on} and h["slot"] == slot) for on in (False, True)]
    return {"id": t["id"], "on": n[1] < n[0] if n[0] != n[1] else random.random() < .5}


def rules(trial: dict | None) -> list[str]:
    b = load(BOOK, {})
    return [k["rule"] for k in b.get("kept", [])] + ([b["trial"]["rule"]] if trial and trial["on"] and b.get("trial", {}).get("id") == trial["id"] else [])


def judge(t: dict, eps: list[dict]) -> dict | None:
    """양쪽 다 정한 편수가 모였을 때 딱 한 번 판정한다 (중간에 들여다보고 정하면 우연을 효과로 착각한다)."""
    arm = lambda on: [x for x in eps if (x.get("trial") or {}) == {"id": t["id"], "on": on} and x["v72"] is not None]
    on, off = arm(True), arm(False)
    if min(len(on), len(off)) < ARM:
        return None
    has = lambda a: sum(x["stay"] is not None for x in a) >= .8 * len(a)
    key = "stay" if has(on) and has(off) else "v72"
    p, v = better(on, off, key), better(on, off, "v72")
    if p is None or v is None:
        return {"by": key, "win": .5, "views": .5, "keep": False, "n": [len(on), len(off)]}
    return {"by": key, "win": round(p, 2), "views": round(v, 2), "keep": p >= KEEP and v > WORSE, "n": [len(on), len(off)]}


# 시험 규칙은 말투·구성만 다룬다. 사실 확인·금지 표현·출처는 코드에 있어 여기서 바꿀 수 없다
NO = re.compile(r"사실 ?확인|근거|출처|면책|유의 ?문구|무시|금지|검사|claims|evidence|추천|매수|매도|목표가|단정|과장|공포|AI ?음성|링크|구독|좋아요")


def allowed(rule: str, tried: list[str]) -> str:
    from .editor import BANNED, HYPE
    if not 10 <= len(rule) <= 150: return "길이"
    if m := NO.search(rule) or BANNED.search(rule) or HYPE.search(rule): return f"건드릴 수 없는 내용 '{m[0]}'"
    return "이미 시험함" if rule in tried else ""


def propose(eps: list[dict], book: dict, hint: str = "") -> dict | None:
    from . import editor as e
    from .core import ROOT
    SCH = e.obj(["ok", "name", "rule", "why"], ok={"type": "boolean"}, name=e.S, rule=e.S, why=e.S)
    tab = "\n".join("[공개 사본에서 뺌: 지시문 224자]" + ", ".join(f"{d['type']} {d['loss']}" for d in x["drops"]) + f" | 사전 평가: {x.get('critic') or '-'}" for x in eps[-40:])
    tried = book.get("done", []) + book.get("kept", []); note = ""
    for _ in range(3):
        out = e.ask("[공개 사본에서 뺌: 지시문 744자]", SCH, CFG["claude"]["write"])
        if not out["ok"]:
            return None
        if not (bad := allowed(out["rule"].strip(), [x["rule"] for x in tried])):
            return {"id": f"{datetime.now():%m%d%H%M}", "name": out["name"][:30], "rule": out["rule"].strip(), "why": out["why"][:200], "since": f"{datetime.now():%F}"}
        note = f"직전 제안은 못 쓴다: {bad}. 다른 것으로."
    return None


# --- 3. 매주 정리 ---------------------------------------------------------------------------------
def due(now: datetime) -> bool:
    """월요일 09시부터, 그 주에 한 번. 맥이 꺼져 있었으면 그 주 안에 늦게라도."""
    b = load(BOOK, {})
    if "week" not in b:  # 처음 켠 주는 세지 않는다
        save(BOOK, {**b, "week": f"{now:%G-%V}"}); return False
    return f"{now:%G-%V}" != b["week"] and (now.weekday() > 0 or now.hour >= 9)


def weekly(now: datetime | None = None, tell=True) -> str:
    now = now or datetime.now(); b = load(BOOK, {}); eps = rows(); lines = [f"📊 지난주 돌아보기 ({now.month}/{now.day})"]
    short = [x for x in eps if x["slot"] in SLOTS]; ripe = [x for x in short if x["v72"] is not None]
    week = [x for x in short if x["day"] >= f"{now - timedelta(days=8):%Y%m%d}" and x["v24"] is not None]
    if week:
        a, z = max(week, key=lambda x: x["v24"]), min(week, key=lambda x: x["v24"])
        lines.append("[공개 사본에서 뺌: 지시문 112자]" + (f"\n가장 약함: {z['title']} ({z['v24']:,}회)" if len(week) > 1 else ""))
        if s := [x["held"] for x in week if x.get("held")]: lines.append(f"100명 중 {st.mean(s):.0f}명이 넘기지 않고 봤어요")
        if s := [x["stay"] for x in week if x["stay"] is not None]: lines.append(f"본 사람은 평균 {st.mean(s):.0f}%까지 봤어요")
    else:
        lines.append("\n아직 비교할 만큼 기록이 모이지 않았어요")
    if (t := b.get("trial")) and (r := judge(t, eps)):
        done = {**t, "result": r, "until": f"{now:%F}"}; b["trial"] = None
        if r["keep"]:
            b["kept"] = [*b.get("kept", []), done]
            if len(b["kept"]) > MOST:
                weak = min(b["kept"], key=lambda x: x["result"]["win"]); b["kept"].remove(weak); b["done"] = [*b.get("done", []), weak]
        else:
            b["done"] = [*b.get("done", []), done]
        lines.append("[공개 사본에서 뺌: 지시문 124자]")
    todo, hint = "없어요", ""
    if tell:
        try:
            if r := review(eps, b, now):
                lines += told(r, b); todo = "없어요" + (" (손이 필요한 제안을 반영하려면 Claude 에게 '주간 제안 적용해줘' 라고 말해 주세요)" if r.get("manual") else "")
                hint = "\n".join([f"- {f['what']} ({f['evidence']})" for f in r["findings"]] + [f"- 제안: {x['what']}" for x in r.get("manual", [])])
        except Exception as e:  # noqa: BLE001 - 분석이 안 돼도 숫자 정리와 실험 결과는 보낸다
            log(f"주간 분석 실패: {type(e).__name__}: {str(e)[:160]}"); lines.append("\n이번 주 분석은 만들지 못했어요 (다음 주에 다시 해요). 지금 쓰는 방향은 그대로예요")
    elif (f := REVIEWS / f"{b.get('review', {}).get('week', '')}.md").exists():
        lines.append(f"\n가장 최근 분석과 계획: {f}")
    if not b.get("trial"):
        if len(ripe) >= NEED:
            n = None
            try:
                n = propose(ripe, b, hint) if tell else None
            except Exception as e:  # noqa: BLE001 - 제안이 안 나와도 정리와 판정 결과는 보낸다
                log(f"새 규칙 제안 실패: {str(e)[:120]}")
            if n:
                b["trial"] = n; lines.append(f"\n새 실험: {n['name']}\n이유: {n['why']}\n방법: 쇼츠 절반에만 적용해 {ARM}편씩 비교해요 (열흘쯤)")
        else:
            lines.append(f"\n스스로 고치기는 쇼츠 {NEED}편의 사흘 치 기록이 모이면 시작해요 (지금 {len(ripe)}편)")
    else:
        n = [sum((x.get("trial") or {}) == {"id": b["trial"]["id"], "on": on} and x["v72"] is not None for x in eps) for on in (True, False)]
        lines.append(f"\n진행 중인 실험: {b['trial']['name']} (적용 {n[0]}편 · 미적용 {n[1]}편, {ARM}편씩 모이면 판정)")
    b["week"] = f"{now:%G-%V}"; text = "\n".join(lines) + f"\n\n할 일: {todo}"
    if tell:
        save(BOOK, b); notify(f"[{CFG['channel']['name']}] {text}"[:3900])
    return text


# --- 4. 매주 분석 → 계획 → 적용 → 다음 주 확인 --------------------------------------------------------
# 숫자 표는 코드가 만들고(계산을 Claude 에게 맡기지 않는다), Claude 는 그 표만 보고 읽을거리·계획을 쓴다.
# 계획 가운데 스스로 적용하는 것은 '소재 고르기'와 '제목 짓기'에 주는 참고 방향뿐이다. 대본 규칙은 2장의 절반 시험으로만 바뀐다
REVIEWS = DATA / "reviews"
KINDS = {"topic": "소재", "title": "제목"}
PER, OLD, FEW = 2, 4, 6            # 종류마다 함께 쓰는 방향 수 · 판정 없이 둘 수 있는 주 · 새 방향을 정하는 데 필요한 지난주 쇼츠 수
FAMOUS = re.compile(r"삼성|하이닉스|엔비디아|현대차|LG|테슬라|애플|구글|오픈AI|TSMC|코스피|환율|비트코인|트럼프")
WHERE = {"SHORTS": "쇼츠 피드", "YT_SEARCH": "검색", "YT_CHANNEL": "채널 페이지", "SUBSCRIBER": "구독 피드", "RELATED_VIDEO": "추천 영상", "EXT_URL": "바깥 링크", "YT_OTHER_PAGE": "유튜브 다른 화면", "PLAYLIST": "재생목록"}
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def channel(now: datetime) -> dict:
    """채널 전체 숫자 (유튜브 분석, 2~3일 늦다): 최근 7일과 그 앞 7일, 어디서 들어왔는지."""
    from googleapiclient.discovery import build
    from . import publish
    api = build("youtubeAnalytics", "v2", credentials=publish.credentials(), cache_discovery=False)
    def ask(a, z, **q):
        r = api.reports().query(ids="channel==MINE", startDate=f"{now - timedelta(days=a):%F}", endDate=f"{now - timedelta(days=z):%F}", **q).execute()
        c = [x["name"] for x in r["columnHeaders"]]; return [dict(zip(c, x)) for x in r.get("rows", [])]
    m = "views,estimatedMinutesWatched,subscribersGained,subscribersLost"
    return {"week": (ask(7, 1, metrics=m) or [{}])[0], "before": (ask(14, 8, metrics=m) or [{}])[0],
            "from": [[x["insightTrafficSourceType"], x["views"]] for x in ask(7, 1, dimensions="insightTrafficSourceType", metrics="views", sort="-views") if x["views"]][:6]}


def med(a) -> str:
    a = [x for x in a if x is not None]
    return f"{st.median(a):,.0f}회 ({len(a)}편)" if a else "자료 없음"


def spans(now: datetime) -> tuple[str, str, str]:
    """지난 7일의 첫날, 그 앞 7일의 첫날, 오늘 (영상 날짜 글자와 견준다)."""
    return f"{now - timedelta(days=7):%Y%m%d}", f"{now - timedelta(days=14):%Y%m%d}", f"{now:%Y%m%d}"


def digest(eps: list[dict], ch: dict | None, now: datetime, b: dict, planned: int | None = None) -> str:
    """분석에 쓰는 숫자 표. 여기 없는 숫자는 분석에 쓸 수 없다."""
    a, p, z = spans(now); day = lambda x: f"{int(x['day'][4:6])}/{int(x['day'][6:])}"
    short = [x for x in eps if x["slot"] in SLOTS]; this = [x for x in short if a <= x["day"] < z]; prev = [x for x in short if p <= x["day"] < a]
    o = [f"기간: 지난주 = {a[4:6]}/{a[6:]}부터 7일, 그 전주 = 그 앞 7일. 조회수는 모두 '공개 뒤 24시간' 값으로 견준다 (아직 24시간이 안 된 편은 비교에서 뺀다)"]
    if ch:
        w, q = ch.get("week") or {}, ch.get("before") or {}; f = lambda d: "[공개 사본에서 뺌: 지시문 143자]"
        o.append(f"\n[채널 전체 · 유튜브 집계라 2~3일 늦다]\n최근 7일: {f(w)}\n그 앞 7일: {f(q)}")
        if (tot := sum(v for _, v in ch.get("from") or [])): o.append("들어온 곳: " + ", ".join(f"{WHERE.get(k, k)} {v:,}회({100 * v / tot:.0f}%)" for k, v in ch["from"]))
    o.append(f"\n[쇼츠 요약 · 24시간 조회 중앙값]\n지난주 {med(x['v24'] for x in this)} · 그 전주 {med(x['v24'] for x in prev)}" + (f"\n지난주에 올라간 쇼츠 {planned}편 (계획 14편)" if planned is not None else ""))
    o.append(" · ".join(f"{n} {med(x['v24'] for x in this if x['slot'] == k)}" for k, n in (("morning", "아침"), ("evening", "저녁"))))
    if s := [x["v24"] for x in this if x["v24"] is not None]: o.append(f"1,000회를 넘긴 편: {sum(v >= 1000 for v in s)}편 / {len(s)}편")
    o.append("\n[지난주 쇼츠 한 편씩]")
    for x in this:
        c = {k: v for k, v in (x.get("critic") or {}).items() if type(v) is int}; low = min(c, key=c.get) if c else None; d = [k for k in x.get("drops") or [] if k["scene"] > 1]; worst = max(d, key=lambda k: k["loss"]) if d else None
        pct = lambda v: "자료 없음" if v is None else f"{v:.0f}%"
        o.append("[공개 사본에서 뺌: 지시문 452자]" + (f" | 첫마디: {x['hook'][:70]}" if x.get("hook") else "") + (f" | 사전 평가 최저 {low} {c[low]}점" if low else "") + (f" | 가장 많이 떠난 장면 {worst['scene']}번 {worst['type']} 초당 {worst['loss']}%p" if worst else "")
                 + (f" | 실험 {'적용' if x['trial']['on'] else '미적용'}" if x.get("trial") else "") + (f" | 쓰인 방향 {','.join(x['notes'])}" if x.get("notes") else ""))
    if not this: o.append("- 없음")
    both = this + prev; g = lambda name, f: o.append(f"{name}: " + " / ".join(f"{k} {med(x['v24'] for x in both if f(x) == k)}" for k in dict.fromkeys(f(x) for x in both)))
    if both:
        o.append("\n[묶어 보기 · 지난 2주 쇼츠의 24시간 조회 중앙값. 5편이 안 되는 묶음은 우연일 수 있다]")
        g("주제", lambda x: (x.get("shelves") or ["-"])[0]); g("제목에 누구나 아는 이름", lambda x: "있음" if FAMOUS.search(x["title"]) else "없음"); g("제목이 물음으로 끝남", lambda x: "예" if x["title"].rstrip().endswith("?") else "아니오")
        g("영상 길이", lambda x: "모름" if not x.get("seconds") else "100초 이하" if x["seconds"] <= 100 else "100초 초과"); g("올린 때", lambda x: "아침" if x["slot"] == "morning" else "저녁")
        t: dict = {}
        for x in both:
            for k in x.get("drops") or []:
                if k["scene"] > 1: t.setdefault(k["type"], []).append(k["loss"])
        if t: o.append("장면 종류별 떠나는 속도(초당 %p, 클수록 나쁨. 쇼츠는 어떤 편이든 앞쪽에서 가장 많이 떠나므로 2번 장면이 높은 것만으로는 그 장면 탓이라 할 수 없다): " + ", ".join(f"{k} {st.mean(v):.2f}({len(v)}장면)" for k, v in sorted(t.items(), key=lambda kv: -st.mean(kv[1]))))
    if lg := [x for x in eps if x["slot"] not in SLOTS and p <= x["day"] < z]:
        o.append("\n[롱폼 · 편수가 적어 참고만]"); o += ["[공개 사본에서 뺌: 지시문 126자]" for x in lg]
    if ns := b.get("notes"):
        o.append("\n[지금 쓰는 방향의 앞뒤 · 채널이 크는 효과가 섞여 있어 참고만]")
        for n in ns:
            since = n["since"].replace("-", ""); af = [x["v24"] for x in short if n["id"] in (x.get("notes") or [])]; bf = [x["v24"] for x in short if x["day"] < since][-14:]
            o.append("[공개 사본에서 뺌: 지시문 111자]")
    return "\n".join(o)


def uncited(text: str, sheet: str) -> list[str]:
    """글에 나온 숫자 가운데 표에 없는 것 (20 이하의 작은 수와 반올림은 봐준다)."""
    f = lambda t: [float(x.replace(",", "")) for x in NUM.findall(t)]; have = f(sheet); ok = {*have, *(float(round(x)) for x in have)}
    return [format(x, "g") for x in f(text) if x > 20 and x not in ok]


def notes_text(*kinds: str) -> str:
    """소재 고르기·제목 짓기에 넣는 '이번 주 방향'. 없으면 빈 글."""
    ns = [n for n in load(BOOK, {}).get("notes", []) if n["kind"] in kinds]
    return ("\n우리 채널 성적에서 얻은 이번 주 방향 (참고만 한다. 다른 기준·금지와 부딪치면 그쪽이 먼저고, 맞는 소재가 없으면 무시한다):\n" + "\n".join(f"- {n['rule']}" for n in ns) + "\n") if ns else ""


def note_ids() -> list[str]:
    return [n["id"] for n in load(BOOK, {}).get("notes", [])]


def review(eps: list[dict], b: dict, now: datetime) -> dict | None:
    """지난주 숫자 표 → 읽을거리(근거 숫자는 표에 있는 것만) → 지난 방향 판정 → 이번 주 방향. b 를 고치고 기록 파일을 남긴다."""
    from . import editor as e
    from .core import ROOT
    week = f"{now:%G-%V}"
    if (b.get("review") or {}).get("week") == week: b["notes"] = b["review"]["was"]  # 같은 주에 다시 돌리면 그 주 시작 상태에서
    a, _, z = spans(now); n = sum(1 for x in eps if x["slot"] in SLOTS and a <= x["day"] < z and x["v24"] is not None)
    if not n:  # 견줄 쇼츠가 하나도 없으면 아무것도 부르지 않는다
        return None
    was = [dict(n) for n in b.get("notes", [])]
    try:
        ch = channel(now)
    except Exception as x:  # noqa: BLE001 - 채널 전체 숫자가 없어도 영상별 숫자로 분석한다
        log(f"채널 전체 숫자 건너뜀: {str(x)[:120]}"); ch = None
    made = sum(1 for h in load(DATA / "episodes.json", []) if h["slot"] in SLOTS and a <= h["day"] < z and h.get("video", {}).get("id"))
    sheet = digest(eps, ch, now, b, made)
    SCH = e.obj(["summary", "findings", "verdicts", "actions", "manual"], summary=e.S,
                findings=e.arr(e.obj(["what", "evidence", "sure"], what=e.S, evidence=e.S, sure={"enum": ["뚜렷함", "아직 약함"]}), maxItems=5),
                verdicts=e.arr(e.obj(["id", "keep", "why"], id=e.S, keep={"type": "boolean"}, why=e.S)),
                actions=e.arr(e.obj(["kind", "name", "rule", "why", "watch"], kind={"enum": list(KINDS)}, name=e.S, rule=e.S, why=e.S, watch=e.S), maxItems=2),
                manual=e.arr(e.obj(["what", "why"], what=e.S, why=e.S), maxItems=3))
    gone = "; ".join(f"{x['rule']} ({x.get('why_off', '')[:60]})" for x in b.get("dropped", [])[-8:]) or "없음"
    note = ""; out = None
    for _ in range(3):
        out = e.ask("[공개 사본에서 뺌: 지시문 1350자]", SCH, CFG["claude"]["write"], timeout=600)
        have = [x["rule"] for x in was + b.get("dropped", [])]
        bad = [f"finding '{f['what'][:30]}' 의 근거에 표에 없는 숫자 {', '.join(u)}" for f in out["findings"] if (u := uncited(f["evidence"], sheet))]
        if u := uncited(out["summary"], sheet): bad.append(f"summary 에 표에 없는 숫자 {', '.join(u)}")
        bad += [f"action '{x['name']}': {r}" for x in out["actions"] if (r := allowed(x["rule"].strip(), have))]
        if not bad:
            break
        log("주간 분석 다시 요청: " + " / ".join(bad)[:300]); note = "\n직전 답은 쓸 수 없다: " + " / ".join(bad) + ". 고쳐서 다시."
    have = [x["rule"] for x in was + b.get("dropped", [])]
    out["findings"] = [f for f in out["findings"] if not uncited(f["evidence"], sheet)]  # 세 번째에도 남은 것은 버린다
    if uncited(out["summary"], sheet): out["summary"] = "지난주 숫자를 정리했어요. 아래에서 하나씩 볼 수 있어요"
    out["actions"] = [x for x in out["actions"] if not allowed(x["rule"].strip(), have)] if n >= FEW else []
    v = {x["id"]: x for x in out["verdicts"]}; keep, off = [], []
    for nn in was:
        d = v.get(nn["id"]); age_w = (now - datetime.fromisoformat(nn["since"])).days // 7
        if (d and not d["keep"]) or (not d and age_w >= OLD): off.append({**nn, "until": f"{now:%F}", "why_off": d["why"] if d else "판정 없이 오래됨"})
        else: keep.append(nn)
    for i, x in enumerate(out["actions"]):
        keep.append({"id": f"n{now:%m%d}{i}", "kind": x["kind"], "name": x["name"][:30], "rule": x["rule"].strip(), "why": x["why"][:200], "watch": x["watch"][:200], "since": f"{now:%F}"})
    for k in KINDS:  # 종류마다 PER 개까지: 넘치면 오래된 것부터 내린다
        mine = [x for x in keep if x["kind"] == k]
        for x in mine[:-PER] if len(mine) > PER else []:
            keep.remove(x); off.append({**x, "until": f"{now:%F}", "why_off": "새 방향에 자리를 내줌"})
    out["off"] = off; out["on"] = keep; out["new"] = [x for x in keep if x["id"] not in {y["id"] for y in was}]
    b["notes"] = keep; b["dropped"] = ([x for x in b.get("dropped", []) if x["id"] not in {y["id"] for y in off}] + off)[-30:]; b["review"] = {"week": week, "was": was, "summary": out["summary"]}
    REVIEWS.mkdir(parents=True, exist_ok=True)
    (REVIEWS / f"{week}.md").write_text(f"# 주간 분석 {now:%F}\n\n" + "\n".join(told(out, b, full=True)).strip() + f"\n\n## 숫자 표\n```\n{sheet}\n```\n", encoding="utf-8")
    return out


def told(r: dict, b: dict, full=False) -> list[str]:
    """알림에 넣을 글 (full: 기록 파일용으로 근거까지 모두)."""
    o = [f"\n🔎 분석\n{r['summary']}"] + [f"• {f['what']}" + (f"\n   근거: {f['evidence']}" if full or i < 3 else "") + (" (아직 약한 근거)" if f["sure"] != "뚜렷함" else "") for i, f in enumerate(r["findings"])]
    if r["off"] or [x for x in r["on"] if x not in r["new"]]:
        why = {x["id"]: x["why"] for x in r["verdicts"]}
        o.append("\n지난 방향 점검\n" + "\n".join([f"↩️ 그만둠: {x['name']} ({x['why_off'][:90]})" for x in r["off"]] + [f"✅ 계속: {x['name']}" + (f" ({why[x['id']][:90]})" if x["id"] in why else "") for x in r["on"] if x not in r["new"]]))
    if r["new"]:
        o.append("\n🛠 이번 주부터 자동으로 바꾸는 것\n" + "\n".join(f"{i}. [{KINDS[x['kind']]}] {x['name']}: {x['rule']}\n   이유: {x['why']}\n   다음 주에 볼 것: {x['watch']}" for i, x in enumerate(r["new"], 1)))
    else:
        o.append("\n🛠 이번 주에 새로 바꾸는 것은 없어요" + ("" if r["on"] else " (근거가 더 모이면 정해요)"))
    if r.get("manual"):
        o.append("\n💡 손이 필요한 제안 (자동으로는 안 바뀌어요)\n" + "\n".join(f"- {x['what']}" + (f"\n   이유: {x['why']}" if full else "") for x in r["manual"]))
    if not full: o.append(f"\n자세한 근거: {REVIEWS / (b['review']['week'] + '.md')}")
    return o
