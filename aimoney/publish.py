"""설명문 · 표지 · YouTube 비공개 업로드 + 예약 공개. 로그인이 없으면 폴더에 준비만 한다."""
from __future__ import annotations

import json, re, time, urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from .core import CFG, DATA, FILMCRAFT, SECRETS, SSD, Stop, load, log, notify, save

TOKEN = SECRETS / "youtube_token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"]
REDIRECT = "http://localhost:8765/"
PENDING = SECRETS / "login_pending.json"


def photo_credits(credits: list[str], level: int) -> list[str]:
    """0: 그대로. 1: 위키미디어 사진은 같은 말을 한 번만 적고 저작자·이용 조건·주소만. 2: 저작자 표시 의무가 없는 사진(CC0·퍼블릭 도메인)은 저작자만 한 줄로 (화면에도 표기돼 있다)."""
    if not level:
        return list(credits)
    pat = re.compile(r"^(?:자료사진|사진 [^:]+): (.+?) \(Wikimedia Commons\) (\S+) \(크기 조정\)$"); rest, wiki, free = [], [], []
    for c in credits:
        m = pat.match(c)
        if not m: rest.append(c)
        elif level > 1 and re.search(r"/ (?:CC0|Public domain|퍼블릭 도메인)", m[1], re.I): free.append(m[1].rsplit(" / ", 1)[0])
        else: wiki.append(f"{m[1]} {m[2].replace('https://', '')}")
    return rest + (["아래 사진은 모두 Wikimedia Commons (크기 조정)"] if wiki or free else []) + wiki + (["CC0·퍼블릭 도메인: " + ", ".join(dict.fromkeys(free))] if free else [])


def description(ep, src, credits, music, clip=None, chapters=None) -> str:
    """YouTube 한도(5000바이트) 안에서. 길면 기사 제목부터 줄이고, 음악 크레딧과 유의 문구는 늘 남긴다."""
    music = [music] if isinstance(music, str) else music
    ids = load(DATA / "playlists.json", {}); head = [ep["description"].strip()]
    if tags := [re.sub(r"\W", "", t) for t in ep.get("tags", [])[:3]]: head += ["", " ".join("#" + t for t in tags if t)]  # 제목 위에 보이는 해시태그 셋
    more = [k for k in dict.fromkeys(["deep", *ep.get("topics", [])[:1], "weekly"]) if k in ids]
    if more:
        head += ["", "■ 몰아보기"] + [f"{CFG['playlists'][k][0].split(' | ')[0]}: https://www.youtube.com/playlist?list={ids[k]}" for k in more]
    if chapters and len(chapters) >= 3:
        head += ["", "■ 목차"] + [f"{t // 60:02d}:{t % 60:02d} {n}" for t, n in chapters]
    fixed = ["", "■ 음악", ", ".join(f'"{m}"' for m in music) + " Kevin MacLeod (incompetech.com)", "Licensed under Creative Commons: By Attribution 4.0 License", "https://creativecommons.org/licenses/by/4.0/",
             "", "■ 안내", "본 영상은 공개된 뉴스를 정리·해설한 정보 전달용 콘텐츠이며, 특정 종목·가상자산의 매수·매도 권유가 아닙니다. 투자 판단과 손실 책임은 투자자 본인에게 있습니다.",
             "내레이션은 AI 음성이며, 화면은 자체 제작한 그래픽입니다. 잘못된 내용은 댓글로 알려 주시면 확인해 고치겠습니다."]
    toc = head.index("■ 목차") - 1 if "■ 목차" in head else len(head)
    for level, n, top in ((0, 90, head), (0, 45, head), (1, 90, head), (1, 45, head), (2, 90, head), (2, 45, head), (2, 24, head), (2, 0, head), (2, 0, head[:toc])):  # 사진이 많은 롱폼: 표기를 묶어 짧게 → 기사 제목을 짧게 → 목차를 뺀다
        shown = photo_credits(credits, level); tail = (["", "■ 사진·영상·데이터"] + ["- " + c for c in shown] if shown else []) + fixed
        body = ["", "■ 참고한 자료"] + [f"- {x['outlet']}" + (f": {x['title'][:n]}" if n else "") + (f"\n  {x['url']}" if x["url"] else "") for x in src]
        d = re.sub(r"[<>]", "", "\n".join(top + body + tail))
        if len(d.encode()) <= 4900:
            return d
    raise Stop("설명문이 너무 길어요")


def required(desc: str, music) -> list[str]:
    return [n for n, k in (("출처", "■ 참고한 자료"), *(("음악 크레딧", m) for m in ([music] if isinstance(music, str) else music)), ("투자 유의 문구", "매수·매도 권유가 아닙니다"), ("AI 음성 안내", "AI 음성")) if k not in desc]


def when(slot: str) -> datetime:
    """이 슬롯의 공개 시각. 확인할 시간이 모자라면 그만큼 미룬다 (너무 늦은 밤이면 다음 날 아침)."""
    now = datetime.now().astimezone()
    soon = (now + timedelta(minutes=CFG["publish"]["min_hold_minutes"])).replace(second=0, microsecond=0)
    if CFG["slots"][slot] == "now":
        return soon
    h, m = map(int, CFG["slots"][slot].split(":"))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if t < soon:
        t = soon
        if t.hour >= 23 or t.hour < 6:
            h, m = map(int, CFG["slots"]["morning"].split(":"))
            t = (t + timedelta(days=1 if t.hour >= 23 else 0)).replace(hour=h, minute=m)
    return t


def client() -> Path:
    for p in (SECRETS / "youtube_client_secret.json", FILMCRAFT / "secrets" / "youtube_client_secret.json", FILMCRAFT / "secrets" / "youtube_insights_client.json"):
        if p.exists():
            return p
    raise Stop("Google OAuth 클라이언트 파일이 없어요")


def credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not TOKEN.exists():
        return None
    c = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not c.valid:
        c.refresh(Request()); TOKEN.write_text(c.to_json()); TOKEN.chmod(0o600)
    return c


def service():
    from googleapiclient.discovery import build
    c = credentials()
    return build("youtube", "v3", credentials=c, cache_discovery=False) if c else None


def guard(yt) -> dict:
    """로그인된 채널이 이 자동화의 채널이 맞는지. 육아 채널이면 절대 올리지 않는다."""
    it = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not it:
        raise Stop("이 계정에 YouTube 채널이 없어요")
    ch = {"id": it[0]["id"], "title": it[0]["snippet"]["title"], "handle": it[0]["snippet"].get("customUrl", "")}
    lock = load(SECRETS / "channel.json", None)
    if ch["handle"].lower() in [h.lower() for h in CFG["publish"]["forbid_handles"]]:
        raise Stop(f"로그인된 채널이 '{ch['title']}'({ch['handle']}) 이에요. 새 채널로 다시 로그인해 주세요")
    if ch["id"] != CFG["channel"]["id"]:
        raise Stop(f"로그인된 채널이 {CFG['channel']['name']} 가 아니라 '{ch['title']}' 이에요. {CFG['channel']['name']} 채널을 골라 다시 로그인해 주세요")
    if lock and lock["id"] != ch["id"]:
        raise Stop(f"처음 연결한 채널({lock['title']})과 달라요: {ch['title']}")
    return ch


def login(code_url: str | None = None) -> str:
    """브라우저에서 새 채널을 골라 허용. 폰에서 할 때는 --remote 로 주소만 받고, 넘어간 주소를 다시 넣는다."""
    from google_auth_oauthlib.flow import Flow, InstalledAppFlow
    SECRETS.mkdir(exist_ok=True)
    if code_url == "start":
        f = Flow.from_client_secrets_file(str(client()), SCOPES, redirect_uri=REDIRECT)
        url, state = f.authorization_url(access_type="offline", prompt="consent select_account")
        save(PENDING, {"state": state, "verifier": f.code_verifier}); PENDING.chmod(0o600)
        return url
    if code_url:
        import os
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(code_url).query); p = load(PENDING, {})
        if not p or q.get("state", [""])[0] != p["state"]:
            raise Stop("로그인 주소가 맞지 않아요. 처음부터 다시 해 주세요")
        os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
        f = Flow.from_client_secrets_file(str(client()), SCOPES, redirect_uri=REDIRECT, code_verifier=p["verifier"])
        f.fetch_token(code=q["code"][0]); PENDING.unlink(); c = f.credentials
    else:
        c = InstalledAppFlow.from_client_secrets_file(str(client()), SCOPES).run_local_server(port=0, prompt="consent select_account")
    TOKEN.write_text(c.to_json()); TOKEN.chmod(0o600)
    try:
        ch = guard(service())
    except Stop:
        TOKEN.unlink(); raise
    save(SECRETS / "channel.json", ch)
    return f"{ch['title']} ({ch['handle']})"


def upload(video: Path, cover: Path, meta: dict, at: datetime | None) -> dict:
    """비공개로 올린다. at 이 있으면 그 시각에 자동 공개, 없으면 사람이 확인할 때까지 비공개."""
    yt = service()
    if yt is None or CFG["publish"]["mode"] != "youtube":
        return {"status": "folder"}
    guard(yt)
    from googleapiclient.http import MediaFileUpload
    st = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}  # 실제처럼 꾸민 장면이 없음 (그래픽 + 일반 TTS)
    if at:
        st["publishAt"] = at.isoformat(timespec="seconds")
    req = yt.videos().insert(part="snippet,status", media_body=MediaFileUpload(str(video), chunksize=8 << 20, resumable=True, mimetype="video/mp4"), body={
        "snippet": {"title": meta["title"][:100], "description": meta["description"], "tags": meta["tags"][:15], "categoryId": CFG["publish"]["category_id"], "defaultLanguage": "ko", "defaultAudioLanguage": "ko"}, "status": st})
    r = None
    while r is None:
        _, r = req.next_chunk(num_retries=5)
    vid = r["id"]
    try:
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(cover))).execute()
    except Exception as e:  # noqa: BLE001 - 표지는 나중에 넣어도 된다
        log(f"표지 지정 실패: {str(e)[:120]}")
    return {"status": "scheduled" if at else "held", "id": vid, "url": f"https://youtu.be/{vid}", "studio": f"https://studio.youtube.com/video/{vid}/edit"}


def shelves(ep: dict, slot: str, kind: str = "") -> list[str]:
    """이 편이 들어갈 재생목록. 주간 정리는 여러 주제를 다루므로 주간 목록에만."""
    if kind in ("weekly", "nextweek") or slot == "weekly":
        return ["weekly"]
    t = [x for x in dict.fromkeys(ep.get("topics", [])) if x in CFG["playlists"]][:2] or (["economy"] if slot == "event" else [])
    return (["deep"] if slot == "deep" else []) + t


def _pages(call, **q) -> list[dict]:
    out, tok = [], None
    while True:
        r = call(**q, maxResults=50, **({"pageToken": tok} if tok else {})).execute(); out += r.get("items", []); tok = r.get("nextPageToken")
        if not tok:
            return out


def playlists(yt=None) -> dict:
    """재생목록 {열쇠: ID}. 없으면 만든다. 사람이 만든 다른 목록은 건드리지 않는다."""
    yt = yt or service()
    if yt is None:
        raise Stop("YouTube 로그인이 없어요")
    guard(yt); f = DATA / "playlists.json"
    have = {x["id"]: x["snippet"]["title"] for x in _pages(yt.playlists().list, part="snippet", mine=True)}
    ids = {k: v for k, v in load(f, {}).items() if v in have}
    for k, (title, desc) in CFG["playlists"].items():
        if k not in ids:
            same = next((i for i, t in have.items() if t == title), None)
            ids[k] = same or yt.playlists().insert(part="snippet,status", body={"snippet": {"title": title, "description": desc, "defaultLanguage": "ko"}, "status": {"privacyStatus": "public"}}).execute()["id"]
            save(f, ids)
        elif have[ids[k]] != title:
            yt.playlists().update(part="snippet,status", body={"id": ids[k], "snippet": {"title": title, "description": desc, "defaultLanguage": "ko"}, "status": {"privacyStatus": "public"}}).execute()
    return ids


def shelve() -> None:
    """올린 영상을 재생목록에 담는다. 실패한 것은 다음 실행 때 다시 (이미 담긴 것은 건너뜀)."""
    h = load(DATA / "episodes.json", [])
    todo = [x for x in h if x.get("video", {}).get("id") and set(x.get("shelves", [])) - set(x.get("shelved", []))]
    if not todo:
        return
    yt = service(); ids = playlists(yt); inside: dict = {}
    for x in todo:
        for k in x["shelves"]:
            if k in x.get("shelved", []) or k not in ids:
                continue
            if k not in inside:
                inside[k] = {i["snippet"]["resourceId"]["videoId"] for i in _pages(yt.playlistItems().list, part="snippet", playlistId=ids[k])}
            try:
                if x["video"]["id"] not in inside[k]:
                    # 기초 시리즈는 1편부터 차례로, 나머지는 새 소식이 맨 앞에 오게
                    yt.playlistItems().insert(part="snippet", body={"snippet": {"playlistId": ids[k], **({} if k == "deep" else {"position": 0}), "resourceId": {"kind": "youtube#video", "videoId": x["video"]["id"]}}}).execute()
                x.setdefault("shelved", []).append(k)
            except Exception as e:  # noqa: BLE001 - 영상이 지워졌거나 잠깐 막힘. 다른 영상은 계속
                log(f"재생목록 담기 실패 {k}: {str(e)[:120]}")
    save(DATA / "episodes.json", h)


def reachable() -> str:
    """지금 유튜브에 올릴 수 있는 상태인가. 안 되면 이유."""
    if CFG["publish"]["mode"] != "youtube":
        return ""
    try:
        yt = service()
        if yt is None: return "유튜브 로그인이 풀렸어요"
        guard(yt); return ""
    except Exception as e:  # noqa: BLE001
        return ("유튜브 로그인이 풀렸어요: " if re.search(r"invalid_grant|RefreshError|expired|revoked", f"{type(e).__name__} {e}") else "") + str(e)[:160]


def preflight(ep: dict, src: list[dict], long: bool) -> None:
    """만들기 전에 끝에서 막힐 것을 먼저 찾는다: 제목·태그 길이, 가장 긴 경우의 설명문."""
    from . import media
    lib = media.library(); cr = [f"자료사진: {p['credit']} {p['page']} (크기 조정)" for x in ep["scenes"] for k in ("pic", "search") if (p := lib.get(x.get(k) or ""))]
    cr += [f"사진 {n}: {p['credit']} {p['page']} (크기 조정)" for n in {x.get("speaker") for x in ep["scenes"]} if n in CFG["people"] and (p := media.vetted(CFG["people"][n]))]
    toc = [(i * 60, x["chapter"]) for i, x in enumerate(ep["scenes"]) if x.get("chapter")] if long else None; music = ["Late Night Radio Long Name"] * (5 if long else 1)
    d = description(ep, src, list(dict.fromkeys(cr)), music, None, toc); bad = [f"빠진 것 {m}" for m in required(d, music)]
    if not ep["title"].strip() or len(ep["title"]) > 100: bad.append(f"제목 길이 {len(ep['title'])}자")
    if sum(len(t) + 3 for t in ep["tags"][:15]) > 500: ep["tags"] = ep["tags"][:8]
    if bad:
        raise Stop("올리기 전 점검에서 문제가 나왔어요: " + ", ".join(bad))
    log(f"올리기 전 점검: 설명문 {len(d.encode())}/4900, 제목 {len(ep['title'])}자, 이상 없음")


def uploaded(yt, title: str, since: float) -> str | None:
    """since(초) 뒤에 같은 제목으로 올라간 영상. 연결이 끊겨 실패로 보였지만 실제로는 올라간 경우 두 번 올리지 않게."""
    up = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    for i in yt.playlistItems().list(part="snippet", playlistId=up, maxResults=10).execute().get("items", []):
        if i["snippet"]["title"] == title[:100] and datetime.fromisoformat(i["snippet"]["publishedAt"].replace("Z", "+00:00")).timestamp() > since:
            return i["snippet"]["resourceId"]["videoId"]
    return None


def upload_safely(video: Path, cover: Path, meta: dict, at: datetime | None, since: float, waits=(0, 30, 90)) -> dict:
    """세 번까지 올려 보고, 다시 올리기 전에는 이미 올라갔는지부터 본다. 로그인·채널 문제는 기다려도 풀리지 않아 바로 멈춘다."""
    first = not load(video.parent / "package.json", {}).get("tries"); err = None
    for n, w in enumerate(waits):
        time.sleep(w)
        try:
            if n or not first:
                yt = service()
                if yt and (vid := uploaded(yt, meta["title"], since)):
                    log(f"이미 올라가 있음: {vid}")
                    if at: set_public_time(vid, at)
                    return {"status": "scheduled" if at else "held", "id": vid, "url": f"https://youtu.be/{vid}", "studio": f"https://studio.youtube.com/video/{vid}/edit"}
            return upload(video, cover, meta, at)
        except Stop:
            raise
        except Exception as e:  # noqa: BLE001
            err = e; log(f"업로드 다시 시도 ({n + 1}/{len(waits)}): {str(e)[:160]}")
            if re.search(r"invalid_grant|RefreshError|revoked", f"{type(e).__name__} {e}"): raise Stop("유튜브 로그인이 풀렸어요") from e
            if re.search(r"quotaExceeded|uploadLimitExceeded", str(e)): break
    raise err


def verify(h: list[dict], now: datetime) -> list[tuple[str, str, str | None]]:
    """앞으로 24시간 안에 나갈 영상이 유튜브에 제대로 예약돼 있는지: 영상이 있는지, 처리됐는지, 예약 시각, 설명문. → [(열쇠, 알릴 말, 다시 올려야 할 편 번호)]"""
    soon = [x for x in h[-10:] if x.get("video", {}).get("status") == "scheduled" and x.get("publish_at") and timedelta(0) < datetime.fromisoformat(x["publish_at"]) - now < timedelta(hours=24)]
    if not soon:
        return []
    try:
        got = {i["id"]: i for i in service().videos().list(part="status,snippet,processingDetails", id=",".join(x["video"]["id"] for x in soon)).execute()["items"]}
    except Exception as e:  # noqa: BLE001
        return [("reach", f"⚠️ 유튜브에서 예약을 확인하지 못했어요\n이유: {str(e)[:160]}\n다음: 다음 점검 때 다시 확인해요", None)]
    out = []
    for x in soon:
        i = got.get(x["video"]["id"]); at = datetime.fromisoformat(x["publish_at"]); why = ""; redo = None
        if not i: why = "유튜브에서 영상을 찾을 수 없어요 (지워졌을 수 있어요)"
        elif i["status"].get("uploadStatus") in ("failed", "rejected", "deleted"): why = f"유튜브가 영상을 받아들이지 않았어요 ({i['status'].get('failureReason') or i['status'].get('rejectionReason') or i['status']['uploadStatus']})"
        elif i.get("processingDetails", {}).get("processingStatus") in ("failed", "terminated"): why = "유튜브가 영상을 처리하지 못했어요"; redo = x["id"]
        elif i["status"]["privacyStatus"] == "private" and not i["status"].get("publishAt"): why = "예약이 풀려 있어요. 직접 멈추신 거라면 그대로 두시면 돼요"
        elif i["status"].get("publishAt") and abs((datetime.fromisoformat(i["status"]["publishAt"].replace("Z", "+00:00")) - at).total_seconds()) > 120: log(f"예약 시각이 바뀌어 있음: {x['title']}")  # 사람이 옮긴 것
        elif not required(i["snippet"].get("description", ""), []): log(f"예약 확인: {at:%H:%M} {x['title']}")
        else: why = "설명문에 출처나 안내 문구가 빠져 있어요"
        if why: out.append((x["video"]["id"], f"⚠️ 이대로면 {at:%H:%M}에 나가지 못하거나 문제가 있어요\n{x['title']}\n이유: {why}\n{x['video'].get('studio')}", redo))
    return out


def overdue() -> None:
    """공개 시각이 지났는데 공개되지 않은 영상이 있으면 한 번 알린다 (기사 모을 때마다 확인)."""
    h = load(DATA / "episodes.json", []); now = datetime.now().astimezone()
    late = [x for x in h[-10:] if x.get("video", {}).get("status") == "scheduled" and x.get("publish_at") and not x.get("seen_public") and timedelta(minutes=10) < now - datetime.fromisoformat(x["publish_at"])]
    if not late:
        return
    try:
        got = {i["id"]: i["status"]["privacyStatus"] for i in service().videos().list(part="status", id=",".join(x["video"]["id"] for x in late)).execute()["items"]}
    except Exception as e:  # noqa: BLE001 - 다음에 다시 본다
        log(f"공개 확인을 못 함: {str(e)[:120]}"); return
    for x in late:
        if got.get(x["video"]["id"]) != "public" and x["video"]["id"] in got:
            notify(f"[{CFG['channel']['name']}] ⚠️ 예약 시각이 지났는데 공개되지 않았어요\n{x['title']}\n직접 멈추신 거라면 그대로 두시면 돼요\n{x['video'].get('studio')}")
        x["seen_public"] = got.get(x["video"]["id"], "deleted")
    save(DATA / "episodes.json", h)


def set_public_time(vid: str, at: datetime | None) -> None:
    yt = service()
    if yt is None:
        raise Stop("YouTube 로그인이 없어요")
    guard(yt)
    cur = yt.videos().list(part="status", id=vid).execute()["items"][0]["status"]
    if cur["privacyStatus"] == "public":
        raise Stop("이미 공개된 영상이에요")
    keep = {k: cur[k] for k in ("embeddable", "publicStatsViewable", "license") if k in cur}  # 빼고 보내면 유튜브가 꺼 버린다
    st = {**keep, "privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": cur.get("containsSyntheticMedia", False)}
    if at:
        st["publishAt"] = at.isoformat(timespec="seconds")
    yt.videos().update(part="status", body={"id": vid, "status": st}).execute()
