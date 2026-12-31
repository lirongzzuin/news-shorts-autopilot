#!/bin/zsh
# 자동 실행 켜기 / 끄기:  install.sh  |  install.sh --off
cd "$(dirname "$0")/.."; ROOT=$PWD; LA=$HOME/Library/LaunchAgents; U=gui/$(id -u); APP=$HOME/Applications/AiMoney.app
for s in morning evening event weekly deep collect guard spare; do launchctl bootout $U/com.aimoney.$s 2>/dev/null; rm -f $LA/com.aimoney.$s.plist; done
[[ $1 == --off ]] && { echo "자동 실행을 껐어요"; exit 0; }
if [[ ! -x $APP/Contents/MacOS/AiMoney ]]; then   # 다시 빌드하면 권한이 풀리므로 없을 때만
  mkdir -p $APP/Contents/MacOS; clang -O2 -o $APP/Contents/MacOS/AiMoney scripts/launcher/main.c || exit 1
  cat > $APP/Contents/Info.plist <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.aimoney.runner</string><key>CFBundleName</key><string>AiMoney</string><key>CFBundleExecutable</key><string>AiMoney</string><key>CFBundlePackageType</key><string>APPL</string><key>LSUIElement</key><true/><key>NSRemovableVolumesUsageDescription</key><string>영상 재료와 완성본이 외장 SSD 에 있습니다.</string></dict></plist>
P
  codesign -s - -f --identifier local.aimoney.runner $APP
fi
T() { print "<dict>${3:+<key>Weekday</key><integer>$3</integer>}<key>Hour</key><integer>$1</integer><key>Minute</key><integer>$2</integer></dict>"; }
mk() { cat > $LA/com.aimoney.$1.plist <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.aimoney.$1</string>
<key>ProgramArguments</key><array><string>$APP/Contents/MacOS/AiMoney</string><string>$1</string></array>
<key>StartCalendarInterval</key><array>$2</array>${3:+<key>RunAtLoad</key><true/>}
<key>StandardOutPath</key><string>$ROOT/logs/launchd.log</string><key>StandardErrorPath</key><string>$ROOT/logs/launchd.log</string>
</dict></plist>
P
launchctl bootstrap $U $LA/com.aimoney.$1.plist && echo "켜짐: $1"; }
mk morning "$(T 6 55)"                       # 미국 장 마감(겨울 06:00 · 여름 05:00)과 FOMC(04:00 / 03:00) 뒤
mk evening "$(T 19 40)"                      # 한국 장 마감·유럽 장 소식 정리 → 21시 공개, 미국 지표·개장 전
E=""; for d in 1 2 3 4 5; do E+="$(T 21 50 $d)$(T 22 50 $d)"; done
mk event "$E"                                # 미국 08:30 지표(여름 21:30 · 겨울 22:30) 20분 뒤. 큰 발표가 없으면 아무것도 안 함
mk deep "$(T 8 0 6)"                          # 토요일 11:00 공개 깊이 보기
mk weekly "$(T 15 0 0)"                       # 일요일 18:00 공개 주간 정리
mk collect "$(T 0 10)$(T 10 0)$(T 13 0)$(T 16 40)$(T 18 30)"   # 기사 모으기(국내 RSS 는 하루치만 남음) + 한국·미국 종가 기록
mk guard "$(T 7 0)$(T 7 25)$(T 10 40 6)$(T 11 15 6)$(T 17 40 0)$(T 18 15 0)$(T 20 55)$(T 21 15)" onload   # 공개 앞(예약됐나) · 뒤(정말 공개됐나) 점검. 맥이 켜질 때도 한 번 (꺼져 있던 동안 놓친 것 복구)
mk spare "$(T 13 30)"                        # 예비 쇼츠가 2편보다 적으면 한 편 만든다
