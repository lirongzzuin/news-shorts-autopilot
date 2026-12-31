"""공통: 설정, 외장 SSD 점검, 명령 실행, 알림."""
from __future__ import annotations

import gzip, json, os, shutil, subprocess, time, tomllib, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILMCRAFT = Path.home() / "filmcraft"  # 육아 채널 프로젝트: 파이썬 환경·API 키·알림 봇을 읽기만 한다 (수정하지 않음)
DATA, LOGS, SECRETS = ROOT / "data", ROOT / "logs", ROOT / "secrets"
UA = "Mozilla/5.0 (compatible; news-digest-reader/1.0)"
CFG = tomllib.loads((ROOT / "config" / "channel.toml").read_text(encoding="utf-8"))
ROOTS = [Path(p) for p in (CFG["storage"]["ssd"], *CFG["storage"].get("spare", []))]  # 무거운 파일을 두는 곳: 맨 앞이 주 경로(외장 하드), 뒤는 주 경로가 없을 때 쓰는 예비 경로(외장 SSD)


def root() -> Path:
    """지금 쓸 저장 경로. 자동 실행(run.sh)은 AIMONEY_SSD 로 정해 준다. 그 밖에는 연결돼 있고 음악 폴더가 있는 첫 경로, 없으면 주 경로(→ ssd_problem 이 알린다)."""
    if e := os.environ.get("AIMONEY_SSD"):
        return Path(e)
    for r in ROOTS:
        try:
            if r.parent.is_mount() and (r / "music").is_dir(): return r
        except OSError:
            pass
    return ROOTS[0]


SSD = root()  # 이름은 처음 외장 SSD 만 쓰던 때의 것. 지금은 '저장 경로'라는 뜻이다
FFMPEG = ROOT / "tools" / "ffmpeg"  # 외장 SSD 에 두면 launchd 자동 실행에서 멈춘다 (2026-12-23 확인) → 실행 파일만 내장 디스크에
BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"


class Stop(RuntimeError):
    """만들지 않고 안전하게 멈춰야 하는 이유."""


def ssd_problem() -> str | None:
    if not SSD.parent.is_mount():  # 연결이 끊겼을 때 내장 디스크에 같은 이름 폴더가 생기는 사고를 막는다
        return f"외장 디스크({SSD.parent.name})가 연결돼 있지 않아요"
    try:
        SSD.mkdir(exist_ok=True)
        t = SSD / f".w{os.getpid()}"
        t.write_text("ok"); ok = t.read_text() == "ok"; t.unlink()
    except OSError as e:
        return f"외장 디스크({SSD.parent.name})에 쓸 수 없어요 ({e})"
    if not ok:
        return "외장 디스크 읽기 검사가 맞지 않아요"
    if shutil.disk_usage(SSD).free < CFG["storage"]["min_free_gb"] * 1e9:
        return "외장 디스크 공간이 모자라요"
    return None if FFMPEG.exists() else f"ffmpeg 가 없어요: {FFMPEG}"


def need_ssd() -> None:
    if p := ssd_problem():
        raise Stop(p)


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def run(args, timeout=600, **kw) -> subprocess.CompletedProcess:
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout, **kw)
    if r.returncode:
        raise RuntimeError(f"{Path(str(args[0])).name} 실패({r.returncode}): {(r.stderr or r.stdout)[-900:]}")
    return r


def ff(*args, timeout=600):
    return run([FFMPEG, "-hide_banner", "-y", "-loglevel", "error", *args], timeout=timeout)


def get(url: str, timeout=25, tries=2, data=None, headers=None) -> bytes:
    p = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit((p.scheme, p.netloc, urllib.parse.quote(p.path, safe="/%:@,()!'*+;=~$"), urllib.parse.quote(p.query, safe="=&%+:,/|;"), ""))
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})}), timeout=timeout) as r:
                b = r.read(80_000_000)
                return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(4 * (i + 1))
    raise OSError(url)


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def routine(text: str) -> bool:
    """보내지 않고 기록만 할 알림인가 (2026-12-29 사용자: "확실하게 내가 확인해야하는 중요한 부분들만"): 잘 예약됐다는 소식, 스스로 다시 하는 일. 영상이 빠지거나(❌) 확인을 기다리거나(⏸) 주간 리포트(📊)면 언제나 보낸다."""
    if any(m in text for m in "❌⏸📊"):
        return False
    return "자동 공개 예약\n" in text or "할 일: 없어요" in text or "다음 점검 때 다시 확인해요" in text


def _record(text: str, sent: bool) -> None:
    """세 채널이 함께 쓰는 알림 기록 (텔레그램 '알림' 으로 꺼내 본다, filmcraft/babyreel/notices.py)."""
    try:
        with (FILMCRAFT / "data" / "notices.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "ch": "데모채널", "sent": sent, "text": text[:1500]}, ensure_ascii=False) + "\n")
    except OSError as e:
        log(f"알림 기록 실패: {type(e).__name__}")


def notify(text: str, photo: Path | None = None) -> None:
    """텔레그램으로 알린다 (육아 채널 봇을 보내기 전용으로 함께 쓴다). 할 일이 없는 소식은 기록만. 실패해도 제작은 계속."""
    quiet = routine(text)
    log(("알림(기록만): " if quiet else "알림: ") + text.replace("\n", " / ")[:300])
    if os.environ.get("AIMONEY_QUIET"):
        return
    _record(text, not quiet)
    if quiet:
        return
    s = load(SECRETS / "telegram.json", None) or load(FILMCRAFT / "secrets" / "telegram.json", {})
    if not s.get("token"):
        return
    for cid in s.get("allowed_chat_ids", []):
        base = f"https://api.telegram.org/bot{s['token']}/"
        try:
            if photo and photo.exists():
                b = "----aimoney"
                body = b"".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (("chat_id", cid), ("caption", text[:1000])))
                body += f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="c.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + photo.read_bytes() + f"\r\n--{b}--\r\n".encode()
                get(base + "sendPhoto", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}"}, timeout=60)
            else:
                get(base + "sendMessage", data=urllib.parse.urlencode({"chat_id": cid, "text": text[:4000], "disable_web_page_preview": "true"}).encode())
        except Exception as e:  # noqa: BLE001
            log(f"텔레그램 전송 실패: {type(e).__name__}")  # 주소에 토큰이 있어 오류 글을 그대로 남기지 않는다


def prune() -> None:
    """오래된 중간 파일·완성본을 SSD 에서 지운다 (이 프로젝트가 만든 폴더만)."""
    now = time.time()
    for sub, days in (("work", CFG["storage"]["keep_work_days"]), ("out", CFG["storage"]["keep_out_days"])):
        for d in (SSD / sub).glob("20*"):
            if d.is_dir() and now - d.stat().st_mtime > days * 86400:
                shutil.rmtree(d, ignore_errors=True)
    for f in LOGS.glob("*.log"):
        if now - f.stat().st_mtime > 30 * 86400:
            f.unlink()
