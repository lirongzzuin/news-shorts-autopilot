"""텔레그램으로 보낼 것과 기록만 할 것 (aimoney/core.py routine). 실제로 나갔던 문구로 확인한다.
실행: PYTHONPATH=. ~/filmcraft/.venv/bin/python -B -m unittest tests.test_notify
"""
import json, os, tempfile, unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from aimoney import core
from aimoney import __main__ as m

QUIET = [
    "[데모채널] 반도체 두 회사, 개인은 왜 하필 그날 팔았나? #shorts\n85초 · 제작 19분 · 출처 매일경제\n12/29 07:40 자동 공개 예약\n멈추기: YouTube 스튜디오 앱에서 비공개로 바꾸기\nhttps://x",
    "[데모채널] ⏳ 아직 못 만들었어요: 12/26(토) 11:00 토요일 롱폼\n\n이유: 설명문이 너무 길어요\n다음: 3분 뒤 자동으로 한 번 더 만들어요\n할 일: 없어요. 계속 반복되면 Claude 에게 이 알림을 보여 주세요",
    "[데모채널] ⏳ 영상은 완성됐는데 유튜브에 올리지 못했어요\n제목\n이유: 끊김\n다음: 점검 시간마다 자동으로 다시 올려요\n할 일: 없어요",
    "[데모채널] ⚠️ 유튜브에서 예약을 확인하지 못했어요\n이유: x\n다음: 다음 점검 때 다시 확인해요",
]
SEND = [
    "[데모채널] ⏸ 아직 공개되지 않았어요: 일요일 롱폼 '주간 정리'\n제목\n이유: 화면 검수에서 …\n할 일: 아래 주소에서 보고 괜찮으면 공개로 바꿔 주세요",
    "[데모채널] ❌ 올라가지 않아요: 12/26(토) 11:00\n\n이유: x\n다음 영상: 저녁\n할 일: 없어요. 계속 반복되면 Claude 에게 이 알림을 보여 주세요",
    "[데모채널] 📊 지난주 돌아보기 (12/28)\n…\n\n할 일: 없어요 (손이 필요한 제안을 반영하려면 …)",
    "[데모채널] ⚠️ 지금은 유튜브에 올릴 수 없어요\n이유: 유튜브 로그인이 풀렸어요\n할 일: Claude 에게 유튜브 다시 로그인 이라고 말해 주세요",
    "[데모채널] ⚠️ 예약 시각이 지났는데 공개되지 않았어요\n제목\n직접 멈추신 거라면 그대로 두시면 돼요",
    "[데모채널] ⏳ 영상은 완성됐는데 유튜브에 올리지 못했어요\n제목\n이유: 끊김\n할 일: Claude 에게 이 알림을 보여 주세요 (네 번째 실패)",
    "[데모채널] 제목 #shorts\n85초\n12/29 07:40 자동 공개 예약\n멈추기: …\n\n인스타그램·틱톡: ❌ 못 올림 (x)",
    "[데모채널] ./am tell 로 직접 보낸 말",
]


class T(unittest.TestCase):
    def test_rule(self):
        for t in QUIET: self.assertTrue(core.routine(t), t)
        for t in SEND: self.assertFalse(core.routine(t), t)

    def test_missed_messages(self):  # 실제 문구를 만드는 함수로: 빠진 날은 보내고, 다시 만드는 중·수요일 보너스는 기록만
        now = datetime(2026, 12, 26, 8, 0)
        with mock.patch.object(core, "ssd_problem", return_value=None), mock.patch.object(m, "spares", return_value=[]):
            self.assertFalse(core.routine(m.missed("deep", False, "x", now)))
            self.assertTrue(core.routine(m.missed("deep", False, "x", now, again=True)))
            self.assertTrue(core.routine(m.missed("evening", True, "인물 영상이 없어요", now)))
            self.assertFalse(core.routine(m.missed("deep", False, "유튜브 로그인이 풀렸어요", now, again=True)))

    def test_past_compares_with_all_shorts(self):  # 2026-12-31: 아침끼리만 견주면 110회가 '0.8배'로 보였다. 배포 문제였던 편(보통의 5% 아래)은 성적으로 치지 않는다
        from aimoney import learn, editor
        eps = [{"id": f"e{i}", "day": "d", "topic": f"t{i}", "title": f"제목{i}", "slot": s} for i, s in enumerate(["morning", "evening"] * 3 + ["deep", "morning", "evening"])]
        v = [110, 1200, 130, 1100, 1150, 1000, 900, 5, None]
        with tempfile.TemporaryDirectory() as t, mock.patch.object(learn, "DATA", Path(t)), mock.patch.object(learn, "rows", return_value=[{**e, "v24": x} for e, x in zip(eps, v)]):
            (Path(t) / "episodes.json").write_text(json.dumps(eps)); out = learn.past().splitlines(); rec = learn.record()
        self.assertIn("110회, 우리 쇼츠 보통의 0.1배", out[0]); self.assertIn("1.2배", out[1]); self.assertNotIn("배", out[6]); self.assertIn("참고하지 않는다", out[7]); self.assertNotIn("(", out[8])  # 롱폼·하루 안 된 편은 견주지 않는다
        self.assertEqual([i for *_, i in rec], ["e0", "e1", "e2", "e3", "e4", "e5"]); self.assertAlmostEqual(rec[1][0], 1200 / 1000)
        with mock.patch.object(learn, "rows", return_value=[{**eps[0], "v24": 100}] * 4): self.assertEqual(learn.record(), [])  # 5편이 안 되면 쓰지 않는다
        asked = []
        def fake(prompt, *a, **k): asked.append(prompt); return {"order": [1, 0]}
        with mock.patch.object(editor, "ask", side_effect=fake):
            self.assertEqual(sorted(editor.ballot(["가", "나"], votes=1, record=rec)), [0, 1]); self.assertEqual(sorted(editor.ballot(["가", "나"], votes=1)), [0, 1])  # 순서는 표마다 섞인다
        self.assertIn("- 1.2배: 제목1", asked[0]); self.assertLess(asked[0].index("1.2배"), asked[0].index("0.1배")); self.assertNotIn("이 채널이 실제로", asked[1])

    def test_login_check(self):  # 2026-12-30: 낮에 풀린 로그인을 기사 모을 때 바로, 하루 한 번만 알린다. 잠깐 끊긴 것은 알리지 않는다
        now = datetime(2026, 12, 30, 13, 0)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(m, "DATA", Path(t)), mock.patch.object(m, "notify") as n, mock.patch.object(m.publish, "reachable") as r:
            r.return_value = ""; self.assertTrue(m.login_check(now))
            r.return_value = "HttpError 503"; self.assertTrue(m.login_check(now)); self.assertEqual(n.call_count, 0)
            r.return_value = "유튜브 로그인이 풀렸어요: invalid_grant"; self.assertFalse(m.login_check(now)); self.assertFalse(m.login_check(now)); self.assertEqual(n.call_count, 1)
            self.assertFalse(core.routine(n.call_args[0][0])); self.assertEqual(json.loads((Path(t) / "guard.json").read_text()), {"login": "20261230"})
            self.assertFalse(m.login_check(datetime(2026, 12, 31, 10, 0))); self.assertEqual(n.call_count, 2)

    def test_notify_records_both_and_sends_only_important(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(core, "FILMCRAFT", Path(t)), mock.patch.object(core, "SECRETS", Path(t)), \
                mock.patch.object(core, "get") as get, mock.patch.dict(os.environ):
            os.environ.pop("AIMONEY_QUIET", None); (Path(t) / "data").mkdir(); (Path(t) / "telegram.json").write_text('{"token": "t", "allowed_chat_ids": [1]}')
            core.notify(QUIET[0]); self.assertEqual(get.call_count, 0)
            core.notify(SEND[0]); self.assertEqual(get.call_count, 1)
            self.assertEqual([json.loads(x)["sent"] for x in (Path(t) / "data/notices.jsonl").read_text().splitlines()], [False, True])
        with mock.patch.object(core, "FILMCRAFT", Path("/없는/곳")), mock.patch.object(core, "SECRETS", Path("/없는/곳")): core.notify(SEND[0])  # 기록을 못 해도 멈추지 않는다


class Motion(unittest.TestCase):
    """소리와 움직임을 한 시계에 (docs/MOTION.md), 읽기 다듬기 (docs/VOICE.md 2027-01-01). 12/31 시험 제작과 저녁 쇼츠에서 실제로 나온 글로 확인한다."""

    def test_items_arrive_when_spoken(self):
        from aimoney import produce
        x = {"type": "list", "items": [{"head": "2월에 열리면", "text": "생산을 서두른다는 신호"}, {"head": "2월을 넘기면", "text": "급하다는 근거 하나가 약해짐"}]}
        caps = [(0., "내년 2월, 용인 새 공장의"), (1.49, "첫 생산 공간이 열리는지 보세요"), (3.54, "5월에서 앞당긴 일정이"), (4.75, "밀리면, <b>급하다는</b> 제 근거"), (6.07, "하나가 약해져요")]
        self.assertEqual(produce.cues(x, caps, 7.4), {"at": [.15, 4.75]})  # 둘 다에 있는 '2월' 로는 찾지 않는다
        self.assertEqual(produce.cues(x, caps, 5.0)["at"], [.15, 1.85])  # 늦게 나와 읽을 틈이 없을 자리는 쓰지 않는다 (끝나기 1.4초 전까지)
        f = {"type": "flow", "items": [{"head": "주문 몰림", "text": "장비 확보 경쟁"}, {"head": "장비 부족", "text": "2028년까지 빠듯"}, {"head": "생산 차질", "text": "공장 지어도 늘리기 어려움"}]}
        at = produce.cues(f, [(0., "게다가 장비를 사려는 줄도 길어요"), (2.11, "ASML은 지금 계획으로는"), (3.99, "2,028년까지 수요를 다"), (5.61, "채우기 어렵다고 내다봤어요")], 7.7)["at"]
        self.assertEqual(at[:2], [.15, 3.99]); self.assertTrue(at[1] + .35 <= at[2] <= 7.7 - 1.4)  # 맞는 말이 없는 셋째는 그 뒤에, 읽을 시간을 남기고
        self.assertEqual(produce.cues({**f, "items": f["items"][:1]}, [], 3.)["at"], [.15])
        v = {"type": "versus", "items": [{"head": "EUV", "value": "가는 펜"}, {"head": "DUV", "value": "굵은 펜"}]}
        self.assertEqual(produce.cues(v, [(0., "잉크 대신 빛을 쓸 뿐"), (1.41, "가는 펜과 굵은 펜")], 6.6)["at"], [.15, 1.41])
        self.assertEqual(produce.cues(v, [(0., "둘은 서로 달라요")], 6.6)["at"], [.15, .5])  # 견주는 두 칸은 맞는 말이 없으면 처음부터 함께

    def test_number_is_pressed_when_spoken(self):
        from aimoney import produce
        c = produce.cues
        self.assertEqual(c({"type": "stat", "value": "3배"}, [(0., "그런데 멈춘 그 값이 1년"), (1.9, "전의 <b>3배</b>예요")], 3.9), {"hit": 1.9})
        self.assertEqual(c({"type": "stat", "value": "50% 이상"}, [(0., "큰 고객 14곳과"), (3.18, "내년과 2028년에"), (4.75, "있는 양의 <b>절반 이상</b>이"), (5.87, "임자가 있어요")], 7.1), {"hit": 4.75})  # 수가 글로 나오면 노란 낱말에서
        self.assertEqual(c({"type": "stat", "value": "3배"}, [(0., "값이 3배예요")], 3.), {})  # 처음부터 말하면 따로 누르지 않는다
        self.assertEqual(c({"type": "stat", "value": "13배"}, [(0., "값이"), (1.2, "3배가 아니에요")], 4.), {})  # 13 을 3 으로 잘못 찾지 않는다
        self.assertEqual(c({"type": "hook", "value": "3배"}, [(1.2, "3배")], 4.), {})

    def test_letters_are_read_without_a_gap(self):
        from aimoney import produce
        with mock.patch.object(produce, "TIDY", True):
            self.assertEqual(produce.spoken("9개월 오르던 PC용 D램값이 멈췄어요."), "구 개월 오르던 피씨용 디램값이 멈췄어요.")
            self.assertIn("에이아이가", produce.spoken("AI가")); self.assertIn("에이 회사", produce.spoken("A 회사"))  # 글에 있던 빈칸은 그대로
        with mock.patch.object(produce, "TIDY", False): self.assertIn("디 램", produce.spoken("D램값"))  # 자매 채널이 빌려 쓰는 기본값은 그대로
        self.assertTrue(m.produce.TIDY)

    def test_stall_inside_a_sentence_is_shortened(self):
        import numpy as np
        from aimoney import voice
        sr = 48000; tone = lambda s: .3 * np.sin(np.arange(int(s * sr)) * .05); z = lambda s: np.zeros(int(s * sr))
        a = np.concatenate([tone(.4), z(.79), tone(.5), z(.24), tone(.5), z(.5), tone(.6), z(.45), tone(.4)]); a = np.stack([a, a], 1)
        cut = [(0, int(2.43 * sr)), (int(2.93 * sr), len(a))]  # 문장 사이의 쉼(0.5초)은 건드리지 않는다
        b, c2, cutn = voice.tighten(a, sr, cut, ["그런데 멈춘 그 값이 3배예요.", "많아야 5%, 그렇게 봐요."])
        self.assertAlmostEqual(cutn, (.79 - .28) + (.45 - .4), delta=.04)  # 0.24초 숨은 그대로; self.assertAlmostEqual(len(b), len(a) - cutn * sr, delta=2)
        self.assertAlmostEqual((c2[1][0] - c2[0][1]) / sr, .5, delta=.01); self.assertEqual(c2[1][1], len(b))
        self.assertAlmostEqual(float(np.abs(b).sum()), float(np.abs(a).sum()), delta=np.abs(a).sum() * .01)  # 말소리는 그대로
        same, c3, n0 = voice.tighten(b, sr, c2, ["가", "나, 다"]); self.assertEqual((n0, c3), (0., c2)); self.assertIs(same, b)


if __name__ == "__main__":
    unittest.main()
