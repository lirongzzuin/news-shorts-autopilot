#!/bin/zsh
# 무인 실행: run.sh morning|evening|event|deep|weekly|collect|guard|spare|check   (launchd → ~/Applications/AiMoney.app → 여기. scripts/install.sh)
cd "$(dirname "$0")/.."; SLOT=${1:-evening}; mkdir -p logs data; LOG=logs/$(date +%Y%m%d_%H%M)_$SLOT.log
exec >>$LOG 2>&1
[[ $SLOT == collect ]] && { ./am collect; exit $?; }   # 기사 모으기·종가 기록 (외장 SSD 가 없어도 됨)
[[ $SLOT == guard ]] && { ./am guard; exit $?; }       # 공개 시각 앞뒤 점검: 예약 확인, 못 올린 완성본 다시 올리기
ROOTS=(/Volumes/Archive/aimoney /Volumes/ExtSSD/aimoney); PY=$HOME/filmcraft/.venv/bin/python   # 저장 경로: 주(외장 하드) · 예비(외장 SSD). config [storage] 와 같아야 한다 (시험이 확인)
typeset -A NM=(morning "아침 쇼츠(07:40)" evening "저녁 쇼츠(20:30)" event "미국 지표 속보" deep "토요일 롱폼(11:00)" weekly "일요일 롱폼(18:00)"); WHAT=${NM[$SLOT]:-영상}
once() { [[ $SLOT == event ]] && return   # 지표 속보는 없는 날이 많아 따로 알리지 않는다
  [[ "$(cat data/told_$1 2>/dev/null)" == "$(date +%F)" ]] && return; date +%F > data/told_$1; ./am tell "$2"; }
mounted() { /sbin/mount | /usr/bin/grep -q " ${1:h} "; }   # mount 목록은 권한 없이 볼 수 있다
# 읽기 시험: 권한이 없으면 macOS 가 허용 창을 띄운 채 읽기를 멈춰 세운다 → 45초만 시험한다 (잠든 하드가 깨어나는 시간 포함)
readable() { $PY -c "import glob;open(sorted(glob.glob('$1/music/[a-z]*.mp3'))[0],'rb').read(9)" & local T=$!
  for _ in {1..45}; do kill -0 $T 2>/dev/null || break; sleep 1; done
  if kill -0 $T 2>/dev/null; then kill -9 $T 2>/dev/null; return 1; fi; wait $T; }
# 주 경로를 먼저 쓴다. 1분 30초를 기다려도 못 쓰면 예비 경로로 간다. 둘 다 안 되면 5분까지 다시 본다 (잠깐 끊긴 경우)
SSD=""
for i in {1..10}; do
  mounted $ROOTS[1] && readable $ROOTS[1] && { SSD=$ROOTS[1]; break; }
  (( i >= 4 )) && mounted $ROOTS[2] && readable $ROOTS[2] && { SSD=$ROOTS[2]; break; }
  sleep 30
done
if [[ -z $SSD ]]; then
  if mounted $ROOTS[1] || mounted $ROOTS[2]; then once perm_$SLOT "❌ 올라가지 않아요: 오늘 $WHAT"$'\n\n'"이유: 맥이 외장 디스크 읽기를 막고 있어요"$'\n'"할 일: 화면의 'AiMoney' 접근 요청 창에서 허용, 또는 시스템 설정 → 개인정보 보호 및 보안 → 전체 디스크 접근 권한에 ~/Applications/AiMoney.app 추가"; echo "권한 없음"; exit 4; fi
  once ssd_$SLOT "❌ 올라가지 않아요: 오늘 $WHAT"$'\n\n'"이유: 외장 하드와 외장 SSD 가 모두 연결돼 있지 않아요"$'\n'"할 일: 외장 하드 독의 전원과 선, 외장 SSD 의 선을 확인해 주세요. 연결되면 다음 영상부터 자동으로 만들어요"; exit 3
fi
export AIMONEY_SSD=$SSD
[[ $SSD != $ROOTS[1] ]] && { echo "예비 경로로 동작: $SSD"; once spare_root "⚠️ 외장 하드를 쓸 수 없어 외장 SSD 로 만들고 있어요: 오늘 $WHAT"$'\n\n'"영향: 영상은 평소처럼 만들어져 올라가요"$'\n'"할 일: 외장 하드 독의 전원과 선을 확인해 주세요. 계속 반복되면 Claude 에게 이 알림을 보여 주세요"; }
echo "저장 경로 읽기 정상: $SSD $(date +%T)"; if [[ $SLOT == check ]]; then   # 자동 실행 환경 점검: 저장 경로 쓰기, 음성, 로그인
  ./am status
  $PY -B -c "
import time; from pathlib import Path; from aimoney import produce, voice
d = Path('$SSD/work/check'); d.mkdir(parents=True, exist_ok=True); t = time.time(); r = produce.speak_scene(['자동 실행 점검입니다.', '목소리가 잘 나옵니다.'], d / 'c'); print('음성', [round(x[1], 1) for x in r], '엔진', 'qwen' if voice._w else '기본', round(time.time() - t), '초'); voice.stop()"
  echo "점검 끝"; exit 0
fi
DONE=data/ran_$SLOT; [[ "$(cat $DONE 2>/dev/null)" == "$(date +%F)" ]] && { echo "오늘 이미 실행함"; exit 0; }
# 육아 채널이 제작 중이면 기다린다 (메모리 16GB). 지표 속보는 늦으면 뜻이 없어 15분만
W=60; [[ $SLOT == event ]] && W=15
for _ in {1..$W}; do [[ -d $HOME/filmcraft/data/auto.lock ]] || break; sleep 60; done
if [[ $SLOT == spare ]]; then   # 예비 쇼츠를 2편까지 채워 둔다 (새 영상을 끝내 만들지 못한 날 대신 올린다)
  N=($SSD/spare/2*/package.json(N)); (( $#N >= 2 )) && { echo "예비 영상 충분"; exit 0; }
  /usr/bin/caffeinate -i ./am make --slot evening --spare; exit $?
fi
ARGS=(--slot $SLOT); [[ $SLOT == weekly || $SLOT == deep ]] && ARGS+=(--long)
AIMONEY_AGAIN=1 /usr/bin/caffeinate -i ./am make $ARGS; RC=$?   # AGAIN=1: 실패하면 한 번 더 만든다고 알린다
if [[ $RC == 1 || ( $RC != 0 && $RC != 143 && $SLOT != event ) ]]; then echo "== 3분 뒤 한 번 더"; sleep 180; /usr/bin/caffeinate -i ./am make $ARGS; RC=$?; fi
[[ $SLOT == event && $RC == 3 ]] && exit 0   # 발표가 없던 날 (21:50 에 없으면 22:50 에 다시 본다)
date +%F > $DONE
[[ $RC != 0 && $SLOT != event ]] && ./am rescue $SLOT   # 두 번 다 실패 → 예비 영상
# 이용 허락된 인물 영상이 새로 있으면 수요일에 한 편 더 (비공개로만 올리고 확인을 기다림)
# 저녁 쇼츠가 완성되고도 못 올라갔으면(로그인 풀림 등) 건너뛴다: 이 제작이 도는 동안에는 점검(guard)이 '제작 중'으로 보고 다시 올리지 않는다 (2026-12-30)
if [[ $SLOT == evening && $(date +%u) == 3 ]]; then
  if $PY -B -c "import sys; from aimoney import __main__ as m; sys.exit(0 if m.waiting('evening') else 1)"; then echo "인물 영상 건너뜀: 저녁 쇼츠가 아직 올라가지 않음"; else ./am make --slot evening --voice; fi
fi
[[ $SLOT == evening ]] && /usr/bin/tar czf $SSD/backup/state_$(date +%u).tgz data config 2>/dev/null
# 예비 경로(외장 SSD)에 음악·배경·사진·예비 영상의 사본을 맞춰 둔다 (하드가 없는 날에도 그대로 만들 수 있게). 주 경로로 돌았을 때만
if [[ $SLOT == evening && $SSD == $ROOTS[1] ]] && mounted $ROOTS[2]; then
  mkdir -p $ROOTS[2]; for d in bg model music tools media spare backup; do [[ -d $SSD/$d ]] && /usr/bin/rsync -rt --delete --modify-window=2 --exclude='._*' --exclude='.DS_Store' $SSD/$d $ROOTS[2]/ ; done; echo "예비 경로 사본 맞춤 $(date +%T)"
fi
exit $RC
