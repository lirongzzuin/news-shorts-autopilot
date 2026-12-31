#!/bin/zsh
# 설명용 3D 장면(HBM·GPU·웨이퍼…)을 외장 SSD 에 한 번만 렌더한다 (있으면 건너뜀). 사용: models.sh [이름...]
cd "$(dirname "$0")/.."; N=150; LIST=${*:-hbm gpu wafer rack power blocks scale basket euv}; B=/Applications/Blender.app/Contents/MacOS/Blender
for S in "1920 1080" "1080 1920"; do W=${S% *}; H=${S#* }
  for k in ${=LIST}; do
    D=${AIMONEY_SSD:-/Volumes/Archive/aimoney}/model/${W}x${H}/$k; [[ -f $D/.done ]] && continue
    mkdir -p $D || exit 1
    nice -n 5 $B -b -P blender/models.py -- $k $D $W $H $N >logs/model_${W}_$k.log 2>&1
    if [[ -f $D/0$N.jpg && -f $D/parts.json ]]; then echo $N > $D/.done; echo "$W $k 완료 $(date +%T)"; else echo "$W $k 실패: logs/model_${W}_$k.log"; fi
  done
done; echo ALL_DONE
