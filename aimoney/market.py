"""한 주의 실제 변화와 다음 주 일정.

지수·종목 데이터는 거래소가 상업 이용을 막아 두었다(docs/RESEARCH.md). 그래서 시세를 내려받지 않고, 여러 매체가 보도한 종가를
근거 문장과 함께 날마다 적어 두었다가 주간 변화를 코드로 계산한다. 앞뒤 날의 종가와 등락률이 서로 맞아떨어질 때만 쓴다.
"""
from __future__ import annotations

import concurrent.futures as cf, html, json, re, tomllib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import collect, editor
from .core import CFG, DATA, ROOT, get, load, log, save

KST, ET = ZoneInfo("Asia/Seoul"), ZoneInfo("America/New_York")
LEDGER = DATA / "market.json"
WD = "월화수목금토일"
ASSETS = {"kospi": ("코스피", "kr"), "kosdaq": ("코스닥", "kr"), "samsung": ("삼성전자", "kr"), "hynix": ("SK하이닉스", "kr"),
          "sp500": ("S&P500", "us"), "nasdaq": ("나스닥", "us"), "sox": ("필라델피아 반도체", "us"), "nvidia": ("엔비디아", "us")}
UNIT = {"samsung": "원", "hynix": "원", "nvidia": "달러"}
FIND = {"kr": re.compile(r"코스피|코스닥|마감시황|삼전|하이닉스"), "us": re.compile(r"뉴욕증시|美 ?증시|미 ?증시|나스닥|S&P|Nasdaq|Dow\b|Wall Street|stocks? (close|end|fall|rise|slide|jump)|stock market today|엔비디아", re.I)}
NEG = re.compile(r"하락|내린|내려|내렸|떨어|밀린|밀려|급락|약세|빠진|빠졌|↓|▼|-\d|−\d|fell|fall|down|drop|lost|slid|declin|lower|slump|sank|shed|tumbl", re.I)
POS = re.compile(r"상승|오른|올라|올랐|뛴|뛰|급등|강세|↑|▲|\+\d|rose|ris|gain|up\b|climb|jump|higher|add|surg|advanc|rall", re.I)
ROW = editor.obj(["rows"], rows=editor.arr(editor.obj(["asset", "close", "pct", "item_id", "evidence_close", "evidence_pct"], asset={"enum": list(ASSETS)}, close={"type": "number"}, pct={"type": "number"}, item_id=editor.S, evidence_close=editor.S, evidence_pct=editor.S)))


def valid(r: dict, texts: dict) -> bool:
    """근거 문장이 기사에 그대로 있고, 그 문장 안에 그 숫자와 방향이 있는가."""
    t = editor.flat(texts.get(r["item_id"], ""))
    for k, v in (("evidence_close", r["close"]), ("evidence_pct", abs(r["pct"]))):
        if len(editor.flat(r[k])) < 6 or editor.flat(r[k]) not in t or not any(abs(x - v) < 1e-6 * max(1, v) for x, _ in editor.nums(r[k])):
            return False
    return abs(r["pct"]) < 30 and (r["pct"] == 0 or bool((NEG if r["pct"] < 0 else POS).search(r["evidence_pct"])))


def merge(rows: list[dict]) -> dict:
    """같은 종목을 여러 기사에서 찾았으면 가장 많이 나온 값. 매체끼리 갈리면 버린다."""
    out = {}
    for a in {r["asset"] for r in rows}:
        g: dict = {}
        for r in (r for r in rows if r["asset"] == a):
            g.setdefault((r["close"], r["pct"]), {})[r["outlet"]] = r
        top = sorted(g.values(), key=len, reverse=True)
        if len(top) == 1 or len(top[0]) > len(top[1]):
            r = next(iter(top[0].values()))
            out[a] = {"close": r["close"], "pct": r["pct"], "outlets": sorted(top[0]), "url": r["url"], "evidence": [r["evidence_close"], r["evidence_pct"]]}
    return out


def session(items: list[dict], market: str, day: date) -> dict:
    """그날 장 마감을 다룬 기사들에서 종가와 등락률을 뽑는다."""
    a = datetime(day.year, day.month, day.day, 15, 40, tzinfo=KST) if market == "kr" else datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET)
    b = a + timedelta(hours=7 if market == "kr" else 6)
    hit = [x for x in items if a <= datetime.fromisoformat(x["at"]) <= b and FIND[market].search(x["title"])]
    hit.sort(key=lambda x: (not re.search(r"마감|브리핑|증시|종가|clos|Dow|S&P", x["title"], re.I), x["at"]))
    hit = hit[:7]
    if not hit:
        return {}
    with cf.ThreadPoolExecutor(5) as ex:
        texts = dict(zip([x["id"] for x in hit], ex.map(collect.article, hit)))
    names = ", ".join(f"{k}={v[0]}" for k, v in ASSETS.items() if v[1] == market)
    docs = "\n\n".join(f"<자료 id={x['id']} 매체={x['outlet']} 시각={x['at']}>\n{texts[x['id']][:7000]}\n</자료>" for x in hit)
    r = editor.ask("[공개 사본에서 뺌: 지시문 356자]", ROW, CFG["claude"]["light"])
    by = {x["id"]: x for x in hit}
    good = [{**x, "outlet": by[x["item_id"]]["outlet"], "url": by[x["item_id"]]["url"]} for x in r["rows"] if x["item_id"] in by and ASSETS[x["asset"]][1] == market and valid(x, texts)]
    log(f"종가 기록 {market} {day}: 기사 {len(hit)}건, 확인된 값 {len(good)}/{len(r['rows'])}")
    return merge(good)


def record() -> None:
    """지난 8일 가운데 비어 있는 장을 채운다 (장마다 최대 3번 시도)."""
    items = collect.news(200); led = load(LEDGER, {}); now = datetime.now(KST)
    for d in (now.date() - timedelta(days=k) for k in range(8, -1, -1)):
        for m in ("kr", "us"):
            end = datetime(d.year, d.month, d.day, 15, 30, tzinfo=KST) if m == "kr" else datetime(d.year, d.month, d.day, 16, 0, tzinfo=ET)
            s = led.setdefault(f"{d} {m}", {"tries": 0, "rows": {}})
            core = ("kospi", "samsung", "hynix") if m == "kr" else ("sp500", "nasdaq", "nvidia")
            if d.weekday() > 4 or now < end + timedelta(minutes=45) or s["tries"] >= 3 or all(k in s["rows"] for k in core):
                continue
            try:
                got = session(items, m, d)
            except Exception as e:  # noqa: BLE001 - 한 장을 놓쳐도 다음에 다시
                log(f"종가 기록 실패 {d} {m}: {type(e).__name__} {e}"[:160]); continue
            s["tries"] += 1; s["rows"] = {**got, **s["rows"]}
    keep = str(now.date() - timedelta(days=400))
    save(LEDGER, {k: v for k, v in sorted(led.items()) if k >= keep and (v["rows"] or v["tries"])})


def span(led: dict, asset: str, monday: date) -> list[dict] | None:
    """[직전 종가, 그 주의 종가들...]. 날마다의 종가와 등락률이 이어지지 않으면(빠진 날·틀린 값) None."""
    m = ASSETS[asset][1]; rows = []
    for k, v in sorted(led.items()):
        d, mk = k.split()
        if mk == m and asset in v["rows"] and str(monday - timedelta(days=10)) <= d <= str(monday + timedelta(days=4)):
            rows.append({"day": date.fromisoformat(d), **v["rows"][asset]})
    week = [r for r in rows if r["day"] >= monday]; prev = [r for r in rows if r["day"] < monday]
    latest = max((k.split()[0] for k, v in led.items() if k.endswith(m) and v["rows"] and k.split()[0] <= str(monday + timedelta(days=4))), default="")
    if not week or str(week[-1]["day"]) != latest:
        return None
    if prev:
        base = {"day": prev[-1]["day"], "close": prev[-1]["close"]}
    elif week[0]["day"] == monday:
        base = {"day": monday - timedelta(days=3), "close": week[0]["close"] / (1 + week[0]["pct"] / 100)}
    else:
        return None
    chain = [base, *week]
    for a, b in zip(chain, chain[1:]):
        if abs((b["close"] / a["close"] - 1) * 100 - b["pct"]) > .13:
            log(f"주간 변화 제외 {asset}: {b['day']} 종가와 등락률이 이어지지 않음"); return None
    return chain


def num(asset: str, v: float) -> str:
    return (f"{v:,.0f}" if UNIT.get(asset) == "원" else f"{v:,.2f}") + UNIT.get(asset, "")


def board(charts: dict, today: date | None = None) -> dict | None:
    """이번 주 등락판. 근거가 있는 것만, 3개가 안 되면 만들지 않는다. charts 에 주간 선 그래프도 더한다."""
    today = today or datetime.now(KST).date(); monday = today - timedelta(days=today.weekday()); led = load(LEDGER, {}); rows, outlets = [], set()
    for a, (name, _) in ASSETS.items():
        c = span(led, a, monday)
        if not c:
            continue
        pct = (c[-1]["close"] / c[0]["close"] - 1) * 100; outlets |= {o for r in c[1:] for o in r["outlets"]}
        rows.append({"name": name, "close": num(a, c[-1]["close"]), "pct": round(pct, 1), "change": f"{pct:+.1f}%", "day": f"{c[-1]['day'].month}월 {c[-1]['day'].day}일"})
        if len(c) >= 4 and a in ("kospi", "nasdaq"):
            v = [x["close"] for x in c]; f = lambda y: f"{y:,.0f}"  # noqa: E731
            charts[a + "_week"] = {"label": f"{name} 이번 주 종가", "points": [[f"{x['day'].month}.{x['day'].day}", x["close"]] for x in c], "value": f(v[-1]), "fmt": [f(min(v)), f((min(v) + max(v)) / 2), f(max(v))],
                                   "source": "언론에 보도된 종가 정리", "note": "직전 주 마지막 종가부터 · 언론에 보도된 종가", "first": f"{c[0]['day'].month}.{c[0]['day'].day} {f(v[0])}", "last": f"{c[-1]['day'].month}.{c[-1]['day'].day} {f(v[-1])}"}
    for k, name, unit in (("usdkrw", "원/달러 환율", "원"), ("us10y", "미국 10년물 금리", "%p")):
        pts = charts.get(k, {}).get("points", [])
        dated = [(date(today.year - (int(p[0].split(".")[0]) > today.month), *map(int, p[0].split("."))), p[1]) for p in pts]
        a, b = [x for x in dated if x[0] < monday], [x for x in dated if x[0] >= monday]
        if a and b:
            d = b[-1][1] - a[-1][1]
            rows.append({"name": name, "close": charts[k]["value"], "pct": round(d, 2), "change": f"{d:+.0f}원" if unit == "원" else f"{d:+.2f}%p", "day": f"{b[-1][0].month}월 {b[-1][0].day}일"})
    if len(rows) < 3:
        return None
    text = "이번 주 등락판 (직전 주 마지막 종가와 비교, 코드로 계산함)\n" + "\n".join(f"{r['name']}: {r['close']} ({r['day']} 기준), 이번 주 {r['change']}" for r in rows)
    return {"rows": rows[:8], "text": text, "outlets": sorted(outlets)}


# --- 다음 주 일정 ---------------------------------------------------------------------------
FED = {"FOMC Meeting": ("FOMC 금리 결정", True), "FOMC Press Conference": ("연준 의장 기자회견", True), "FOMC Minutes": ("FOMC 의사록 공개", True), "Beige Book": ("연준 베이지북 공개", True)}


def fed_events(raw: bytes) -> list[dict]:
    out = []
    for x in json.loads(raw.decode("utf-8-sig"))["events"]:
        t = html.unescape(x.get("title") or "").strip(); name = next((v[0] for k, v in FED.items() if t.startswith(k)), None)
        hol = x.get("type") == "Other" and t.startswith("Holiday")
        if not x.get("month") or not (name or hol) or re.search(r"Columbus|Indigenous|Veterans", t):
            continue
        ds = [int(d) for d in re.findall(r"\d+", str(x.get("days", "")))]
        if name == "FOMC 금리 결정": ds = ds[-1:]
        for d in ds:
            y, mo = map(int, x["month"].split("-")); day = date(y, mo, d)
            if hol:
                out.append({"day": day, "time": "", "name": "미국 증시 휴장"})
            elif m := re.match(r"(\d+):(\d+) ?([ap])", x.get("time") or ""):
                h = int(m[1]) % 12 + (12 if m[3] == "p" else 0)
                k = datetime(y, mo, d, h, int(m[2]), tzinfo=ET).astimezone(KST); out.append({"day": k.date(), "time": f"{k:%H:%M}", "name": name})
    return out


def agenda(monday: date) -> dict | None:
    """monday 부터 한 주 동안의 확정된 공식 일정 (한국 시각)."""
    c = tomllib.loads((ROOT / "config" / "agenda.toml").read_text(encoding="utf-8")); ev = [{"day": date.fromisoformat(d), "time": "", "name": "미국 증시 휴장"} for d in c["nyse_extra_holidays"]]
    for r in c["release"]:
        for mo, d in enumerate(r["days"], 1):
            h, mi = map(int, r["time"].split(":")); k = datetime(c["year"], mo, d, h, mi, tzinfo=ET).astimezone(KST)
            ev.append({"day": k.date(), "time": f"{k:%H:%M}", "name": r["name"]})
    try:
        ev += fed_events(get("https://www.federalreserve.gov/json/calendar.json"))
    except Exception as e:  # noqa: BLE001
        log(f"연준 일정 읽기 실패: {type(e).__name__}")
    ev = sorted((e for e in ev if monday <= e["day"] <= monday + timedelta(days=5)), key=lambda e: (e["day"], e["time"]))
    if not ev:
        return None
    text = "다음 주 확정된 공식 일정 (모두 한국 시각)\n" + "\n".join("[공개 사본에서 뺌: 지시문 121자]" for e in ev)
    return {"events": ev, "text": text, "url": c["source"]}
