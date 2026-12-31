"""./am <명령>  (자세한 설명: README.md)"""
from __future__ import annotations

import argparse, concurrent.futures as cf, fcntl, json, os, re, shutil, subprocess, sys, time, traceback
from datetime import datetime, timedelta
from pathlib import Path

from . import collect, core, editor, learn, market, media, music as bgm, produce, publish, social
from .core import CFG, DATA, SSD, Stop, load, log, notify, save

produce.TIDY = True  # 읽기 다듬기는 이 채널에서만 (produce.TIDY)


def make(slot: str, long=False, voice=False, dry=False, spare=False) -> Path:
    core.need_ssd(); core.prune(); t0 = time.time()
    if not (voice or dry or spare): save(DATA / "missed.json", {k: v for k, v in load(DATA / "missed.json", {}).items() if k != slot})
    if not (voice or dry or spare) and (done := waiting(slot)):  # 다 만들어 놓고 올리기만 못 한 것이 있으면 처음부터 다시 만들지 않는다
        log(f"이미 완성된 영상을 올립니다: {done.name}"); return ship(done, t0)
    ep_id = datetime.now().strftime("%Y%m%d_%H%M") + ("_long" if long else "_voice" if voice else "_spare" if spare else "")
    work = SSD / "work" / ep_id; work.mkdir(parents=True)
    try:
        learn.collect()
    except Exception as e:  # noqa: BLE001
        log(f"성과 기록 건너뜀: {e}"[:120])
    clip = board = plan = None
    kind = "nextweek" if slot == "evening" and datetime.now().weekday() == 6 and not voice else slot if slot in ("weekly", "deep") else ""
    basic = editor.basics() if kind == "deep" else None
    if basic:
        kind = "basics"
    if spare:
        kind = "spare"; basic = editor.spare_topic([load(f / "package.json", {}).get("series") for f in spares()])
        if not basic: raise Stop("예비 영상으로 만들 주제가 더 없어요")
    if kind == "weekly":
        market.record()
    with cf.ThreadPoolExecutor(3) as ex:
        n, c, d = ex.submit(collect.news, 72 if voice else CFG["slot_hours"][slot]), ex.submit(collect.charts), ex.submit(collect.demand)
        items, charts, demand = n.result(), c.result(), d.result()
    if slot == "event":
        items = editor.indicator(items)
    if kind in ("weekly", "nextweek"):
        today = datetime.now().date(); plan = market.agenda(today + timedelta(days=7 - today.weekday()))
    if kind == "weekly":
        board = market.board(charts)
        log("이번 주 등락판: " + (board["text"].replace("\n", " / ") if board else "자료 부족"))
    if voice:
        clip, p, src = find_clip(work, items)
    elif kind in ("basics", "spare"):
        p, src = editor.basics_pick(basic); charts = {}
    elif kind == "weekly":
        p, src = editor.pick_week(items, board, plan)
    else:
        p, src = editor.pick(items, demand, kind or slot)
    log(f"소재: {p['topic']} ← {', '.join(x['outlet'] for x in src)}")
    with cf.ThreadPoolExecutor(5) as ex:
        texts = dict(zip([x["id"] for x in src], ex.map(lambda x: collect.article(x, 14000 if kind in ("basics", "spare") else 9000), src)))
    if kind not in ("basics", "spare"):  # 이야기의 중심 인물 사진을 미리 찾아 둔다. 실패해도 제작은 계속
        try:
            if kind == "weekly":
                media.refresh_people(editor.review_people)
            media.add_people(editor.cast(p, texts), "\n".join(texts.values()), editor.review_people)
        except Exception as e:  # noqa: BLE001
            log(f"인물 사진 준비 건너뜀: {e}"[:160])
    if slot != "event":  # 이야기에 실제로 나오는 회사·제품·장소 사진. 실패해도 제작은 계속
        try:
            p["photos"] = media.add_photos(editor.props(p, texts), editor.review_photos)
        except Exception as e:  # noqa: BLE001
            log(f"이야기 사진 준비 건너뜀: {e}"[:160])
    if sum(map(len, texts.values())) < 900:
        raise Stop("기사 본문을 충분히 읽지 못해 근거가 부족해요")
    if kind in ("basics", "spare"):  # 읽힌 자료가 서로 다른 곳 2개는 있어야 한다
        src = [x for x in src if len(texts[x["id"]]) > 1000]
        if len({x["outlet"] for x in src}) < 2:
            raise Stop("기초 편의 자료를 두 곳 이상에서 읽지 못했어요: " + basic["title"])
    for i, d, outlet, title, url in (("board", board, "언론 보도 종가 종합", "이번 주 등락 (보도된 종가로 계산: " + ", ".join(board["outlets"] if board else []) + ")", ""), ("agenda", plan, "미국 정부·연준 발표 일정", "다음 주 공식 일정", plan["url"] if plan else "")):
        if d:  # 코드가 만든 자료도 기사와 같은 방식으로 근거가 된다
            src.append({"id": i, "outlet": outlet, "tier": 1, "title": title, "url": url, "at": datetime.now().astimezone().isoformat(timespec="minutes"), "summary": ""}); texts[i] = d["text"]
    save(work / "sources.json", {"pick": p, "src": src, "texts": texts, "charts": charts, "board": board["rows"] if board else [], "kind": kind})
    trial = learn.assign(slot) if not (kind or voice or dry) else None  # 스스로 고치기: 규칙 하나를 절반의 쇼츠에만 적용해 비교
    if trial: log(f"실험 {trial['id']}: {'적용' if trial['on'] else '미적용'}")
    at = CFG["slots"][slot]; now = datetime.now()  # 공개까지 시간이 빠듯하면 다듬기를 건너뛴다
    left = (now.replace(hour=int(at[:2]), minute=int(at[3:])) - now).total_seconds() / 60 if at != "now" else 0
    ep = editor.write(p, src, texts, charts, CFG["video"]["long_seconds" if long else "short_seconds"], long, clip, kind, learn.rules(trial) if not long else (), quick=at == "now" or 0 <= left < 25)
    now = datetime.now(); left = (now.replace(hour=int(at[:2]), minute=int(at[3:])) - now).total_seconds() / 60 if at != "now" else 0
    if not long and not clip and at != "now" and not 0 <= left < 26:  # 공개까지 여유가 있을 때만 제목을 겨룬다 (음성·화면 10분 + 올리고 확인 12분)
        ep = {**editor.headline(ep, verifier(ep, load(work / "sources.json", None), long, clip)), "critic": ep.get("critic")}
    ep["trial"] = trial
    save(work / "script.json", ep)
    return build(ep_id, slot, long, clip, dry, t0)


def verifier(ep, s, long, clip):
    """화면 글자를 고친 원고를 다시 확인: 규칙 검사에서 새로 생긴 문제 + 사실 확인 + 논리 점검."""
    chars = [int(x * CFG["voice"].get("rate", 6.2)) for x in CFG["video"]["long_seconds" if long else "short_seconds"]]
    rules = lambda e: editor.check(e, s["src"], s["texts"], s["charts"], chars, long, clip, s.get("kind", ""))
    docs = "\n\n".join(f"<자료 id={x['id']} 매체={x['outlet']} 시각={x['at']}>\n{s['texts'][x['id']]}\n</자료>" for x in s["src"]) + "\n\n<자료 id=chart>\n" + "\n".join(f"{v['label']}: {v['first']} → {v['last']}" for v in (s["charts"] or {}).values()) + "\n</자료>"
    def verify(new):
        old = set(rules(ep)); return [e for e in rules(new) if e not in old] or editor.confirm(new, docs, clip)
    return verify


SERIOUS = "⛔ "  # 남은 문제가 '그대로 공개하면 안 되는 것'일 때 concern 앞에 붙는다


def inspect(ep, work, verify, again) -> str:
    """화면을 눈으로 검수하고 스스로 고친다: 엉뚱한 사진은 빼고, 잘린 글자는 줄이고, 뜻이 거꾸로 읽히는 글자는 고쳐 쓴다.
    두 번 고쳐도 남으면 그 장면을 낱말 하나로 단순하게 바꾼다(3D 그림·표도 마지막에는 걷어 낸다). 고칠 때마다 다시 검수한다.
    같은 문제가 장면 여럿에 한꺼번에 보이면 장면이 아니라 화면 틀의 문제다 → 장면을 걷어 내지 않는다(걷어 내도 안 고쳐지고 영상만 비게 된다. 2026-12-30 출처 줄 겹침).
    돌려주는 것: 끝내 남은 문제. 글자 배치 문제만 남았으면 그대로(알림에 적고 공개), 사진·뜻·그 밖의 문제가 남았으면 앞에 SERIOUS (after() 가 새로 만들지·예비 영상을 쓸지 정한다)."""
    drop, simple = set(), set(); n = len(ep["scenes"]); bad = []
    def fold(bad):  # 화면 틀의 문제(같은 글자 배치 문제가 장면 여럿에)는 한 줄로 접고, 장면별로 고칠 것만 남긴다
        hit = {i for b in bad if b["kind"] == "layout" and (i := editor.at_scene(b)) is not None}
        if len(hit) < max(4, n * .4): return bad, []
        return [b for b in bad if b["kind"] != "layout"], [{"file": "-", "kind": "layout", "what": f"장면 {len(hit)}개에 같은 글자 배치 문제: " + next(b["what"] for b in bad if b["kind"] == "layout")}]
    for turn in range(6):
        seen = editor.look(work / "shots", ep["scenes"], ep.get("cover") if not (turn and 0 in drop) else "") + produce.misfit(work)
        log(f"화면 검수: {'문제 없음' if not seen else ' / '.join(b['file'] + ' ' + b['what'] for b in seen)[:300]}")
        bad, frame = fold(seen)
        if frame: log(f"{frame[0]['what'][:120]} → 화면 틀의 문제로 보고 장면은 걷어 내지 않는다")
        if not bad or turn == 5:
            break
        wrong = {i for b in bad if b["kind"] == "wrong_photo" and (i := editor.at_scene(b)) is not None}
        gone = [i for i in wrong & drop if i < len(ep["scenes"]) and any([ep["scenes"][i].pop(k, None) for k in ("pic", "pic2")])]  # 표지를 빼자 뒤에 깔려 있던 사진이 드러났는데 그것도 엉뚱하다 → 사진 없이
        if gone: ep.pop("cover", None)
        new = wrong - drop
        cut, fixed = [], []
        if turn < 2:
            try:
                cut = editor.shorten(ep, bad); fixed = editor.reword(ep, bad, verify)
            except Exception as e:  # noqa: BLE001 - 못 고치면 아래에서 장면을 단순하게 바꾼다
                log(f"글자 고치기 실패: {e}"[:160])
        left = [b for b in bad if editor.at_scene(b) not in {*new, *cut, *fixed, *gone}]
        flat = editor.plain(ep, left) if left and (turn or not (new or cut or fixed)) else []
        if left and not flat and (turn or not (new or cut or fixed)):
            flat = editor.plain(ep, left, hard=True)  # 코드가 그리는 장면(3D 그림 등)도 못 고치면 걷어 낸다 → 비공개로 남기지 않는다
        if left and not flat and turn >= 1:  # 첫·끝 장면에 남은 문제: 사진과 표지를 걷어 낸다 (글자는 대본 그대로)
            for i in {editor.at_scene(b) for b in left} & {0, n - 1}:
                if any([ep["scenes"][i].pop(k, None) for k in ("pic", "pic2")] + ([ep.pop("cover", None)] if i == 0 else [])): gone.append(i); new.add(i)
        drop |= new | set(flat); simple |= set(flat)
        if not (new or cut or fixed or flat or gone):
            break
        log(f"고쳐서 다시 그림: 사진 뺌 {sorted(new)}, 글자 줄임 {cut}, 고쳐 씀 {fixed}, 단순하게 {flat}")
        again(drop)
    bad = bad + frame
    return (SERIOUS if any(b["kind"] != "layout" for b in bad) else "") + " / ".join(b["what"] for b in bad)[:200]


def after(concern: str, long: bool, clip, dry: bool, first: bool, stock: int) -> str:
    """검수에서 끝내 남은 문제를 어떻게 할지: go 그대로 예약 · redo 버리고 새로 만든다(실패하면 예비 영상) · hold 비공개로 올리고 사람 확인.
    사람 확인으로 남는 것은 마지막 경우뿐이다: 심각한 문제가 두 번 만들어도 남았고 대신 올릴 예비 영상도 없을 때."""
    if dry or not concern.startswith(SERIOUS): return "go"
    if first: return "redo"                      # run.sh 가 3분 뒤 한 번 더 만든다
    return "redo" if stock and not long and not clip else "hold"   # 마지막 시도: 쇼츠는 예비 영상이 대신 나간다


def build(ep_id, slot, long, clip, dry, t0) -> Path:
    work = SSD / "work" / ep_id
    ep, s = load(work / "script.json", None), load(work / "sources.json", None)
    src, charts = s["src"], s["charts"]; board = s.get("board") or []
    if not dry and (why := publish.reachable()):
        notify(f"[{CFG['channel']['name']}] ⚠️ 영상은 만들고 있지만 지금은 유튜브에 올릴 수 없어요: {NAME.get(slot, slot)}\n이유: {why}\n할 일: {'Claude 에게 유튜브 다시 로그인 이라고 말해 주세요' if '로그인' in why else '없어요. 다 만든 뒤 자동으로 다시 시도해요'}")
    publish.preflight(ep, src, long)  # 오래 걸리는 음성·화면을 만들기 전에, 끝에서 막힐 것을 먼저 찾는다
    produce.READ.clear(); produce.READ.update(editor.readings(ep))
    log("음성 만드는 중"); tl = produce.timeline(ep, work, clip, long); log(produce.flow(tl))
    err = produce.voice_check(tl); log(f"음성 {tl['duration']:.0f}초, 받아쓰기 차이 {err:.0%}")
    if err > .3:
        raise Stop(f"음성이 대본과 많이 달라요 ({err:.0%})")
    plan = bgm.plan(ep["bgm"], tl, long); produce.mix(tl, plan, work / "a.wav", calm=True, polish=produce.CFG["voice"].get("polish", False)); music = [n for _, n in plan]; log("음악: " + ", ".join(f"{t:.0f}초 {n}" for t, n in plan))
    rr = produce.render(ep, tl, work, charts, src, long, board, clip); r = rr["render"]
    sh = produce.shots(work, r)
    def again(drop):
        nonlocal rr, r, sh
        for x, y in zip(tl["scenes"], ep["scenes"]):  # 화면 글자만 새로 옮긴다 (말·시각은 그대로)
            for k in [k for k in x if k not in ("start", "end") and k not in y]: del x[k]
            x.update({k: v for k, v in y.items() if k != "say"})
            if x["type"] != "clip": x.update(produce.cues(x, [(c["t0"] - x["start"], c["html"]) for c in tl["captions"] if x["start"] <= c["t0"] < x["end"]], x["end"] - x["start"]))  # 글자가 바뀌었으니 말에 맞춘 시각도 다시
        rr = produce.render(ep, tl, work, charts, src, long, board, clip, drop); r = rr["render"]; sh = produce.shots(work, r)
    concern = inspect(ep, work, verifier(ep, s, long, clip), again)
    todo = after(concern, long, clip, dry, os.environ.get("AIMONEY_AGAIN") == "1", len(spares())) if s.get("kind") != "spare" else "go"
    if todo == "redo":
        raise Stop("화면 검수에서 스스로 고치지 못한 문제가 남아 이 영상은 쓰지 않아요: " + concern[len(SERIOUS):])
    spare = s.get("kind") == "spare"; out = SSD / ("spare" if spare else "out") / ep_id; out.mkdir(parents=True, exist_ok=True)
    name = "long" if long else "short"
    produce.finish(work, r, out / f"{name}.mp4")
    if bad := produce.qa(out / f"{name}.mp4", r):
        raise Stop("완성 영상 검수에서 문제가 나왔어요: " + ", ".join(bad))
    log("검수 통과"); shutil.copyfile(produce.thumb(ep, r, work, board) if long else sh[0], out / "cover.jpg")
    save(out / "package.json", {"id": ep_id, "slot": slot, "file": f"{name}.mp4", "dry": dry, "spare": spare, "clip": clip["title"] if clip else "", "concern": concern, "hold": todo == "hold", "credits": rr["credits"], "music": music, "chapters": produce.chapters(tl) if long else None,
                                "ep": ep, "src": src, "topic": s["pick"]["topic"], "series": s["pick"].get("series"), "kind": s.get("kind", ""), "cuts": [[x["start"], x["type"]] for x in tl["scenes"]], "seconds": tl["duration"], "minutes": (time.time() - t0) / 60, "at": time.time()})
    if spare and not dry:
        if concern: shutil.rmtree(out, ignore_errors=True); raise Stop("예비 영상에 남은 문제가 있어 쓰지 않아요: " + concern)  # 사람이 보지 않고 나갈 영상이라 깨끗한 것만
        shutil.rmtree(work, ignore_errors=True); log(f"예비 영상 준비됨: {ep['title']} (모두 {len(spares())}편)"); return out
    return ship(out, t0)


def spares() -> list[Path]:
    """미리 만들어 둔 예비 쇼츠. 새 영상을 끝내 만들지 못한 날 대신 올린다."""
    used = {x.get("title") for x in load(DATA / "episodes.json", [])}  # 이미 올라간 편은 뺀다 (저장 경로가 예비 쪽으로 넘어갔다 돌아오면 사본이 남아 있을 수 있다)
    return [f.parent for f in sorted((SSD / "spare").glob("2*/package.json")) if not (k := load(f, None) or {"dry": True})["dry"] and k.get("ep", {}).get("title") not in used]


def again(out: Path) -> bool:
    """올리지 못한 완성본을 다시 올린다. 완성본 자체에 문제가 있으면 접어 두고 False (예비 영상으로 넘어간다)."""
    log(f"못 올린 완성본을 다시 올립니다: {out.name}")
    try:
        ship(out, time.time()); return True
    except Exception as e:  # noqa: BLE001
        k = load(out / "package.json", {}); k["dry"] = True; save(out / "package.json", k); log(f"이 완성본은 쓸 수 없음: {e}"[:200]); return False


def login_check(now: datetime | None = None) -> bool:
    """기사 모을 때마다 유튜브 로그인을 본다 (2026-12-30: 낮에 풀린 로그인을 저녁 제작이 시작된 뒤에야 알렸다). 로그인 문제만, 하루 한 번 알린다. 잠깐 끊긴 것은 다음에 다시 본다."""
    why = publish.reachable()
    if "로그인" not in why:
        return True
    log(f"유튜브 로그인 확인 실패: {why}"[:200]); today = f"{now or datetime.now():%Y%m%d}"; told = load(DATA / "guard.json", {})
    if told.get("login") != today:  # guard 와 같은 칸을 써서 같은 날 두 번 알리지 않는다
        told["login"] = today; save(DATA / "guard.json", told)
        notify(f"[{CFG['channel']['name']}] ⚠️ 지금은 유튜브에 올릴 수 없어요\n이유: {why}\n영향: 다시 로그인하기 전까지 새 영상이 올라가지 않아요\n할 일: Claude 에게 유튜브 다시 로그인 이라고 말해 주세요")
    return False


def making() -> bool:
    """정규 제작이 도는 중인가. 다시 만들기 전 3분 쉬는 동안이나 육아 채널을 기다리는 동안에는 자물쇠가 풀려 있어 따로 본다 (두 편이 올라가지 않게)."""
    return subprocess.run(["/usr/bin/pgrep", "-f", rf"scripts/run\.sh ({'|'.join(STARTS)})"], capture_output=True).returncode == 0


def rescue(slot: str) -> bool:
    """새 영상을 끝내 만들지 못했다 → 예비 쇼츠를 대신 올린다. (제작 자물쇠를 쥔 채로 부른다)"""
    today = f"{datetime.now():%Y%m%d}"
    if slot not in STARTS or core.ssd_problem() or any(x["day"] == today and x["slot"] == slot for x in load(DATA / "episodes.json", [])):
        return False
    if (w := waiting(slot)) and again(w):
        return True
    if not (stock := spares()):
        return False
    new = SSD / "out" / f"{datetime.now():%Y%m%d_%H%M}_spare"; shutil.move(stock[0], new)
    k = load(new / "package.json", None); k.update(id=new.name, slot=slot, at=time.time()); save(new / "package.json", k)
    log(f"예비 영상으로 대신합니다: {k['ep']['title']}"); ship(new, time.time()); return True


def waiting(slot: str | None = None, hours=5) -> Path | None:
    """완성되어 검수까지 통과했는데 아직 올라가지 않은 오늘 영상. 오래된 뉴스는 뒤늦게 올리지 않는다."""
    for f in sorted((SSD / "out").glob(f"{datetime.now():%Y%m%d}_*/package.json"), reverse=True):
        k = load(f, None)
        if k and not k["dry"] and not k.get("shipped") and slot in (None, k["slot"]) and time.time() - k["at"] < hours * 3600:
            return f.parent
    return None


def ship(out: Path, t0: float) -> Path:
    """완성본 → 설명문 → 업로드 → 기록. 여기서 막혀도 완성본(package.json)이 남아 이 단계만 다시 할 수 있다."""
    k = load(out / "package.json", None); ep, src, slot, music, clip, concern, ep_id = (k[x] for x in ("ep", "src", "slot", "music", "clip", "concern", "id")); long = k["file"] == "long.mp4"
    desc = publish.description(ep, src, k["credits"], music, None, k["chapters"])
    if miss := publish.required(desc, music):
        raise Stop(f"설명문에 빠진 것: {miss}")
    meta = {"title": ep["title"] + ("" if long or "#" in ep["title"] else " #shorts"), "description": desc, "tags": ep["tags"], "comment": ep["comment"]}
    save(out / "meta.json", {**meta, "claims": ep["claims"], "sources": src, "script": ep})
    (out / "업로드_글.txt").write_text(f"[제목]\n{meta['title']}\n\n[설명]\n{desc}\n\n[태그]\n{', '.join(ep['tags'])}\n\n[고정 댓글]\n{ep['comment']}\n", encoding="utf-8")
    if k["dry"]:
        log(f"완성 (시험: 올리지 않음, {k['minutes']:.0f}분) {out}"); return out
    # 인물 영상이 든 편만 사람이 확인한 뒤에 공개. 화면 검수에 남은 점이 있어도 공개 예약은 한다 (2026-12-30 사용자: 비공개로 남지 않고 고쳐서 반드시 올라가게) → 알림에 남은 점을 적는다
    at = None if clip or k.get("hold") else publish.when(slot)
    try:
        v = publish.upload_safely(out / k["file"], out / "cover.jpg", meta, at, k["at"])
    except Exception as e:  # noqa: BLE001 - 완성본은 남아 있고, 점검(guard)이 다시 올린다
        k["tries"] = k.get("tries", 0) + 1; save(out / "package.json", k); log(f"업로드 실패 {k['tries']}번째: {e}"[:300])
        if k["tries"] in (1, 4):
            notify(f"[{CFG['channel']['name']}] ⏳ 영상은 완성됐는데 유튜브에 올리지 못했어요\n{meta['title']}\n이유: {str(e)[:160]}\n다음: 점검 시간마다 자동으로 다시 올려요\n할 일: {'Claude 에게 유튜브 다시 로그인 이라고 말해 주세요' if '로그인' in str(e) else '없어요' if k['tries'] == 1 else 'Claude 에게 이 알림을 보여 주세요 (네 번째 실패)'}")
        return out
    k["shipped"] = v.get("id") or v["status"]; save(out / "package.json", k)
    h = [x for x in load(DATA / "episodes.json", []) if x["id"] != ep_id]
    h.append({"id": ep_id, "day": ep_id[:8], "slot": slot, "topic": k["topic"], "title": ep["title"], "music": music, "shape": [x["type"] for x in ep["scenes"]], "cuts": k["cuts"], "seconds": k["seconds"], "hook": " ".join(ep["scenes"][0]["say"]), "critic": ep.get("critic"), "trial": ep.get("trial"), "view": ep.get("view"), "notes": learn.note_ids() if slot in learn.SLOTS and not k["kind"] else [], "publish_at": at.isoformat() if at else None, "video": v, "out": str(out), "series": k["series"], "shelves": publish.shelves(ep, slot, k["kind"])})
    save(DATA / "episodes.json", h)
    try:
        publish.shelve()
    except Exception as e:  # noqa: BLE001 - 다음 제작 때 다시 담는다
        log(f"재생목록은 다음에 다시: {str(e)[:120]}")
    also = social.auto(ep_id, at) if not long else ""
    if clip:
        save(DATA / "clips_used.json", load(DATA / "clips_used.json", []) + [clip])
    state = {"scheduled": f"{at:%m/%d %H:%M} 자동 공개 예약\n멈추기: YouTube 스튜디오 앱에서 비공개로 바꾸기\n{v.get('studio')}" + (f"\n⚠️ 화면 검수에서 끝내 못 고친 점(글자 배치): {concern}" if concern else "") if at else "", "held": f"{'이유: 두 번 만들어도 화면 검수에서 고치지 못한 문제가 남았고 대신 올릴 예비 영상이 없어요 (' + concern.removeprefix(SERIOUS) + ')' if concern else '이유: 실제 인물 영상이 들어 있어 직접 확인이 필요해요'}\n할 일: 아래 주소에서 보고 괜찮으면 공개로 바꿔 주세요\n{v.get('studio')}",
             "folder": f"파일만 준비했어요 (업로드 안 됨, YouTube 로그인 전)\n{out}"}[v["status"]]
    head = f"⏸ 아직 공개되지 않았어요: {NAME.get(slot, slot)}\n" if v["status"] == "held" else ""
    notify(f"[{CFG['channel']['name']}] {head}{meta['title']}\n{k['seconds']:.0f}초 · 제작 {k['minutes']:.0f}분 · 출처 {', '.join(dict.fromkeys(x['outlet'] for x in src))}\n{state}" + (f"\n\n{also}" if also else ""), out / "cover.jpg")
    shutil.rmtree(SSD / "work" / ep_id, ignore_errors=True)
    return out


STARTS = {"morning": ("06:55", None), "evening": ("19:40", None), "deep": ("08:00", 5), "weekly": ("15:00", 6)}  # 제작 시작 시각과 요일. scripts/install.sh 와 같아야 한다


def guard(now: datetime | None = None) -> tuple[list[str], str | None]:
    """공개 시각 앞뒤의 점검: ① 완성됐는데 못 올린 영상을 올리고 ② 오늘 나갈 영상이 정말 예약됐는지 유튜브에서 확인하고 ③ 만들기가 끊겼으면 다시 시작하고, 끝내 실패했으면 예비 영상을 올린다. 찾은 문제와 다시 만들 슬롯을 돌려준다."""
    now = now or datetime.now(); found = []; busy = False; restart = None; today = f"{now:%Y%m%d}"
    told = {k: v for k, v in load(DATA / "guard.json", {}).items() if v == today}
    def tell(key, text):
        found.append(key)
        if key not in told: told[key] = today; notify(f"[{CFG['channel']['name']}] {text}")
    with open(DATA / "make.lock", "a") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            busy = True
        busy = busy or making()
        if not busy and not core.ssd_problem() and (w := waiting()): again(w)
        if p := core.ssd_problem(): tell("ssd", f"⚠️ {p}\n영향: 연결되기 전까지 새 영상을 만들거나 올릴 수 없어요\n할 일: 외장 하드 독과 외장 SSD 의 전원·선을 확인해 주세요")
        if why := publish.reachable(): tell("login", f"⚠️ 지금은 유튜브에 올릴 수 없어요\n이유: {why}\n할 일: {'Claude 에게 유튜브 다시 로그인 이라고 말해 주세요' if '로그인' in why else '없어요. 다음 점검 때 다시 확인해요'}")
        for slot, (at, wd) in STARTS.items():
            start, t = (now.replace(hour=int(x[:2]), minute=int(x[3:]), second=0, microsecond=0) for x in (at, CFG["slots"][slot]))
            if wd not in (None, now.weekday()) or not start + timedelta(minutes=5) <= now <= t + timedelta(hours=3) or any(x["day"] == today and x["slot"] == slot for x in load(DATA / "episodes.json", [])):
                continue
            what = f"{now.month}/{now.day} {CFG['slots'][slot]} {NAME[slot]}"; ran = DATA / f"ran_{slot}"
            if busy:
                if now > t - timedelta(minutes=25): tell("late_" + slot, f"⏳ 조금 늦어지고 있어요: {what}\n이유: 아직 만드는 중이에요\n다음: 다 만들면 자동으로 올라가요\n할 일: 없어요")
            elif core.ssd_problem() or waiting(slot): found.append("wait_" + slot)  # 이유를 이미 알렸다. 다음 점검 때 다시 올린다
            elif load(DATA / "missed.json", {}).get(slot) == today or ran.exists() and ran.read_text().strip() == f"{now:%F}" or now > t + timedelta(hours=1):  # 만들어 봤지만 실패했거나, 새로 만들기엔 늦었다
                if rescue(slot): found.append("spare_" + slot)
                else: tell("none_" + slot, f"❌ 올릴 영상이 없어요: {what}\n이유: 새 영상을 만들지 못했고 예비 영상도 없어요\n할 일: Claude 에게 이 알림을 보여 주세요")
            elif not restart: restart = slot; tell("restart_" + slot, f"🔁 다시 만들기 시작했어요: {what}\n이유: 만들기가 시작되지 않았거나 중간에 끊겼어요 (맥미니가 꺼졌거나 재시동된 경우)\n다음: 공개가 조금 늦어질 수 있어요. 또 실패하면 예비 영상이 올라가요\n할 일: 없어요")
        h = load(DATA / "episodes.json", [])
        for key, text, redo in publish.verify(h, now.astimezone()):
            f = SSD / "out" / (redo or "-") / "package.json"
            if redo and not busy and (k := load(f, None)) and not k.get("redo"):  # 유튜브 쪽 처리 실패 → 한 번 다시 올린다
                k.pop("shipped", None); k["redo"] = True; save(f, k); log(f"다시 올립니다: {redo}"); again(f.parent); found.append("redo")
            else: tell(key, text)
    save(DATA / "guard.json", told); publish.overdue()
    log("점검 결과: " + (", ".join(found) or "문제 없음")); return found, restart


def find_clip(work: Path, items):
    """이용 허락된 인물 영상 → 쓸 구간 → 관련 뉴스."""
    cand = media.clips()
    for j in sorted((SSD / "licensed").glob("*.json")) if (SSD / "licensed").exists() else []:
        m = load(j, {}); f = next((x for x in (j.with_suffix(e) for e in (".mp4", ".mov", ".webm")) if x.exists()), None)  # 직접 허락받은 영상
        if f and all(m.get(k) for k in ("person", "title", "credit", "page", "permission")) and m["title"] not in load(DATA / "clips_used.json", []):
            cand.insert(0, {"en": m["person"], "desc": "", "date": "", **m, "url": str(f)})
    log(f"쓸 수 있는 인물 영상 {len(cand)}개")
    for c in cand[:4]:
        try:
            c = produce.fetch_clip(c, work); sg = editor.segment(c, c["segs"])
            if not sg["ok"]:
                log(f"건너뜀 '{c['title'][:40]}': {sg['reason'][:100]}"); save(DATA / "clips_used.json", load(DATA / "clips_used.json", []) + [c["title"]]); continue
            clip = produce.cut_clip(c, sg, work)
            words = [w.lower() for w in sg["search"] + [c["person"], c["en"]]]
            src = sorted(items, key=lambda x: -sum(w in (x["title"] + x["summary"]).lower() for w in words))
            src = [x for x in src if any(w in (x["title"] + x["summary"]).lower() for w in words)][:4]
            if len({x["outlet"] for x in src}) >= 2:
                return clip, sg, src
        except Exception as e:  # noqa: BLE001
            log(f"클립 실패 {c['title'][:40]}: {e}"[:200])
    raise Stop("지금 쓸 수 있는(이용 허락된) 인물 영상이 없어요")


def status() -> None:
    print("저장 경로:", SSD, "·", core.ssd_problem() or f"정상 (여유 {shutil.disk_usage(SSD).free / 1e9:.0f}GB)" + ("" if SSD == core.ROOTS[0] else " · ⚠️ 예비 경로로 동작 중 (주 경로 " + str(core.ROOTS[0]) + " 가 없음)"))
    ch = load(core.SECRETS / "channel.json", None)
    print("YouTube:", f"{ch['title']} {ch['handle']}" if ch and publish.TOKEN.exists() else "로그인 전 → ./am login (그 전에는 파일만 준비)")
    for w in ("1080x1920", "1920x1080"):
        print(f"3D 배경 {w}:", len(list((SSD / 'bg' / w).glob('*/.done'))), "/ 6")
    print("자료사진:", len(media.library()), "/", len(media.LIB))
    seen = load(learn.METRICS, {})
    for h in load(DATA / "episodes.json", [])[-8:]:
        print(f"  {h['id']} {h['video']['status']:<9} {(h['publish_at'] or '-')[5:16]} 조회 {seen.get(h['video'].get('id'), {}).get('now', '-')} {h['title']}")


# 못 만들었을 때 보내는 알림: 무엇이 · 왜 · 그래서 어떻게 되는지
NAME = {"morning": "아침 쇼츠", "evening": "저녁 쇼츠", "event": "미국 지표 속보 쇼츠", "deep": "토요일 롱폼 '기초부터 몰아보기'", "weekly": "일요일 롱폼 '주간 정리'"}
WHY = [("자료를 두 곳", "설명에 쓸 자료를 충분히 읽지 못했어요"), ("두 곳 이상에서", "서로 다른 언론사 두 곳 이상에서 확인되는 소식이 부족했어요 (한 곳만 보도한 내용은 쓰지 않아요)"), ("만들 만한 소재", "다룰 만한 새 소식이 없었어요"), ("재료가 모자라", "한 주를 정리할 만큼 확인된 소식이 부족했어요"),
       ("본문을 충분히", "기사 본문을 읽지 못해 사실을 확인할 수 없었어요"), ("대본이 검사를", "대본에 확인되지 않는 내용이 남아 안전하게 멈췄어요"), ("음성이 대본과", "목소리가 대본과 다르게 읽혀서 멈췄어요"), ("영상 검수에서", "완성된 영상에서 문제가 발견돼 올리지 않았어요"),
       ("Claude 가 답하지", "대본을 쓰는 Claude 가 응답하지 않았어요 (사용 한도이거나 일시적인 문제일 수 있어요)"), ("로그인", "유튜브 로그인을 다시 해야 해요"), ("다른 제작이", "다른 영상을 만드는 중이라 겹쳤어요")]


def upcoming(now: datetime) -> str:
    """지금 이후에 만들기 시작하는 가장 가까운 정규 영상 (제작 시각은 scripts/install.sh 와 같아야 한다)."""
    c = []
    for d in range(8):
        day = now + timedelta(days=d)
        for slot, (at, wd) in STARTS.items():
            t = day.replace(hour=int(at[:2]), minute=int(at[3:]), second=0, microsecond=0)
            if t > now and wd in (None, day.weekday()): c.append((t, slot))
    t, slot = min(c); return f"{t.month}/{t.day}({'월화수목금토일'[t.weekday()]}) {CFG['slots'][slot]} {NAME[slot]}"


def missed(slot: str, voice: bool, why: str, now: datetime, again=False, crash=False) -> str:
    day = f"{now.month}/{now.day}({'월화수목금토일'[now.weekday()]})"
    if voice:
        r = "저작권 걱정 없이 쓸 수 있는 인물 영상이 없었어요" if "인물 영상이 없어요" in why else next((b for a, b in WHY if a in why), "만드는 중에 문제가 생겼어요")
        return f"ℹ️ 수요일 보너스 '인물 발언 영상'은 이번 주에 쉬어요\n\n이유: {r}\n영향: 매일 올라가는 쇼츠와 주말 롱폼은 그대로예요\n할 일: 없어요"
    r = "프로그램 오류가 났어요" if crash else next((b for a, b in WHY if a in why), why[:200])
    at = CFG["slots"][slot]; what = f"{day} {'' if at == 'now' else at + ' '}{NAME[slot]}"
    todo = "Claude 에게 '유튜브 다시 로그인' 이라고 말해 주세요" if "로그인" in why else "없어요" if again else "없어요. 계속 반복되면 Claude 에게 이 알림을 보여 주세요"
    if again:
        return f"⏳ 아직 못 만들었어요: {what}\n\n이유: {r}\n다음: 3분 뒤 자동으로 한 번 더 만들어요\n할 일: {todo}"
    if not core.ssd_problem() and slot in STARTS and spares():
        return f"🔁 새 소식 대신 예비 영상이 올라가요: {what}\n\n이유: {r}\n다음: 미리 만들어 둔 영상을 곧 예약해요\n할 일: {'없어요' if '로그인' not in why else todo}"
    return f"❌ 올라가지 않아요: {what}\n\n이유: {r}\n다음 영상: {upcoming(now)}\n할 일: {todo}" + (f"\n\n자세히: {why[:250]}" if crash or r != why[:200] else "")


def main() -> None:
    a = argparse.ArgumentParser(prog="am"); s = a.add_subparsers(dest="cmd", required=True)
    m = s.add_parser("make"); m.add_argument("--slot", default="evening", choices=list(CFG["slots"])); m.add_argument("--long", action="store_true"); m.add_argument("--voice", action="store_true"); m.add_argument("--dry", action="store_true")
    m.add_argument("--spare", action="store_true"); s.add_parser("rescue").add_argument("slot", choices=list(STARTS))
    b = s.add_parser("rebuild"); b.add_argument("id"); b.add_argument("--slot", default="evening")
    l = s.add_parser("login"); l.add_argument("url", nargs="?"); l.add_argument("--remote", action="store_true")
    s.add_parser("report").add_argument("--send", action="store_true")
    for n in ("status", "selftest", "guard", "library", "collect", "playlists"): s.add_parser(n)
    s.add_parser("tell").add_argument("text")
    x = s.add_parser("social"); x.add_argument("do", choices=["key", "status", "post", "cancel", "check", "caption"]); x.add_argument("id", nargs="?"); x.add_argument("--only", choices=["instagram", "tiktok"])
    for n in ("hold", "release"): s.add_parser(n).add_argument("id")
    o = a.parse_args()
    try:
        if o.cmd in ("make", "rebuild"):
            DATA.mkdir(exist_ok=True)
            with open(DATA / "make.lock", "w") as lk:
                try:
                    fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Stop("다른 제작이 진행 중이에요")
                make(o.slot, o.long, o.voice, o.dry, o.spare) if o.cmd == "make" else build(o.id, o.slot, o.id.endswith("_long"), None, True, time.time())
        elif o.cmd == "login":
            r = publish.login("start" if o.remote else o.url)
            print(("이 주소를 열어 새 채널을 고르고 허용 → 넘어간 주소를 ./am login '<주소>' 로 넣기\n" if o.remote else "연결됨: ") + r)
        elif o.cmd == "tell":
            notify(f"[{CFG['channel']['name']}] {o.text}")
        elif o.cmd == "social":
            if o.do in ("key", "status"):
                cs = social.set_key(social.clipboard()) if o.do == "key" else social.channels()
                if o.do == "key": print("✅ Buffer 열쇠를 저장했어요")
                for k, n in social.NAMES.items():
                    c = [x for x in cs if x["service"] == k]
                    print(f"{n}: " + (", ".join(f"✅ {x['name']}" + (" (끊김, 다시 연결 필요)" if x["isDisconnected"] else " (개인 계정: 프로페셔널로 바꿔야 자동으로 올라감)" if k == "instagram" and x["type"] == "profile" else "") for x in c) or "❌ 아직 연결 안 됨"))
            elif o.do == "check": social.check()
            elif not o.id: raise Stop("편 번호가 필요해요")
            elif o.do == "caption": print(social.caption(load(SSD / "out" / o.id / "meta.json", None)))
            elif o.do == "cancel": social.cancel(o.id)
            else: print("\n".join(social.publish(o.id, None, o.only)) or "보낼 곳이 없어요 (이미 보냈거나 연결된 계정이 없음)")
        elif o.cmd == "library":
            media.build_people(editor.review_people); media.build_library(editor.review_photos)
        elif o.cmd == "playlists":
            for k, i in publish.playlists().items(): print(f"{CFG['playlists'][k][0]}  https://www.youtube.com/playlist?list={i}")
            publish.shelve()
        elif o.cmd == "collect":
            market.record(); social.check(); login_check(); learn.collect(); publish.overdue()
            if learn.due(datetime.now()): learn.weekly()
        elif o.cmd == "guard":
            if (slot := guard()[1]): sys.exit(subprocess.run(["/bin/zsh", "-l", str(core.ROOT / "scripts/run.sh"), slot]).returncode)
        elif o.cmd == "rescue":
            with open(DATA / "make.lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); log("예비 영상 " + ("올림" if rescue(o.slot) else "없음 또는 필요 없음"))
        elif o.cmd == "report":
            learn.collect(); print(learn.weekly(tell=o.send))  # --send: 분석·계획을 새로 만들고 적용하고 알림까지 (월요일 자동 실행과 같다)
        elif o.cmd == "status":
            status()
        elif o.cmd == "selftest":
            import unittest
            sys.exit(not unittest.main(module="tests.test_all", argv=["x"], exit=False).result.wasSuccessful())
        else:
            h = next(x for x in load(DATA / "episodes.json", []) if x["id"] == o.id)
            t = publish.when(h["slot"]) if o.cmd == "release" else None
            publish.set_public_time(h["video"]["id"], t); print("보류했어요" if not t else f"{t:%m/%d %H:%M} 공개 예약")
            hs = load(DATA / "episodes.json", [])  # 기록도 맞춘다 (점검이 예약된 영상으로 보고 공개 시각을 확인하도록)
            for x in hs:
                if x["id"] == o.id: x["video"]["status"] = "scheduled" if t else "held"; x["publish_at"] = t.isoformat() if t else None
            save(DATA / "episodes.json", hs)
    except Stop as e:
        log(f"멈춤: {e}")
        if o.cmd == "make" and not (o.dry or o.spare) and o.slot != "event":
            o.voice or save(DATA / "missed.json", {**load(DATA / "missed.json", {}), o.slot: f"{datetime.now():%Y%m%d}"})
            notify(f"[{CFG['channel']['name']}] " + missed(o.slot, o.voice, str(e), datetime.now(), again=os.environ.get("AIMONEY_AGAIN") == "1"))
        sys.exit(3)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        if o.cmd == "guard":
            notify(f"[{CFG['channel']['name']}] ⚠️ 업로드 점검이 오류로 멈췄어요\n{type(e).__name__}: {str(e)[:200]}\n할 일: Claude 에게 이 알림을 보여 주세요")
        if o.cmd == "make" and not (o.dry or o.spare):
            o.voice or save(DATA / "missed.json", {**load(DATA / "missed.json", {}), o.slot: f"{datetime.now():%Y%m%d}"})
            notify(f"[{CFG['channel']['name']}] " + missed(o.slot, o.voice, f"{type(e).__name__}: {e}", datetime.now(), again=os.environ.get("AIMONEY_AGAIN") == "1", crash=True))
        sys.exit(1)


if __name__ == "__main__":
    main()
