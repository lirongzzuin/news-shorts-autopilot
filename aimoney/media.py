"""위키미디어 공용의 자유 이용 사진·영상만 찾는다. 표기만 믿지 않고 출처까지 확인한다."""
from __future__ import annotations

import json, re, time, urllib.parse
from pathlib import Path

from .collect import strip
from .core import CFG, DATA, SSD, ff, load, log, save
from .core import get as _get

_last = [0.0]
_busy = [0.0]  # 이 시각까지는 위키미디어에 묻지 않는다 (요청 제한에 걸림)
CFG["people"].update(load(DATA / "people.json", {}))  # 제작하다가 자동으로 더해진 인물


def get(url: str, **k) -> bytes:
    """위키미디어는 천천히: 요청 사이 1.5초, 429 면 길게 쉬었다 다시."""
    if time.time() < _busy[0]: raise RuntimeError("위키미디어 요청 제한 중")  # 제작이 여기서 몇 분씩 멈추지 않게, 있는 사진으로 간다
    for i in range(3):
        time.sleep(max(0, _last[0] + 1.5 - time.time())); _last[0] = time.time()
        try:
            return _get(url, **{**k, "tries": 1}, headers={"User-Agent": "news-digest-reader/1.0"})
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", 0) != 429 or i == 2:
                if getattr(e, "code", 0) == 429: _busy[0] = time.time() + 600
                raise
            time.sleep(12 * (i + 1))


API = "https://commons.wikimedia.org/w/api.php?"
OK = re.compile(r"^(CC0|CC BY [234]\.0|CC BY 2\.5|Public domain)", re.I)
# 표기는 '퍼블릭 도메인'이어도 원 권리자가 상업 이용을 막는 곳 (2026-12-23 확인: 젠슨 황 청문회 = C-SPAN)
BAD = re.compile(r"c-?span|reuters|getty|associated press|\bAP photo|bloomberg|cnbc|all-in|\b(?-i:TED)\b|youtube|world economic forum|weforum|fair use|\bNC\b|\bND\b|-SA\b| SA |senator|\bsen\.|\brep\.|congress(wo)?man", re.I)


def query(q: str, kind: str, n=20, sort="relevance") -> list[dict]:
    p = dict(action="query", format="json", generator="search", gsrsearch=f"filetype:{kind} {q}", gsrnamespace=6, gsrlimit=n, gsrsort=sort,
             prop="videoinfo" if kind == "video" else "imageinfo")
    x = "vi" if kind == "video" else "ii"
    p[x + "prop"] = "extmetadata|size|url|mime" + ("|derivatives" if kind == "video" else "")
    if kind != "video":
        p["iiurlwidth"] = 1280
    for i in range(2):
        r = json.loads(get(API + urllib.parse.urlencode(p), timeout=12, tries=1))
        if "error" not in r:
            break
        time.sleep(2)
    if "error" in r:  # 검색 서버가 바쁨: '없음'으로 기억하면 안 된다
        raise RuntimeError(r["error"].get("code"))
    return rows(r)


def category(name: str, kind="image", n=200) -> list[dict]:
    """분류에 든 파일 목록. 검색 서버를 쓰지 않아 바쁠 때도 된다."""
    p = dict(action="query", format="json", generator="categorymembers", gcmtitle=f"Category:{name}", gcmtype="file", gcmlimit=n, gcmsort="timestamp", gcmdir="desc")
    if kind == "video":
        p |= dict(prop="videoinfo", viprop="extmetadata|size|url|mime|derivatives")
    else:
        p |= dict(prop="imageinfo", iiprop="extmetadata|size|url|mime", iiurlwidth=1280)
    out = rows(json.loads(get(API + urllib.parse.urlencode(p), timeout=40)))
    want = "video/" if kind == "video" else "image/jpeg"
    return [f for f in out if str(f["info"].get("mime", "")).startswith(want)]


def rows(r: dict) -> list[dict]:
    out = []
    for pg in r.get("query", {}).get("pages", {}).values():
        i = (pg.get("videoinfo") or pg.get("imageinfo") or [{}])[0]
        m = {k: strip(str(v.get("value", ""))) for k, v in i.get("extmetadata", {}).items()}
        out.append({"title": pg["title"][5:], "page": f"https://commons.wikimedia.org/?curid={pg['pageid']}" if pg.get("pageid") else i.get("descriptionurl"), "license": m.get("LicenseShortName", ""), "artist": m.get("Artist", "")[:200] or "작자 미상", "meta": m, "info": i, "rank": pg.get("index", 99)})
    return sorted(out, key=lambda x: x["rank"])


def usable(f: dict) -> bool:
    m = f["meta"]
    blob = " ".join([f["license"], f["artist"], m.get("Credit", ""), m.get("Categories", ""), m.get("UsageTerms", ""), f["title"]])
    if not OK.match(f["license"]) or BAD.search(blob) or re.search(r"delet|disputed|missing permission|license review needed", blob, re.I):
        return False
    if f["license"].lower().startswith("public domain"):  # 미국 연방정부 저작물만
        return bool(re.search(r"PD[- ]US[- ]?Gov|PD NASA|PD-user|White House|Federal Reserve|National Institute|NASA|U\.?S\.? Department", blob, re.I))
    return True


def author(a: str, most=46) -> str:
    """화면에 넣을 저작자 이름. 길면 사는 곳("from 도시, 나라")을 빼고, 그래도 길면 낱말 사이에서 줄인다 (이름이 중간에 잘리지 않게)."""
    a = re.sub(r"^(Photographer|Photo by|Author)\s*:\s*", "", " ".join(a.split())).strip(" -")
    if len(a) > 30: a = re.sub(r"\s+from\s+[A-Z].*$", "", a)
    return a if len(a) <= most else a[:most + 1].rsplit(" ", 1)[0].rstrip(" ,-(/") + "…"


def credit(f: dict) -> str:
    return f"{author(f['artist'])} / {f['license']} (Wikimedia Commons)"


def person_files(name_en: str) -> list[dict]:
    """위키데이터가 가리키는 대표 사진과 공용 분류(해마다 나뉜 하위 분류 포함)의 파일. 분류 이름이 영어 이름과 다른 사람이 많다 (젠슨 황 = Jen-Hsun Huang)."""
    r = json.loads(get("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(dict(action="wbgetentities", sites="enwiki", titles=name_en, props="claims", format="json", redirects="yes")), timeout=20))
    cl = next(iter(r.get("entities", {}).values()), {}).get("claims", {})
    val = lambda p: [x["mainsnak"].get("datavalue", {}).get("value") for x in cl.get(p, []) if x["mainsnak"].get("datavalue")]  # noqa: E731
    out = []
    for t in val("P18")[:1]:
        p = dict(action="query", format="json", titles="File:" + t, prop="imageinfo", iiprop="extmetadata|size|url|mime", iiurlwidth=1280)
        out += [{**f, "main": True, "sure": True} for f in rows(json.loads(get(API + urllib.parse.urlencode(p), timeout=20)))]
    year = time.localtime().tm_year
    for cat in (val("P373")[:1] or [name_en]):
        for n, c in enumerate((f"{cat} in {year}", f"{cat} in {year - 1}", f"Portrait photographs of {cat}", cat)):
            out += [{**f, "sure": "cropped" in f["title"].lower(), "recent": n} for f in category(c)]  # 분류 안은 최근에 올라온 순서
    return out


def is_person(name_en: str) -> bool:
    """영어 위키백과 문서가 실제 사람인가 (위키데이터 P31 = 사람)."""
    r = json.loads(get("https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(dict(action="wbgetentities", sites="enwiki", titles=name_en, props="claims", format="json", redirects="yes")), timeout=20))
    cl = next(iter(r.get("entities", {}).values()), {}).get("claims", {})
    return any((x["mainsnak"].get("datavalue", {}).get("value") or {}).get("id") == "Q5" for x in cl.get("P31", []))


def _fits(f: dict, last: str, bad) -> bool:
    i = f["info"]
    return (f["title"] not in bad and usable(f) and (last in f["title"].lower() or bool(f.get("sure"))) and not re.search(r" and | with |meet|visit|signing", f["title"], re.I)
            and i.get("height", 0) >= 600 and .55 < i["width"] / i["height"] < 1.6)


def add_people(found: list[dict], blob: str, review) -> None:
    """이번 이야기의 중심 인물을 인물 목록에 더하고 사진을 찾아 둔다 (자료에 이름이 실제로 있고, 위키백과에 문서가 있는 공인만)."""
    new = {}
    for x in found[:3]:
        ko, en = x["ko"].strip(), x["en"].strip()
        if ko and en and ko not in CFG["people"] and en not in CFG["people"].values() and (ko in blob or en.split()[-1].lower() in blob.lower()) and is_person(en):
            new[ko] = en
    if new:
        log("새 인물: " + ", ".join(f"{k}({v})" for k, v in new.items()))
        CFG["people"].update(new); save(DATA / "people.json", {**load(DATA / "people.json", {}), **new})
        build_people(review, list(new.values()))


def refresh_people(review, days: int = 28) -> None:
    """주마다: 사진을 정한 지 오래된 인물은 올해 새로 올라온 사진으로 바꿔 본다. 검수를 통과해야 바뀌고, 아니면 지금 것을 둔다."""
    F, B = DATA / "photos.json", DATA / "photos_rejected.json"
    c, bad, today, tmp = load(F, {}), set(load(B, [])), time.strftime("%F"), {}
    old = time.strftime("%F", time.localtime(time.time() - days * 86400))
    for ko, en in CFG["people"].items():
        v = c.get(en)
        if not v or not v.get("checked") or v.get("at", "") > old:
            continue
        v["at"] = today
        try:
            f = next((f for f in person_files(en) if f.get("recent") == 0 and f["title"] != v["title"] and _fits(f, en.split()[-1].lower(), bad)), None)
            if f:
                dst = SSD / "media" / "new" / (re.sub(r"\W+", "_", en) + ".jpg"); dst.parent.mkdir(parents=True, exist_ok=True)
                raw = dst.with_suffix(".src"); raw.write_bytes(get(f["info"].get("thumburl") or f["info"]["url"])); ff("-i", raw, "-frames:v", "1", "-q:v", "3", dst); raw.unlink()
                tmp[dst.name] = (ko, en, f, dst)
        except Exception as e:  # noqa: BLE001
            log(f"새 사진 찾기 실패 {en}: {e}"[:120])
    if tmp:
        rej = review(SSD / "media" / "new", {n: x[1] for n, x in tmp.items()})
        for n, (ko, en, f, dst) in tmp.items():
            if n in rej:
                bad.add(f["title"]); dst.unlink(missing_ok=True)
            else:
                dst.replace(SSD / "media" / n)
                c[en] = {"path": f"media/{n}", "credit": credit(f), "page": f["page"], "license": f["license"], "title": f["title"], "checked": True, "at": today}
                log(f"인물 사진 새로 바꿈: {ko} ← {f['title'][:50]}")
    save(F, c); save(B, sorted(bad))


def portrait(name_en: str, bad=()) -> dict | None:
    """인물 사진 한 장. {path, credit, page, license}"""
    cache = DATA / "photos.json"
    c = load(cache, {})
    if name_en in c and (not c[name_en] or (SSD / c[name_en]["path"]).exists()):
        return c[name_en]
    pick = None
    try:
        last = name_en.split()[-1].lower()
        found = person_files(name_en)
        if not any(usable(f) for f in found):
            try:
                found += query(f'"{name_en}"', "bitmap", 40)
            except RuntimeError:
                return None
        named = lambda f: last in f["title"].lower() or f.get("sure")  # noqa: E731
        # 올해 올라온 얼굴 사진 → 대표 사진 → 올해 사진 → 나머지 (최근 모습을 먼저)
        found.sort(key=lambda f: 0 if f.get("recent") == 0 and "cropped" in f["title"].lower() else 1 if f.get("main") else 2 if f.get("recent") == 0 else 3 if "cropped" in f["title"].lower() else 4)
        for f in found:
            i = f["info"]
            if f["title"] not in bad and usable(f) and named(f) and not re.search(r" and | with |meet|visit|signing", f["title"], re.I) and i.get("height", 0) >= 600 and .55 < i["width"] / i["height"] < 1.6:
                dst = SSD / "media" / (re.sub(r"\W+", "_", name_en) + ".jpg")
                dst.parent.mkdir(exist_ok=True)
                raw = dst.with_suffix(".src"); raw.write_bytes(get(i.get("thumburl") or i["url"]))
                ff("-i", raw, "-frames:v", "1", "-q:v", "3", dst); raw.unlink()
                pick = {"path": str(dst.relative_to(SSD)), "credit": credit(f), "page": f["page"], "license": f["license"], "title": f["title"], "at": time.strftime("%F")}
                break
    except Exception as e:  # noqa: BLE001
        log(f"사진 찾기 실패 {name_en}: {e}"[:140]); return None
    c[name_en] = pick
    save(cache, c)
    return pick


def clips(days: int = 21) -> list[dict]:
    """최근 올라온, 상업 이용·편집이 허용된 인물 영상."""
    from datetime import datetime, timedelta
    used, out = set(load(DATA / "clips_used.json", [])), []
    since = (datetime.now() - timedelta(days=days)).strftime("%F")
    bad = 0
    for ko, en in CFG["people"].items():
        if ko in CFG["media"]["clip_skip"]:
            continue
        if bad >= 3:
            log("위키미디어 검색이 바빠서 클립 찾기는 다음에"); break
        try:
            for f in category(en, "video") + category(f"Videos of {en}", "video"):
                i = f["info"]
                up = f["meta"].get("DateTime", "")[:10]
                d = [x for x in i.get("derivatives", []) if x["src"].endswith(".webm") and re.match(r"(480|720|360)p", x.get("transcodekey") or "")]
                if usable(f) and f["title"] not in used and up >= since and 25 <= i.get("duration", 0) <= 2400:
                    d.sort(key=lambda x: x["height"] if x["height"] <= 720 else 0)
                    out.append({"person": ko, "en": en, "title": f["title"], "page": f["page"], "license": f["license"], "credit": credit(f), "duration": i["duration"], "url": (d[-1]["src"] if d else i["url"]), "uploaded": up,
                                "date": f["meta"].get("DateTimeOriginal", "")[:40], "desc": f["meta"].get("ImageDescription", "")[:600]})
        except Exception as e:  # noqa: BLE001
            bad += 1
            log(f"클립 검색 실패 {en}: {e}"[:120])
    return list({c["title"]: c for c in out}.values())


# --- 자료사진 보관함: 자주 쓰는 소재를 미리 받아 눈검수까지 해 둔다 (./am library) ---------------------------
LIB = {"데이터센터": ["Data centers", "Server rooms", "Computer data centers"], "서버": ["Servers (computing)", "Rack-mounted servers", "Blade servers"], "반도체 웨이퍼": ["Wafers (semiconductor)", "Silicon wafers", "Semiconductor wafers"],
       "반도체 칩": [],  # 받지 않는다: 공용 사진은 옛 제품뿐이라 두 번 걸러짐. 칩은 3D 설명 장면(gpu·hbm)으로. 줄은 지우지 않는다(파일 번호가 순서라서)
       "그래픽카드": ["Nvidia graphics cards", "Video cards", "NVIDIA Tesla"], "반도체 공장": ["Semiconductor fabrication plants", "Cleanrooms", "TSMC"],
       "메모리 반도체": ["DDR SDRAM", "RAM modules", "Memory modules"], "미국 의회": ["United States Capitol", "West facade of the United States Capitol"], "백악관": ["White House", "North facade of the White House"],
       "미 연준": ["Marriner S. Eccles Federal Reserve Board Building", "Federal Reserve Bank of New York"], "뉴욕 증권거래소": ["New York Stock Exchange Building", "New York Stock Exchange", "Wall Street"], "월스트리트": ["Wall Street", "Charging Bull"],
       "달러 지폐": ["Banknotes of the United States", "United States dollar banknotes", "United States one-hundred-dollar bills"], "원화": ["Banknotes of South Korea", "Coins of South Korea"], "비트코인": ["Bitcoin", "Bitcoin coins", "Physical bitcoins"], "코인 채굴": ["Bitcoin mining", "Cryptocurrency mining"],
       "서울": ["Skyline of Seoul", "Views of Seoul", "Seoul"], "여의도": ["Yeouido-dong", "Yeouido"], "국회의사당": ["National Assembly Building of South Korea"], "한국은행": ["Bank of Korea", "Bank of Korea Money Museum"], "사무실 직장인": ["Office workers", "Offices", "Open-plan offices"], "개발자": ["Programmers", "People using laptops"],
       "로봇": ["Humanoid robots", "Industrial robots"], "산업용 로봇": ["Industrial robots", "KUKA robots"], "자율주행차": ["Waymo", "Self-driving cars"], "전기차": ["Tesla Model Y", "Charging stations for electric vehicles"], "스마트폰": ["Smartphones", "People using smartphones"], "노트북": ["Laptops", "MacBook Pro"],
       "발전소": ["Power stations", "Nuclear power plants"], "송전탑": ["Transmission towers", "Electricity pylons"], "태양광": ["Solar panels", "Photovoltaic power stations"], "컨테이너 항구": ["Container terminals", "Port of Busan"], "실리콘밸리": ["Googleplex", "Silicon Valley"], "법원": ["Gavels", "United States Supreme Court building"],
       "중국 도시": ["Skyline of Shanghai", "Shanghai", "Shenzhen"], "베이징": ["Great Hall of the People", "Tiananmen Square"], "유럽연합": ["Berlaymont building", "European Parliament"], "은행 창구": ["Bank branches", "Automated teller machines"], "인공위성": ["Satellites", "Starlink"], "마트 물가": ["Supermarkets", "Supermarket shelves"]}


# 배경까지 넉넉히 쓰도록 넓힌 목록 (2026-12-23). "?" 로 시작하면 분류 대신 검색
LIB |= {"주식 시세판": ["Stock exchange displays", "?stock exchange trading floor screens"], "계산기와 서류": ["Calculators", "?calculator accounting documents desk"], "동전 더미": ["Stacks of coins", "?stack of coins savings"], "유로 지폐": ["Euro banknotes", "?euro banknotes"], "엔화": ["Banknotes of Japan", "?japanese yen banknotes"], "위안화": ["Banknotes of the People's Republic of China", "?renminbi banknotes"],
        "금괴": ["Gold bars", "Gold bullion"], "신용카드 결제": ["Payment terminals", "?credit card payment terminal"], "아파트 단지": ["Apartment buildings in Seoul", "Apartment complexes in South Korea", "?apartment complex Seoul"], "공사 현장 크레인": ["Tower cranes", "Construction sites"], "주유소": ["Filling stations", "?gas station fuel pumps"], "유조선": ["Oil tankers"], "정유 공장": ["Oil refineries"], "석유 시추": ["Oil platforms", "Pumpjacks"],
        "원자력 발전소": ["Nuclear power plants", "Cooling towers"], "풍력 발전": ["Wind turbines", "Offshore wind farms"], "변전소": ["Electrical substations", "?electrical substation transformers"], "배터리": ["Lithium-ion batteries", "?lithium ion battery cells"], "전기차 충전": ["Electric vehicle charging stations", "?electric car charging"], "냉각탑": ["Cooling towers", "?data center cooling"], "통신탑": ["Cell towers", "Telecommunication towers"], "해저 케이블": ["Cable layers (ships)", "?submarine cable"], "광케이블": ["Optical fiber cables", "Optical fibers"], "네트워크 케이블": ["Network cables", "Patch panels"],
        "회로 기판": ["Printed circuit boards", "?printed circuit board macro"], "메인보드": ["Motherboards", "?computer motherboard macro"], "저장 장치": ["Solid-state drives", "Hard disk drives"], "키보드 치는 손": ["Computer keyboards", "?hands typing laptop keyboard"], "코딩 화면": ["Source code", "?programming code on screen"], "회의실": ["Conference rooms", "Meeting rooms"], "빈 사무실": ["Open-plan offices", "Offices"], "출근길 지하철": ["Seoul Metropolitan Subway trains", "Seoul Subway stations"], "공장 조립 라인": ["Assembly lines", "Automobile factories"], "자동차 수출": ["Car carriers", "Ro-ro ships"],
        "화물선": ["Container ships"], "부산항": ["Port of Busan"], "화물 열차": ["Container trains", "Freight trains"], "화물기": ["Cargo aircraft"], "물류 창고": ["Warehouses", "Distribution centers"], "택배 상자": ["Cardboard boxes", "?parcels delivery warehouse"], "트럭 운송": ["Semi-trailer trucks", "?trucks on highway"], "쇼핑몰": ["Shopping malls", "Interiors of shopping malls"], "시장 과일": ["Fruit markets", "Vegetable markets"], "식당 거리": ["Restaurants in Seoul", "Myeong-dong"], "커피": ["Coffee cups", "Cups of coffee"],
        "도쿄": ["Skyline of Tokyo", "Views of Tokyo"], "일본은행": ["Bank of Japan"], "런던 금융가": ["City of London", "Canary Wharf"], "프랑크푸르트": ["Skyline of Frankfurt", "European Central Bank headquarters"], "뉴욕": ["Skyline of Manhattan", "Skylines of New York City"], "워싱턴": ["Washington, D.C.", "United States Department of the Treasury"], "미국 재무부": ["Treasury Building (Washington, D.C.)"], "미국 대법원": ["United States Supreme Court Building"], "대만 타이베이": ["Taipei 101", "Skyline of Taipei"], "홍콩": ["Skyline of Hong Kong", "Victoria Harbour"], "싱가포르": ["Skyline of Singapore", "Marina Bay, Singapore"], "두바이": ["Skyline of Dubai", "Burj Khalifa"], "상하이 항구": ["Port of Shanghai", "Yangshan Port"],
        "희토류 광산": ["Open-pit mines", "?rare earth mine"], "구리": ["Copper wire", "Copper mines"], "로켓 발사": ["Falcon 9 launches", "Rocket launches"], "드론": ["Unmanned aerial vehicles", "Quadcopters"], "실험실": ["Laboratories", "?research laboratory equipment"], "약과 제약": ["Tablets (pharmacy)", "?pharmaceutical production"], "병원": ["Hospital corridors", "Hospitals"], "도서관": ["Library interiors", "Libraries"], "문서와 서명": ["Signing documents", "?signing contract pen"], "달력": ["Calendars", "?desk calendar"], "시계": ["Clock faces", "Clocks"],
        "신문": ["Newspapers", "Stacks of newspapers"], "헤드셋과 콜센터": ["Call centers", "Headsets"], "보안 자물쇠": ["Padlocks", "?padlock security"], "저울": ["Balance scales", "Weighing scales"], "빗속 도시": ["Rain in cities", "?rainy city street night"], "폭풍 구름": ["Storm clouds", "Cumulonimbus clouds"], "해돋이": ["Sunrises", "?sunrise over city"], "고속도로 야경": ["Light trails", "Highways at night"], "산길 갈림길": ["Forks in roads", "?road fork"], "도미노": ["Dominoes", "?falling dominoes"], "체스": ["Chess pieces", "Chessboards"]}


# 설명용 3D 장면 (blender/models.py 가 미리 그려 둔 것. 이름표 글자는 그 파일에 있다)
MODELS = {"hbm": "HBM 구조: D램을 층층이 쌓아 구멍(TSV)으로 잇고 AI 칩 옆에 붙인 모습", "gpu": "AI 칩 분해도: 덮개·계산하는 칩·옆에 붙은 메모리·기판", "wafer": "웨이퍼(실리콘 원판)에서 칩 하나를 잘라 내는 모습",
          "rack": "데이터센터 서버 랙: AI 서버가 층층이 꽂히고 식히는 물이 도는 관", "power": "전력 흐름: 발전소 → 송전망 → 데이터센터", "blocks": "블록체인: 거래 기록 묶음이 앞 블록의 지문으로 사슬처럼 이어짐",
          "scale": "저울: 한쪽에 풀린 돈·물가, 다른 쪽에 금리", "basket": "ETF: 여러 회사 주식을 한 바구니에 담음", "euv": "노광: 아주 짧은 빛(EUV)을 거울로 보내 웨이퍼에 회로를 새김"}


def models(long=False) -> dict:
    return {k: v for k, v in MODELS.items() if (SSD / "model" / ("1920x1080" if long else "1080x1920") / k / ".done").exists()}


def library() -> dict:
    return {k: v for k, v in load(DATA / "library.json", {}).items() if (SSD / v["path"]).exists()}


def vetted(name_en: str) -> dict | None:
    """제작에는 구도 검수를 통과한 사진만 쓴다. 없으면 글자만 있는 인용 카드가 된다."""
    v = load(DATA / "photos.json", {}).get(name_en)
    return v if v and v.get("checked") and (SSD / v["path"]).exists() else None


def build_people(review, only: list[str] | None = None) -> None:
    """인물 사진을 고르고 구도를 검수한다. 빠진 사람은 다음 후보로 최대 3번. 통과한 것은 checked 표시.
    only: 제작 중에는 새로 나온 사람만 찾는다 (예전에는 사진이 없는 사람을 매번 모두 다시 찾아 5분 넘게 걸렸다)."""
    F, B = DATA / "photos.json", DATA / "photos_rejected.json"
    bad = set(load(B, []))
    save(F, {k: v for k, v in load(F, {}).items() if v or (only and k not in only)})   # 못 찾았던 사람은 다시 찾는다
    for _ in range(3):
        for v in only or CFG["people"].values():
            portrait(v, bad)
        c = load(F, {}); new = {Path(v["path"]).name: k for k, v in c.items() if v and not v.get("checked")}
        if not new:
            break
        rej = review(SSD / "media", new)
        for fn, k in new.items():
            if fn in rej:
                log(f"제외 {k}: {rej[fn][:80]}"); bad.add(c[k]["title"]); del c[k]
            else:
                c[k]["checked"] = True
        save(F, c); save(B, sorted(bad))
        if not rej:
            break
    c = load(F, {}); log("인물 사진: " + ", ".join(f"{k}{'' if c.get(v) else '(없음)'}" for k, v in CFG["people"].items()))


def build_library(review) -> None:
    lib, bad = library(), set(load(DATA / "library_rejected.json", []))
    for turn in range(3):
        new = {}
        for ko, cats in LIB.items():
            if ko in lib:
                continue
            for c in cats:
                try:
                    cand = [f for f in (query(c[1:], "bitmap", 40) if c[0] == "?" else category(c)) if usable(f) and f["title"] not in bad and f["info"].get("width", 0) >= 1600 and 1.2 < f["info"]["width"] / f["info"]["height"] < 1.9
                            and not re.search(r"logo|map|diagram|chart|screenshot|icon|poster|1[89]\d\d|protest", f["title"], re.I)]
                    if not cand:
                        continue
                    good = lambda f: bool(re.search(r"Quality images|Featured pictures|Valued images|Pictures of the day", f["meta"].get("Categories", "")))  # noqa: E731
                    f = sorted(cand, key=lambda f: not good(f))[0]; i = f["info"]  # 공용 이용자들이 뽑은 좋은 사진을 먼저
                    dst = SSD / "media" / "lib" / f"{list(LIB).index(ko):02d}.jpg"; dst.parent.mkdir(parents=True, exist_ok=True)
                    raw = dst.with_suffix(".src"); raw.write_bytes(get(i.get("thumburl") or i["url"])); ff("-i", raw, "-frames:v", "1", "-q:v", "3", dst); raw.unlink()
                    new[ko] = {"path": str(dst.relative_to(SSD)), "credit": credit(f), "page": f["page"], "license": f["license"], "title": f["title"]}
                    break
                except Exception as e:  # noqa: BLE001
                    log(f"{ko}/{c}: {type(e).__name__} {e}"[:120])
        if not new:
            break
        rej = review(SSD / "media" / "lib", {Path(v["path"]).name: k for k, v in new.items()})
        for k, v in new.items():
            if Path(v["path"]).name in rej:
                bad.add(v["title"]); log(f"제외 {k}: {rej[Path(v['path']).name][:80]}")
            else:
                lib[k] = v
        save(DATA / "library.json", lib); save(DATA / "library_rejected.json", sorted(bad))
        log(f"자료사진 {len(lib)}/{len(LIB)}")


FREE = "haswbstatement:P275=Q20007257|P275=Q14947546|P275=Q19125117|P275=Q18810333|P275=Q6938433"  # 검색 단계에서 CC BY 4.0·3.0·2.0·2.5 와 CC0 만


def find(q: str) -> list[dict]:
    """자유 이용 사진 검색. 검색 서버가 바쁘다고 하면 잠깐 쉬었다 다시."""
    for i in range(4):
        try:
            return query(f"{q} {FREE}", "bitmap", 40)
        except RuntimeError:
            if time.time() < _busy[0]: break
            time.sleep(4 * (i + 1))
    return []


def shot_year(f: dict) -> int:
    """찍은 해 (모르면 0)."""
    m = re.search(r"\b(19|20)\d\d\b", f["meta"].get("DateTimeOriginal", "")) or re.search(r"(?<!\d)(19|20)\d\d(?!\d)", f["title"])
    return int(m[0]) if m else 0


def add_photos(things: list[dict], review, most=3) -> list[str]:
    """이번 이야기에 나오는 실제 회사·제품·장소 사진을 찾아 보관함에 더한다 (한 번 찾은 것은 계속 쓴다).
    things: [{"ko": 이름, "en": 영어 검색어, "cat": 공용 분류 이름(없으면 "")}]. 이용 조건은 usable, 내용은 review(눈으로 검수)가 거른다. 쓸 수 있게 된 이름을 돌려준다."""
    import hashlib
    lib, bad, new, ok = library(), set(load(DATA / "library_rejected.json", [])), {}, []
    for t in things:
        ko = " ".join(t["ko"].split())[:16]
        if not ko or ko in lib: ok += [ko] if ko in lib else []; continue
        try:
            old = time.localtime().tm_year - 9; fit = lambda f: (usable(f) and f["title"] not in bad and f["info"].get("width", 0) >= 1200 and .9 < f["info"]["width"] / max(1, f["info"]["height"]) < 2.1 and not 0 < shot_year(f) < old  # 오래된 모습은 쓰지 않는다
                             and not re.search(r"logo|map|diagram|chart|screenshot|icon|poster|seal|\bflag\b|president|minister|visit|ceremony|protest|\.svg", f["title"], re.I))
            cand = [f for f in find(t["en"]) if fit(f)]
            if len(cand) < most and t.get("cat"):
                try: cand += [f for f in category(t["cat"]) if fit(f)]
                except Exception: pass  # noqa: BLE001 - 없는 분류일 수 있다
            seen, rank = set(), lambda f: (not re.search(r"Quality images|Featured pictures|Valued images", f["meta"].get("Categories", "")), f["rank"])
            for f in sorted(cand, key=rank):
                if f["title"] in seen or len(seen) >= most: continue
                seen.add(f["title"]); i = f["info"]; dst = SSD / "media" / "lib" / f"t{hashlib.md5(f['title'].encode()).hexdigest()[:10]}.jpg"; dst.parent.mkdir(parents=True, exist_ok=True)
                raw = dst.with_suffix(".src"); raw.write_bytes(get(i.get("thumburl") or i["url"])); ff("-i", raw, "-frames:v", "1", "-q:v", "3", dst); raw.unlink()
                new[dst.name] = (ko, {"path": str(dst.relative_to(SSD)), "credit": credit(f), "page": f["page"], "license": f["license"], "title": f["title"], "at": time.strftime("%F")})
        except Exception as e:  # noqa: BLE001 - 사진 하나를 못 찾아도 제작은 계속
            log(f"사진 찾기 실패 {ko}: {e}"[:120])
    if new:
        rej = review(SSD / "media" / "lib", {fn: f"{k} (파일 제목: {v['title'][:70]})" for fn, (k, v) in new.items()}); now = load(DATA / "library.json", {})
        for fn, (k, v) in new.items():
            if fn in rej: bad.add(v["title"]); log(f"제외 {k}: {rej[fn][:80]}")
            elif k not in now: now[k] = v; ok.append(k)
        save(DATA / "library.json", now); save(DATA / "library_rejected.json", sorted(bad))
    log(f"이 이야기의 사진: {', '.join(ok) or '없음'}"); return ok
