"""완성된 쇼츠를 Buffer 를 거쳐 인스타그램 릴스와 틱톡에 예약한다.
규격은 developers.buffer.com (2026-12-23 확인). 열쇠는 secrets/buffer.json 에만 두고 화면·기록에 남기지 않는다."""
from __future__ import annotations

import base64, json, re, subprocess, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .core import CFG, DATA, SECRETS, SSD, Stop, ff, load, log, notify, save

KEY, SENT = SECRETS / "buffer.json", DATA / "social.json"
NAMES = {"instagram": "인스타그램", "tiktok": "틱톡"}
LIMIT = 2200                      # 두 곳 모두 영상 설명글 한도 (줄바꿈은 두 글자로 센다)
ONE_SHOT = 95_000_000             # 한 번에 보낼 수 있는 크기는 100MB


def _http(url: str, data: bytes, headers: dict, timeout=60) -> dict:
    k = load(KEY, {}).get("key")
    if not k:
        raise Stop("Buffer 열쇠가 없어요")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Authorization": f"Bearer {k}", "User-Agent": "news-digest-reader/1.0", **headers}), timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        t = e.read().decode(errors="replace")[:300]
        raise Stop({401: "Buffer 열쇠가 맞지 않아요. 새로 만들어 다시 넣어 주세요", 403: "Buffer 열쇠에 파일 올리기 권한이 없어요. 권한을 모두 켜고 새로 만들어 주세요"}.get(e.code, f"Buffer 응답 {e.code}: {t}")) from None


def gql(q: str, **v) -> dict:
    r = _http("https://api.buffer.com", json.dumps({"query": q, "variables": v}).encode(), {"Content-Type": "application/json"})
    if r.get("errors"):
        raise Stop("Buffer: " + "; ".join(str(e.get("message")) for e in r["errors"])[:300])
    return r["data"]


def channels() -> list[dict]:
    """연결된 인스타그램·틱톡 계정."""
    out = []
    for o in gql("query{account{organizations{id name}}}")["account"]["organizations"]:
        for c in gql("query($i:ChannelsInput!){channels(input:$i){id name service type isDisconnected isLocked}}", i={"organizationId": o["id"]})["channels"]:
            if c["service"] in NAMES:
                out.append({**c, "org": o["id"]})
    return out


def set_key(k: str) -> list[dict]:
    """복사해 둔 열쇠를 저장하고 바로 확인한다. 틀리면 예전 것을 되돌린다."""
    k = k.strip()
    if not re.fullmatch(r"[\w.\-~+/=]{20,400}", k):
        raise Stop("복사된 내용이 열쇠처럼 보이지 않아요. Buffer 화면에서 열쇠를 다시 복사해 주세요")
    old = load(KEY, None); save(KEY, {"key": k, "at": datetime.now().date().isoformat()}); KEY.chmod(0o600)
    try:
        return channels()
    except Exception:
        save(KEY, old) if old else KEY.unlink()
        raise


def caption(meta: dict) -> str:
    """유튜브 설명글을 줄인 것. 음악·사진 출처, 투자 유의, AI 음성 안내는 반드시 남긴다."""
    ep = meta["script"]; tags = [re.sub(r"[^\w가-힣]", "", t) for t in ep["tags"]]; tags = " ".join("#" + t for t in dict.fromkeys(tags) if t)
    desc = meta["description"]; music = re.search(r'■ 음악\n(.+)', desc)[1]
    pic = re.search(r"■ 사진·영상·데이터\n((?:- .+\n?)+)", desc); pics = [re.sub(r"\s*https?://\S+", "", x[2:]).replace(" (크기 조정)", "") for x in pic[1].splitlines() if x] if pic else []
    src = ", ".join(dict.fromkeys(x["outlet"] for x in meta["sources"]))
    title = re.sub(r"\s*#shorts", "", meta["title"], flags=re.I)
    must = [f"자료: {src}", *(["사진(크기 조정): " + "; ".join(re.sub(r"^(자료사진|사진)( [^:]+)?: ", "", p) for p in pics)] if pics else []),
            f"음악: {music} CC BY 4.0 creativecommons.org/licenses/by/4.0",
            f"자세한 출처 주소는 유튜브 {CFG['channel']['name']}(@demo_channel) 영상 설명에 있어요.", "정보 전달용이며 투자 권유가 아닙니다. 내레이션은 AI 음성입니다."]
    lines = [x.strip() for x in ep["description"].splitlines() if x.strip()]
    size = lambda t: len(t.encode("utf-16-le")) // 2 + t.count("\n")  # noqa: E731
    while True:
        t = "\n".join([title, "", *lines, "", " ".join(tags.split()[:5]), "", *must])
        if size(t) <= LIMIT:
            return t
        if not lines:
            raise Stop("인스타그램·틱톡 설명글이 너무 길어요")
        lines.pop()


def prepare(video: Path) -> Path:
    """소리는 128kbps(인스타그램 규격). 95MB 를 넘으면 화면도 조금 줄인다."""
    out = video.with_name("social.mp4"); a = ["-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart"]
    ff("-i", video, "-c:v", "copy", *a, out)
    if out.stat().st_size > ONE_SHOT:
        ff("-i", video, "-c:v", "h264_videotoolbox", "-b:v", "5M", "-maxrate", "6M", "-bufsize", "10M", "-pix_fmt", "yuv420p", *a, out)
    if out.stat().st_size > ONE_SHOT:
        raise Stop("영상 파일이 너무 커서 인스타그램·틱톡에 보내지 못했어요")
    return out


def _upload(f: Path, org: str) -> str:
    b = lambda s: base64.b64encode(s.encode()).decode()  # noqa: E731
    r = _http("https://uploads.buffer.com/uploads", f.read_bytes(), {"Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream", "Upload-Length": str(f.stat().st_size),
                                                                "Upload-Metadata": f"filename {b('short.mp4')},organizationId {b(org)}"}, timeout=600)
    i, st, wait = r["id"], r.get("status"), 5
    while st != "ready":
        if st == "failed" or wait > 60:
            raise Stop("Buffer 가 영상 파일을 처리하지 못했어요")
        time.sleep(wait); wait *= 2
        e = gql("query($i:AssetsInput!){assets(input:$i){edges{node{id status}}}}", i={"organizationId": org, "ids": [i]})["assets"]["edges"]; st = e[0]["node"]["status"] if e else "failed"
    return i


CREATE = "mutation($i:CreatePostInput!){createPost(input:$i){__typename ... on PostActionSuccess{post{id status}} ... on MutationError{message}}}"


def post_input(ch: dict, asset: str, text: str, at: datetime | None) -> dict:
    d = {"channelId": ch["id"], "text": text, "schedulingType": "automatic", "assets": [{"video": {"id": asset, "metadata": {"thumbnailOffset": 1200}}}],
         # 목소리가 AI 라서 두 곳 모두 AI 표시를 켠다
         "metadata": {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}} if ch["service"] == "instagram" else {"tiktok": {"isAiGenerated": True, "isBrandedContent": False, "isBrandOrganic": False}}}
    return {**d, **({"mode": "customScheduled", "dueAt": at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")} if at else {"mode": "shareNow"})}


def publish(ep_id: str, at: datetime | None, only=None) -> list[str]:
    """쇼츠 한 편을 연결된 곳마다 예약. 한 곳이 막혀도 다른 곳은 올린다. 이미 보낸 곳은 건너뛴다. 결과 문장을 돌려준다."""
    out = SSD / "out" / ep_id; meta = load(out / "meta.json", None)
    if not meta or not (out / "short.mp4").exists():
        raise Stop(f"쇼츠 파일이 없어요: {ep_id}")
    text, res, assets, f = caption(meta), [], {}, None
    if at and at < datetime.now().astimezone() + timedelta(minutes=2):
        at = None
    for c in channels():
        nm = NAMES[c["service"]]; led = load(SENT, [])
        if (only and c["service"] != only) or any(x["ep"] == ep_id and x["channel"] == c["id"] and x["status"] != "error" for x in led):
            continue
        try:
            if c["isDisconnected"] or c["isLocked"]:
                raise Stop("Buffer 와 연결이 끊겼어요. buffer.com 에서 다시 연결해 주세요")
            if c["service"] == "instagram" and c["type"] == "profile":
                raise Stop("개인 계정이라 자동으로 올릴 수 없어요. 인스타그램에서 프로페셔널 계정으로 바꿔 주세요")
            f = f or prepare(out / "short.mp4"); assets[c["org"]] = assets.get(c["org"]) or _upload(f, c["org"])
            r = gql(CREATE, i=post_input(c, assets[c["org"]], text, at))["createPost"]
            if r["__typename"] != "PostActionSuccess":
                raise Stop(r.get("message") or r["__typename"])
            save(SENT, load(SENT, []) + [{"ep": ep_id, "title": meta["title"], "channel": c["id"], "service": c["service"], "org": c["org"], "post": r["post"]["id"], "status": r["post"]["status"], "at": at.isoformat() if at else None}])
            res.append(f"{nm}: {f'{at:%m/%d %H:%M} 예약' if at else '지금 올리는 중'}")
        except Exception as e:  # noqa: BLE001
            res.append(f"{nm}: ❌ 못 올림 ({str(e)[:160]})"); log(res[-1])
    if f: f.unlink(missing_ok=True)
    return res


def auto(ep_id: str, at: datetime | None) -> str:
    """제작 끝에 부른다. 켜져 있고 유튜브 공개가 예약된 쇼츠만. 어떤 문제도 유튜브 쪽을 막지 않는다."""
    if not CFG.get("social", {}).get("auto") or not at or not KEY.exists():
        return ""
    try:
        return "\n".join(publish(ep_id, at))
    except Exception as e:  # noqa: BLE001
        return f"인스타그램·틱톡: ❌ 못 올림 ({str(e)[:160]})"


def cancel(ep_id: str) -> None:
    led = load(SENT, [])
    for x in led:
        if x["ep"] == ep_id and x["status"] not in ("sent", "error", "canceled"):
            r = gql("mutation($i:DeletePostInput!){deletePost(input:$i){__typename ... on MutationError{message}}}", i={"id": x["post"]})["deletePost"]
            if r.get("message"): raise Stop(r["message"])
            x["status"] = "canceled"; log(f"{NAMES[x['service']]} 예약 취소")
    save(SENT, led)


def check() -> None:
    """예약했던 글이 실제로 올라갔는지 확인하고, 실패한 것만 한 번 알린다."""
    k = load(KEY, {}); days = (datetime.now() - datetime.fromisoformat(k["at"])).days if k.get("at") else 0
    if days >= 350 and k.get("told") != str(datetime.now().date()):  # 열쇠는 길어야 1년
        save(KEY, {**k, "told": str(datetime.now().date())}); KEY.chmod(0o600)
        notify(f"[{CFG['channel']['name']}] ⏳ 인스타그램·틱톡 자동 올리기 열쇠가 곧 만료돼요 (만든 지 {days}일)\n\n할 일: https://publish.buffer.com/settings/api 에서 새 열쇠를 만들고 복사한 뒤, 맥미니에서 ~/aimoney/am social key 실행")
    led = load(SENT, []); wait = [x for x in led if x["status"] not in ("sent", "error", "canceled")]
    if not wait or not KEY.exists():
        return
    for x in wait:
        try:
            p = gql("query($i:PostInput!){post(input:$i){status externalLink error{message}}}", i={"id": x["post"]})["post"]
        except Stop as e:
            log(f"{NAMES[x['service']]} 확인 못 함: {e}"); continue
        x["status"] = p["status"]; x["url"] = p.get("externalLink")
        if p["status"] == "error":
            notify(f"[{CFG['channel']['name']}] ❌ {NAMES[x['service']]}에 올라가지 않았어요: {x['title']}\n\n이유: {(p.get('error') or {}).get('message') or '알 수 없음'}\n영향: 유튜브는 그대로예요\n할 일: https://publish.buffer.com 에서 계정 연결을 확인해 주세요")
        elif p["status"] == "sent":
            log(f"{NAMES[x['service']]} 올라감: {x.get('url')}")
    save(SENT, led)


def clipboard() -> str:
    return subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
