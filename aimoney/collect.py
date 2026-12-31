"""뉴스 수집(RSS) · 기사 본문 읽기(robots.txt 준수) · 공개 시장 데이터 · 요즘 소재 파악."""
from __future__ import annotations

import concurrent.futures as cf, csv, fcntl, hashlib, html, io, json, math, re, time, urllib.parse, urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from .core import CFG, DATA, FILMCRAFT, UA, get, load, log, save

KST = timezone(timedelta(hours=9))


def strip(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def when(s: str) -> datetime | None:
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat((s or "").strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=KST)


def parse(raw: bytes, outlet: str, tier: int) -> list[dict]:
    if b"<!ENTITY" in raw[:4000]:
        return []
    out = []
    for n in ET.fromstring(raw.lstrip()).iter():
        if n.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f: dict[str, str] = {}
        for c in n:
            k = c.tag.split("}")[-1]
            v = (c.text or "").strip() or (c.get("href", "") if k == "link" and c.get("rel", "alternate") == "alternate" else "")
            if v and k not in f:
                f[k] = v
        t = when(f.get("pubDate") or f.get("published") or f.get("updated") or f.get("date") or "")
        if t and f.get("title") and f.get("link", "").startswith("http"):
            out.append({"id": hashlib.sha1(f["link"].encode()).hexdigest()[:8], "outlet": outlet, "tier": tier, "title": strip(f["title"])[:220],
                        "url": f["link"], "at": t.astimezone(KST).isoformat(timespec="minutes"), "summary": strip(f.get("description") or f.get("summary") or f.get("encoded") or "")[:600]})
    return out


def archive(fresh: list[dict]) -> list[dict]:
    """국내 매체 RSS 에는 하루치만 남는다 → 볼 때마다 쌓아 두고 9일 동안 보관한다 (주간 영상의 재료)."""
    f = DATA / "news.json"; DATA.mkdir(exist_ok=True)
    with open(DATA / "news.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        cut = (datetime.now(KST) - timedelta(days=9)).isoformat()
        got = {x["id"]: x for x in load(f, []) + fresh if x["at"] > cut}
        if fresh:
            save(f, sorted(got.values(), key=lambda x: x["at"]))
    return list(got.values())


def news(hours: int = 30) -> list[dict]:
    def one(feed):
        try:
            return parse(get(feed[2]), feed[0], feed[1])
        except Exception as e:  # noqa: BLE001 - 한 곳이 막혀도 나머지로 만든다
            log(f"수집 실패 {feed[0]}: {type(e).__name__} {e}"[:120])
            return []
    with cf.ThreadPoolExecutor(8) as ex:
        items = [x for r in ex.map(one, CFG["sources"]["feeds"]) for x in r]
    items = archive(items)
    now = datetime.now(KST)
    seen, out = set(), []
    for x in sorted(items, key=lambda x: x["at"], reverse=True):
        age = now - datetime.fromisoformat(x["at"])
        if x["id"] not in seen and timedelta(hours=-1) < age < timedelta(hours=hours):
            seen.add(x["id"]); out.append(x)
    log(f"뉴스 {len(out)}건 (매체 {len({x['outlet'] for x in out})}곳)")
    return out


class _Text(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "aside", "form", "button", "figure", "header", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.buf, self.out, self.on = 0, [], [], False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("p", "h1", "h2", "li", "br", "div", "article"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in ("p", "h1", "h2", "li", "div", "article"):
            self.flush()

    def handle_data(self, d):
        if not self.skip:
            self.buf.append(d)

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if len(t) > 45 and t not in self.out:
            self.out.append(t)


_robots: dict = {}


def allowed(url: str) -> bool:
    host = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))
    if host not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(get(host + "/robots.txt", timeout=12, tries=1).decode("utf-8", "replace").splitlines())
        except Exception as e:  # noqa: BLE001
            rp = None if getattr(e, "code", 0) in (404, 410) else False
        _robots[host] = rp
    rp = _robots[host]
    return True if rp is None else False if rp is False else rp.can_fetch(UA, url)


def article(item: dict, most=9000) -> str:
    """기사 본문 (사실 확인용. 문장을 옮겨 쓰지 않는다). 막혀 있으면 RSS 요약만."""
    text = ""
    try:
        if allowed(item["url"]):
            raw = get(item["url"], timeout=20)
            m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000])
            p = _Text()
            p.feed(raw.decode(m[1].decode() if m else "utf-8", "replace")); p.flush()
            text = "\n".join(p.out)[:most]
    except Exception as e:  # noqa: BLE001
        log(f"본문 읽기 실패 {item['outlet']}: {type(e).__name__}")
    return (item["title"] + "\n" + item["summary"] + "\n" + text).strip()


# --- 화면에 그려도 되는 공개 데이터만 (docs/RESEARCH.md 의 허용 목록) ---------------------------------
def charts() -> dict:
    """차트 재료 {id: {label, points, value, note, source}}. 실패한 것은 빠진다."""
    out = {}

    def add(key, label, pts, fmt, source, unit_note=""):
        if len(pts) >= 5:
            v = [p[1] for p in pts]
            out[key] = {"label": label, "points": pts, "value": fmt(v[-1]), "fmt": [fmt(min(v)), fmt((min(v) + max(v)) / 2), fmt(max(v))], "source": source, "note": unit_note,
                        "first": f"{pts[0][0]} {fmt(v[0])}", "last": f"{pts[-1][0]} {fmt(v[-1])}"}
    try:
        d = json.loads(get("https://api.alternative.me/fng/?limit=30"))["data"][::-1]
        add("fear_greed", "가상자산 공포·탐욕 지수", [[datetime.fromtimestamp(int(x["timestamp"]), timezone.utc).strftime("%-m.%-d"), int(x["value"])] for x in d], lambda v: f"{v:.0f}", "Alternative.me", "0 극단적 공포 · 100 극단적 탐욕 / 자료: Alternative.me")
    except Exception as e:  # noqa: BLE001
        log(f"공포탐욕 실패 {e}")
    try:
        rows = list(csv.DictReader(io.StringIO(get("https://data-api.ecb.europa.eu/service/data/EXR/D.USD+KRW.EUR.SP00.A?lastNObservations=60&format=csvdata").decode())))
        by = {c: {r["TIME_PERIOD"]: float(r["OBS_VALUE"]) for r in rows if r["CURRENCY"] == c} for c in ("USD", "KRW")}
        pts = [[f"{int(k[5:7])}.{int(k[8:])}", by["KRW"][k] / by["USD"][k]] for k in sorted(by["USD"]) if k in by["KRW"]]
        add("usdkrw", "원/달러 환율", pts, lambda v: f"{v:,.0f}원", "유럽중앙은행(ECB) 기준환율로 계산", "ECB 기준환율로 계산한 값 (실제 거래 환율과 다를 수 있음)")
    except Exception as e:  # noqa: BLE001
        log(f"환율 실패 {e}")
    try:
        y = datetime.now().year
        rows = []
        for yy in (y - 1, y) if datetime.now().month < 4 else (y,):
            rows += list(csv.DictReader(io.StringIO(get(f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{yy}/all?type=daily_treasury_yield_curve&field_tdr_date_value={yy}&page&_format=csv", timeout=40).decode())))
        rows.sort(key=lambda r: (r["Date"][6:], r["Date"][:5]))
        add("us10y", "미국 10년물 국채 금리", [[f"{int(r['Date'][:2])}.{int(r['Date'][3:5])}", float(r["10 Yr"])] for r in rows[-60:] if r.get("10 Yr")], lambda v: f"{v:.2f}%", "미 재무부", "자료: 미 재무부")
    except Exception as e:  # noqa: BLE001
        log(f"국채 실패 {e}")
    return out


def yt(path: str, **q) -> dict:
    key = (FILMCRAFT / "secrets" / "youtube_api_key.txt").read_text().strip()
    try:
        return json.loads(get(f"https://www.googleapis.com/youtube/v3/{path}?" + urllib.parse.urlencode({**q, "key": key})))
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"YouTube API {path}: {type(e).__name__} {getattr(e, 'code', '')}") from None  # 키가 주소에 있어 감춘다


# --- 지금 얼마나 읽히고 다뤄지는가 (기사 조회수는 공개되지 않아 아래 신호로 가늠한다. docs/TOPICS.md) -----------------------
ALIAS = {"엔비디아": "nvidia", "오픈ai": "openai", "오픈에이아이": "openai", "구글": "google", "알파벳": "google", "삼성전자": "samsung", "삼성": "samsung", "sk하이닉스": "hynix", "하이닉스": "hynix", "앤트로픽": "anthropic", "앤스로픽": "anthropic",
         "메타": "meta", "애플": "apple", "테슬라": "tesla", "마이크로소프트": "microsoft", "아마존": "amazon", "딥마인드": "deepmind", "제미나이": "gemini", "챗gpt": "chatgpt", "챗지피티": "chatgpt", "클로드": "claude", "그록": "grok",
         "트럼프": "trump", "머스크": "musk", "올트먼": "altman", "알트먼": "altman", "젠슨": "jensen", "연준": "fed", "비트코인": "bitcoin", "이더리움": "ethereum", "인공지능": "ai", "반도체": "chip", "칩": "chip", "관세": "tariff", "데이터센터": "datacenter", "data center": "datacenter"}
DULL = set("[공개 사본에서 뺌: 지시문 285자]".split())
END = re.compile(r"(으로|에서|에게|까지|부터|이라|라고|은|는|이|가|을|를|의|에|와|과|도|로|만)$")
AI = re.compile(r"(?<![A-Za-z])AI(?![A-Za-z])|인공지능|OpenAI|앤트로픽|Anthropic|제미나이|Gemini|챗GPT|ChatGPT|GPT|클로드|Claude|딥마인드|DeepMind|그록|Grok|xAI|Llama|미스트랄|Mistral|딥시크|DeepSeek|코파일럿|Copilot|LLM|거대언어|생성형|파운데이션 ?모델|휴머노이드|로보택시", re.I)  # '라마'(드라마), '에이전트'(부동산·선수)는 다른 뜻으로 걸려서 뺐다
NEW = re.compile(r"출시|공개|발표|선보|내놓|내놨|업데이트|새 버전|신형|차세대|launch|releas|unveil|introduc|announc|roll(?:s|ing|ed)? out|debut|now available|ships?\b|update", re.I)
BIG = re.compile(r"OpenAI|오픈AI|GPT|Google|구글|Gemini|제미나이|DeepMind|딥마인드|Anthropic|앤트로픽|Claude|클로드|(?<![A-Za-z])Meta(?![A-Za-z])|메타|Microsoft|마이크로소프트|(?<![A-Za-z])MS(?![A-Za-z])|Copilot|코파일럿|Nvidia|엔비디아|Apple|애플|Samsung|삼성|네이버|카카오|xAI|Grok|그록|DeepSeek|딥시크|Mistral|미스트랄|Amazon|아마존|Tesla|테슬라|SK|LG|현대차|Llama", re.I)  # 누구나 아는 이름. 이름 없는 회사의 '출시'는 새 발표로 치지 않는다
PUFF = re.compile(r"수상|표창|선정|인증|협약|MOU|모집|특허|신년사|세미나|포럼|박람회|전시회|참가|개최|투자 유치|우수기업|우수사례|후원|기부|캠페인|동참|\[인사\]|\[게시판\]|\[부고\]|award|sponsor|webinar", re.I)  # 홍보성 소식. 화제로 치지 않는다
LABS = {"OpenAI", "Google AI", "Google DeepMind", "Microsoft", "Mistral AI", "Meta AI"}


def words(t: str) -> set[str]:
    t = t.lower()
    for k, v in ALIAS.items(): t = t.replace(k, f" {v} ")
    return {w for w in (END.sub("", x) if re.match(r"[가-힣]{3,}", x) else x for x in re.findall(r"[a-z][a-z0-9.\-]*|[가-힣]{2,}|\d+(?:\.\d+)?", t)) if len(w) > 1 and w not in DULL} | ({"ai"} if re.search(r"\bai\b", t) else set())


def same_story(a: set, b: set, idf: dict) -> bool:
    c = a & b
    return len(c) >= 2 and sum(idf.get(w, 1) for w in c) >= .33 * min(sum(idf.get(w, 1) for w in a), sum(idf.get(w, 1) for w in b))


def buzz() -> dict:
    """바깥 신호 (30분에 한 번): 해외 개발자 커뮤니티(Hacker News) 첫 화면, 구글 급상승 검색어(한국·미국). 뉴스 순위 화면(네이버·구글 뉴스)은 자동 읽기를 막아 두어 쓰지 않는다."""
    f = DATA / "buzz.json"; c = load(f, {})
    if time.time() - c.get("at", 0) < 1800:
        return c
    out = {"at": time.time(), "hn": [], "trend": []}
    try:
        out["hn"] = [[h["title"], h.get("url") or "", h.get("points") or 0, h.get("num_comments") or 0] for h in json.loads(get("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=60", timeout=15, tries=1))["hits"]]
    except Exception as e:  # noqa: BLE001 - 신호는 덤이다
        log(f"화제 신호 건너뜀 (HN): {type(e).__name__}")
    for geo in ("KR", "US"):
        try:
            for n in ET.fromstring(get(f"https://trends.google.com/trending/rss?geo={geo}", timeout=15, tries=1).lstrip()).iter("item"):
                g = lambda k: next((c.text or "" for c in n.iter() if c.tag.split("}")[-1] == k), "")
                out["trend"].append([g("title"), g("approx_traffic"), geo, [c.text or "" for c in n.iter() if c.tag.split("}")[-1] == "news_item_title"][:3]])
        except Exception as e:  # noqa: BLE001
            log(f"화제 신호 건너뜀 (검색어 {geo}): {type(e).__name__}")
    if out["hn"] or out["trend"]: save(f, out)
    return out


def heat(items: list[dict], bz: dict | None = None) -> dict[str, dict]:
    """기사마다 화제 점수와 그 까닭. ① 같은 사건을 다룬 매체 수(36시간 안) ② 해외 개발자 커뮤니티 점수 ③ 구글 급상승 검색어(어디에나 있는 낱말은 빼고) ④ 누구나 아는 회사의 AI 새 발표. 홍보성 소식(수상·협약·캠페인 등)은 0점."""
    bz = buzz() if bz is None else bz
    w = {x["id"]: words(x["title"]) for x in items}; df: dict = {}
    for t in w.values():
        for k in t: df[k] = df.get(k, 0) + 1
    idf = {k: math.log(1 + len(items) / v) for k, v in df.items()}
    at = {x["id"]: datetime.fromisoformat(x["at"]) for x in items}; by: dict = {}
    for x in items:
        for k in w[x["id"]]: by.setdefault(k, []).append(x)
    hn = [(words(t), u.split("?")[0].rstrip("/"), p) for t, u, p, _ in bz.get("hn", []) if p >= 100]
    rare = max(6, len(items) // 60)  # '기술'·'술'처럼 어디에나 있는 낱말은 검색어로 치지 않는다
    tr = [(q.lower(), n, g, [words(t) for t in ts], len(q) >= (3 if q.isascii() else 2) and sum(q.lower() in x["title"].lower() for x in items) <= rare) for q, n, g, ts in bz.get("trend", [])]
    out = {}
    for x in items:
        me = w[x["id"]]; why = []; near = {y["id"]: y for k in me if df[k] <= max(40, len(items) // 8) for y in by[k]}
        outs = {y["outlet"] for y in near.values() if abs(at[y["id"]] - at[x["id"]]) <= timedelta(hours=36) and (y["id"] == x["id"] or same_story(me, w[y["id"]], idf))} | {x["outlet"]}
        score = 0.0
        if len(outs) >= 2: why.append(f"매체 {len(outs)}곳"); score += len(outs) - 1
        if h := max((p for t, u, p in hn if (u and u == x["url"].split("?")[0].rstrip("/")) or same_story(me, t, idf)), default=0): why.append(f"해외 개발자 커뮤니티 {h}점"); score += min(3, h / 200)
        low = x["title"].lower(); puff = bool(PUFF.search(x["title"]))
        if t := next(((q, n, g) for q, n, g, ts, ok in tr if (ok and (re.search(rf"(?<![a-z0-9]){re.escape(q)}(?![a-z0-9])", low) if q.isascii() else q in low)) or any(len({k for k in me & z if not k[0].isdigit()}) >= 3 and same_story(me, z, idf) for z in ts)), None): why.append(f"구글 급상승 검색어 '{t[0]}'({'한국' if t[2] == 'KR' else '미국'} {t[1]})"); score += 2
        ai = bool(AI.search(x["title"]))
        if ai and not puff and NEW.search(x["title"] + " " + x["summary"][:160]) and (x["outlet"] in LABS or (BIG.search(x["title"]) and (x["tier"] == 1 or len(outs) >= 2))): why.append("AI 새 발표"); score += 2 if len(outs) >= 2 else 1
        if puff: why = []; score = 0.0
        out[x["id"]] = {"score": round(score, 1), "why": why, "ai": ai, "puff": puff}
    return out


def demand() -> list[str]:
    """비슷한 채널에서 최근 4일 동안 많이 본 제목 (하루 한 번, API 약 18단위)."""
    f = DATA / "demand.json"
    c = load(f, {})
    today = datetime.now().strftime("%F")
    if c.get("day") == today:
        return c["rows"]
    rows = []
    for h in CFG["demand"]["handles"]:
        try:
            ch = yt("channels", part="contentDetails", forHandle=h)["items"][0]
            ids = [i["contentDetails"]["videoId"] for i in yt("playlistItems", part="contentDetails", maxResults=30, playlistId=ch["contentDetails"]["relatedPlaylists"]["uploads"])["items"]]
            vs = yt("videos", part="snippet,statistics", id=",".join(ids))["items"]; views = [int(v["statistics"].get("viewCount", 0)) for v in vs]; usual = max(1, sorted(views)[len(views) // 2])
            for v, n in zip(vs, views):
                if datetime.now(timezone.utc) - datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00")) < timedelta(days=4) and n >= 3000:
                    rows.append((n / usual, n, re.sub(r"#\S+", "", v["snippet"]["title"]).strip()))  # 큰 채널이 목록을 독차지하지 않게, 그 채널 보통의 몇 배인지로 줄 세운다
        except Exception as e:  # noqa: BLE001
            log(f"소재 파악 실패 {h}: {e}"[:120])
    rows = [f"보통의 {r:.1f}배 ({v:,}회) | {t[:80]}" for r, v, t in sorted(rows, reverse=True)[:25]]
    save(f, {"day": today, "rows": rows})
    return rows
