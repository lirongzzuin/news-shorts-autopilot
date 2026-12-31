"""TTS 에 넣기 전 한국어 글 → 읽는 말 (숫자·단위·기호). 표준 라이브러리만.

TTS 모델은 '3번'을 '삼 번'으로, '2시'를 '이 시'로 읽는 등 고유어(하나·둘·셋)/한자어(일·이·삼) 구분이 서툴다.
그래서 자막 글은 그대로 두고, 읽을 때만 사람이 읽는 말로 바꿔서 넘긴다 (docs/FEEDBACK.md 2026-10-20).

규칙 (국립국어원 수사 용법 기준):
- 고유어 + 관형사형(한·두·세·네·스무): 개·명·마리·살·시(시각)·시간·번(횟수)·번째·달·잔·병·권·장·벌·가지 …
  단 100 이상은 한자어 ('120개' → 백이십 개)
- 한자어: 분·초·일·주·개월·년·월(유월·시월)·원·층·회·차·도·점·kg·g·cm·ml·% · 번(순서: '관찰일지 7번', '7번 클립')
- 소수 '4.9' → 사 점 구, 시각 '14:02' → 열네 시 이 분, 'D+61' → 디 플러스 육십일
- 단위는 낱말 전체로 알아본다 (2026-12-26: "30달러"의 "달"을 "한 달, 두 달"의 달로 알아듣고 "서른 달러"로 읽은 사고). 모르는 말이 붙으면 한자어
- 단위 없는 숫자는 한자어 ('120까지' → 백이십까지)
"""

from __future__ import annotations

import re

_SINO_DIGITS = "영일이삼사오육칠팔구"
_NATIVE_ONES = ["", "하나", "둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟", "아홉"]
_NATIVE_TENS = ["", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"]
# 단위 앞에서 줄어드는 꼴 (하나 개 → 한 개)
_PRENOUN = {"하나": "한", "둘": "두", "셋": "세", "넷": "네", "스물": "스무"}

# 고유어로 세는 단위 → 고유어로 읽는 가장 큰 수. 그보다 크면 한자어 ('70명' 칠십 명, '24시간' 이십사 시간, '52시간제' 오십이 시간제)
NATIVE_COUNTERS = {
    **dict.fromkeys(("살", "시"), 99),
    **dict.fromkeys(("개", "명", "마리", "번", "번째", "가지", "달", "잔", "병", "권", "벌", "켤레", "송이", "그루", "사람", "바퀴", "방울", "모금", "숟가락", "걸음", "마디", "끼", "밤", "통", "곡", "입", "군데"), 39),
    **dict.fromkeys(("시간", "곳", "건", "표", "팀", "종", "종목", "문제", "차례", "대", "장", "판", "배", "줄", "칸", "쌍", "채", "척", "그릇", "상자", "글자", "자리", "조각", "묶음"), 19),
}
SINO_COUNTERS = (
    "개월", "개국", "개사", "개년", "개소", "개주", "주년", "주째", "주일", "주간", "일째", "년째", "년대", "년물", "학년", "학년도", "거래일", "영업일", "분기", "킬로그램", "그램", "센티미터", "센티", "밀리리터", "미리", "퍼센트", "퍼센트포인트",
    "달러", "유로", "위안", "엔", "포인트", "세대", "단계", "번지", "시리즈", "대손", "장기", "종합", "배럴", "톤", "선", "기", "부", "세", "인", "인분", "인당", "자", "사", "국",
    "분", "초", "일", "주", "년", "월", "원", "층", "회", "차", "차례상", "도", "점", "위", "등", "호", "호점", "기가바이트", "테라바이트", "메가바이트", "기가와트", "메가와트", "킬로와트", "와트", "볼트", "나노미터",
)
# 단위 뒤에 붙을 수 있는 말. 이것이 아니면 다른 낱말의 앞 글자다 ('30달러'의 '달', '6개국'의 '개', '4대손'의 '대')
_TAIL = re.compile(r"(?:째|씩|간|만|쯤|당|짜리|가량|정도|이상|이하|미만|초과|안팎|내외|남짓|여|치|분|제|반|전|후|뒤|동안|마다|중|들|꼴|대|어치|생|차|물)*"
                   r"(?:에서부터|으로부터|로부터|에게서|이라도|이라는|이라고|이라며|이라면|이라서|이나마|이거든요?|이에요|이었던|이었[가-힣]*|였[가-힣]*|입니다|이고요?|이며|이면|이자|이던|이든|인데요?|인가요?|인지|이죠|이요|이다|이란|이라|예요|라는|라고|라며|라면|라서|라도|거든요?|네요|에서|에게|에는|에도|에만|에야|에요|으로|로는|로도|로만|까지|부터|보다|처럼|만큼|마저|조차|밖에|뿐|이나|나|은|는|이|가|을|를|에|의|도|로|와|과|랑|만|죠|요|다|란|라|고|며|인|든|야)*$")
# '3대 지수'(삼대)와 '서버 3대'(세 대)를 가르는 뒷말
_BIG = r"\s*(?:지수|은행|그룹|메모리|빅테크|시장|거래소|통신사|이통사|증시|주가|핵심|업체|기업|회사|제조사|클라우드|원칙|요소|강국|산업|교역국|수출국|경제국|코인|암호화폐|가상자산|주주|연기금|금융|신용평가사|신평사|완성차|자동차|조선|반도체|정유|투자은행|운용사|악재|호재|변수|쟁점|과제|전략|축|주요|글로벌|미국|세계|메이저|플랫폼|목록|품목|공적|손보사|생보사|증권사|건설사|백화점|편의점|게임사|로펌|회계법인|기관|도시|광역시|질문|이유|포인트|키워드|뉴스|이슈|리스크|위험|천왕|독자)"
UNITS = {"kg": "킬로그램", "g": "그램", "cm": "센티미터", "mm": "밀리미터", "ml": "밀리리터", "cc": "씨씨", "%": "퍼센트",
         "km": "킬로미터", "nm": "나노미터", "GW": "기가와트", "MW": "메가와트", "kW": "킬로와트", "W": "와트", "V": "볼트", "m": "미터", "l": "리터", "L": "리터"}
# '번'이 순서(한자어)로 읽히는 앞말: 관찰일지 7번, 7번 클립, 제7번
_ORDINAL_BEFORE = ("관찰일지", "일지", "No.", "No", "넘버", "제", "번호", "버스", "출구", "트랙", "채널", "에피소드")


def sino(n: int) -> str:
    """한자어 수: 120 → 백이십, 10 → 십, 10000 → 만, 0 → 영."""
    if n == 0:
        return "영"
    out = []
    for unit, name in ((10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만")):
        if n >= unit:
            head = n // unit
            out.append(("" if head == 1 and name == "만" else _under_10000(head)) + name)
            n %= unit
    if n:
        out.append(_under_10000(n))
    return "".join(out)


def _under_10000(n: int) -> str:
    s = ""
    for unit, name in ((1000, "천"), (100, "백"), (10, "십")):
        d = n // unit
        if d:
            s += ("" if d == 1 else _SINO_DIGITS[d]) + name
        n %= unit
    if n:
        s += _SINO_DIGITS[n]
    return s


def native(n: int, prenoun: bool = True) -> str:
    """고유어 수 (1~99): 3 → 세(단위 앞)/셋, 20 → 스무/스물, 21 → 스물한. 100 이상·0 은 한자어."""
    if not 0 < n < 100:
        return sino(n)
    tens, ones = _NATIVE_TENS[n // 10], _NATIVE_ONES[n % 10]
    if prenoun:
        if ones:
            ones = _PRENOUN.get(ones, ones)
        elif tens == "스물":
            tens = "스무"
    return tens + ones


def month(n: int) -> str:
    return {6: "유", 10: "시"}.get(n, sino(n)) + "월"


def _decimal(s: str) -> str:
    whole, _, frac = s.partition(".")
    return sino(int(whole)) + " 점 " + " ".join(_SINO_DIGITS[int(d)] for d in frac)


def _num(s: str) -> int:
    return int(s.replace(",", ""))


# 겹받침 대표음 (표준 발음법 10·11항): 말 끝·쉼 앞에서만. '잠듦'→[잠듬], '없'→[업], '닭'→[닥], '여덟'→[여덜]
# TTS 가 겹받침을 'ㄹ+ㅁ' 처럼 둘 다 내려다 끝음을 끈다 (2026-10-20: '잠듦'을 '잠들~'로 읽음)
_JONG_SIMPLE = {3: 1, 5: 4, 6: 4, 9: 1, 10: 16, 11: 8, 12: 8, 13: 8, 14: 17, 15: 8, 18: 17}


def pronounce_finals(text: str) -> str:
    out = list(text)
    for i, ch in enumerate(out):
        code = ord(ch) - 0xAC00
        if not 0 <= code < 11172 or code % 28 not in _JONG_SIMPLE:
            continue
        nxt = out[i + 1] if i + 1 < len(out) else ""
        if nxt and "가" <= nxt <= "힣":
            continue  # 뒤에 글자가 이어지면 연음 등으로 달라지므로 그대로 둔다 ('닭이' [달기])
        out[i] = chr(0xAC00 + code - code % 28 + _JONG_SIMPLE[code % 28])
    return "".join(out)


def _unit(run: str) -> str:
    """숫자 뒤에 붙은 말에서 단위만: '명이' → 명, '달러를' → 달러, '개국' → 개국. 아는 단위가 아니면 ''."""
    for u in sorted({*NATIVE_COUNTERS, *SINO_COUNTERS}, key=len, reverse=True):
        if run.startswith(u) and _TAIL.match(run[len(u):]):
            return u
    return ""


def number(m: re.Match) -> str:
    """정수 하나와 바로 뒤의 말 → 읽는 말. 확실히 고유어로 세는 단위일 때만 고유어, 나머지는 모두 한자어."""
    n, gap, run = _num(m[1]), m[2], m[3]
    before, after = m.string[max(0, m.start() - 12):m.start()].rstrip(), m.string[m.end():]
    u = _unit(run); rest = run[len(u):]
    if not run:
        return sino(n) + gap
    if not u:
        return sino(n) + gap + run
    if u == "번째" and n == 1:
        return "첫 번째" + rest
    count = 0 < n <= NATIVE_COUNTERS.get(u, 0)
    if u == "번" and before.endswith(_ORDINAL_BEFORE) or u == "시" and n > 24:
        count = False
    if u == "대" and (n % 10 == 0 or gap and re.match(r"\s*\d", after) or not rest and re.match(_BIG, after)):  # 20대(나이) · 3 대 2 · 3대 지수
        count = False
    if u == "주" and n == 1 and (not rest or rest[0] in "당씩를가에의"):
        count = True  # 1주당 → 한 주당
    return (native(n) if count else sino(n)) + " " + u + rest


# 대본에 이미 한글로 적힌 '서른 달러' 도 바로잡는다
_WRONG = re.compile(r"(?<![가-힣])(열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)(하나|한|둘|두|셋|세|넷|네|다섯|여섯|일곱|여덟|아홉)?\s*(?=(?:달러|유로|위안|퍼센트|포인트|기가바이트|억|조\s?(?:원|달러)|만\s?(?:원|달러|명)|천\s?(?:원|달러|명)))")


def _to_sino(m: re.Match) -> str:
    ones = {v: k for k, v in _PRENOUN.items()}
    t = "스물" if m[1] == "스무" else m[1]
    return sino(_NATIVE_TENS.index(t) * 10 + (_NATIVE_ONES.index(ones.get(m[2], m[2])) if m[2] else 0)) + " "


def spoken(text: str) -> str:
    """자막 글 → TTS 가 읽을 말. 숫자가 없는 문장은 기호만 정리한다."""
    t = text.replace("\n", " ")
    t = re.sub(r"[ㅋㅎㅠㅜ]{2,}", "", t)  # ㅋㅋ·ㅠㅠ 는 읽지 않는다
    # 범위 3~5개 → 세 개에서 다섯 개, 3~5% → 삼에서 오 퍼센트 (물결표를 그냥 지우면 35가 된다)
    t = re.sub(r"(?<![\d.,])(\d[\d,]*)\s*[~∼～]\s*(\d[\d,]*)(\s*)([가-힣]+)", lambda m: f"{m[1]}{u}에서 {m[2]}{m[3]}{m[4]}" if (u := _unit(m[4])) in NATIVE_COUNTERS else f"{m[1]}에서 {m[2]}{m[3]}{m[4]}", t)
    t = re.sub(r"(?<=[\d가-힣%])\s*[~∼～]\s*(?=\d)", "에서 ", t)
    t = re.sub(r"(?<![\w%.])([-−–+])(?=\d)", lambda m: "플러스 " if m[1] == "+" else "마이너스 ", t)
    t = re.sub(r"[~♡♥★☆]+", "", t)
    # 6·25 → 육이오, 10·15 대책 → 십일오, 12·12 → 십이십이
    t = re.sub(r"(?<![\d.,])(\d{1,2})·(\d{1,2})(?![\d.])", lambda m: sino(int(m[1])) + (sino(int(m[2])) if m[1] == m[2] or m[2][-1] == "0" else "".join(_SINO_DIGITS[int(d)] for d in m[2])), t)
    t = t.replace("…", ", ").replace("...", ", ").replace("·", ", ")

    # D+61 / D-3
    t = re.sub(r"\bD\s*([+-])\s*(\d+)", lambda m: f"디 {'플러스' if m[1] == '+' else '마이너스'} {sino(int(m[2]))}", t)
    # 시각 14:02 → 열네 시 이 분 (24시간제는 그대로 읽는다)
    t = re.sub(r"(\d{1,2}):(\d{2})", lambda m: f"{native(int(m[1]))} 시" + (f" {sino(int(m[2]))} 분" if int(m[2]) else ""), t)
    # 날짜: 12월 14일, 2024년
    t = re.sub(r"(\d{1,2})\s*월", lambda m: month(int(m[1])), t)
    # 소수 + 단위/기호
    t = re.sub(r"(\d+\.\d+)(?:\s*(kg|cm|mm|nm|ml|cc|km|GW|MW|kW|g|m|W|V|%)(?![A-Za-z]))?(?:(?=([가-힣]+)))?",
               lambda m: _decimal(m[1]) + (" " + UNITS[m[2]] if m[2] else " " if m[3] and _unit(m[3]) else ""), t)
    # 영문 단위·% (정수)
    t = re.sub(r"(\d[\d,]*)\s*(kg|cm|mm|nm|ml|cc|km|GW|MW|kW|g|m|W|V|%)(?![A-Za-z])", lambda m: f"{sino(_num(m[1]))} {UNITS[m[2]]}", t)
    # 'No.7', '#7' → 칠 번
    t = re.sub(r"(?:No\.?|#)\s*(\d+)", lambda m: f"{sino(int(m[1]))} 번", t)

    t = re.sub(r"(?<![\d.,])1(?=[만천]\s*(?:[가-힣\d]|$))", "", re.sub(r"(?<![\d.,])1(?=만\s*\d|천\s*\d)", "", t))  # 1만 명 → 만 명, 1천여 → 천여
    t = re.sub(r"(\d+(?:,\d{3})*)(\s*)([가-힣]*)", number, t)
    t = _WRONG.sub(_to_sino, t)
    t = pronounce_finals(t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    t = re.sub(r",(\s*,)+", ",", t)
    return t.strip(" ,")


def tokens(text: str) -> list[tuple[str, int]]:
    """글 속의 '정수+한글' 토막들 → [(토막, 수)]. 소수는 읽는 법이 하나뿐이라 뺀다."""
    return [(m[0], _num(m[1])) for m in re.finditer(r"(?<![\d.,A-Za-z])(\d[\d,]*)(?!\.\d)\s?[가-힣]+", text)]


def same_number(tok: str, n: int, said: str) -> bool:
    """said 가 정말 tok 을 읽은 말인가: 같은 수의 고유어·한자어 가운데 하나 + 뒤에 붙은 말 그대로."""
    tail = re.sub(r"^[\d,]+\s?", "", tok); flat = said.replace(" ", "")
    return any(flat == f + tail for f in {sino(n), native(n), native(n, False)})
