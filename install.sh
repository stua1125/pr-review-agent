#!/usr/bin/env bash
#
# pr-review-agent 설치 스크립트 (팀원용).
# - 의존성 확인 (gh, claude, python3)
# - review-pr 스킬을 ~/.claude/skills 에 설치 (현재 clone 경로를 자동 주입)
#
# 사용: 레포를 clone한 디렉터리에서  ./install.sh
set -euo pipefail

PRA_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "pr-review-agent 위치: $PRA_HOME"

echo "== 의존성 확인 =="
ok=1
command -v gh      >/dev/null 2>&1 && echo "  gh      OK ($(gh --version | head -1))"      || { echo "  gh 없음 (https://cli.github.com)"; ok=0; }
command -v claude  >/dev/null 2>&1 && echo "  claude  OK"                                   || { echo "  claude(Claude Code) 없음"; ok=0; }
command -v python3 >/dev/null 2>&1 && echo "  python3 OK ($(python3 --version))"            || { echo "  python3 없음"; ok=0; }
if [ "$ok" -eq 1 ]; then
  gh auth status >/dev/null 2>&1 && echo "  gh 로그인 OK" || echo "  ! gh 로그인 필요: gh auth login (그리고 gh auth refresh -s repo)"
fi

echo "== review-pr 스킬 설치 =="
SKILL_DST="$HOME/.claude/skills/review-pr"
mkdir -p "$SKILL_DST"
sed "s|__PRA_HOME__|$PRA_HOME|g" "$PRA_HOME/skill/review-pr/SKILL.md" > "$SKILL_DST/SKILL.md"
echo "  설치됨: $SKILL_DST/SKILL.md (경로 $PRA_HOME 주입)"

echo
echo "완료. Claude Code에서 '/review-pr <PR번호>' 로 사용하세요."
echo "(resolve 권한이 없으면: gh auth refresh -s repo)"
