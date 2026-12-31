"""편집국: 소재 고르기 → 대본 쓰기 → 코드 검사 → 독립 사실 확인. Claude 는 도구 없이 글만 쓴다.

기사 본문은 외부 글이라 그 안에 지시문이 섞여 있을 수 있다 → 도구를 모두 끄고(JSON 으로만 답) 부른다.
"""
from __future__ import annotations

import concurrent.futures as cf, copy, json, os, re, subprocess, tempfile, time, urllib.parse
from datetime import date, datetime, timedelta

from . import kotext, media, music
from .core import CFG, DATA, ROOT, Stop, load, log

S = {"type": "string"}
def arr(x, **k): return {"type": "array", "items": x, **k}
def obj(req, **p): return {"type": "object", "properties": p, "required": req, "additionalProperties": False}


def ask(prompt: str, schema: dict, model: str, effort: str | None = None, timeout=900) -> dict:
    cmd = ["claude", "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--output-format", "json", "--json-schema", json.dumps(schema)]
    if effort:
        cmd += ["--effort", effort]
    for i in range(2):
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir())
        try:
            d = json.loads(r.stdout)
            if isinstance(d.get("structured_output"), dict):
                return d["structured_output"]
            err = str(d.get("result"))[:300]
        except ValueError:
            err = (r.stderr or r.stdout)[:300]
        log(f"Claude 응답 다시 요청: {err}")
    raise Stop(f"Claude 가 답하지 못했어요: {err}")


# --- 1. 소재 고르기 ---------------------------------------------------------------------
PICK = obj(["ok", "reason", "topic", "angle", "item_ids", "why_now", "question"], ok={"type": "boolean"}, reason=S, topic=S, angle=S, item_ids=arr(S), why_now=S, question=S)
PICKS = obj(["ok", "reason", "cands"], ok={"type": "boolean"}, reason=S, cands=arr(obj(["topic", "angle", "item_ids", "why_now", "question", "title", "repeat", "ai", "gain"], ai={"type": "boolean"}, gain=S, topic=S, angle=S, item_ids=arr(S), why_now=S, question=S, title=S, repeat=S), maxItems=6))

# 비슷한 채널 20곳, 쇼츠 2,617편을 채널 안에서 비교해 얻은 것 (2026-12-26, docs/GROWTH.md). 원인이 아니라 경향이다
DRAW = "[공개 사본에서 뺌: 지시문 300자]"
JUDGE = obj(["order"], order=arr({"type": "integer"}))


def ballot(titles: list[str], votes=3, record=()) -> list[int]:
    """제목만 보고 고르는 눈가림 투표 → 좋은 순서의 번호. 실제로 터진 쇼츠와 묻힌 쇼츠 60쌍으로 시험해 65% 맞혔다(찍으면 50%). 순서에 끌리지 않게 표마다 섞는다.
    record(우리 쇼츠의 실제 성적, learn.record)를 주면 그것을 보여 주고 고르게 한다. 2026-12-31 우리 쇼츠 12편으로 되짚어 본 결과(맞힐 제목은 성적표에서 빼고): 안 보여 주면 61%, 보여 주면 78%. docs/TOPICS.md 8절"""
    import random
    n = len(titles); score = [0.0] * n
    ours = ("[공개 사본에서 뺌: 지시문 157자]"
            + "\n".join(f"- {k:.1f}배: {t}" for k, t, *_ in sorted(record, key=lambda x: -x[0])) + "\n\n순서를 정할 제목:\n") if record else ""
    def one(k):
        o = list(range(n)); random.Random(k * 7919 + n).shuffle(o)
        r = ask("[공개 사본에서 뺌: 지시문 144자]" + ours
                + "\n".join(f"{i}. {titles[j]}" for i, j in enumerate(o)), JUDGE, CFG["claude"]["light"], "low", timeout=180)["order"]
        return [o[i] for i in dict.fromkeys(r) if 0 <= i < n]
    with cf.ThreadPoolExecutor(votes) as ex:
        for f in [ex.submit(one, k) for k in range(votes)]:
            try:
                for place, j in enumerate(f.result()): score[j] += n - place
            except Exception as e:  # noqa: BLE001 - 한 표가 빠져도 나머지로 정한다
                log(f"투표 한 표 빠짐: {e}"[:120])
    return sorted(range(n), key=lambda j: -score[j])  # 표가 하나도 없으면 원래 순서


SLOT = {
    "morning": "[공개 사본에서 뺌: 지시문 274자]",
    "evening": "[공개 사본에서 뺌: 지시문 176자]",
    "event": "방금 나온 미국 경제 지표 속보. 아래는 관련 기사만 추린 것이다. 발표된 실제 수치와 예상치·이전치, 시장의 첫 반응이 자료에 있는 것만 고른다. 발표 전 예고 기사뿐이면 ok=false",
    "nextweek": "[공개 사본에서 뺌: 지시문 207자]",
    "deep": "[공개 사본에서 뺌: 지시문 273자]",
}
THEME = re.compile(r"AI|인공지능|반도체|메모리|HBM|칩|파운드리|데이터 ?센터|전력|원전|엔비디아|삼성|하이닉스|TSMC|오픈AI|앤트로픽|구글|메타|애플|테슬라|마이크로|비트코인|이더|코인|가상자산|가상화폐|디지털자산|토큰|금리|연준|한은|물가|환율|달러|증시|코스피|코스닥|나스닥|수출|관세|국채|실적|유가|chip|semiconductor|memory|data ?cent|power|nvidia|openai|anthropic|google|meta|apple|tesla|microsoft|amazon|bitcoin|ether|crypto|stablecoin|token|fed\b|rate|inflation|tariff|stock|market|earnings|bond|oil", re.I)


def shortlist(items: list[dict], n=1300) -> list[dict]:
    """한 주치 기사(수천 건)에서 주제에 맞는 것만. 날마다 고르게 뽑아 앞쪽 요일이 빠지지 않게 한다."""
    days: dict = {}
    for x in items:
        if THEME.search(x["title"]):
            days.setdefault(x["at"][:10], []).append(x)
    per = n // max(1, len(days))
    return [x for d in sorted(days) for x in sorted(days[d], key=lambda x: x["tier"])[:per]]


WEEK = obj(["ok", "reason", "topic", "angle", "question", "stories", "ahead_ids"], ok={"type": "boolean"}, reason=S, topic=S, angle=S, question=S, ahead_ids=arr(S),
           stories=arr(obj(["what", "why", "item_ids"], what=S, why=S, item_ids=arr(S))))


def pick_week(items: list[dict], board: dict | None, agenda: dict | None) -> tuple[dict, list[dict]]:
    """주간 정리의 재료: 이번 주를 움직인 이야기 3~4개(각각 매체 2곳 이상)와 다음 주 일정 기사."""
    by = {x["id"]: x for x in items}; note = ""
    rows = "\n".join(f"{x['id']} [{x['outlet']}] {x['at'][5:10]} {x['title'][:110]}" for x in shortlist(items))
    past = "\n".join(f"- {h['day']} {h['topic']}" for h in history(14)) or "- 없음"
    for _ in range(3):
        p = ask("[공개 사본에서 뺌: 지시문 784자]", WEEK, CFG["claude"]["light"], timeout=1200)
        if not p["ok"]:
            raise Stop("주간 정리를 만들 재료가 모자라요: " + p["reason"])
        good = []
        for st in p["stories"]:
            src = [by[i] for i in dict.fromkeys(st["item_ids"]) if i in by][:3]
            if any(x["tier"] == 1 for x in src) or len({x["outlet"] for x in src}) >= 2:
                good.append({**st, "item_ids": [x["id"] for x in src]})
        if len(good) >= 3:
            p["stories"] = good[:4]
            ids = [i for st in p["stories"] for i in st["item_ids"]] + [i for i in p["ahead_ids"] if i in by][:3]
            return p, [by[i] for i in dict.fromkeys(ids)]
        note = "\n(직전 선택은 서로 다른 매체 2곳 조건을 채운 이야기가 3개가 안 됐다. 조건을 지켜 다시 고른다)\n"
    raise Stop("두 곳 이상에서 확인되는 이야기를 3개 찾지 못했어요")


# 한국·영어 기사에서 '주요 지표가 나왔다'를 알아보는 낱말
BIG = re.compile(r"\bCPI\b|\bPPI\b|\bPCE\b|consumer prices?|inflation (rate|report|data)|jobs report|payrolls|unemployment rate|jobless rate|\bGDP\b|retail sales|소비자물가|생산자물가|비농업|고용보고서|실업률|개인소비지출|소매판매", re.I)
US = re.compile(r"\bU\.?S\.?\b|America|Fed\b|payrolls|Labor Department|미국|미 |연준|美", re.I)


def indicator(items: list[dict]) -> list[dict]:
    """최근 80분 안에 서로 다른 매체 2곳 이상이 미국 주요 지표를 보도했을 때만 진행한다. Claude 를 부르지 않아 평소엔 비용이 없다."""
    from datetime import datetime, timedelta
    now = datetime.now().astimezone()
    hit = [x for x in items if BIG.search(x["title"]) and US.search(x["title"] + x["summary"]) and now - datetime.fromisoformat(x["at"]) < timedelta(minutes=80)]
    if len({x["outlet"] for x in hit}) < 2:
        raise Stop("새로 나온 미국 주요 지표가 없어요")
    return hit


def history(n=24) -> list[dict]:
    return load(DATA / "episodes.json", [])[-n:]


def ai_turn(slot: str) -> bool:
    """이번 쇼츠에서 AI 소재를 먼저 고를 차례인가: 최근 쇼츠 5편 가운데 AI 가 중심인 편이 정한 수보다 적을 때."""
    n = CFG.get("topics", {}).get("ai_first", 0)
    if not n or slot not in ("morning", "evening"):
        return False
    last = [h for h in load(DATA / "episodes.json", []) if h.get("slot") in ("morning", "evening") and h.get("video", {}).get("id")][-5:]
    return sum("ai" in (h.get("shelves") or []) for h in last) < n


WORTH = obj(["rows"], rows=arr(obj(["n", "use", "filler", "why"], n={"type": "integer"}, use={"type": "integer", "minimum": 0, "maximum": 3}, filler={"type": "boolean"}, why=S)))


def worth(good: list) -> list[dict]:
    """후보마다 '보통 사람에게 쓸모 있는 정보인가'를 따로 본다 (고른 사람과 다른 눈으로). 못 보면 모두 통과시킨다: 이 검사 때문에 영상이 빠지지 않게."""
    out = [{"use": 2, "filler": False, "why": "검토 못 함"} for _ in good]
    try:
        r = ask("[공개 사본에서 뺌: 지시문 635자]" + "\n\n".join(f"[{i}] 제목: {c['title']}\n관점: {c['angle']}\n왜 지금: {c['why_now']}\n보고 나면: {c.get('gain', '')}\n자료:\n" + "\n".join(f"- [{x['outlet']}] {x['title']} — {x['summary'][:220]}" for x in src) for i, (c, src) in enumerate(good)), WORTH, CFG["claude"]["light"], "low", timeout=300)
        for v in r["rows"]:
            if 0 <= v["n"] < len(out): out[v["n"]] = {"use": v["use"], "filler": v["filler"], "why": v["why"]}
    except Exception as e:  # noqa: BLE001
        log(f"쓸모 검토 건너뜀: {str(e)[:120]}")
    return out


def pick(items: list[dict], demand: list[str], slot: str) -> tuple[dict, list[dict]]:
    deep = slot == "deep"; most = 8 if deep else 5
    by = {x["id"]: x for x in items}
    from . import collect, learn
    try:
        hot = {} if deep else collect.heat(items)
    except Exception as e:  # noqa: BLE001 - 화제 신호가 없어도 고를 수 있다
        log(f"화제 신호 건너뜀: {str(e)[:120]}"); hot = {}
    sc = lambda x: hot.get(x["id"], {}).get("score", 0)
    show = shortlist(items) if deep else sorted(sorted(items, key=lambda x: -sc(x))[:330], key=lambda x: x["at"], reverse=True)  # 많으면 화제가 큰 것부터 남기고, 보여 줄 때는 새 것부터
    mark = lambda x: f" 🔥{' · '.join(hot[x['id']]['why'])}" if hot.get(x["id"], {}).get("why") else ""
    rows = "\n".join("[공개 사본에서 뺌: 지시문 139자]" for x in show)
    want_ai = ai_turn(slot)
    past = learn.past() or "- 없음 (첫 영상)"
    note = ""
    for _ in range(3):
        p = ask("[공개 사본에서 뺌: 지시문 2786자]", PICKS, CFG["claude"]["light"], timeout=1200)
        if not p["ok"] or not p["cands"]:
            raise Stop("오늘은 만들 만한 소재가 없어요: " + p["reason"])
        good = []
        for c in p["cands"]:
            src = [by[i] for i in dict.fromkeys(c["item_ids"]) if i in by][:most]
            if len({x["outlet"] for x in src}) >= 3 if deep else any(x["tier"] == 1 for x in src) or len({x["outlet"] for x in src}) >= 2:
                good.append((c, src))
            else: log(f"후보에서 뺌 (매체가 모자람): {c['title']}")
            if c.get("repeat", "").strip(): log(f"이미 다룬 사건: {c['title']} ← {c['repeat'][:60]}")
        good = [g for g in good if not g[0].get("repeat", "").strip()] or good  # 이미 다룬 사건은 다른 후보가 하나도 없을 때만
        if good:
            w = worth(good) if not deep else [{"use": 2, "filler": False, "why": "롱폼은 따로 보지 않음"} for _ in good]
            for (c, _), v in zip(good, w): log("[공개 사본에서 뺌: 지시문 117자]")
            ok = [i for i, v in enumerate(w) if not v["filler"] and v["use"] >= 2] or [i for i, v in enumerate(w) if not v["filler"]] or list(range(len(good)))  # 알맹이 없는 소식은 다른 후보가 하나도 없을 때만
            try:
                ours = [] if deep else learn.record()
            except Exception as e:  # noqa: BLE001 - 성적표가 없어도 투표는 한다
                log(f"우리 성적표 건너뜀: {str(e)[:120]}"); ours = []
            o = [ok[j] for j in ballot([good[i][0]["title"] for i in ok], record=ours)] if len(ok) > 1 else ok
            log(f"소재 투표{f' (우리 쇼츠 {len(ours)}편의 성적 참고)' if ours else ''}: " + " > ".join(good[j][0]["title"] for j in o)[:600])
            top = o[0]
            if want_ai and not good[top][0].get("ai") and len(o) > 1 and good[o[1]][0].get("ai") and w[o[1]]["use"] >= 3 and w[o[1]]["use"] >= w[top]["use"]:  # 억지로 AI 를 고르지 않는다. 제목 투표 2등 안에 들고 쓸모가 가장 높을 때만 앞세운다
                top = o[1]; log(f"AI 소재를 앞세움 (투표 2등, 쓸모 3점): {good[top][0]['title']}")
            c, src = good[top]
            return {"ok": True, "reason": "", **{k: c[k] for k in ("topic", "angle", "item_ids", "why_now", "question")}, "title": c["title"], "ai": bool(c.get("ai")), "use": w[top]["use"], "gain": c.get("gain", "")}, src
        note = f"\n(직전 후보들은 서로 다른 매체 {3 if deep else 2}곳 조건을 못 채웠다. 조건을 채우는 다른 소재를 고른다)\n"
    raise Stop("두 곳 이상에서 확인되는 소재를 찾지 못했어요")


CAST = obj(["people"], people=arr(obj(["ko", "en"], ko=S, en=S)))


def cast(p: dict, texts: dict) -> list[dict]:
    """이 이야기의 중심 인물 (사진을 미리 찾아 두려고)."""
    blob = "\n\n".join(texts.values())[:24000]
    return ask("[공개 사본에서 뺌: 지시문 228자]", CAST, CFG["claude"]["light"], timeout=300)["people"]


# --- 2. 대본 ---------------------------------------------------------------------------
ITEM = obj(["head"], head=S, text=S, value=S, number={"type": "number"}, muted={"type": "boolean"})
TYPES = ["hook", "stat", "flow", "versus", "bars", "quote", "list", "timeline", "photo", "image", "chart", "clip", "board", "calendar", "model", "outro"]
VIEW = obj(["question", "a", "b", "pick", "because", "against", "unless", "odds"], question=S, a=S, b=S, pick={"enum": ["a", "b"]}, because=arr(S, minItems=2, maxItems=3), against=S, unless=S, odds={"enum": ["clear", "lean", "even"]})
SCRIPT = obj(["view", "title", "title_lines", "theme", "chip", "background", "bgm", "scenes", "claims", "topics", "description", "tags", "comment"], view=VIEW,
             title=S, title_lines=arr(S, minItems=2, maxItems=2), theme={"enum": ["ai", "market", "crypto"]}, chip=S,
             background={"enum": ["chip", "network", "coin", "bars", "globe", "server"]}, bgm={"enum": list(music.MEAN)},
             scenes=arr(obj(["type", "say"], type={"enum": TYPES}, say=arr(S, minItems=1), hl=arr(S), value=S, label=S, note=S, text=S, speaker=S, direction={"enum": ["up", "down", "none"]}, items=arr(ITEM), chart=S, search=S, pic=S, pic2=S, model=S, chapter=S, bgm={"enum": list(music.MEAN)})),
             claims=arr(obj(["fact", "item_id", "evidence"], fact=S, item_id=S, evidence=S)), thumb=arr(S), thumb_tag=S, cover=S, topics=arr({"enum": ["chip", "datacenter", "ai", "coin", "economy"]}, minItems=1, maxItems=2), description=S, tags=arr(S), comment=S)

GUIDE = "[공개 사본에서 뺌: 지시문 1791자]"


LONG = "[공개 사본에서 뺌: 지시문 906자]"
BRIEF = {"weekly": "[공개 사본에서 뺌: 지시문 577자]",
"deep": "[공개 사본에서 뺌: 지시문 283자]",
"basics": "[공개 사본에서 뺌: 지시문 505자]",
"spare": "[공개 사본에서 뺌: 지시문 348자]",
"nextweek": "[공개 사본에서 뺌: 지시문 202자]"}


def basics() -> dict | None:
    """토요일 시리즈에서 아직 만들지 않은 첫 주제 (다 만들었으면 None)."""
    import tomllib
    ts = tomllib.loads((ROOT / "config" / "basics.toml").read_text(encoding="utf-8"))["topic"]; done = [h.get("series") for h in load(DATA / "episodes.json", [])]
    left = [t for t in ts if t["id"] not in done]
    return {**left[0], "no": len(ts) - len(left) + 1, "next": left[1]["title"] if len(left) > 1 else ""} if left else None


def spare_topic(stock: list[str]) -> dict | None:
    """예비 쇼츠로 만들 주제: config/why.toml 부터, 그다음 롱폼으로 이미 다룬 기초 주제, 그다음 순서가 먼 것부터. 한 번 쓴 주제는 다시 쓰지 않는다."""
    import tomllib
    read = lambda n: tomllib.loads((ROOT / "config" / n).read_text(encoding="utf-8"))["topic"]
    ts = read("basics.toml"); done = [h.get("series") for h in load(DATA / "episodes.json", [])]
    left = [t for t in [*read("why.toml"), *(t for t in ts if t["id"] in done), *(t for t in reversed(ts) if t["id"] not in done)] if "spare-" + t["id"] not in [*done, *stock]]  # '아는 회사 + 뜻밖의 이유'가 먼저
    return {**left[0], "id": "spare-" + left[0]["id"], "no": 0, "next": ""} if left else None


def basics_pick(t: dict) -> tuple[dict, list[dict]]:
    now = datetime.now().astimezone().isoformat(timespec="minutes")
    src = [{"id": f"b{i}", "outlet": o, "tier": tier, "title": urllib.parse.unquote(u.rstrip("/").split("/")[-1])[:60], "url": u, "at": now, "summary": "", "ever": True} for i, (o, tier, u) in enumerate(t["source"], 1)]
    return {"topic": t["title"], "angle": t["angle"] + (f". 다음 편 예고: '{t['next']}'" if t["next"] else ""), "question": t["title"], "series": t["id"], "no": t["no"]}, src


DATED = re.compile(r"오늘|어제|내일 밤|간밤|이번 ?주|지난 ?주|다음 ?주(?!문)|이번 ?달|지난 ?달|올해|작년|내년|요즘|최근|며칠 전")


# 말맛: 정보 채널의 선 안에서 덜 지루하게 (2026-12-24 사용자 요청). 세기는 사실이 정하고, 낱말은 그 사실을 또렷하게만 한다
TONE = "[공개 사본에서 뺌: 지시문 1339자]"
SHORTS = "[공개 사본에서 뺌: 지시문 1453자]"
USE = "[공개 사본에서 뺌: 지시문 752자]"
MIND = "[공개 사본에서 뺌: 지시문 1599자]"
MINE = re.compile(r"저는[^.?!]{0,45}(?:봐요|봅니다|생각해요|생각합니다|둬요|둡니다|꼽아요|꼽겠어요|골라요|고르겠어요)|제 (?:판단|생각|결론)[은으이]|제가 보기엔|저라면")
VAGUE = re.compile(r"지켜봐야|두고 봐야|답할 수 없|답하기(?:엔|는)? (?:어렵|이르|일러)|(?:하긴|하기엔|하기는) (?:일러|이르)|알아서 판단|판단은 (?:여러분|각자)|각자의 몫")
PRICE = re.compile(r"(?:주가|주식|코스피|코스닥|지수|종목|비트코인|이더리움|코인|시세|가격|값)[^.?!]{0,30}(?:오를|내릴|떨어질|반등할|뛸|빠질|바닥|저점|고점|꼭지)|(?:사야|팔아야|사도 (?:돼|됩)|팔아도 (?:돼|됩)|버텨야|버티(?:세요|는 게))")
# 제목·표지·큰 글자에서 내용 없이 놀라게만 하는 말. 본문 말은 사실 확인 단계가 본다
HYPE = re.compile(r"충격|경악|소름|대참사|폭망|떡락|난리 ?났|발칵|초비상|역대급|미쳤|미친|ㄷㄷ|헉|실화|망했|망한다|끝장|큰일 ?났|모르면 ?(손해|망)|안 ?보면 ?(손해|후회)|당장 ?(확인|보세요)|절대 ?(하지|사지|팔지)")


def write(p: dict, src: list[dict], texts: dict, charts: dict, secs, long=False, clip=None, kind="", rules=(), quick=False) -> dict:
    docs = "\n\n".join(f"<자료 id={x['id']} 매체={x['outlet']} 시각={x['at']}>\n{texts[x['id']]}\n</자료>" for x in src)
    ch = "\n".join("[공개 사본에서 뺌: 지시문 176자]" for k, v in charts.items())
    chars = [int(s * CFG["voice"].get("rate", 6.2)) for s in secs]
    recent = "; ".join(h["title"] + " / 장면 " + "-".join(h.get("shape", [])) for h in history(5)) or "없음"
    extra = (LONG if long else SHORTS) + BRIEF.get(kind, "")
    if p.get("stories"):
        extra += "\n\n## 다룰 이야기\n" + "\n".join(f"{i}. {x['what']} — {x['why']} (자료 {', '.join(x['item_ids'])})" for i, x in enumerate(p["stories"], 1))
    if clip:
        extra += "[공개 사본에서 뺌: 지시문 230자]"
    when = '' if kind in ('basics', 'spare') else "[공개 사본에서 뺌: 지시문 121자]"
    learned = "\n- 우리 시청자에게서 배운 것 (아래 '반드시 지킬 것'과 부딪치면 그쪽이 먼저): " + " / ".join(rules) if rules else ""
    base = "[공개 사본에서 뺌: 지시문 3227자]"
    facts_docs = docs + '\n\n<자료 id=chart 화면에 쓰는 차트의 실제 값>\n' + ch + '\n</자료>'
    def draft(fix: str, tries: int, name="대본") -> dict:
        for i in range(tries):
            s = ask(base + fix, SCRIPT, CFG["claude"]["write"], timeout=1800 if long else 900)
            if s.get("background") == "coin" and "coin" not in s.get("topics", []): s["background"] = "bars"  # 동전 배경은 코인 편에만 (2026-12-29 세금 편 시험에서 비트코인 동전이 깔렸다)
            errs = check(s, src, texts, charts, chars, long, clip, kind)
            if i == tries - 1 and any(x.startswith("그림이 있는 장면") for x in errs):  # 그림 비율은 보기 좋으라는 목표다. 마지막 시도에서는 이것 때문에 영상이 빠지지 않게 한다
                log("그림 비율이 모자라지만 마지막 시도라 넘어간다"); errs = [x for x in errs if not x.startswith("그림이 있는 장면")]
            log(f"{name} {i + 1}차: 장면 {len(s['scenes'])}개, 고칠 점 {len(errs)}개" + (": " + " / ".join(errs)[:300] if errs else ""))
            if not errs:
                errs = confirm(s, facts_docs, clip, view=True)
                if i == tries - 1 and errs and all(x.startswith(SECOND_TAG) for x in errs):
                    log("판단 검토 지적이 남았지만 마지막 시도라 이 원고로 간다"); errs = []
                if not errs:
                    return s
            fix = again(s, "이 원고의 문제 (모두 고쳐서 전체를 다시 낸다. 다른 부분은 되도록 유지)", errs)
        raise Stop("대본이 검사를 끝내 통과하지 못해 만들지 않았어요: " + " / ".join(errs)[:400])
    s = draft("", 6)  # 쇼츠도 6번까지 (4번으로는 사실·논리 지적을 고치다 끝나 버리는 날이 있었다. 2026-12-29 시험 4번 가운데 3번)
    return s if quick else polish(s, draft)


def again(s: dict, head: str, notes: list[str]) -> str:
    return "\n\n## 직전 원고\n" + json.dumps({k: v for k, v in s.items() if k != "critic"}, ensure_ascii=False) + f"\n\n## {head}\n- " + "\n- ".join(notes)


# --- 2-2. 재미 평가: 처음 보는 시청자의 눈으로 채점 → 약한 곳만 다시 쓰기 → 눈가리고 비교해 나은 쪽 -------------
SCORES = {"hook": "첫 두 문장에서 멈추게 되는가", "flow": "가운데가 늘어지지 않고 다음이 궁금한가", "clear": "귀로 한 번만 들어도 알아듣는가", "words": "말이 기사처럼 딱딱하지 않고 생생한가", "payoff": "던진 질문에 답하고, 그래서 뭐가 달라지는지 또렷한가", "stance": "만든 사람이 어느 쪽이라고 보는지와 그 이유를 분명히 말해서 '그래서 뭐 어쩌라고'가 남지 않는가 (양쪽만 늘어놓거나 '지켜봐야 한다'로 끝나면 2점 이하)", "trust": "낚시·억지 비교·과장 없이 믿음이 가는가", "useful": "보고 나서 '나와 무슨 상관이고 앞으로 뭘 보면 되는지'를 알게 됐는가"}
CRITIC = obj(["takeaway", "lost", *SCORES, "weak"], takeaway=S, lost=arr(S, maxItems=5), **{k: {"type": "integer", "minimum": 1, "maximum": 5} for k in SCORES}, weak=arr(obj(["scene", "problem", "fix"], scene={"type": "integer"}, problem=S, fix=S), maxItems=5))
VIEWER = "너는 경제·IT 뉴스를 유튜브로 보는 평범한 한국 직장인이다. 전문 지식은 없고, 지루하면 바로 넘기고, 낚시라고 느끼면 채널을 차단한다."


def spoken_view(s: dict) -> str:
    """시청자가 보고 듣는 것만 (근거·태그 같은 뒷이야기는 뺀다)."""
    return f"제목: {s['title']} / 화면 위 두 줄: {' '.join(s['title_lines'])}\n" + "\n".join(f"{i}. [{x['type']}] {' '.join(x['say'])} | 화면: {' / '.join(screen(x))}" for i, x in enumerate(s["scenes"], 1))


def critic(s: dict) -> dict:
    return ask("[공개 사본에서 뺌: 지시문 458자]", CRITIC, CFG["claude"]["light"], "medium")


def duel(old: dict, new: dict) -> bool:
    """어느 쪽이 새 원고인지 모르게, 순서를 바꿔 두 번 묻는다. 두 번 다 새 원고를 골라야 바꾼다."""
    def one(flip):
        a, b = (new, old) if flip else (old, new)
        r = ask("[공개 사본에서 뺌: 지시문 195자]", obj(["pick", "why"], pick={"enum": ["A", "B"]}, why=S), CFG["claude"]["light"], "medium")
        return r["pick"] == ("A" if flip else "B")
    with cf.ThreadPoolExecutor(2) as ex:
        return all(ex.map(one, (False, True)))


def polish(s: dict, draft) -> dict:
    """사실 확인까지 통과한 원고를 한 번 더 다듬는다. 실패해도 원래 원고로 계속 만든다."""
    try:
        c = critic(s); low = [k for k in SCORES if c[k] <= 3]; s["critic"] = {k: c[k] for k in SCORES}
        log("재미 평가: " + ", ".join(f"{k} {c[k]}" for k in SCORES))
        lost = c.get("lost") or []
        log(f"남은 한 문장: {c.get('takeaway', '')}"[:260] + (f" / 못 알아들은 말: {', '.join(lost)}"[:200] if lost else ""))
        if not low and len(lost) < 2:
            return s
        notes = [f"{k} {c[k]}점 ({SCORES[k]})" for k in low] + [f"{w['scene']}번 장면: {w['problem']} → {w['fix']}" for w in c["weak"]] + ([f"한 번 듣고 못 알아들은 말 (더 쉬운 말로 바꾸거나 바로 풀거나 뺀다): {' / '.join(lost)}"] if lost else []) + ([f"시청자가 기억한 내용: '{c['takeaway']}' → 원래 전하려던 뜻과 다르거나 빠진 것이 있으면 그 부분을 더 또렷하게"] if c.get("takeaway") else [])
        n = draft(again(s, "처음 보는 시청자의 평가 (약한 곳만 고쳐 전체를 다시 낸다. 사실·숫자·근거와 잘된 장면은 그대로. 평가의 제안이 자료나 '반드시 지킬 것'과 어긋나면 따르지 않는다)", notes), 2, "다듬은 대본")
        win = duel(s, n); log(f"눈가리고 비교: {'다듬은 원고로 바꿈' if win else '원래 원고 유지'}")
        if win:
            n["critic"] = {**s["critic"], "polished": True}; return n
    except Exception as e:  # noqa: BLE001 - 다듬기는 덤이다
        log(f"다듬기 건너뜀: {str(e)[:160]}")
    return s


# --- 2-3. 화면 글자 줄이기: 검수에서 글자가 잘리거나 겹친 장면만 ------------------------------------------
PARTS = ("label", "value", "note", "text")
SHORT = obj(["scenes"], scenes=arr(obj(["scene"], scene={"type": "integer"}, **{k: S for k in PARTS}, items=arr(obj([], head=S, value=S, text=S)))))


def trimmed(old: str, new: str) -> bool:
    """글자를 빼기만 했고(덧붙이거나 바꾼 글자 없음) 숫자와 부정하는 말이 그대로인가 → 새로운 주장이 생길 수 없다."""
    a, b = re.sub(r"\s", "", old), re.sub(r"\s", "", new); it = iter(a)
    keep = lambda t: (re.findall(r"\d[\d.,]*", t), re.findall(r"[안못]|아니|않|없|미만|이하|이상|초과|예정|전망|추정|최대|최소|약(?=\d)|[-+−%]", t))
    return bool(b) and len(b) <= len(a) and all(c in it for c in b) and keep(a) == keep(b)


def shorten(s: dict, bad: list[dict]) -> list[int]:
    """잘린 장면의 화면 글자를 줄인다 (말은 그대로라 음성을 다시 만들지 않는다). 고친 장면 번호(0부터)를 돌려준다."""
    want = {int(m[1]): b["what"] for b in bad if b["kind"] == "layout" and (m := re.search(r"s(\d+)", b["file"])) and int(m[1]) < len(s["scenes"])}
    if not want:
        return []
    r = ask("[공개 사본에서 뺌: 지시문 337자]", SHORT, CFG["claude"]["light"])
    done = []
    for x in r["scenes"]:
        if x["scene"] not in want: continue
        o = s["scenes"][x["scene"]]; pairs = [(o, x, k) for k in PARTS] + ([(a, b, k) for a, b in zip(o["items"], x["items"]) for k in ("head", "value", "text")] if o.get("items") and len(o["items"]) == len(x.get("items") or []) else [])
        for a, b, k in pairs:
            if a.get(k) and b.get(k) and a[k] != b[k] and trimmed(a[k], b[k]):
                a[k] = b[k]; done.append(x["scene"])
    return sorted(set(done))


HEADS = obj(["heads"], heads=arr(obj(["title", "title_lines"], title=S, title_lines=arr(S, minItems=2, maxItems=2)), minItems=3, maxItems=6))


def headline(s: dict, verify, more=()) -> dict:
    """완성된 대본에 맞는 제목 후보를 더 써서 눈가림 투표로 겨룬다. 이긴 제목도 검사(verify: 규칙·사실·논리)를 통과해야 바뀐다. 실패하면 원래 제목."""
    from . import learn
    try:
        r = ask("[공개 사본에서 뺌: 지시문 517자]", HEADS, CFG["claude"]["write"], timeout=300)["heads"]
        cand = [{"title": s["title"], "title_lines": s["title_lines"]}] + [h for h in r if h["title"] != s["title"]]
        o = ballot([h["title"] for h in cand]); log("제목 투표: " + " > ".join(cand[j]["title"] for j in o)[:700])
        for j in o[:2]:
            if j == 0: break
            n = {**copy.deepcopy(s), **cand[j]}
            if not (errs := verify(n)): log(f"제목 바꿈: {n['title']}"); return n
            log("이 제목은 못 씀: " + " / ".join(errs)[:200])
    except Exception as e:  # noqa: BLE001 - 제목 겨루기는 덤이다
        log(f"제목 겨루기 건너뜀: {str(e)[:160]}")
    return s


PROPS = obj(["things"], things=arr(obj(["ko", "en", "cat"], ko=S, en=S, cat=S), maxItems=6))


def props(p: dict, texts: dict) -> list[dict]:
    """이 이야기를 그림으로 보여 줄 실제 회사·제품·장소 (사진을 미리 찾아 두려고)."""
    have = ", ".join(media.library())
    return ask("[공개 사본에서 뺌: 지시문 385자]", PROPS, CFG["claude"]["light"], "low", timeout=240)["things"]


FREE = ("clip", "board", "calendar", "chart", "model")  # 코드가 채우거나 꼭 있어야 해서 글자를 손대지 않는 장면


def at_scene(b: dict) -> int | None:
    return int(m[1]) if (m := re.search(r"s(\d+)", b["file"])) else None


def reword(s: dict, bad: list[dict], verify) -> list[int]:
    """뜻이 거꾸로 읽히는 화면 글자를 말(내레이션)에 맞게 고쳐 쓴다. verify(원고)가 문제를 찾으면 되돌린다. 고친 장면 번호를 돌려준다."""
    want = {i: b["what"] for b in bad if b["kind"] == "misleading" and (i := at_scene(b)) is not None and i < len(s["scenes"]) and s["scenes"][i]["type"] not in FREE}
    notes = ""
    for _ in range(2 if want else 0):
        r = ask("[공개 사본에서 뺌: 지시문 454자]", SHORT, CFG["claude"]["light"], "medium")
        new = copy.deepcopy(s); done = set()
        for x in r["scenes"]:
            if x["scene"] not in want: continue
            o = new["scenes"][x["scene"]]
            for a, b, k in [(o, x, k) for k in PARTS] + ([(a, b, k) for a, b in zip(o["items"], x["items"]) for k in ("head", "value", "text")] if o.get("items") and len(o["items"]) == len(x.get("items") or []) else []):
                if a.get(k) and b.get(k) and a[k] != b[k]:
                    a[k] = b[k]; done.add(x["scene"])
        if not done:
            break
        if not (errs := verify(new)):
            for i in done: s["scenes"][i] = new["scenes"][i]
            return sorted(done)
        notes = "\n직전에 고친 글자의 문제 (되풀이하지 않는다): " + " / ".join(errs)[:500]
    return []


def plain(s: dict, bad: list[dict], hard: bool = False) -> list[int]:
    """끝내 못 고친 장면은 사진과 글자를 걷어 내고, 말에서 강조하던 낱말 하나만 크게 띄운다. 첫·끝 장면과 FREE 는 손대지 않는다.
    hard: 그래도 남으면 3D 그림·표·달력·그래프 장면(FREE)도 걷어 낸다 (2026-12-30: 3D 그림의 이름표가 겹친 것 하나로 그날 영상이 비공개로 남았다). 인물 영상만 그대로."""
    done = sorted({i for b in bad if (i := at_scene(b)) is not None and 0 < i < len(s["scenes"]) - 1 and s["scenes"][i]["type"] not in (("clip",) if hard else FREE)})
    for i in done:
        o = s["scenes"][i]; word = next((h for h in o.get("hl", []) if 2 <= len(h) <= 12), s["chip"])
        s["scenes"][i] = {"type": "image", "search": "", "label": word, **{k: o[k] for k in ("say", "hl", "chapter", "bgm") if k in o}}
    return done


# --- 3. 코드로 하는 검사 ------------------------------------------------------------------
BANNED = re.compile(r"무조건|확실히 오|반드시 오|수익(을|률)? ?보장|원금 ?보장|손실 ?보전|지금 ?(당장 )?(사야|사세요|매수|팔아야|파세요)|매수하세요|매도하세요|매수 ?타이밍|목표가는|몰빵|풀매수|떡상|급등주|추천 ?종목|제가 전문가")
KU = {"조": 1e12, "억": 1e8, "만": 1e4, "천": 1e3, "백": 1e2}
EU = {"trillion": 1e12, "tn": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}
EN = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}


def nums(t: str) -> list[tuple[float, str]]:
    """글 속 숫자를 실제 크기로 ('1조 2천억'·'$1.2 trillion' → 1.2e12)."""
    out = []
    for m in re.finditer(r"(?:\d[\d,]*(?:\.\d+)?\s*[조억만천백]+\s*)+(?:\d[\d,]*(?:\.\d+)?(?![\d,.]*\s*[조억만천%년월일]))?|\d[\d,]*(?:\.\d+)?(?:[\s-]*(?:trillion|billion|million|thousand|tn|bn|mn|[bBmMkK])\b)?", t):
        s = m[0]
        if re.search(r"[조억만천백]", s):
            v, big = 0.0, 0.0
            for a, u in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*([조억만천백]*)", s):
                x = float(a.replace(",", "") or 0)
                for c in u:
                    x *= KU[c]
                v += x
        else:
            a, u = re.match(r"([\d,.]+)[\s-]*([a-zA-Z]*)", s).groups()
            v = float(a.replace(",", "").rstrip(".") or 0) * EU.get(u.lower(), 1)
        out.append((v, s.strip()))
    return out


def known(texts: str) -> set[float]:
    v = {x for x, _ in nums(texts)}
    low = texts.lower()
    v |= {float(n) for w, n in EN.items() if re.search(rf"\b{w}\b", low)}
    if re.search(r"\bhalf\b|절반", low): v |= {50.0, .5}
    if re.search(r"\b(double|twice)", low): v.add(2.0)
    if re.search(r"\btripl", low): v.add(3.0)
    return v


def screen(s: dict) -> list[str]:
    out = []
    for k in ("value", "label", "note", "text"):
        if s.get(k): out.append(s[k])
    for it in s.get("items", []):
        out += [str(it[k]) for k in ("head", "text", "value") if it.get(k)]
    return out


HEDGE = re.compile(r"볼 수 있(?:어요|습니다|고요|죠)|확인하지 못|아직 (?:모르|몰라|알 수 없|안 나왔|확인)|알 수 없(?:어요|습니다)|나오지 않았|단정(?:하기|할 수)|(?:근거|시점|내용)[은는이가] (?:이 보도|자료)[^.]{0,8}없")
CITE = re.compile(r"에 따르면|(?:로이터|블룸버그|CNBC|BBC|연합뉴스|[가-힣]+(?:경제|신문|일보|타임스|저널))[은는이가] [^.]{0,40}(?:전했|보도했|밝혔|짚었)")


def flat(t: str) -> str:
    return re.sub(r"[\s\W_]+", "", t).lower()


OURS = {"board", "agenda"}  # 코드가 만든 자료 (기사가 아님)


def calendar_day(head: str) -> date | None:
    """'12/31 목 04:00' → 날짜. 요일이 달력과 다르면 None."""
    m = re.match(r"(\d{1,2})/(\d{1,2})\s*\(?([월화수목금토일])", head)
    if not m: return None
    t = date.today()
    try:
        d = date(t.year + (int(m[1]) < t.month), int(m[1]), int(m[2]))
    except ValueError:
        return None
    return d if "월화수목금토일"[d.weekday()] == m[3] else None


def check(s, src, texts, charts, chars, long=False, clip=None, kind="") -> list[str]:
    e, sc = [], s["scenes"]
    kinds = [x["type"] for x in sc]
    say = " ".join(t for x in sc if x["type"] != "clip" for t in x["say"])
    n = len(re.sub(r"\s", "", say))
    if not chars[0] * .93 <= n <= chars[1] * 1.05:
        e.append(f"내레이션이 {n}자 (빈칸 제외 {chars[0]}~{chars[1]}자로)")
    if kinds[0] != "hook" or kinds[-1] != "outro":
        e.append("첫 장면은 hook, 끝 장면은 outro")
    if any(a == b for a, b in zip(kinds, kinds[1:])):
        e.append("같은 종류 장면이 연달아 나옴")
    if len(set(kinds)) < (7 if long else 5):
        e.append(f"장면 종류가 {len(set(kinds))}가지뿐")
    if (kinds.count("clip") != 1) if clip else ("clip" in kinds):
        e.append("clip 장면은 정확히 한 번" if clip else "clip 장면은 쓸 수 없음 (영상 없음)")
    need = {"stat": ("value", "label"), "hook": ("value", "label"), "quote": ("speaker", "text"), "photo": ("speaker",), "image": ("search", "label"), "outro": ("text",), "chart": ("chart",), "model": ("model", "label")}
    for i, x in enumerate(sc, 1):
        for k in need.get(x["type"], ()):
            if not x.get(k): e.append(f"{i}번 {x['type']} 장면에 {k} 없음")
        if x["type"] in ("flow", "versus", "bars", "list", "timeline"):
            m = len(x.get("items", []))
            if not 2 <= m <= 4 or (x["type"] == "versus" and m != 2): e.append(f"{i}번 {x['type']} items 개수 {m}")
            if x["type"] == "flow" and m > 3 and not long: e.append(f"{i}번 flow items 는 3개까지")
            if x["type"] == "bars" and any("number" not in it or not it.get("value") for it in x.get("items", [])): e.append(f"{i}번 bars 의 items 에 number·value 필요")
            if x["type"] == "timeline" and any(not it.get("text") for it in x.get("items", [])): e.append(f"{i}번 timeline items 에 text 필요")
            for it in x.get("items", []):
                if len(it["head"]) > 22 or len(it.get("text", "")) > 34 or len(it.get("value", "")) > 12: e.append(f"{i}번 화면 글자가 김: {it['head']}")
        if x["type"] == "chart" and x.get("chart") not in charts: e.append(f"{i}번 chart '{x.get('chart')}' 는 목록에 없음")
        if x["type"] == "model" and x.get("model") not in media.models(long): e.append(f"{i}번 model '{x.get('model')}' 는 3D 설명 장면 목록에 없음")
        if x["type"] == "image" and x.get("search") not in media.library(): e.append(f"{i}번 image '{x.get('search')}' 는 자료사진 목록에 없음")
        if x["type"] == "photo" and x.get("speaker") not in [k for k, v in CFG["people"].items() if media.vetted(v)]: e.append(f"{i}번 photo 인물 '{x.get('speaker')}' 는 목록에 없음")
        if len(x.get("value", "")) > (9 if x["type"] == "hook" else 14): e.append(f"{i}번 value 가 김: {x['value']}")
        for t in x["say"]:
            if len(t) > 75: e.append(f"{i}번 문장이 김: {t[:30]}…")
    if kind in ("basics", "spare"):
        if m := DATED.search(allt := " ".join([s["title"], *s["title_lines"], *s.get("thumb", []), s.get("thumb_tag", ""), say, *(t for x in sc for t in screen(x))])): e.append(f"시간이 지나면 틀리는 말: '{m[0]}' ({allt[max(0, m.start() - 12):m.end() + 12]})")
        if {"calendar", "chart"} & set(kinds): e.append("calendar·chart 장면은 쓸 수 없음")
    if any(x["type"] == "board" for x in sc) != (kind == "weekly" and "board" in texts):
        e.append("board 장면은 주간 정리에서 정확히 한 번" if kind == "weekly" and "board" in texts else "board 장면은 쓸 수 없음")
    if kinds.count("board") > 1: e.append("board 장면은 한 번만")
    if kinds.count("model") > (3 if long else 1): e.append(f"model 장면은 {3 if long else 1}번까지")
    if len({x.get("model") for x in sc if x["type"] == "model"}) < kinds.count("model"): e.append("같은 model 을 두 번 쓰지 않는다")
    if kind in ("weekly", "nextweek") and kinds.count("calendar") != 1: e.append("calendar 장면이 정확히 한 번 필요함")
    for i, x in enumerate(sc, 1):
        if x["type"] == "calendar":
            its = x.get("items", []); days = [calendar_day(it["head"]) for it in its]
            if not (3 <= len(its) <= 6 or (kind == "weekly" and len(its) == 2)): e.append(f"{i}번 calendar items 는 3~6개")
            if None in days: e.append("[공개 사본에서 뺌: 지시문 116자]")
            elif days != sorted(days) or days[0] < date.today() or days[-1] > date.today() + timedelta(days=9): e.append(f"{i}번 calendar 는 앞으로 한 주 안의 일정을 날짜 순서로")
            if any(not it.get("text") or len(it["text"]) > 20 for it in its): e.append(f"{i}번 calendar 의 text 는 1~16자")
    if long:
        ch = [x["chapter"] for x in sc if x.get("chapter")]
        if not 5 <= len(ch) <= 9 or not sc[0].get("chapter"): e.append(f"chapter 가 {len(ch)}개 (첫 장면부터 5~8개)")
        if len({x.get("bgm") for x in sc if x.get("chapter")} - {None}) < 3: e.append("chapter 장면마다 bgm 을 적고, 한 편에 3가지 이상 쓴다")
        if any(len(c) > 16 for c in ch): e.append("chapter 이름은 14자 이하")
        if len(s.get("thumb", [])) != 2 or any(not 2 <= len(t) <= 11 for t in s.get("thumb", [])): e.append("thumb 는 두 줄, 줄마다 5~10자")
        if not 2 <= len(s.get("thumb_tag", "")) <= 15: e.append("thumb_tag 는 4~13자")
        if len(s["claims"]) < 12: e.append("claims 가 12개보다 적음 (화면·말의 주요 숫자마다 하나씩)")
    if (c := s.get("cover")) and not (c in media.library() or c in media.models(long) or (c in CFG["people"] and media.vetted(CFG["people"][c]))): e.append(f"cover '{c}' 는 인물·자료사진·3D 장면 목록에 없음 (목록의 이름 그대로, 없으면 빈 문자열)")
    lib = media.library(); used = [x.get("search") if x["type"] == "image" else x.get("pic") for x in sc]; used = [u for u in used if u] + [x["pic2"] for x in sc if x.get("pic2")]
    if odd := [x[k] for x in sc for k in ("pic", "pic2") if x.get(k) and x[k] not in lib]: e.append(f"pic 이 자료사진 목록에 없음: {', '.join(odd[:5])}")
    if twice := {u for u in used if used.count(u) > (2 if long else 1)}: e.append(f"같은 자료사진을 되풀이함: {', '.join(sorted(twice))}")
    if s.get("cover") and any(x.get("pic") == s["cover"] for x in sc[1:]): e.append(f"cover 로 쓴 사진 '{s['cover']}' 를 pic 으로 또 씀")
    if len(lib) >= 60:
        seen = sum(x["type"] in ("photo", "image", "model", "clip", "chart", "board") or x.get("pic") in lib or (i == 1 and bool(s.get("cover"))) or (x["type"] == "quote" and x.get("speaker") in CFG["people"]) for i, x in enumerate(sc, 1))
        if seen < len(sc) * (.55 if long else .65): e.append(f"그림이 있는 장면이 {seen}/{len(sc)}개뿐. 글자 장면에 내용과 맞는 pic 을 더 붙일 것 (목표 {'60' if long else '75'}%)")
    if s.get("cover") and any(x["type"] == "image" and x.get("search") == s["cover"] for x in sc): e.append(f"cover 로 쓴 사진 '{s['cover']}' 를 image 장면에서 또 씀 (다른 사진으로 바꾸거나 다른 장면 종류로)")
    if re.sub(r"\W", "", sc[0].get("label") or "") in [re.sub(r"\W", "", t) for t in s["title_lines"]]: e.append("첫 장면 label 이 title_lines 와 같음 (다른 말로)")
    if not long:
        if m := [i for i, x in enumerate(sc, 1) if x["type"] not in ("clip", "calendar", "model") and len(re.sub(r"\s", "", "".join(x["say"]))) > 82]: e.append(f"{', '.join(map(str, m))}번 장면의 말이 김 (빈칸 빼고 70자 이하로 줄이거나 장면을 나눈다)")
        if len(re.sub(r"\s", "", "".join(sc[0]["say"]))) > 50: e.append("1번 장면의 말이 김 (빈칸 빼고 46자 이하. 처음 몇 초에 가장 많이 나간다)")
        if (m := sum(k in ("flow", "versus", "list", "bars", "timeline") for k in kinds)) > 6: e.append(f"글자판 장면이 {m}번 (5번까지. image·photo·stat 으로 바꾼다)")
        if len(m := HEDGE.findall(say)) > 3: e.append(f"물러서는 말이 {len(m)}번: {', '.join(m[:5])} (2번까지. 불확실한 내용은 빼거나 하나만 남긴다)")
        if len(m := CITE.findall(say)) > 2: e.append(f"말 속의 출처 표시가 {len(m)}번 (1번까지. 화면에 출처가 늘 보인다)")
    if v := s.get("view"):
        own = [t for x in sc if x["type"] != "clip" for t in x["say"] if MINE.search(t)]; end = " ".join(t for x in sc[-2:] for t in x["say"])
        if len(own) < (2 if not long else 3): e.append(f"1인칭 판단 문장이 {len(own)}번 (가운데 '진짜 이유'와 마지막 장면에서 \"저는 ~라고 봐요\", \"제 판단은 ~예요\"처럼 {2 if not long else 3}번 이상)")
        if len(own) > (4 if not long else 9): e.append(f"1인칭 판단 문장이 {len(own)}번으로 너무 잦음 (힘줄 곳에만)")
        if not MINE.search(end): e.append("마지막 두 장면에 내 판단이 없음 (\"저는 ~라고 봐요\"로 어느 쪽인지 말하고 끝낸다)")
        if m := VAGUE.search(" ".join(sc[-1]["say"])): e.append(f"마지막 장면이 얼버무림: '{m[0]}' (내 판단과 그래서 달라지는 것으로 끝낸다)")
        if m := next((m for t in [v["a"] if v["pick"] == "a" else v["b"], *own] if (m := PRICE.search(t))), None): e.append(f"내 판단이 가격 방향·매매에 대한 것임: '{m[0]}' (값이 아니라 원인·뜻·영향을 판단한다)")
    if len(s["title"]) > 60: e.append("title 45자 이하로")
    if any(len(t) > 15 for t in s["title_lines"]): e.append("title_lines 줄마다 13자 이하로")
    allt = " ".join([s["title"], *s["title_lines"], *s.get("thumb", []), s.get("thumb_tag", ""), say, s["description"], *(t for x in sc for t in screen(x))])
    if m := BANNED.search(allt): e.append(f"금지 표현: '{m[0]}'")
    big = " / ".join([s["title"], *s["title_lines"], *s.get("thumb", []), s.get("thumb_tag", ""), *(x.get(k) or "" for x in sc for k in ("label", "value"))])
    if m := HYPE.search(big): e.append(f"제목·화면 글자에 놀라게만 하는 말: '{m[0]}' (무엇이 놀라운지 사실로 바꿔 쓴다)")
    if m := re.search(r"[\U0001F000-\U0001FAFF☀-➿]", allt): e.append("이모지 금지")
    # 근거: 원문에 글자 그대로 있어야 한다
    ids = {x["id"] for x in src}
    ftexts = {i: flat(texts[i]) for i in ids}
    for c in s["claims"]:
        if c["item_id"] not in ids or len(flat(c["evidence"])) < 8 or flat(c["evidence"]) not in ftexts[c["item_id"]]:
            e.append(f"근거가 자료 원문에 그대로 없음: '{c['evidence'][:50]}' (자료 {c['item_id']})")
    if len(s["claims"]) < 4: e.append("claims 가 4개보다 적음")
    # 숫자: 자료나 차트에 실제로 있는 값인가
    ok = known("\n".join(texts[i] for i in ids) + "\n" + "\n".join(f"{v['first']} {v['last']} {v['note']} {' '.join(v.get('fmt', []))}" for v in charts.values()) + ("\n" + clip["ko"] + clip["date"] if clip else ""))
    ok |= {round(o) for o in ok}
    dates = "\n".join(x["at"] for x in src)
    for v, raw in {(v, r) for v, r in nums(re.sub(r"\d{1,2}월(\s*\d{1,2}일)?|\d{1,2}일(?!\s*만)", " ", allt))}:
        if v <= 4 or raw in dates: continue
        if not any(abs(v - o) <= max(abs(o) * .006, 1e-9) for o in ok):
            e.append(f"숫자 '{raw}' 이 자료에 없음 (빼거나 자료의 숫자로)")
    # 베끼기: 우리말 자료와 14글자 넘게 똑같이 이어지는 문장
    for x in src:
        if x["id"] in OURS: continue
        for t in (t for y in sc if y["type"] != "clip" for t in y["say"]):
            f = flat(t)
            if any(f[k:k + 17] in ftexts[x["id"]] for k in range(len(f) - 16)): e.append(f"{x['outlet']} 기사 문장과 너무 비슷함: '{t[:30]}…' 다르게 쓰기")
    return e[:14]


# --- 4. 다른 눈으로 사실 확인 ---------------------------------------------------------------
FACT = obj(["problems"], problems=arr(obj(["where", "what", "severity"], where=S, what=S, severity={"enum": ["serious", "minor"]})))


def facts(s, docs, clip=None) -> list[str]:
    body = "\n".join(f"{i}. [{x['type']}] 말: {' '.join(x['say'])} | 화면: {' / '.join([x.get('speaker', ''), *screen(x)])}" for i, x in enumerate(s["scenes"], 1))
    r = ask("[공개 사본에서 뺌: 지시문 976자]", FACT, CFG["claude"]["light"], "high", timeout=1500)
    return [f"{p['where']}: {p['what']}" for p in r["problems"] if p["severity"] == "serious"]


# --- 4-2. 앞뒤가 맞는가 · 말마다 근거가 있는가 ------------------------------------------------------
LEDGER = obj(["ledger", "problems"], ledger=arr(obj(["scene", "claim", "kind", "quote"], scene={"type": "integer"}, claim=S, kind={"enum": ["fact", "reading", "none"]}, quote=S)),
             problems=arr(obj(["kind", "where", "a", "b", "why"], kind={"enum": ["contradiction", "leap", "no_basis", "unanswered"]}, where=S, a=S, b=S, why=S)))
CONFIRM = obj(["results"], results=arr(obj(["i", "real", "why"], i={"type": "integer"}, real={"type": "boolean"}, why=S)))
LOGIC = {"contradiction": "앞뒤가 다름", "leap": "논리가 건너뜀", "no_basis": "근거 없음", "unanswered": "질문과 답이 어긋남"}


def whole(s: dict) -> str:
    """시청자가 만나는 모든 글: 제목·화면·말·설명문·고정 댓글."""
    v = s.get("view")
    return spoken_view(s) + "[공개 사본에서 뺌: 지시문 130자]" + (f"\n만든 사람의 판단 (화면에는 안 나온다. 말에서 1인칭으로 들려야 한다): '{v['question']}' → {v[v['pick']]}" if v else "")


def logic(s: dict, docs: str, clip=None) -> list[str]:
    """① 주장마다 자료의 근거 구절을 찾아 적게 하고, 그 구절이 정말 자료에 있는지는 코드가 확인한다 ② 앞뒤 모순과 비약을 찾는다
    ③ 걸린 것만 다른 심사자가 다시 봐서, 진짜 문제만 돌려준다 (멀쩡한 대본을 막지 않게)."""
    text = whole(s) + (f"\n클립 발언(확인됨): {clip['ko']}" if clip else "")
    r = ask("[공개 사본에서 뺌: 지시문 1084자]", LEDGER, CFG["claude"]["light"], "high", timeout=1500)
    have = flat(docs)
    found = [f"{LOGIC[p['kind']]} · {p['where']}: '{p['a']}' ↔ '{p['b']}' ({p['why']})" for p in r["problems"]]
    found += [f"{LOGIC['no_basis']} · {x['scene']}번 장면: '{x['claim']}' 을 받쳐 주는 구절을 자료에서 찾지 못함" for x in r["ledger"] if x["kind"] == "fact" and (len(flat(x["quote"])) < 6 or flat(x["quote"]) not in have)]
    facts_n = sum(x["kind"] == "fact" for x in r["ledger"])
    if not found:
        log(f"논리·근거 점검: 사실 {facts_n}개 모두 근거 있음, 앞뒤 문제 0개"); return []
    c = ask("[공개 사본에서 뺌: 지시문 452자]", CONFIRM, CFG["claude"]["light"], "high", timeout=1500)
    no = {x["i"] for x in c["results"] if not x["real"]}  # 답이 빠진 지적은 문제로 남긴다
    real = [t for i, t in enumerate(found) if i not in no]
    log(f"논리·근거 점검: 사실 {facts_n}개, 지적 {len(found)}개 → 다시 보니 진짜 문제 {len(real)}개" + (": " + " / ".join(real)[:400] if real else ""))
    return real


SECOND_TAG = "판단 검토"
SECOND = obj(["pick", "odds", "why", "price"], pick={"enum": ["가", "나", "neither"]}, odds={"enum": ["clear", "lean", "even"]}, why=S, price={"type": "boolean"})


def second(s: dict, docs: str) -> list[str]:
    """대본의 판단이 자료에 비추어 더 맞는 쪽인지: 대본을 보지 않은 검토자가 자료만 읽고 두 갈래 중 하나를 고른다(어느 쪽이 대본의 선택인지 모른다)."""
    v = s.get("view")
    if not v:
        return []
    flip = len(v["question"]) % 2 == 1; ga, na = (v["b"], v["a"]) if flip else (v["a"], v["b"]); mine = "나" if (v["pick"] == "a") == flip else "가"
    try:
        r = ask("[공개 사본에서 뺌: 지시문 425자]", SECOND, CFG["claude"]["light"], "high", timeout=900)
    except Exception as x:  # noqa: BLE001 - 판단 검토는 덤이다. 못 해도 사실 확인과 논리 점검은 그대로다
        log(f"판단 검토 건너뜀: {str(x)[:120]}"); return []
    log("[공개 사본에서 뺌: 지시문 164자]" + (" · 값의 방향을 묻는 갈래로 보임(기록만. 막는 것은 규칙 검사와 사실 확인이 한다)" if r["price"] else ""))
    e = []
    if r["pick"] == "neither": e.append(f"{SECOND_TAG}: 자료만 본 검토자는 두 갈래 모두 자료로 말할 수 없다고 봄 ({r['why']}) → 자료가 답할 수 있는 갈래로 view 를 다시 세운다")
    elif r["pick"] != mine and r["odds"] != "even": e.append("[공개 사본에서 뺌: 지시문 140자]")
    elif r["pick"] == mine and v["odds"] == "clear" and r["odds"] == "even": e.append(f"{SECOND_TAG}: 방향은 같지만 자료는 거의 반반인데 너무 세게 말함 ({r['why']}) → odds 를 lean 으로, 말도 '굳이 고르자면' 정도로")
    return e


def confirm(s: dict, docs: str, clip=None, view=False) -> list[str]:
    """사실 확인(자료와 맞는가)과 논리 점검(앞뒤가 맞고 근거가 있는가)을 서로 모르게 동시에. view: 판단이 더 맞는 쪽인지도 본다(대본을 쓸 때만)."""
    with cf.ThreadPoolExecutor(3) as ex:
        a, b, c = ex.submit(facts, s, docs, clip), ex.submit(logic, s, docs, clip), ex.submit(second, s, docs) if view else None; f, g = a.result(), b.result()
    log(f"사실 확인: 문제 {len(f)}개" + (": " + " / ".join(f)[:400] if f else ""))
    return f + g + (c.result() if c else [])


# --- 5. 인물 영상에서 쓸 구간 ---------------------------------------------------------------
SEG = obj(["ok", "reason", "first", "last", "lines", "topic", "angle", "question", "search"], ok={"type": "boolean"}, reason=S, first={"type": "integer"}, last={"type": "integer"},
          lines=arr(obj(["i", "ko"], i={"type": "integer"}, ko=S)), topic=S, angle=S, question=S, search=arr(S))


READING = obj(["wrong"], wrong=arr(obj(["i", "right", "why"], i={"type": "integer"}, right=S, why=S)))


def readings(s: dict) -> dict[str, str]:
    """숫자를 소리 내어 읽는 말이 문맥에 맞는지 다른 눈으로 확인 → 바로잡을 것만 {"30곳": "서른 곳"}.
    읽는 법만 바꿀 수 있고 수는 바꿀 수 없다 (kotext.same_number). 확인을 못 하면 규칙대로 읽는다."""
    rows, seen = [], {}
    for x in s["scenes"]:
        if x["type"] == "clip": continue
        for t in x["say"]:
            for tok, n in kotext.tokens(t):
                if tok not in seen: seen[tok] = n; rows.append((tok, kotext.spoken(tok), t))
    if not rows:
        return {}
    log("숫자 읽기: " + ", ".join(f"{a}→{b}" for a, b, _ in rows)[:600])
    try:
        r = ask("[공개 사본에서 뺌: 지시문 349자]" + "\n".join(f"{i}. {a} → {b} | {t}" for i, (a, b, t) in enumerate(rows)), READING, CFG["claude"]["light"], "low", timeout=180)
    except Exception as e:  # noqa: BLE001 - 규칙만으로도 읽을 수 있다
        log(f"숫자 읽기 확인을 못 함 → 규칙대로: {e}"[:160]); return {}
    out = {}
    for w in r["wrong"]:
        if 0 <= w["i"] < len(rows):
            tok, now, _ = rows[w["i"]]; right = w["right"].strip()
            if right.replace(" ", "") != now.replace(" ", "") and kotext.same_number(tok, seen[tok], right): out[tok] = right
    if out: log("숫자 읽기 바로잡음: " + ", ".join(f"{k}→{v}" for k, v in out.items()))
    return out


def segment(c: dict, segs: list[dict]) -> dict:
    rows = "\n".join(f"{i} [{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for i, s in enumerate(segs))
    return ask("[공개 사본에서 뺌: 지시문 425자]", SEG, CFG["claude"]["write"])


# --- 6. 완성 화면을 눈으로 검수 ---------------------------------------------------------------
LOOK = obj(["problems"], problems=arr(obj(["file", "kind", "what"], file=S, kind={"enum": ["wrong_photo", "layout", "misleading", "other"]}, what=S)))


def eyes(folder, task: str) -> list[dict]:
    cmd = ["claude", "-p", "--model", CFG["claude"]["light"], "--tools", "Read", "--allowedTools", f"Read(/{folder}/**)", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--output-format", "json", "--json-schema", json.dumps(LOOK)]
    for wait in (0, 20, 60):  # 잠깐 응답이 없었다고 그날 영상을 묵히지 않게 세 번까지
        time.sleep(wait)
        try:
            d = json.loads(subprocess.run(cmd, input=task, capture_output=True, text=True, timeout=300, cwd=folder).stdout)
            if d.get("structured_output") is not None:
                return d["structured_output"]["problems"]
        except (ValueError, subprocess.TimeoutExpired):
            pass
    return [{"file": "-", "kind": "other", "what": "화면 검수를 하지 못함"}]


def review_photos(folder, names: dict) -> dict:
    """자료사진 보관함 검수 → {파일: 제외 이유}. 여러 장이면 나눠서 본다."""
    out, keys = {}, list(names); parts = [keys[i:i + 14] for i in range(0, len(keys), 14)]
    ask1 = lambda part: eyes(folder, "[공개 사본에서 뺌: 지시문 517자]" + "\n".join(f"{k}: {names[k]}" for k in part))
    with cf.ThreadPoolExecutor(4) as ex:
        done = list(ex.map(ask1, parts))
    for part, r in zip(parts, done):
        if any(p["file"] == "-" for p in r):
            out |= {k: "검수 못 함" for k in part}
        out |= {p["file"].split("/")[-1]: p["what"] for p in r}
    return out


def review_people(folder, names: dict) -> dict:
    """인물 사진 구도 검수 (누구인지는 파일 제목으로 이미 정해짐) → {파일: 제외 이유}"""
    r = eyes(folder, "[공개 사본에서 뺌: 지시문 228자]" + "\n".join(names))
    return {k: "검수 못 함" for k in names} if any(p["file"] == "-" for p in r) else {p["file"].split("/")[-1]: p["what"] for p in r}


def look(folder, scenes: list[dict], cover="") -> list[dict]:
    """장면별 정지 화면을 Claude 가 직접 본다. 읽기는 이 폴더만 허용."""
    rows = ["[공개 사본에서 뺌: 지시문 282자]" for i, x in enumerate(scenes)]
    rows += ["[공개 사본에서 뺌: 지시문 201자]" for i, x in enumerate(scenes) if os.path.exists(f"{folder}/s{i:02d}a.jpg")]
    if len(rows) > 16:  # 많으면 나눠서 한꺼번에 본다
        with cf.ThreadPoolExecutor(3) as ex:
            return [p for r in ex.map(lambda k: _look(folder, "\n".join(rows[k:k + 14])), range(0, len(rows), 14)) for p in r]
    return _look(folder, "\n".join(rows))


def _look(folder, names: str) -> list[dict]:
    return eyes(folder, "[공개 사본에서 뺌: 지시문 501자]")
