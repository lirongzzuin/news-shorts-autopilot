#!/bin/zsh
# 3D 배경을 외장 SSD 에 한 번만 렌더한다 (있으면 건너뜀). 사용: backgrounds.sh [가로 세로]
cd "$(dirname "$0")/.."; W=${1:-1080}; H=${2:-1920}; OUT=${AIMONEY_SSD:-/Volumes/Archive/aimoney}/bg/${W}x${H}; N=180
B=/Applications/Blender.app/Contents/MacOS/Blender
for k in chip coin network bars globe server; do
  [[ -f $OUT/$k/.done ]] && continue
  mkdir -p $OUT/$k || exit 1
  nice -n 5 $B -b -P blender/loops.py -- $k $OUT/$k $W $H $N >logs/blender_$k.log 2>&1
  if [[ -f $OUT/$k/$(printf %04d $N).jpg ]]; then echo $N > $OUT/$k/.done; echo "$k 완료 $(date +%T)"; else echo "$k 실패: logs/blender_$k.log"; fi
done
echo ALL_DONE
