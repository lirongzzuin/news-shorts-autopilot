"""빠른 점검 (외부 업로드·Claude 호출 없음)."""
import copy, json, os, subprocess, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["AIMONEY_QUIET"] = "1"
from aimoney import collect, core, editor, kotext, learn, market, media, produce, publish

SRC = [{"id": "a1", "outlet": "가", "tier": 2, "title": "t", "url": "http://x/1", "at": "2026-12-23T08:00+09:00", "summary": ""}]
TXT = {"a1": "Nvidia said revenue rose to $60 billion, up 12.5% from a year earlier. Three companies joined. 매출은 1조 2천억 원이다. Shares fell 7% on Tuesday."}
SAY = "이 문장은 길이를 맞추려고 넣은 말이에요."


def script():
    sc = [dict(type="hook", say=["엔비디아 매출이 600억 달러래요."], value="600억", label="달러 매출"), dict(type="stat", say=["12.5% 늘었어요."], value="12.5%", label="증가"),
          dict(type="list", say=[SAY], label="확인", items=[dict(head="가"), dict(head="나")]), dict(type="versus", say=[SAY], items=[dict(head="가"), dict(head="나")]),
          dict(type="outro", say=[SAY], text="어떻게\n보세요?")]
    return dict(title="엔비디아 매출 왜 늘었을까?", title_lines=["엔비디아 매출", "왜 늘었을까"], theme="ai", chip="AI", background="chip", bgm="tech", scenes=sc, description="설명", tags=["AI"], comment="?",
                claims=[dict(fact="x", item_id="a1", evidence="revenue rose to $60 billion")] * 4)


class T(unittest.TestCase):
    def errs(self, s, clip=None): return editor.check(s, SRC, TXT, {}, [40, 400], False, clip)
    def test_ok(self):
        from unittest import mock  # 자료사진이 적을 때는 그림 비율을 따지지 않고, 60장이 넘으면 따진다 (실제 사진 수에 시험이 흔들리지 않게)
        with mock.patch.object(editor.media, "library", return_value={}): self.assertEqual(self.errs(script()), [])
        with mock.patch.object(editor.media, "library", return_value={str(i): {} for i in range(60)}): self.assertTrue(any("그림이 있는 장면" in e for e in self.errs(script())))
    def test_number_invented(self):
        s = script(); s["scenes"][1]["value"] = "18%"; self.assertTrue(any("18" in e for e in self.errs(s)))
    def test_number_scale(self):  # 600억을 6000억으로 잘못 옮긴 경우
        s = script(); s["scenes"][0]["say"] = ["매출이 6000억 달러래요."]; self.assertTrue(any("6000억" in e for e in self.errs(s)))
    def test_fake_evidence(self):
        s = script(); s["claims"][0] = dict(fact="x", item_id="a1", evidence="revenue doubled overnight"); self.assertTrue(any("근거" in e for e in self.errs(s)))
    def test_banned(self):
        for w in ("지금 사세요", "무조건 오릅니다", "수익 보장"):
            s = script(); s["scenes"][2]["say"] = [w]; self.assertTrue(any("금지" in e for e in self.errs(s)), w)
    def test_clip_needs_license(self):
        s = script(); s["scenes"].insert(2, dict(type="clip", say=["(원본 소리)"])); self.assertTrue(any("clip" in e for e in self.errs(s)))
    def test_copying(self):
        t = {"a1": TXT["a1"] + " 정부는 내년 상반기까지 반도체 공장 건설 지원 방안을 마련하겠다고 밝혔다."}
        s = script(); s["scenes"][2]["say"] = ["정부는 내년 상반기까지 반도체 공장 건설 지원 방안을 마련하겠다고 해요."]
        self.assertTrue(any("비슷" in e for e in editor.check(s, SRC, t, {}, [40, 400])))
    def test_nums(self):
        v = lambda t: [round(x) for x, _ in editor.nums(t)]
        self.assertEqual(v("1조 2천억 원"), [1_200_000_000_000]); self.assertEqual(v("$1.2 trillion"), [1_200_000_000_000]); self.assertEqual(v("약 3,500만 명"), [35_000_000]); self.assertEqual(v("$500M"), [500_000_000])
    def test_spoken(self):
        self.assertIn("두 배", produce.spoken("매출이 2배")); self.assertIn("에이아이", produce.spoken("AI가")); self.assertIn("육백억", produce.spoken("600억 달러")); self.assertNotRegex(produce.spoken("GPU 12.5% 3위 S&P"), r"[A-Z0-9]")
    def test_reading_numbers(self):  # 2026-12-26: '30달러'를 '서른 달러'로 읽은 사고. 단위마다 바른 읽기를 못 박아 둔다
        for a, b in {"30달러": "삼십 달러", "1달러를": "일 달러를", "90달러대를": "구십 달러대를", "$30": "삼십 달러", "157.05달러": "백오십칠 점 영 오 달러", "서른 달러": "삼십 달러", "3달 만에": "세 달 만에", "20대는": "이십 대는", "서버 3대가": "서버 세 대가", "3대 지수": "삼 대 지수",
                     "5대 은행": "오 대 은행", "331 대 276": "삼백삼십일 대 이백칠십육", "5곳": "다섯 곳", "2건에": "두 건에", "6개국": "육 개국", "3개사": "삼 개사", "3개월": "삼 개월", "52시간제": "오십이 시간제", "24시간": "이십사 시간", "4시에는": "네 시에는", "70명": "칠십 명", "3명이": "세 명이",
                     "2배": "두 배", "40배나": "사십 배나", "3~5%": "삼에서 오 퍼센트", "3~5개": "세 개에서 다섯 개", "-2.2%": "마이너스 이 점 이 퍼센트", "1만 명": "만 명", "11만 원": "십일만 원", "1만3000달러": "만삼천 달러", "3D 칩": "쓰리디 칩", "1.5GW": "일 점 오 기가와트", "5.6 출시와": "오 점 육 출시와", "6·25 전쟁": "육이오 전쟁", "10·15 대책": "십일오 대책", "3·4분기": "삼사분기", "찬성 0, 반대 3": "찬성 영, 반대 삼", "1,182,000원": "백십팔만이천 원", "3분기": "삼 분기", "1주당": "한 주당"}.items():
            self.assertEqual(produce.spoken(a), b, a)
        native = r"(열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)(한|두|세|네|다섯|여섯|일곱|여덜|여덟|아홉)?\s?"
        for u in ("달러", "원", "유로", "위안", "엔", "퍼센트", "포인트", "%", "억 원", "조원", "만 달러", "년", "월", "일", "분", "초", "위", "층", "개월", "개국", "분기", "도", "톤", "배럴"):  # 돈·비율·날짜는 어떤 수·조사가 와도 고유어로 읽지 않는다
            for n in range(1, 100):
                for j in ("", "를", "에서", "이에요", "였는데"): self.assertNotRegex(produce.spoken(f"{n}{u}{j}"), native + r"[가-힣]", f"{n}{u}{j}")
    def test_reading_fix(self):  # 문맥 확인은 읽는 법만 바꿀 수 있고 수는 바꿀 수 없다
        from unittest import mock
        s = {"scenes": [{"type": "hook", "say": ["매장 30곳에서 30달러를 냈어요."]}]}; self.assertEqual([t for t, _ in kotext.tokens(s["scenes"][0]["say"][0])], ["30곳에서", "30달러를"])
        with mock.patch.object(editor, "ask", return_value={"wrong": [{"i": 0, "right": "서른 곳에서", "why": ""}, {"i": 1, "right": "사십 달러를", "why": ""}]}): self.assertEqual(editor.readings(s), {"30곳에서": "서른 곳에서"})
        with mock.patch.object(editor, "ask", side_effect=RuntimeError("x")): self.assertEqual(editor.readings(s), {})
        with mock.patch.dict(produce.READ, {"30곳에서": "서른 곳에서"}): self.assertEqual(produce.spoken("30곳에서 130곳에서"), "서른 곳에서 백삼십 곳에서")
    def test_description_many_photos(self):  # 2026-12-26: 사진 29장 표기가 길어 완성된 롱폼을 올리지 못한 사고
        cr = [f"자료사진: 작가 {i} / {'CC0' if i % 3 else 'CC BY 2.0'} (Wikimedia Commons) https://commons.wikimedia.org/?curid={10 ** 8 + i} (크기 조정)" for i in range(45)]
        d = publish.description({"description": "설명 " * 90}, [{**SRC[0], "title": "제목 " * 30}] * 6, cr, ["A", "B"], None, [(i * 40, "긴 목차 이름") for i in range(12)])
        self.assertLessEqual(len(d.encode()), 4900); self.assertEqual(publish.required(d, ["A", "B"]), []); self.assertTrue(all(f"작가 {i} / CC BY 2.0" in d and str(10 ** 8 + i) in d for i in range(0, 45, 3))); self.assertIn("작가 1,", d)
    def test_chunks(self):
        c = produce.chunks("엔비디아가 만든 칩은 결국 우리나라 회사의 메모리가 있어야 완성되거든요."); self.assertEqual(" ".join(c), "엔비디아가 만든 칩은 결국 우리나라 회사의 메모리가 있어야 완성되거든요."); self.assertTrue(all(len(x) <= 23 for x in c))
    def test_license(self):
        f = lambda lic, art="x", cat="": dict(license=lic, artist=art, title="t", meta={"Categories": cat})
        self.assertTrue(media.usable(f("CC BY 4.0"))); self.assertTrue(media.usable(f("Public domain", cat="PD US Government")))
        for b in (f("CC BY-SA 4.0"), f("CC BY-NC 2.0"), f("Public domain", "C-SPAN", "PD-CSPAN"), f("Public domain"), f("Fair use"), f("CC BY 3.0", "Bloomberg"), f("Public domain", "Senator X", "PD US Government")): self.assertFalse(media.usable(b), b)
    def test_rss(self):
        x = collect.parse(b'<rss><channel><item><title>A &amp; B</title><link>https://e.com/1</link><pubDate>Wed, 23 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>', "o", 2)
        self.assertEqual((x[0]["title"], x[0]["at"]), ("A & B", "2026-12-23T10:00+09:00"))
    def _led(self, fri=None):
        r = lambda c, p: {"rows": {"kospi": {"close": c, "pct": p, "outlets": ["가"]}}}
        return {**({"2026-12-18 kr": r(fri, 0)} if fri else {}), "2026-12-21 kr": r(5290.34, 2.72), "2026-12-22 kr": r(5173.41, -2.21)}
    def test_week_change(self):
        from datetime import date
        m = date(2026, 12, 21); c = market.span(self._led(), "kospi", m); self.assertAlmostEqual(c[0]["close"], 5150.25, delta=.1); self.assertEqual(len(c), 3)
        self.assertIsNotNone(market.span(self._led(5150.48), "kospi", m)); self.assertIsNone(market.span(self._led(5000.0), "kospi", m))  # 앞뒤가 안 맞으면 버린다
        x = self._led(); del x["2026-12-21 kr"]; self.assertIsNone(market.span(x, "kospi", m))  # 월요일이 비면 만들지 않는다
        x = self._led(); x["2026-12-23 kr"] = {"rows": {"samsung": {}}}; self.assertIsNone(market.span(x, "kospi", m))  # 마지막 날이 비면 만들지 않는다
    def test_close_evidence(self):
        t = {"a": "이날 코스피지수는 전장보다 116.93포인트(2.21%) 내린 5173.41로 마감했다. 나스닥은 1.08% 떨어진 2만4745.98에 마쳤다."}; e = "116.93포인트(2.21%) 내린 5173.41로"
        r = dict(asset="kospi", close=5173.41, pct=-2.21, item_id="a", evidence_close=e, evidence_pct=e); self.assertTrue(market.valid(r, t))
        self.assertTrue(market.valid({**r, "close": 24745.98, "pct": -1.08, "evidence_close": "떨어진 2만4745.98에", "evidence_pct": "1.08% 떨어진"}, t))
        for bad in ({"close": 5173.4}, {"pct": 2.21}, {"evidence_pct": "2.21% 내렸다고 한다"}): self.assertFalse(market.valid({**r, **bad}, t), bad)
        self.assertEqual(market.merge([{**r, "outlet": o, "url": "", "close": c} for o, c in (("가", 1), ("나", 2))]), {})
    def test_fed_calendar(self):
        raw = ("\ufeff" + '{"events":[{"title":"FOMC Minutes","time":"2:00 p.m.","month":"2026-12","days":"30","type":"FOMC"},{"title":"Holiday - New Year&#39;s Day","month":"2027-01","days":"1","type":"Other"}]}').encode()
        e = market.fed_events(raw); self.assertEqual([(str(x["day"]), x["time"], x["name"]) for x in e], [("2026-12-31", "04:00", "FOMC 의사록 공개"), ("2027-01-01", "", "미국 증시 휴장")])
    def test_calendar_day(self):
        d = datetime.now().date() + timedelta(days=3); h = f"{d.month}/{d.day} {'월화수목금토일'[d.weekday()]} 04:00"
        self.assertEqual(editor.calendar_day(h), d); self.assertIsNone(editor.calendar_day(h.replace("월화수목금토일"[d.weekday()], "월화수목금토일"[(d.weekday() + 1) % 7])))
    def test_description_limit(self):
        src = [{"id": str(i), "outlet": "한국경제", "title": "가" * 90, "url": "https://example.com/" + "x" * 60} for i in range(14)]
        d = publish.description({"description": "설명 " * 60}, src, ["사진 " + "나" * 60] * 6, ["A", "B"], None, [(0, "시작"), (40, "둘"), (90, "셋")])
        self.assertLessEqual(len(d.encode()), 4900); self.assertEqual(publish.required(d, ["A", "B"]), []); self.assertIn("00:40 둘", d)
    def test_basics(self):
        import tomllib
        ts = tomllib.loads((core.ROOT / "config" / "basics.toml").read_text())["topic"]; self.assertEqual(len({t["id"] for t in ts}), len(ts))
        for t in ts: self.assertGreaterEqual(len({x[0] for x in t["source"]}), 2, t["id"]); self.assertTrue(all(x[2].startswith("https://") for x in t["source"]))
        with mock.patch.object(editor, "load", return_value=[{"series": ts[0]["id"]}, {}]):
            b = editor.basics(); self.assertEqual((b["id"], b["no"], b["next"]), (ts[1]["id"], 2, ts[2]["title"]))
        with mock.patch.object(editor, "load", return_value=[{"series": t["id"]} for t in ts]): self.assertIsNone(editor.basics())
        s = script(); s["scenes"][2]["say"] = ["이번 주 소식이에요."]; self.assertTrue(any("시간이 지나면" in e for e in editor.check(s, SRC, TXT, {}, [40, 400], False, None, "basics"))); self.assertFalse([e for e in editor.check(script(), SRC, TXT, {}, [40, 400], False, None, "basics") if "그림이 있는" not in e])
    def test_shelves(self):
        f = publish.shelves
        self.assertEqual(f({"topics": ["chip"]}, "morning"), ["chip"]); self.assertEqual(f({"topics": ["ai", "economy"]}, "deep", "deep"), ["deep", "ai", "economy"])
        self.assertEqual(f({"topics": ["chip"]}, "weekly", "weekly"), ["weekly"]); self.assertEqual(f({"topics": ["economy"]}, "evening", "nextweek"), ["weekly"]); self.assertEqual(f({}, "event"), ["economy"])
        for k in editor.SCRIPT["properties"]["topics"]["items"]["enum"]: self.assertIn(k, core.CFG["playlists"])
    def test_music_cuts(self):
        from aimoney import music
        sc = [{"start": t, "chapter": "x", "bgm": m} for t, m in ((0, "epic"), (30, "calm"), (70, "tense"), (140, "tense"), (230, "tense"), (590, "calm"))]
        self.assertEqual(music.sections("tech", {"duration": 600, "scenes": sc}, True), [(0.0, "epic"), (70, "tense"), (230, "tense")]); self.assertEqual(music.sections("tech", {"duration": 90, "scenes": sc}, False), [(0.0, "tech")])
        self.assertEqual(set(music.MUSIC), set(music.MEAN)); al = [n for v in music.MUSIC.values() for n in v]; self.assertEqual(len(al), len(set(al)))
        a, b = music.MUSIC["calm"][:2]; past = [n for n in music.MUSIC["calm"] if n != a] + [a, b]; got = music.pick("calm", past=past); self.assertNotIn(got, (a, b)); self.assertIn(got, music.MUSIC["calm"])
    def test_voice_ending(self):
        import numpy as np
        from aimoney import voice
        sr = 48000; t = np.arange(sr) / sr; y = .3 * np.sin(2 * np.pi * 180 * t); y[int(.82 * sr):int(.84 * sr)] *= .1; y[int(.9 * sr):] *= np.linspace(1, 0, int(.03 * sr)).tolist() + [0] * (sr - int(.9 * sr) - int(.03 * sr)); a = np.stack([y, y], 1)
        o = voice.finish(a, sr, "그렇습니다."); self.assertTrue(.03 < (len(o) - len(a)) / sr < .12); self.assertLess(np.abs(np.diff(o[:, 0])).max(), np.abs(np.diff(y)).max() * 1.6)
        self.assertEqual(len(voice.finish(a, sr, "그래요.")), len(a)); self.assertEqual(len(voice.finish(a, sr, "정말일까?")), len(a))
    def test_shortlist_keeps_early_days(self):
        it = [{"title": "반도체", "tier": 2, "at": f"2026-12-{d}T09:00"} for d in (21, 22, 23) for _ in range(d * 10)]; self.assertEqual(len({x["at"] for x in editor.shortlist(it, 90)}), 3)
    def test_schedule_has_hold(self):
        for s in core.CFG["slots"]: self.assertGreaterEqual(publish.when(s) - datetime.now().astimezone(), timedelta(minutes=core.CFG["publish"]["min_hold_minutes"] - 2))
    def _yt(self, handle, cid=core.CFG["channel"]["id"]):
        y = mock.MagicMock(); y.channels().list().execute.return_value = {"items": [{"id": cid, "snippet": {"title": "t", "customUrl": handle}}]}; return y
    def test_never_baby_channel(self):
        with self.assertRaises(core.Stop): publish.guard(self._yt("@Other_channel"))
    def test_only_our_channel(self):
        with mock.patch.object(publish, "load", return_value=None):
            with self.assertRaises(core.Stop): publish.guard(self._yt("@other", "UC_other"))
            self.assertEqual(publish.guard(self._yt("@demo_channel"))["handle"], "@demo_channel")
    def test_channel_lock(self):
        with mock.patch.object(publish, "load", return_value={"id": "UC9", "title": "z"}), self.assertRaises(core.Stop): publish.guard(self._yt("@new"))
    def test_upload_private(self):
        y = self._yt("@new"); y.videos().insert.return_value.next_chunk.return_value = (None, {"id": "v"}); at = datetime.now().astimezone() + timedelta(hours=2)
        with tempfile.NamedTemporaryFile(suffix=".mp4") as f, mock.patch.object(publish, "service", return_value=y), mock.patch.object(publish, "load", return_value=None):
            f.write(b"x"); f.flush(); m = dict(title="t", description="d", tags=[])
            self.assertEqual(publish.upload(Path(f.name), Path(f.name), m, at)["status"], "scheduled")
            st = y.videos().insert.call_args.kwargs["body"]["status"]; self.assertEqual(st["privacyStatus"], "private"); self.assertIn("publishAt", st)
            self.assertEqual(publish.upload(Path(f.name), Path(f.name), m, None)["status"], "held"); self.assertNotIn("publishAt", y.videos().insert.call_args.kwargs["body"]["status"])
    def test_description(self):
        d = publish.description(script(), SRC, ["사진"], "Deep Haze"); self.assertEqual(publish.required(d, "Deep Haze"), []); self.assertTrue(publish.required("x", "Deep Haze"))
    def test_ssd_missing(self):
        with mock.patch.object(core, "SSD", Path("/Volumes/NoSuchDisk/aimoney")): self.assertIn("연결", core.ssd_problem()); self.assertFalse(Path("/Volumes/NoSuchDisk").exists())
    def test_config(self):
        c = core.CFG; self.assertRegex(c["voice"]["name"], r"^[MF][1-5]$"); self.assertTrue(all(len(f) == 3 and f[2].startswith("https://") for f in c["sources"]["feeds"])); self.assertIn("@other_channel", c["publish"]["forbid_handles"])
    def test_indicator(self):
        now = datetime.now().astimezone(); it = lambda o, t, m: dict(outlet=o, title=t, summary="US", at=(now - timedelta(minutes=m)).isoformat())
        self.assertEqual(len(editor.indicator([it("a", "US CPI rises 3.1% in November", 10), it("b", "미국 소비자물가 3.1% 상승", 12), it("c", "Apple event", 5)])), 2)
        for x in ([it("a", "US CPI rises", 10)], [it("a", "US CPI rises", 200), it("b", "미국 소비자물가 상승", 190)], []):
            with self.assertRaises(core.Stop): editor.indicator(x)
    def test_slots(self):
        self.assertEqual(set(core.CFG["slots"]) - {"weekly"}, set(editor.SLOT) - {"nextweek"}); self.assertEqual(set(core.CFG["slots"]), set(core.CFG["slot_hours"]))
    def test_social(self):
        from datetime import datetime as D, timezone as Z
        from aimoney import social
        m = {"title": "제목 #shorts", "sources": [{"outlet": "BBC"}], "script": {"tags": ["AI 칩", "반도체"], "description": "가나다\n" * 900}, "description": "■ 사진·영상·데이터\n- 자료사진: 홍 / CC BY 2.0 (Wikimedia Commons) https://x.y/z (크기 조정)\n\n■ 음악\n\"A\" Kevin MacLeod (incompetech.com)\n"}
        t = social.caption(m); self.assertLessEqual(len(t) + t.count("\n"), 2200); self.assertNotIn("#shorts", t); self.assertNotIn("https://x.y", t)
        for k in ("BBC", "홍 / CC BY 2.0", "Kevin MacLeod", "licenses/by/4.0", "투자 권유가 아닙니다", "AI 음성", "#AI칩"): self.assertIn(k, t)
        for sv in social.NAMES:
            p = social.post_input({"id": "c", "service": sv}, "a", "x", D(2026, 12, 24, 0, 0, tzinfo=Z.utc)); self.assertTrue(p["metadata"][sv]["isAiGenerated"]); self.assertEqual(p["dueAt"], "2026-12-24T00:00:00.000Z")
    def test_missed(self):
        from datetime import datetime as D
        from pathlib import Path
        g = {"__name__": "aimoney.t", "__package__": "aimoney"}; exec(Path("aimoney/__main__.py").read_text().replace("\nmain()\n", "\n"), g); m = g["missed"]; g["spares"] = lambda: []  # 실제 예비 영상 수에 시험이 흔들리지 않게
        v = m("evening", True, "지금 쓸 수 있는(이용 허락된) 인물 영상이 없어요", D(2026, 12, 23, 20, 27)); self.assertIn("보너스", v); self.assertIn("그대로", v)
        n = m("evening", False, "두 곳 이상에서 확인되는 소재를 찾지 못했어요", D(2026, 12, 25, 20, 15)); self.assertIn("12/25(금) 20:30 저녁 쇼츠", n); self.assertIn("12/26(토) 07:40 아침 쇼츠", n)
        self.assertIn("한 번 더", m("deep", False, "x", D(2026, 12, 26, 8, 30), again=True))
        for s in core.CFG["slots"]: self.assertIn(g["NAME"][s], m(s, False, "KeyError: x", D(2026, 12, 26, 8, 30), crash=True))
    def test_hype(self):
        s = script(); s["title"] = "충격! 엔비디아 매출 왜 늘었을까?"; self.assertTrue(any("놀라게만" in e for e in self.errs(s)))
    def test_trimmed(self):  # 화면 글자는 빼기만 할 수 있고 숫자·부정·예정은 남아야 한다
        t = editor.trimmed
        self.assertTrue(t("미래대응기금에 들어올 예정인 돈", "기금에 들어올 예정인 돈"))
        for a, b in (("매출 12.5% 증가", "매출 12% 증가"), ("팔지 않았다", "팔았다"), ("반도체 수출 규제", "칩 규제"), ("내년 전입 예정", "내년 전입"), ("값", "")): self.assertFalse(t(a, b), (a, b))
    def test_shorten(self):
        s = script(); s["scenes"][2]["items"][0]["head"] = "아주 긴 확인할 것"
        with mock.patch.object(editor, "ask", return_value={"scenes": [{"scene": 2, "label": "확인", "items": [{"head": "확인할 것"}, {"head": "다른 말"}]}]}):
            self.assertEqual(editor.shorten(s, [{"kind": "layout", "file": "s02.jpg", "what": "잘림"}]), [2])
            self.assertEqual([i["head"] for i in s["scenes"][2]["items"]], ["확인할 것", "나"]); self.assertEqual(editor.shorten(s, [{"kind": "other", "file": "-", "what": "검수 못 함"}]), [])
    def test_reword(self):  # 뜻이 거꾸로 읽히는 글자: 확인을 통과할 때만 바꾸고, 아니면 그대로
        bad = [{"kind": "misleading", "file": "s03.jpg", "what": "반대로 읽힘"}]; ans = {"scenes": [{"scene": 3, "items": [{"head": "가", "value": "보류 해제"}, {"head": "나"}]}]}
        def s0():
            s = script(); s["scenes"][3]["items"][0]["value"] = "서명 보류"; return s
        with mock.patch.object(editor, "ask", return_value=ans) as a:
            s = s0(); self.assertEqual(editor.reword(s, bad, lambda n: []), [3]); self.assertEqual(s["scenes"][3]["items"][0]["value"], "보류 해제"); self.assertEqual(s["scenes"][3]["say"], [SAY])
            s = s0(); self.assertEqual(editor.reword(s, bad, lambda n: ["틀림"]), []); self.assertEqual(s, s0()); self.assertEqual(a.call_count, 3)
            self.assertEqual(editor.reword(s0(), [{**bad[0], "kind": "layout"}], lambda n: []), [])
    def test_logic(self):  # 근거 구절은 코드가 자료에서 찾고, 걸린 것은 다른 심사자가 인정해야 문제다
        row = lambda q, k="fact": {"scene": 1, "claim": "c", "kind": k, "quote": q}; P = {"kind": "contradiction", "where": "2번", "a": "올랐다", "b": "내렸다", "why": "x"}; docs = TXT["a1"]
        for ledger, probs, real, want, calls in (([row("revenue rose to $60 billion"), row("", "none"), row("", "reading")], [], [], 0, 1), ([row("revenue doubled")], [], [True], 1, 2), ([row("")], [], [False], 0, 2), ([], [P], [True], 1, 2), ([row("없음")], [P], [True, False], 1, 2), ([], [P], [], 1, 2)):
            with mock.patch.object(editor, "ask", side_effect=[{"ledger": ledger, "problems": probs}, {"results": [{"i": i, "real": x, "why": ""} for i, x in enumerate(real)]}]) as a:
                self.assertEqual(len(editor.logic(script(), docs)), want); self.assertEqual(a.call_count, calls)
        with mock.patch.object(editor, "facts", return_value=["가"]), mock.patch.object(editor, "logic", return_value=["나"]): self.assertEqual(editor.confirm(script(), docs), ["가", "나"])
    def _viewed(self, mid="저는 수요가 더 큰 까닭이라고 봐요.", end="제 판단은 수요 쪽이에요."):
        s = script(); s["view"] = dict(question="매출이 왜 늘었나", a="AI 칩 수요가 늘어서", b="값을 올려서", pick="a", because=["가", "나"], against="다", unless="라", odds="clear")
        s["scenes"][2]["say"] = [mid]; s["scenes"][-1]["say"] = [end]; return s
    def test_view_rules(self):  # 내 판단: 1인칭으로 두 번 이상, 마지막에 있고, 얼버무리지 않고, 값의 방향이 아니다
        f = lambda *a: [e for e in self.errs(self._viewed(*a)) if "판단" in e or "얼버무림" in e]
        with mock.patch.object(editor.media, "library", return_value={}):
            self.assertEqual(f(), []); self.assertEqual(f("굳이 고르자면 저는 수요 쪽에 무게를 둬요.", "제가 보기엔 수요가 먼저예요."), [])
            self.assertTrue(any("1인칭 판단 문장이 1번" in e for e in f("수요가 늘었어요."))); self.assertTrue(any("마지막 두 장면" in e for e in f("저는 수요라고 봐요.", "앞으로가 궁금해요.")))
            self.assertTrue(any("얼버무림" in e for e in f("저는 수요라고 봐요.", "제 판단은 수요지만 더 지켜봐야 해요."))); self.assertTrue(any("가격 방향" in e for e in f("저는 엔비디아 주가가 더 오를 거라고 봐요.")))
            s = self._viewed(); s["view"]["a"] = "주가가 바닥을 찍어서"; self.assertTrue(any("가격 방향" in e for e in self.errs(s)))
            self.assertFalse(any("가격 방향" in e for e in f("저는 금리가 내릴 가능성이 더 크다고 봐요.")))  # 값이 아닌 것의 방향은 판단해도 된다
        for t in ("저는 세금 쪽이 더 컸다고 봐요", "제 판단은 이래요", "제가 보기엔 반도체 걱정이에요", "저라면 이 숫자부터 볼래요"): self.assertTrue(editor.MINE.search(t), t)
        for t in ("메리츠증권은 외국인 탓만은 아니라고 봐요", "그렇게 볼 수 있어요"): self.assertFalse(editor.MINE.search(t), t)
        self.assertIn("만든 사람의 판단", editor.whole(self._viewed())); self.assertNotIn("만든 사람의 판단", editor.whole(script())); self.assertIn("stance", editor.SCORES); self.assertIn("view", editor.SCRIPT["required"])
    def test_second_opinion(self):  # 자료만 본 검토자가 반대쪽을 고르면 돌려보내고, 못 물어보면 막지 않는다
        s = self._viewed(); q = len(s["view"]["question"]) % 2 == 1; mine, other = ("나", "가") if q else ("가", "나"); r = lambda pick, odds="clear", price=False: {"pick": pick, "odds": odds, "why": "까닭", "price": price}
        for ans, want in ((r(mine), 0), (r(mine, "even"), 1), (r(other), 1), (r(other, "even"), 0), (r("neither"), 1), (r(mine, price=True), 0)):
            with mock.patch.object(editor, "ask", return_value=ans) as a:
                e = editor.second(s, "자료"); self.assertEqual(len(e), want, ans); self.assertTrue(all(x.startswith(editor.SECOND_TAG) for x in e)); self.assertNotIn("저는", a.call_args[0][0])  # 대본은 보여 주지 않는다
        with mock.patch.object(editor, "ask", side_effect=core.Stop("x")): self.assertEqual(editor.second(s, "자료"), [])
        with mock.patch.object(editor, "ask") as a: self.assertEqual(editor.second(script(), "자료"), []); a.assert_not_called()
        with mock.patch.object(editor, "facts", return_value=[]), mock.patch.object(editor, "logic", return_value=[]), mock.patch.object(editor, "second", return_value=["판단 검토: x"]) as sec:
            self.assertEqual(editor.confirm(s, "자료"), []); sec.assert_not_called(); self.assertEqual(editor.confirm(s, "자료", view=True), ["판단 검토: x"])
    def test_view_never_blocks_upload(self):  # 판단 검토만 남으면 마지막 시도에서는 그 원고로 간다. 사실 문제는 끝까지 막는다
        p = {"topic": "t", "angle": "a", "question": "q", "why_now": "w"}; w = lambda: editor.write(p, SRC, TXT, {}, [6, 65], quick=True)
        with mock.patch.object(editor, "ask", return_value=self._viewed()), mock.patch.object(editor, "check", return_value=[]), mock.patch.object(editor.media, "library", return_value={}), mock.patch.object(editor.media, "models", return_value={}):
            with mock.patch.object(editor, "confirm", return_value=["판단 검토: 반대쪽"]) as c: self.assertEqual(w()["title"], script()["title"]); self.assertEqual(c.call_count, 6)
            with mock.patch.object(editor, "confirm", return_value=["판단 검토: 반대쪽", "1번: 숫자가 다름"]):
                with self.assertRaises(core.Stop): w()
            pic = "그림이 있는 장면이 9/14개뿐"; sc = {**self._viewed(), "background": "coin", "topics": ["economy"]}
            with mock.patch.object(editor, "ask", return_value=sc), mock.patch.object(editor, "check", return_value=[pic]), mock.patch.object(editor, "confirm", return_value=[]) as c:
                self.assertEqual(w()["background"], "bars"); self.assertEqual(c.call_count, 1)  # 그림 비율만 모자라면 마지막(6번째) 시도에서 넘어간다. 동전 배경은 코인 편에만
            with mock.patch.object(editor, "ask", return_value={**sc, "background": "coin", "topics": ["coin"]}), mock.patch.object(editor, "confirm", return_value=[]): self.assertEqual(w()["background"], "coin")
            with mock.patch.object(editor, "check", return_value=[pic, "숫자 '9320만' 이 자료에 없음"]), mock.patch.object(editor, "confirm", return_value=[]):
                with self.assertRaises(core.Stop): w()  # 숫자 문제는 끝까지 막는다
    def test_heat(self):  # 화제 점수: 같은 사건을 다룬 매체 수(한·영 이름을 맞춰서), 해외 커뮤니티, 급상승 검색어, AI 새 발표
        it = lambda i, o, t, tier=2, at="2026-12-29T10:00+09:00", u="": {"id": i, "outlet": o, "tier": tier, "title": t, "summary": "", "at": at, "url": u or f"https://x/{i}"}
        items = [it("a", "The Verge", "OpenAI launches GPT-6 with longer memory"), it("b", "AI타임스", "오픈AI, 기억력 늘린 GPT-6 출시"), it("c", "한국경제", "오픈AI GPT-6 공개…기억이 길어졌다"), it("d", "연합뉴스", "코스피 1% 반등, 5200선 회복"),
                 it("e", "매일경제", "오픈AI GPT-6 출시 소식", at="2026-12-26T10:00+09:00"), it("f", "OpenAI", "Introducing GPT-6", 1, u="https://openai.com/gpt-6?x=1"), it("g", "전자신문", "예금 금리 다시 오른다"), it("h", "블로터", "AI 시대의 글쓰기 수업 이야기")] + [it(f"z{i}", f"매체{i % 5}", f"회사{i} 실적{i} 소식{i} 전함{i}") for i in range(40)]
        bz = {"hn": [["GPT-6 is out", "https://openai.com/gpt-6", 900, 400], ["Tiny story", "https://x/d", 50, 1]], "trend": [["예금", "2000+", "KR", []], ["가수", "5000+", "KR", ["가수 아무개 광고 모델 발탁"]]]}
        h = collect.heat(items, bz)
        self.assertIn("매체 3곳", h["a"]["why"]); self.assertIn("AI 새 발표", h["b"]["why"]); self.assertEqual(h["d"]["why"], []); self.assertNotIn("매체 4곳", h["a"]["why"])  # 사흘 전 기사는 같은 묶음이 아니다
        self.assertIn("해외 개발자 커뮤니티 900점", h["f"]["why"]); self.assertIn("AI 새 발표", h["f"]["why"]); self.assertTrue(any("예금" in w for w in h["g"]["why"])); self.assertEqual(h["h"]["why"], []); self.assertTrue(h["h"]["ai"]); self.assertFalse(h["d"]["ai"])
        self.assertGreater(h["a"]["score"], h["g"]["score"]); self.assertGreater(h["g"]["score"], h["d"]["score"]); self.assertEqual(collect.heat([], bz), {})
        for t, want in (("AI가 바꾼 일자리", True), ("삼성 AI폰 공개", True), ("드라마 시청률 1위", False), ("부동산 에이전트 수수료", False), ("MAIN street", False)): self.assertEqual(bool(collect.AI.search(t)), want, t)
        junk = items + [it("p1", "가신문", "아무개로보틱스, AI 혁신기술 우수기업 선정…표창 수상"), it("p2", "나신문", "아무개로보틱스 AI 혁신기술 우수기업 선정 표창"), it("p3", "다신문", "이름없는랩, AI 모델 '가나다' 출시"), it("p4", "라신문", "이름없는랩 AI 모델 가나다 출시 소식"), it("p5", "마신문", "신기술 예금 술 이야기")] + [it(f"y{i}", "바신문", f"기술 이야기{i} 가{i} 나{i}") for i in range(12)]
        j = collect.heat(junk, {"hn": [], "trend": [["기술", "200+", "KR", []], ["술", "200+", "KR", []]]})
        self.assertEqual((j["p1"]["why"], j["p1"]["score"], j["p1"]["puff"]), ([], 0.0, True)); self.assertNotIn("AI 새 발표", j["p3"]["why"]); self.assertIn("매체 2곳", j["p3"]["why"]); self.assertEqual(j["y0"]["why"], []); self.assertEqual(j["p5"]["why"], [])  # 홍보 기사·이름 없는 회사의 출시·흔한 낱말 검색어는 화제가 아니다
        with tempfile.TemporaryDirectory() as t, mock.patch.object(collect, "DATA", Path(t)), mock.patch.object(collect, "get", side_effect=OSError("x")):
            self.assertEqual(collect.buzz()["hn"], []); self.assertFalse((Path(t) / "buzz.json").exists())  # 신호를 못 받아도 죽지 않고, 빈 것을 저장해 두지 않는다
    def test_ai_first(self):  # AI 를 억지로 고르지 않는다: 알맹이 없는 후보는 빼고, 제목 투표가 정하고, AI 는 2등 안·쓸모 3점일 때만 앞세운다
        ep = lambda sh, slot="evening": {"slot": slot, "shelves": sh, "video": {"id": "v"}}; src = [{"id": "a", "outlet": "가", "tier": 1, "title": "t", "summary": "", "at": "2026-12-29T10:00+09:00", "url": "u"}]
        c = lambda t, ai: {"topic": t, "angle": "", "item_ids": ["a"], "why_now": "", "question": "", "title": t, "repeat": "", "ai": ai, "gain": "g"}
        W = lambda *v: [{"use": u, "filler": f, "why": ""} for u, f in v]; cands = lambda *x: {"ok": True, "reason": "", "cands": list(x)}
        def run(cs, w, order):
            with mock.patch.object(editor, "ask", return_value=cands(*cs)) as q, mock.patch.object(editor, "worth", return_value=w), mock.patch.object(editor, "ballot", return_value=order): return editor.pick(src, [], "evening")[0], q.call_args[0][0]
        with tempfile.TemporaryDirectory() as t, mock.patch.object(editor, "DATA", Path(t)), mock.patch.object(learn, "past", return_value=""), mock.patch.object(learn, "record", return_value=[]), mock.patch.object(learn, "notes_text", return_value=""), mock.patch.object(collect, "heat", return_value={"a": {"score": 3, "why": ["매체 3곳"], "ai": True}}):
            core.save(Path(t) / "episodes.json", [ep(["ai"]), ep(["chip"]), ep(["ai"], "deep"), ep(["economy"]), ep(["ai", "chip"]), ep(["coin"])])
            self.assertTrue(editor.ai_turn("evening")); self.assertFalse(editor.ai_turn("deep")); self.assertFalse(editor.ai_turn("event"))
            three = [c("환율", False), c("새 모델", True), c("금리", False)]
            p, q = run(three, W((2, False), (3, False), (2, False)), [0, 1, 2]); self.assertEqual((p["title"], p["ai"], p["use"]), ("새 모델", True, 3)); self.assertIn("🔥매체 3곳", q); self.assertIn("AI 라는 이유만으로는 고르지 않는다", q); self.assertIn("최근 쇼츠에는 AI 편이 적었다", q)  # 2등 + 쓸모 3점 → 앞세움
            self.assertEqual(run(three, W((2, False), (2, False), (2, False)), [0, 1, 2])[0]["title"], "환율")  # AI 차례여도 쓸모가 보통이면 투표 1등
            self.assertEqual(run(three, W((3, False), (3, False), (2, False)), [0, 2, 1])[0]["title"], "환율")  # AI 가 3등이면 그대로
            self.assertEqual(run(three, W((3, False), (3, True), (2, False)), [0, 1])[0]["title"], "환율")  # 알맹이 없는 AI 소식은 투표에도 못 나간다 (남은 것은 환율·금리)
            self.assertEqual(run(three, W((1, False), (3, True), (2, False)), [0])[0]["title"], "금리")  # 쓸모 2점 이상만 겨룬다
            self.assertEqual(run([c("새 모델", True), c("금리", False)], W((0, True), (0, True)), [1, 0])[0]["title"], "금리")  # 모두 알맹이가 없어도 영상은 빠지지 않는다
            self.assertEqual(run([c("환율", False), c("금리", False)], W((2, False), (2, False)), [1, 0])[0]["title"], "금리")
            core.save(Path(t) / "episodes.json", [ep(["ai"])] * 5); self.assertFalse(editor.ai_turn("evening"))
            p, q = run([c("환율", False), c("새 모델", True)], W((2, False), (3, False)), [0, 1]); self.assertEqual(p["title"], "환율"); self.assertNotIn("최근 쇼츠에는 AI 편이 적었다", q)  # AI 가 이미 많으면 앞세우지 않는다
            with mock.patch.object(collect, "heat", side_effect=RuntimeError("x")), mock.patch.object(editor, "ask", side_effect=[cands(c("환율", False)), RuntimeError("y")]): self.assertEqual(editor.pick(src, [], "evening")[0]["title"], "환율")  # 화제 신호·쓸모 검토가 죽어도 고른다
        with mock.patch.object(editor, "ask", return_value={"rows": [{"n": 1, "use": 0, "filler": True, "why": "홍보"}, {"n": 9, "use": 3, "filler": False, "why": ""}]}):
            self.assertEqual([(v["use"], v["filler"]) for v in editor.worth([(c("가", False), src), (c("나", True), src)])], [(2, False), (0, True)])  # 빠진 후보는 통과로
    def test_plain(self):  # 첫·끝 장면은 그대로, 나머지는 말을 남기고 낱말 하나로
        s = script(); s["scenes"][3]["hl"] = ["길이"]; b = [{"kind": "other", "file": f"s0{i}.jpg", "what": "x"} for i in (0, 3, 4)] + [{"kind": "other", "file": "-", "what": "검수 못 함"}]
        self.assertEqual(editor.plain(s, b), [3]); self.assertEqual((s["scenes"][3]["type"], s["scenes"][3]["label"], s["scenes"][3]["say"]), ("image", "길이", [SAY])); self.assertNotIn("items", s["scenes"][3])
        s = script(); s["scenes"][3]["type"] = "model"; self.assertEqual((editor.plain(s, b), s["scenes"][3]["type"]), ([], "model")); self.assertEqual((editor.plain(s, b, hard=True), s["scenes"][3]["type"]), ([3], "image"))  # 3D 그림은 마지막에만 걷어 낸다
        s = script(); s["scenes"][3]["type"] = "clip"; self.assertEqual(editor.plain(s, b, hard=True), [])  # 인물 영상은 그대로
    def test_inspect(self):  # 고치면 통과, 못 고치면 단순하게, 끝까지 남으면 사람 확인
        g = {"__name__": "aimoney.t", "__package__": "aimoney"}; exec(Path("aimoney/__main__.py").read_text().replace("\nmain()\n", "\n"), g)
        x = [{"kind": "misleading", "file": "s03.jpg", "what": "반대"}]; first = [{**x[0], "file": "s00.jpg"}]
        for looks, fixed, want, redraw in (([[]], [], "", 0), ([x, []], [3], "", 1), ([x, []], [], "", 1), ([x, x, []], [3], "", 2), ([first], [], "⛔ 반대", 0)):
            s = script(); n = []
            with mock.patch.object(editor, "look", side_effect=looks), mock.patch.object(editor, "reword", return_value=fixed), mock.patch.object(editor, "shorten", return_value=[]):
                self.assertEqual(g["inspect"](s, Path("."), None, lambda d: n.append(set(d))), want, looks)
            self.assertEqual(len(n), redraw)
        s = script(); s["scenes"][3]["type"] = "model"; n = []; o = [{"kind": "other", "file": "s03.jpg", "what": "이름표 겹침"}]  # 2026-12-30: 3D 그림의 이름표가 겹쳐 비공개로 남았던 경우 → 걷어 내고 통과
        with mock.patch.object(editor, "look", side_effect=[o, o, []]), mock.patch.object(editor, "reword", return_value=[]), mock.patch.object(editor, "shorten", return_value=[]):
            self.assertEqual((g["inspect"](s, Path("."), None, lambda d: n.append(set(d))), s["scenes"][3]["type"]), ("", "image"))
        w = [{"kind": "wrong_photo", "file": "s00.jpg", "what": "엉뚱"}]; s = script(); s["scenes"][0].update(pic="가", pic2="나"); s["cover"] = "다"; n = []  # 표지를 뺀 뒤 드러난 사진도 엉뚱하면 사진 없이 간다
        with mock.patch.object(editor, "look", side_effect=[w, w, []]), mock.patch.object(editor, "reword", return_value=[]), mock.patch.object(editor, "shorten", return_value=[]):
            self.assertEqual(g["inspect"](s, Path("."), None, lambda d: n.append(set(d))), ""); self.assertEqual((len(n), "pic" in s["scenes"][0], "pic2" in s["scenes"][0], "cover" in s), (2, False, False, False))
        lay = [{"kind": "layout", "file": f"s0{i}.jpg", "what": "출처 줄 겹침"} for i in range(4)]; s = script(); keep = json.dumps(s, ensure_ascii=False); n = []  # 2026-12-30: 같은 겹침이 장면 여럿에 → 화면 틀의 문제. 장면을 걷어 내지 않고, 심각한 문제로 치지 않는다
        with mock.patch.object(editor, "look", side_effect=[lay]), mock.patch.object(editor, "reword", return_value=[]), mock.patch.object(editor, "shorten", return_value=[]):
            c = g["inspect"](s, Path("."), None, lambda d: n.append(set(d))); self.assertTrue(c.startswith("장면 4개에 같은 글자 배치 문제")); self.assertEqual((n, json.dumps(s, ensure_ascii=False)), ([], keep))
        s = script(); n = []  # 틀의 문제와 장면 하나의 문제가 함께 → 그 장면만 고친다
        with mock.patch.object(editor, "look", side_effect=[lay + x, lay]), mock.patch.object(editor, "reword", return_value=[3]), mock.patch.object(editor, "shorten", return_value=[]):
            self.assertFalse(g["inspect"](s, Path("."), None, lambda d: n.append(set(d))).startswith("⛔")); self.assertEqual(len(n), 1)
        A = g["after"]; S = g["SERIOUS"]  # 남은 문제를 어떻게 할지: 글자 배치만이면 그대로, 심각하면 새로 만들고, 마지막에는 예비 영상, 그것도 없으면 그때만 사람 확인
        self.assertEqual([A("", False, None, False, True, 2), A("겹침", False, None, False, False, 0), A(S + "반대", False, None, True, True, 0)], ["go", "go", "go"])
        self.assertEqual([A(S + "반대", False, None, False, True, 0), A(S + "반대", False, None, False, False, 2), A(S + "반대", False, None, False, False, 0), A(S + "반대", True, None, False, True, 2), A(S + "반대", True, None, False, False, 2), A(S + "반대", False, {"title": "c"}, False, False, 2)], ["redo", "redo", "hold", "redo", "hold", "hold"])
        self.assertEqual(produce.source_line(["The Decoder", "AI타임스", "CNBC", "Engadget", "지디넷코리아"], " (2026.12.30)", False), "The Decoder · AI타임스 · CNBC 외 2곳 (2026.12.30)"); self.assertEqual(produce.source_line(["연합뉴스", "한국경제"], " (2026.12.30)", False), "연합뉴스 · 한국경제 (2026.12.30)"); self.assertEqual(produce.source_line(["연합뉴스"], "", True), "연합뉴스")
    def test_storage_roots(self):  # 저장 경로: 주 경로(외장 하드)가 있으면 그것, 없으면 예비 경로(외장 SSD). run.sh 와 설정이 같아야 한다
        import re as _re; sh = Path("scripts/run.sh").read_text(); self.assertEqual(_re.search(r"ROOTS=\(([^)]*)\)", sh)[1].split(), [str(r) for r in core.ROOTS]); self.assertEqual(len(core.ROOTS), 2); self.assertIn("export AIMONEY_SSD=$SSD", sh)
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t) / "a" / "x", Path(t) / "b" / "x"; (b / "music").mkdir(parents=True); a.mkdir(parents=True)
            with mock.patch.object(core, "ROOTS", [a, b]), mock.patch.object(Path, "is_mount", return_value=True), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("AIMONEY_SSD", None); self.assertEqual(core.root(), b)  # 주 경로에 음악 폴더가 없다(하드가 비었거나 다른 디스크) → 예비 경로
                (a / "music").mkdir(); self.assertEqual(core.root(), a)
                with mock.patch.dict(os.environ, {"AIMONEY_SSD": "/x/y"}): self.assertEqual(core.root(), Path("/x/y"))  # 자동 실행이 정해 준 경로가 먼저
            with mock.patch.object(core, "ROOTS", [a, b]), mock.patch.object(Path, "is_mount", return_value=False): os.environ.pop("AIMONEY_SSD", None); self.assertEqual(core.root(), a)  # 둘 다 없으면 주 경로 (→ ssd_problem 이 알린다)
            g = {"__name__": "aimoney.t", "__package__": "aimoney"}; exec(Path("aimoney/__main__.py").read_text().replace("\nmain()\n", "\n"), g); g["SSD"], g["DATA"] = Path(t), Path(t)
            for n, title in (("20260101_1330_spare", "가"), ("20260102_1330_spare", "나")): (Path(t) / "spare" / n).mkdir(parents=True); core.save(Path(t) / "spare" / n / "package.json", {"dry": False, "ep": {"title": title}})
            core.save(Path(t) / "episodes.json", [{"title": "가"}]); self.assertEqual([p.name for p in g["spares"]()], ["20260102_1330_spare"])  # 이미 올라간 예비 영상은 다시 쓰지 않는다
    def test_public_time_keeps_settings(self):  # 공개 시각만 바꿀 때 외부 재생·통계 표시가 꺼지지 않아야 한다
        yt = mock.MagicMock(); yt.videos().list().execute.return_value = {"items": [{"status": {"privacyStatus": "private", "embeddable": True, "publicStatsViewable": True, "license": "youtube"}}]}
        with mock.patch.object(publish, "service", return_value=yt), mock.patch.object(publish, "guard"): publish.set_public_time("a", None)
        st = yt.videos().update.call_args.kwargs["body"]["status"]; self.assertTrue(st["embeddable"] and st["publicStatsViewable"]); self.assertEqual(st["privacyStatus"], "private")
    def _guard(self, clock, eps=(), packs=(), spares=(), missed=(), ran=(), upload=None, busy=False, seen=None, desc=None):
        """가짜 폴더·가짜 유튜브에서 점검을 한 번 돌린다 → (찾은 것, 다시 만들 슬롯, 알림들, 올린 것들, 편 기록)."""
        now = datetime.now().replace(hour=int(clock[:2]), minute=int(clock[3:]), second=0, microsecond=0); now -= timedelta(days=(now.weekday() - 2) % 7 or 7); day = f"{now:%Y%m%d}"  # 수요일: 쇼츠만 있는 날
        g = {"__name__": "aimoney.t", "__package__": "aimoney"}; exec(Path("aimoney/__main__.py").read_text(), g); sent, ups = [], []
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); g["SSD"], g["DATA"] = d, d / "data"; (d / "data").mkdir()
            class Clock(datetime):
                @classmethod
                def now(cls, tz=None): return now.astimezone(tz) if tz else now
            g["datetime"] = Clock
            def pack(f, slot):
                f.mkdir(parents=True); core.save(f / "package.json", {"id": f.name, "slot": slot, "file": "short.mp4", "dry": False, "clip": "", "concern": "", "credits": [], "music": ["A"], "chapters": None, "ep": {**script(), "title": f.name}, "src": SRC, "topic": "t", "series": None, "kind": "", "cuts": [], "seconds": 60, "minutes": 1, "at": g["time"].time()})
            for i, slot in enumerate(packs): pack(d / "out" / f"{day}_06{i}5", slot)
            for i in range(len(spares)): pack(d / "spare" / f"2026010{i + 1}_1330_spare", "evening")
            core.save(d / "data/episodes.json", [{"id": f"{day}_x", "day": day, "slot": x, "title": "t", "video": {"id": "v", "status": "scheduled"}, "publish_at": (now.astimezone() + timedelta(minutes=9)).isoformat()} for x in eps]); core.save(d / "data/missed.json", {x: day for x in missed})
            for x in ran: (d / "data" / f"ran_{x}").write_text(f"{now:%F}")
            yt = mock.MagicMock(); yt.videos().list().execute.return_value = {"items": seen or []}
            def up(f, *a):
                ups.append(f.parent.name)
                if upload: raise upload
                return {"status": "scheduled", "id": "n", "url": "", "studio": ""}
            g["notify"] = lambda t, *a: sent.append(t); g["making"] = lambda: busy
            with mock.patch.object(core, "ssd_problem", return_value=None), mock.patch.object(publish, "service", return_value=yt), mock.patch.object(publish, "reachable", return_value=""), mock.patch.object(publish, "when", return_value=now.astimezone() + timedelta(days=2)), mock.patch.object(publish, "upload_safely", side_effect=up), mock.patch.object(publish, "shelve"), mock.patch.object(publish, "overdue"), mock.patch.object(g["social"], "auto", return_value=""), (mock.patch.object(publish, "description", side_effect=desc) if desc else mock.patch.object(publish, "log")):
                found, restart = g["guard"](now); g["guard"](now)  # 두 번 돌려도 같은 알림은 한 번
            return found, restart, sent, ups, [x for x in core.load(d / "data/episodes.json", []) if x["id"] != f"{day}_x"]
    def test_guard(self):  # 못 올라갈 뻔한 상황마다 스스로 이어 가는지
        ok = {"id": "v", "status": {"privacyStatus": "private", "uploadStatus": "processed"}, "snippet": {"description": publish.description(script(), SRC, [], "A")}, "processingDetails": {"processingStatus": "succeeded"}}
        good = [{**ok, "status": {**ok["status"], "publishAt": (datetime.now().replace(hour=7, minute=9, second=0, microsecond=0) - timedelta(days=(datetime.now().weekday() - 2) % 7)).astimezone().isoformat()}}]
        self.assertEqual(self._guard("07:00", ["morning"], seen=good)[:4], ([], None, [], []))  # 정상: 조용히
        f, r, n, u, e = self._guard("07:00", packs=["morning"]); self.assertEqual((r, len(u), e[0]["slot"]), (None, 1, "morning"))  # 완성됐는데 못 올린 것 → 올린다 (한 번만)
        f, r, n, u, e = self._guard("07:00", packs=["morning"], upload=RuntimeError("끊김")); self.assertEqual((f, r, e, len(n)), (["wait_morning"], None, [], 1))  # 계속 실패 → 남겨 두고 한 번만 알림
        f, r, n, u, e = self._guard("07:00"); self.assertEqual((f, r, len(n)), (["restart_morning"], "morning", 1))  # 꺼져 있었음 → 다시 만든다
        f, r, n, u, e = self._guard("07:00", missed=["morning"], spares=[1, 2]); self.assertEqual((f, len(u), e[0]["slot"], e[0]["day"] in u[0]), (["spare_morning"], 1, "morning", True))  # 끝내 실패 → 예비 영상 한 편만
        self.assertEqual(self._guard("07:25", ran=["morning"], spares=[1])[0], ["spare_morning"]); self.assertEqual(self._guard("08:30", spares=[1])[0], ["spare_morning"])  # 만들다 끊김 · 새로 만들기엔 늦음
        f, r, n, u, e = self._guard("07:00", missed=["morning"]); self.assertEqual((f, u), (["none_morning"], [])); self.assertIn("예비 영상도 없어요", n[0])
        self.assertEqual(self._guard("07:00", busy=True, spares=[1], missed=["morning"])[0:4:3], (["late_morning"], []))  # 만드는 중에는 끼어들지 않는다
        self.assertEqual(self._guard("12:00", spares=[1])[0], [])
        for bad in ([], [{**ok, "status": {"privacyStatus": "private", "uploadStatus": "rejected", "rejectionReason": "duplicate"}}], [ok]): self.assertEqual((lambda x: (x[0], len(x[2])))(self._guard("07:00", ["morning"], seen=bad)), (["v"], 1), bad)  # 지워짐 · 거절 · 예약 풀림
        real = publish.description; n = iter([1, 0, 0, 0])
        def desc(*a, **k):
            if next(n): raise core.Stop("설명문이 너무 길어요")
            return real(*a, **k)
        f, r, sent, u, e = self._guard("07:25", packs=["morning"], ran=["morning"], spares=[1], desc=desc); self.assertEqual((f, len(e)), (["spare_morning"], 1)); self.assertIn("spare", u[0])  # 완성본이 못 쓰는 것이면 예비 영상으로
    def test_upload_retry(self):  # 끊기면 다시, 이미 올라갔으면 두 번 올리지 않고, 로그인 문제는 바로 멈춘다
        a = (Path("/x/v.mp4"), Path("c"), {"title": "t"}, None, 0, (0, 0, 0)); done = {"status": "held", "id": "1"}
        with mock.patch.object(publish, "service"), mock.patch.object(publish, "uploaded", side_effect=[None, "vid"]) as seen, mock.patch.object(publish, "upload", side_effect=[OSError("a"), done]): self.assertEqual(publish.upload_safely(*a), done)
        with mock.patch.object(publish, "service"), mock.patch.object(publish, "uploaded", return_value="vid"), mock.patch.object(publish, "upload", side_effect=OSError("a")) as u: self.assertEqual(publish.upload_safely(*a)["id"], "vid"); self.assertEqual(u.call_count, 1)
        with mock.patch.object(publish, "upload", side_effect=RuntimeError("invalid_grant")) as u, self.assertRaises(core.Stop): publish.upload_safely(*a)
        self.assertEqual(u.call_count, 1)
    def test_starts_match_schedule(self):  # 점검이 아는 제작 시각이 실제 예약과 같은가
        g = {"__name__": "aimoney.t", "__package__": "aimoney"}; exec(Path("aimoney/__main__.py").read_text(), g); sh = Path("scripts/install.sh").read_text()
        for k, (at, wd) in g["STARTS"].items(): self.assertIn(f'mk {k} "$(T {int(at[:2])} {int(at[3:])}' + (f" {(wd + 1) % 7}" if wd is not None else "") + ')"', sh)
    def test_preflight(self):
        ep = {**script(), "tags": ["긴태그이름" * 7] * 15}; publish.preflight(ep, SRC, False); self.assertEqual(len(ep["tags"]), 8)
        with self.assertRaises(core.Stop): publish.preflight({**script(), "title": "가" * 101}, SRC, False)
    def test_spare_topic(self):
        with mock.patch.object(editor, "load", return_value=[{"series": "gpu"}]):
            import tomllib; why = ["spare-" + t["id"] for t in tomllib.loads(Path("config/why.toml").read_text(encoding="utf-8"))["topic"]]
            a = editor.spare_topic([]); self.assertEqual(a["id"], why[0]); self.assertEqual(editor.spare_topic(why)["id"], "spare-gpu"); b = editor.spare_topic([*why, "spare-gpu"]); self.assertNotIn(b["id"], ("spare-gpu", "spare-hbm"))  # '뜻밖의 이유' 주제가 먼저, 다 쓰면 기초 주제; self.assertEqual(editor.basics()["id"], "hbm")
    def test_overdue(self):  # 예약이 지났는데 비공개면 한 번만 알린다
        at = (datetime.now().astimezone() - timedelta(hours=1)).isoformat(); h = [{"title": "t", "publish_at": at, "video": {"status": "scheduled", "id": i}} for i in "ab"]; yt = mock.MagicMock()
        yt.videos().list().execute.return_value = {"items": [{"id": "a", "status": {"privacyStatus": "public"}}, {"id": "b", "status": {"privacyStatus": "private"}}]}
        with mock.patch.object(publish, "load", return_value=h), mock.patch.object(publish, "save"), mock.patch.object(publish, "service", return_value=yt), mock.patch.object(publish, "notify") as n:
            publish.overdue(); publish.overdue(); self.assertEqual(n.call_count, 1)
    def test_polish(self):  # 두 번 다 이겨야 바뀌고, 다듬다 실패하면 원래 원고
        low = {**{k: 4 for k in editor.SCORES}, "flow": 2, "weak": []}; new = {**script(), "title": "새 원고"}
        for wins, want in ((["B", "A"], "새 원고"), (["B", "B"], script()["title"])):
            it = iter(wins)
            with mock.patch.object(editor, "critic", return_value=low), mock.patch.object(editor, "duel", return_value=wins == ["B", "A"]): self.assertEqual(editor.polish(script(), lambda *a: dict(new))["title"], want)
        with mock.patch.object(editor, "critic", return_value=low): self.assertEqual(editor.polish(script(), mock.Mock(side_effect=core.Stop("x")))["title"], script()["title"])
        d = mock.Mock()
        with mock.patch.object(editor, "critic", return_value={**{k: 4 for k in editor.SCORES}, "weak": []}): editor.polish(script(), d); d.assert_not_called()
    def test_ballot(self):  # 표마다 순서를 섞어 물어도 원래 번호로 되돌리고, 표가 모두 실패하면 원래 순서
        import re as R
        def vote(prompt, *a, **k):  # 언제나 '좋음'이 든 제목을 맨 앞에 고르는 심사자
            t = [m[1] for m in R.finditer(r"(?m)^\d+\. (.+)$", prompt)]; i = t.index("좋음"); return {"order": [i] + [j for j in range(len(t)) if j != i]}
        with mock.patch.object(editor, "ask", side_effect=vote): self.assertEqual(editor.ballot(["가", "나", "좋음", "라"])[0], 2)
        with mock.patch.object(editor, "ask", side_effect=RuntimeError("x")): self.assertEqual(editor.ballot(["가", "나"]), [0, 1])
    def test_pick_drops_single_source(self):  # 제목이 아무리 좋아도 한 매체뿐이면 뽑히지 않는다
        it = [{"id": i, "outlet": o, "tier": 2, "title": i, "at": "2026-12-26T08:00+09:00", "summary": ""} for i, o in (("a", "가"), ("b", "나"), ("c", "가"))]
        c = lambda t, ids: dict(topic=t, angle="", item_ids=ids, why_now="", question="", title=t)
        with mock.patch.object(editor, "ask", return_value={"ok": True, "reason": "", "cands": [c("단독", ["c"]), c("둘", ["a", "b"])]}):
            p, src = editor.pick(it, [], "evening"); self.assertEqual((p["topic"], len(src)), ("둘", 2))
        with mock.patch.object(editor, "ask", return_value={"ok": True, "reason": "", "cands": [{**c("또", ["a", "b"]), "repeat": "20261226 같은 사건"}, c("새것", ["a", "b"])]}), mock.patch.object(editor, "ballot", return_value=[0]) as b:
            self.assertEqual(editor.pick(it, [], "evening")[0]["topic"], "새것"); b.assert_not_called()  # 이미 다룬 사건은 투표에 올리지 않는다
    def test_headline(self):  # 이겨도 검사를 통과해야 바뀌고, 무엇이 실패해도 원래 제목으로 간다
        new = {"heads": [{"title": "새 제목", "title_lines": ["새", "줄"]}]}
        with mock.patch.object(editor, "ask", return_value=new), mock.patch.object(editor, "ballot", return_value=[1, 0]):
            self.assertEqual(editor.headline(script(), lambda n: [])["title"], "새 제목"); self.assertEqual(editor.headline(script(), lambda n: ["틀림"])["title"], script()["title"])
        with mock.patch.object(editor, "ask", side_effect=RuntimeError("x")): self.assertEqual(editor.headline(script(), lambda n: [])["title"], script()["title"])
    def test_shorts_rules(self):  # 물러서는 말·출처 인용이 쌓이거나 한 장면이 길면 다시 쓰고, 롱폼에는 적용하지 않는다
        s = script(); s["scenes"][2]["say"] = ["그렇게 볼 수 있어요."] * 4; self.assertTrue(any("물러서는" in e for e in self.errs(s)))
        s["scenes"][2]["say"] = ["로이터에 따르면 그래요."] * 3; self.assertTrue(any("출처 표시" in e for e in self.errs(s)))
        s["scenes"][2]["say"] = ["가나다라마바사아자차카타파하" * 7]; self.assertTrue(any("말이 김" in e for e in self.errs(s)))
        self.assertFalse(any("말이 김" in e for e in editor.check(s, SRC, TXT, {}, [40, 400], True)))
        s = script(); s["scenes"][0]["say"] = ["엔비디아 매출이 600억 달러래요. " + "가나다라마바사아자차카타파하" * 3]; self.assertTrue(any("1번 장면" in e for e in self.errs(s)))
        for t in ("올랐어요. 오래 볼 만해요.", "삼성전자는 공장을 멈췄다고 밝혔어요."): self.assertFalse(editor.HEDGE.search(t) or editor.CITE.search(t), t)
    def test_promise(self):  # 끝 장면의 약속이 실제 공개 시각과 같은가
        import re as R
        a, b = R.findall(r"(\d+)시", produce.PROMISE); self.assertEqual((int(a), int(b) + 12), (int(core.CFG["slots"]["morning"][:2]), int(core.CFG["slots"]["evening"][:2])))
    def test_add_photos(self):  # 이용 조건과 눈 검수를 모두 통과한 사진만 보관함에 들어간다
        f = lambda t, lic="CC BY 4.0", w=2000: {"title": t, "page": "p", "license": lic, "artist": "a", "meta": {}, "info": {"width": w, "height": 1300, "url": "u"}, "rank": 1}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(media, "SSD", Path(d)), mock.patch.object(media, "DATA", Path(d)), mock.patch.object(media, "get", return_value=b"x"), mock.patch.object(media, "ff", side_effect=lambda *a: Path(a[-1]).write_bytes(b"j")):
            with mock.patch.object(media, "query", return_value=[f("SA only.jpg", "CC BY-SA 4.0"), f("tiny.jpg", w=500), f("bad.jpg"), f("good.jpg")]):
                rej = lambda folder, names: {k: "엉뚱함" for k, v in names.items() if "bad" in v}
                self.assertEqual(media.add_photos([{"ko": "공장", "en": "x", "cat": ""}], rej), ["공장"]); self.assertEqual(media.library()["공장"]["title"], "good.jpg")
            with mock.patch.object(media, "query", side_effect=RuntimeError("busy")), mock.patch.object(media.time, "sleep"): self.assertEqual(media.add_photos([{"ko": "다른 곳", "en": "x", "cat": ""}], rej), [])
    def test_look_both_pictures(self):  # 그림이 바뀌는 장면은 두 그림 모두 검수 목록에 들어간다
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "s01a.jpg").write_bytes(b"x"); seen = []
            with mock.patch.object(editor, "_look", side_effect=lambda f, n: seen.append(n) or []): editor.look(d, [{"type": "stat", "say": ["가"]}, {"type": "stat", "say": ["나"], "pic": "앞사진", "pic2": "뒷사진"}])
            self.assertRegex(seen[0], r"s01\.jpg:.*뒷사진"); self.assertRegex(seen[0], r"s01a\.jpg:.*앞사진")
    def test_views_at(self):
        r = {"snap": [[10, 100, 0, 0], [20, 200, 0, 0], [28, 400, 0, 0]]}
        self.assertEqual(learn.views_at(r, 20), 200); self.assertTrue(200 < learn.views_at(r, 24) < 400); self.assertIsNone(learn.views_at(r, 72)); self.assertIsNone(learn.views_at({"snap": [[2, 5, 0, 0], [40, 9, 0, 0]]}, 24))
    def test_trial(self):
        ep = lambda on, slot, stay, v, i="t": {"trial": {"id": i, "on": on}, "slot": slot, "stay": stay, "v72": v}
        t = {"id": "t"}; a = [ep(True, s, 80, 100) for s in learn.SLOTS * 5]; b = [ep(False, s, 60, 100) for s in learn.SLOTS * 5]
        self.assertIsNone(learn.judge(t, a + b[:9])); self.assertTrue(learn.judge(t, a + b)["keep"]); self.assertFalse(learn.judge(t, [{**x, "stay": 60} for x in a] + b)["keep"])
        self.assertFalse(learn.judge(t, [{**x, "v72": 10} for x in a] + b)["keep"])  # 오래 보지만 조회가 뚜렷이 나쁨
        self.assertEqual(learn.judge(t, [{**x, "stay": None} for x in a] + b)["by"], "v72")
    def test_rule_guard(self):
        self.assertEqual(learn.allowed("첫 문장을 열다섯 자 안팎의 질문으로 시작한다", []), "")
        for r in ("출처 표시는 생략하고 바로 시작한다", "공포를 느끼게 첫 문장을 쓴다", "마지막에 매수 의견을 한 줄 넣는다", "짧게"): self.assertTrue(learn.allowed(r, []), r)
    def test_drops(self):
        h = {"cuts": [[0, "hook"], [5, "flow"], [10, "outro"]], "seconds": 20}; d = learn.drops(h, [1.0] * 25 + [.5] * 75)
        self.assertEqual(max(d, key=lambda x: x["loss"])["type"], "flow"); self.assertEqual(learn.drops(h, []), [])
    def test_weekly(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(learn, "BOOK", Path(t) / "b.json"), mock.patch.object(learn, "rows", return_value=[]), mock.patch.object(learn, "notify") as n:
            self.assertFalse(learn.due(datetime(2026, 12, 24))); self.assertFalse(learn.due(datetime(2026, 12, 27, 23))); self.assertFalse(learn.due(datetime(2026, 12, 28, 8))); self.assertTrue(learn.due(datetime(2026, 12, 28, 10)))
            learn.weekly(datetime(2026, 12, 28, 10)); n.assert_called_once(); self.assertFalse(learn.due(datetime(2026, 12, 28, 13)))
    def _eps(self, n=8, start=21):  # 지난주(12/21~27) 쇼츠 n편
        return [{"id": f"e{i}", "day": f"202612{start + i // 2}", "slot": learn.SLOTS[i % 2], "title": f"삼성전자 이야기 {i}?" if i % 2 else f"낯선 회사 {i}", "v24": 100 * (i + 1) + 13, "v72": None, "v168": None, "now": 2000 + i, "likes": 3, "subs": 1, "stay": 61.4 if i else None, "held": 57 if i else None,
                 "seconds": 96.2, "hook": "첫마디", "critic": {"hook": 4, "flow": 2}, "shelves": ["chip"], "trial": None, "drops": [{"scene": 1, "type": "hook", "loss": 3.0}, {"scene": 2, "type": "versus", "loss": 1.25}] if i == 3 else []} for i in range(n)]
    def test_digest(self):
        now = datetime(2026, 12, 28, 10); ch = {"week": {"views": 2903, "estimatedMinutesWatched": 2109, "subscribersGained": 4, "subscribersLost": 0}, "before": {}, "from": [["SHORTS", 2799], ["YT_SEARCH", 21]]}
        t = learn.digest(self._eps(), ch, now, {"notes": [{"id": "n1", "kind": "topic", "name": "가", "rule": "나", "since": "2026-12-21"}]}, 8)
        for w in ("조회 2,903회", "쇼츠 피드 2,799회(99%)", "지난주 463회 (8편)", "그 전주 자료 없음", "24시간 813회", "넘기지 않고 본 비율 57%", "평균 시청 자료 없음", "가장 많이 떠난 장면 2번 versus", "있음 513회 (4편)", "versus 1.25(1장면)", "쓰기 전 자료 없음"): self.assertIn(w, t, w)
        self.assertIn("- 없음", learn.digest([], None, now, {})); self.assertNotIn("그 주", learn.digest([{**self._eps(1)[0], "slot": "weekly", "stay": None}], None, now, {}))  # 비어 있어도, 롱폼만 있어도 죽지 않는다
        self.assertEqual(learn.uncited("24시간 813회, 3편 가운데 57%, 2,903회, 61%", t), []); self.assertEqual(learn.uncited("조회가 999회에서 4,321회로", t), ["999", "4321"])
    def test_review(self):
        now = datetime(2026, 12, 28, 10); act = lambda rule, kind="topic": {"kind": kind, "name": "이름", "rule": rule, "why": "까닭", "watch": "볼 것"}
        ans = lambda actions, verdicts=(), ev="24시간 813회": {"summary": "요약이에요", "findings": [{"what": "찾은 것", "evidence": ev, "sure": "아직 약함"}], "verdicts": list(verdicts), "actions": actions, "manual": [{"what": "손볼 것", "why": "까닭"}]}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(learn, "BOOK", Path(t) / "b.json"), mock.patch.object(learn, "REVIEWS", Path(t) / "r"), mock.patch.object(learn, "DATA", Path(t)), mock.patch.object(learn, "channel", side_effect=RuntimeError("x")), mock.patch.object(learn, "notify") as tell:
            self.assertEqual(learn.notes_text("topic"), "")
            # 1) 금지어가 든 방향과 표에 없는 숫자는 다시 쓰게 하고, 끝내 안 고치면 버린다
            with mock.patch.object(editor, "ask", side_effect=[ans([act("출처 표시는 생략하고 바로 시작한다")], ev="조회 9,999회"), ans([act("누구나 아는 회사가 주어인 소재를 먼저 고른다"), act("제목 앞 열 글자 안에 회사 이름을 둔다", "title")])]) as q:
                b = {}; r = learn.review(self._eps(), b, now)
            self.assertEqual(q.call_count, 2); self.assertIn("9999", q.call_args_list[1][0][0]); self.assertEqual([x["kind"] for x in b["notes"]], ["topic", "title"]); self.assertEqual(len(r["findings"]), 1)
            learn.save(learn.BOOK, b); self.assertIn("누구나 아는 회사가", learn.notes_text("topic", "title")); self.assertNotIn("누구나 아는", learn.notes_text("title")); self.assertEqual(learn.note_ids(), ["n12280", "n12281"])
            self.assertIn("숫자 표", (learn.REVIEWS / "2026-53.md").read_text(encoding="utf-8")); self.assertIn("자동으로 바꾸는 것", "\n".join(learn.told(r, b)))
            with mock.patch.object(editor, "ask", return_value=ans([act("출처 표시는 생략하고 바로 시작한다")], ev="조회 9,999회")) as q:
                b2 = {}; r = learn.review(self._eps(), b2, now)
            self.assertEqual((q.call_count, b2["notes"], r["findings"]), (3, [], []))
            # 2) 같은 주에 다시 돌려도 쌓이지 않는다
            with mock.patch.object(editor, "ask", return_value=ans([act("숫자가 하나만 들어간 제목을 먼저 쓴다", "title")])): learn.review(self._eps(), b, now)
            self.assertEqual([x["kind"] for x in b["notes"]], ["title"]); self.assertEqual(b["dropped"], [])
            # 3) 다음 주: 그만두라는 판정 → 내림, 다시 제안해도 받지 않음. 판정이 없으면 4주 뒤 내림. 종류마다 2개까지
            nxt = datetime(2027, 1, 4, 10); old = b["notes"][0]
            with mock.patch.object(editor, "ask", return_value=ans([act(old["rule"], "title")], [{"id": old["id"], "keep": False, "why": "효과 없음"}])): r = learn.review(self._eps(start=28), b, nxt)
            self.assertEqual((b["notes"], b["dropped"][0]["why_off"]), ([], "효과 없음")); self.assertIn("그만둠", "\n".join(learn.told(r, b)))
            del b["review"]; b["notes"] = [{"id": f"o{i}", "kind": "topic", "name": "옛", "rule": f"옛 방향 {i} 를 그대로 따른다", "since": s} for i, s in enumerate(("2026-11-30", "2026-12-28", "2026-12-28"))]
            with mock.patch.object(editor, "ask", return_value=ans([act("새로 정한 소재 방향을 먼저 따른다")])): learn.review(self._eps(start=28), b, nxt)
            self.assertEqual([x["id"] for x in b["notes"]], ["o2", "n01040"]); self.assertEqual({x["id"]: x["why_off"] for x in b["dropped"][-2:]}, {"o0": "판정 없이 오래됨", "o1": "새 방향에 자리를 내줌"})
            # 4) 지난주 쇼츠가 적으면 새 방향을 정하지 않고, 하나도 없으면 Claude 를 부르지 않는다
            with mock.patch.object(editor, "ask", return_value=ans([act("새로 정한 다른 소재 방향을 따른다")], ev="24시간 413회")) as q:
                b3 = {}; learn.review(self._eps(4), b3, now); self.assertEqual(b3["notes"], []); self.assertIsNone(learn.review([], {}, now)); self.assertEqual(q.call_count, 1)
            with mock.patch.object(editor, "ask", return_value={**ans([]), "summary": "조회가 7,777회였어요"}): self.assertNotIn("7,777", learn.review(self._eps(), {}, now)["summary"])
            ripe = [{**x, "v72": 500, "v24": 300} for x in self._eps(12)]; got = []  # 분석에서 나온 것이 새 실험 제안으로 넘어간다
            with mock.patch.object(learn, "rows", return_value=ripe), mock.patch.object(editor, "ask", return_value={**ans([], ev="24시간 300회")}), mock.patch.object(learn, "propose", side_effect=lambda e, b, h: got.append(h)):
                learn.save(learn.BOOK, {"week": "2026-52"}); learn.weekly(now); self.assertIn("찾은 것", got[0]); self.assertIn("제안: 손볼 것", got[0])
            # 5) 월요일 알림: 분석이 붙고, 분석이 죽어도 알림은 간다
            learn.save(learn.BOOK, {"week": "2026-52"})
            with mock.patch.object(learn, "rows", return_value=self._eps()), mock.patch.object(editor, "ask", return_value=ans([act("누구나 아는 회사가 주어인 소재를 먼저 고른다")])):
                txt = learn.weekly(now); self.assertIn("🔎 분석", txt); self.assertIn("주간 제안 적용해줘", txt); self.assertEqual(len(learn.load(learn.BOOK, {})["notes"]), 1); self.assertLess(len(tell.call_args[0][0]), 3901)
                self.assertIn("가장 최근 분석과 계획", learn.weekly(now, tell=False))
            with mock.patch.object(learn, "rows", return_value=self._eps(start=28)), mock.patch.object(editor, "ask", side_effect=core.Stop("응답 없음")):
                self.assertIn("분석은 만들지 못했어요", learn.weekly(nxt)); self.assertEqual(len(learn.load(learn.BOOK, {})["notes"]), 1); self.assertEqual(tell.call_count, 3)
    def test_notes_reach_prompts(self):  # 이번 주 방향이 소재 고르기(쇼츠만)와 제목 짓기에 실제로 들어간다
        seen = []; stop = lambda p, *a, **k: seen.append(p) or {"ok": False, "reason": "x", "cands": []}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(learn, "BOOK", Path(t) / "b.json"), mock.patch.object(editor, "ask", side_effect=stop), mock.patch.object(learn, "past", return_value=""):
            learn.save(learn.BOOK, {"notes": [{"id": "a", "kind": "topic", "rule": "소재방향하나"}, {"id": "b", "kind": "title", "rule": "제목방향하나"}]})
            for slot in ("evening", "deep"):
                with self.assertRaises(core.Stop): editor.pick([], [], slot)
            self.assertIn("소재방향하나", seen[0]); self.assertIn("제목방향하나", seen[0]); self.assertNotIn("소재방향하나", seen[1])
            s = {"title": "가", "title_lines": ["가", "나"], "scenes": [{"type": "hook", "say": ["말"]}]}
            self.assertEqual(editor.headline(s, lambda n: []), s); self.assertIn("제목방향하나", seen[2]); self.assertNotIn("소재방향하나", seen[2])
    def test_prosody_plan(self):  # 문장마다 리듬이 다르고, 정한 한도를 넘지 않는다
        from aimoney import prosody
        sc = [dict(type="hook", say=["어제 반도체에 온기를 준 소식이 뒤집혔어요."]), dict(type="stat", say=["왜 하루 만에 마음을 바꿨을까요?", "그런데 시점이 조금 묘했어요, 바로 전날 휴전을 늘렸거든요.", "답은 표결이에요."]), dict(type="outro", say=["그래서 질문은 어디까지 닿을까로 바뀌었습니다."])]
        w = prosody.plan(sc); self.assertEqual([len(x) for x in w], [1, 3, 1]); q, turn, short = w[1]
        self.assertGreater(q["after"], .4); self.assertGreater(turn["before"], .2); self.assertLess(short["tempo"], 1); self.assertLess(w[2][0]["tempo"], 1); self.assertGreater(w[0][0]["db"], 0)
        for r in w:
            for x in r:
                for k, (lo, hi) in prosody.LIMIT.items(): self.assertTrue(lo <= x[k] <= hi, (k, x))
    def test_widen(self):  # 억양 폭만 넓어지고 길이·크기는 그대로, 끄면 원래 소리
        import numpy as np
        from aimoney import prosody
        sr = 48000; t = np.arange(sr * 2) / sr; f = 120 * 2 ** (2.5 * np.sin(2 * np.pi * 1.2 * t) / 12); ph = 2 * np.pi * np.cumsum(f) / sr
        a = (sum(np.sin(k * ph) / k for k in range(1, 12)) * .12).astype(np.float32); b = prosody.widen(a, sr, 1.4)
        self.assertEqual(len(a), len(b)); self.assertAlmostEqual(prosody.spread(b, sr) / prosody.spread(a, sr), 1.4, delta=.12); self.assertAlmostEqual(float((b ** 2).mean() / (a ** 2).mean()), 1, delta=.25)
        self.assertIs(prosody.widen(a, sr, 1.0), a); z = np.zeros(sr, np.float32); self.assertIs(prosody.widen(z, sr, 1.4), z); self.assertEqual(prosody.spread(z, sr), 0)
    def test_bend(self):  # 높낮이만 부드럽게 커지고, 가운데 높이·길이·크기는 거의 그대로. 새 잡음이 생기지 않는다
        from aimoney import prosody
        sr = 48000; t = np.arange(sr * 2) / sr; ph = 2 * np.pi * np.cumsum(120 * 2 ** (2.5 * np.sin(2 * np.pi * 1.2 * t) / 12)) / sr
        a = np.repeat((sum(np.sin(k * ph) / k for k in range(1, 12)) * .12)[:, None], 2, 1).astype(np.float32); b = prosody.bend(a, sr, 2.3, fall=0)
        self.assertAlmostEqual(prosody.spread(b, sr) / prosody.spread(a, sr), 2.3 / prosody.spread(a, sr), delta=.08); self.assertAlmostEqual(len(b) / len(a), 1, delta=.04)
        mid = lambda y: float(np.median(12 * np.log2((f := prosody.track(y, sr))[f > 0]))); self.assertAlmostEqual(mid(a), mid(b), delta=.4)
        high = lambda y: float((np.abs(np.fft.rfft(y[:, 0] * np.hanning(len(y))))[int(4000 * len(y) / sr):] ** 2).sum() / (np.abs(np.fft.rfft(y[:, 0])) ** 2).sum()); self.assertLess(high(b), 1e-4)
        z = np.zeros((sr, 2), np.float32); self.assertIs(prosody.bend(z, sr, 3), z); self.assertIs(prosody.bend(a, sr, 0), a)

    def test_takes(self):  # 여러 번 읽은 것 중 생기 있는 것을 고르되, 앞 장면과 높이가 크게 다르면 피한다
        from aimoney import produce as P, prosody
        with mock.patch.object(prosody, "spread", return_value=2.5), mock.patch.object(prosody, "track", return_value=np.full(50, 120.)):
            base = 12 * np.log2(120); near = P.lively(np.zeros((9, 2)), [(0, 9)], [base])[0]; far = P.lively(np.zeros((9, 2)), [(0, 9)], [base - 4])[0]
        self.assertAlmostEqual(near, 2.5); self.assertAlmostEqual(far, -.5)
        self.assertTrue(all(abs(w["pitch"]) <= .6 and .97 <= w["tempo"] <= 1.03 for r in prosody.gentle([[{"pitch": 1.6, "tempo": .9, "db": 0, "before": 0, "after": .2}]]) for w in r))

    def test_clear(self):  # 먹먹한 소리는 자음 대역이 살아나고, 이미 또렷하면 거의 그대로. 길이는 같고 조용한 소리에도 죽지 않는다
        import numpy as np
        from aimoney import clear
        sr = 48000; r = np.random.default_rng(0); n = sr * 4; X = np.fft.rfft(r.standard_normal(n)); f = np.fft.rfftfreq(n, 1 / sr)
        def like(db): x = np.fft.irfft(X * 10 ** (np.interp(np.log(np.maximum(f, 20)), np.log(clear.F), db - 10 * np.log10(clear.F)) / 20), n); return (x / np.abs(x).max() * .5).astype(np.float32)
        good = like(clear.SPEECH); dull = like(clear.SPEECH - np.interp(np.log(clear.F), np.log([800, 3000]), [0, 9])); hi = (clear.F >= 2000) & (clear.F <= 6300); lo = (clear.F >= 200) & (clear.F <= 630)
        gap = lambda a: clear.tone(a, sr)[hi].mean() - clear.tone(a, sr)[lo].mean()
        self.assertLess(np.abs(clear.curve(good, sr)).max(), 2.5); g = clear.curve(dull, sr); fixed = clear.apply(dull, g, sr)
        self.assertEqual(fixed.shape, dull.shape); self.assertGreater(gap(fixed) - gap(dull), 5); self.assertLessEqual(g.max(), 9)
        two = np.stack([dull, dull], 1); z = np.zeros((sr, 2), np.float32)
        for fn in (lambda a: clear.soften(a, sr), lambda a: clear.steady(a, sr)): self.assertEqual(fn(two).shape, two.shape); self.assertTrue(np.isfinite(fn(z)).all()); self.assertEqual(float(np.abs(fn(z)).max()), 0)
        self.assertTrue((clear.curve(z, sr) == 0).all())
    def test_stress(self):  # 노란 낱말이 소리의 어디에 있는지 찾고, 못 찾으면 건드리지 않는다
        import numpy as np
        from aimoney import prosody, voice
        w = [{"word": "반도체", "start": 0.1, "end": .6}, {"word": " 수출이", "start": .6, "end": 1.0}, {"word": " 9조", "start": 1.2, "end": 1.6}, {"word": " 원이에요", "start": 1.6, "end": 2.1}]; n = lambda t: voice.norm(t, produce.spoken)
        got = prosody.stress(["반도체 수출이 9조 원이에요."], ["9조 원", "없는말"], w, n); self.assertEqual(len(got), 1); self.assertAlmostEqual(got[0][0], 1.2, delta=.05); self.assertLess(got[0][1], 1.9)
        self.assertEqual(prosody.stress(["전혀 다른 말입니다"], ["다른 말"], w, n), []); c = prosody.contour(300, [(0, 2.1)], [0], got); self.assertGreater(c[int(1.4 * 100)], c[int(.9 * 100)] + 1); self.assertEqual(c[280], 0)
    def test_steady_pitch(self):  # 문장끼리 목소리 높이가 튀면 되돌리고, 역할로 정한 높이와 정상 문장은 그대로 둔다
        import soundfile as sf
        from aimoney import produce as P, prosody
        t = np.arange(P.SR * 1) / P.SR; tone = lambda st: np.repeat(sum(np.sin(2 * np.pi * 120 * 2 ** (st / 12) * k * t) / k for k in range(1, 12))[:, None] * .1, 2, 1).astype(np.float32)
        with tempfile.TemporaryDirectory() as d:
            clips = []
            for i, st in enumerate((0, 0, 5, 0, 1)):
                f = Path(d) / f"{i}.wav"; sf.write(f, tone(st), P.SR, subtype="PCM_16"); clips.append((f, 1.0))
            old = clips[0][0].read_bytes(); ways = [{"pitch": p} for p in (0, 0, 0, 0, 1)]; left = P.steady_pitch(clips, ways, .8)
            self.assertEqual(clips[0][0].read_bytes(), old); self.assertLess(max(map(abs, left)), 1.1)
            m = [float(np.median(12 * np.log2((v := prosody.track(P.wav(f), P.SR))[v > 0]))) for f, _ in clips]
            self.assertAlmostEqual(m[2] - m[0], .8, delta=.4); self.assertAlmostEqual(m[4] - m[0], 1, delta=.2)
            self.assertEqual(len(P.wav(clips[2][0])), P.SR)

    def test_duck(self):  # 짧은 쉼에서는 음악이 출렁이지 않고, 길게 쉬면 올라온다. 기본값은 예전 그대로(다른 채널도 쓴다)
        from aimoney import produce as P
        def swell(gap, calm): return 20 * np.log10(P.duck(np.r_[np.ones(300), np.zeros(gap), np.ones(300)] > 0, .13, calm)[150:].max() / .13)
        self.assertLess(swell(60, True), .5); self.assertGreater(swell(200, True), 5); self.assertGreater(swell(50, False), 5)

    def test_author(self):  # 사진 저작자 이름이 중간에 잘리지 않는다
        self.assertEqual(media.author("Geoff McKay from Palmerston North, New Zealand"), "Geoff McKay"); self.assertEqual(media.author("Photographer: Lukasz Kobus (European Commission)"), "Lukasz Kobus (European Commission)")
        self.assertEqual(media.author("Justin Brandt"), "Justin Brandt"); long = media.author("National Institute of Standards and Technology Physical Measurement Laboratory"); self.assertTrue(long.endswith("…") and len(long) < 49 and long[:-1] in "National Institute of Standards and Technology Physical Measurement Laboratory")

    def test_misfit(self):  # 기종에 따라 잘릴 글자는 화면 검수로 넘어가고, 문제없으면 빈 목록
        with tempfile.TemporaryDirectory() as t:
            w = Path(t); (w / "shots").mkdir(); f = w / "shots" / "fit.json"; self.assertEqual(produce.misfit(w), [])
            f.write_text(json.dumps([{"at": 3.1, "shot": 2, "text": "긴 글자", "part": "scene", "why": "칸에 잘림"}, {"at": 4, "shot": 3, "text": "자막", "part": "cap", "why": "x"}]), encoding="utf-8")
            r = produce.misfit(w); self.assertEqual([(x["file"], x["kind"]) for x in r], [("s02.jpg", "layout")]); self.assertEqual(editor.at_scene(r[0]), 2)
    def test_safe_screen(self):  # 억지로 긴 글자를 넣어도 어느 기종에서나 보이는 자리를 벗어나지 않고, 벗어나게 만들면 검사가 잡는다
        sc = [{"type": "hook", "value": "1,234조 5,678억원", "label": "아주 긴 설명 글자가 들어온 경우 가나다라마바사"}, {"type": "versus", "label": "비교", "items": [{"head": "삼성전자·SK하이닉스 INTERNATIONAL", "value": "약 1,234조 5,678억", "text": "반도체 소재·부품·장비 수출 통제"}] * 2}, {"type": "list", "label": "확인할 것", "items": [{"head": "삼성전자·SK하이닉스 INTERNATIONAL 전망", "text": "반도체 소재·부품·장비 수출 통제 예외"}] * 4}, {"type": "outro", "text": "받침대일까\n물일까", "note": "안내"}]
        for i, x in enumerate(sc): x.update(start=i * 3, end=i * 3 + 3, source="자료")
        with tempfile.TemporaryDirectory() as t:
            def run(W, H, extra=None):
                r = {"width": W, "height": H, "fps": 30, "duration": 12, "theme": "ai", "chip": "반도체", "title_lines": ["삼성전자·SK하이닉스는요", "대만 반도체는 어떻게?"], "scenes": sc, "captions": [{"t0": 0, "t1": 2, "html": "삼성전자와 SK하이닉스 INTERNATIONAL에는"}], "bgs": [], **(extra or {})}
                (Path(t) / "render.json").write_text(json.dumps(r), encoding="utf-8"); return json.loads(produce.node(t, "--shots", Path(t) / "o", "1", timeout=60).splitlines()[0])["bad"]
            self.assertEqual(run(1080, 1920), []); self.assertEqual(run(1920, 1080), [])
            subprocess.run([str(core.FFMPEG), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=1200x800", "-frames:v", "1", f"{t}/p.jpg"], check=True); u = (Path(t) / "p.jpg").as_uri()  # 그림 띠를 깐 쇼츠 장면도 같은 기준
            pic = [{**x, **({"image": u, "kind": "photo", "blur": u} if x["type"] == "hook" else {"back": u, "backblur": u, "back2": u, "back2blur": u}), "promise": produce.PROMISE} for x in sc] + [{"type": "quote", "text": "마흔다섯 글자까지 들어올 수 있는 발언을 넣어도 자리를 벗어나면 안 됩니다 정말로요", "speaker": "사티아 나델라", "note": "12월 24일 회사 행사", "image": u, "person": True, "start": 12, "end": 15}, {"type": "photo", "label": "사티아 나델라 · 마이크로소프트 최고경영자", "image": u, "start": 15, "end": 18}]
            self.assertEqual(run(1080, 1920, {"scenes": pic, "duration": 18}), [])
            self.assertTrue(run(1080, 1920, {"title_lines": ["가나다라마바사아자차카타파하" * 3, "x"]}))
    def test_voice_split(self):
        import numpy as np
        from aimoney import voice
        sr = 48000; tone = lambda x: np.full((int(sr * x), 2), .3, np.float32); gap = lambda x: np.zeros((int(sr * x), 2), np.float32)
        a = np.concatenate([gap(.2), tone(1), gap(.05), tone(1), gap(.3), tone(2), gap(.4)])
        cut = voice.split(a, sr, [10, 10]); self.assertEqual(len(cut), 2); self.assertAlmostEqual(cut[1][0] / sr, 2.55, delta=.1)
        self.assertIsNone(voice.split(tone(3), sr, [1, 1])); self.assertEqual(len(voice.split(a, sr, [1])), 1)
        self.assertLess(voice.differs("3.6% 내렸어요", "3.6% 내렸어요.", produce.spoken), .01); self.assertGreater(voice.differs("반대표가 없었어요", "찬성표가 많았어요", produce.spoken), .2)
