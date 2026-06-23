# pr-review-agent

로컬 tmux 기반 PR 셀프리뷰 가속 에이전트. wantedlab private 레포 대상.

PR에 달린 AI 리뷰어(CodeRabbit) 코멘트를 Claude 독립 리뷰와 **크로스체크**하여
코멘트별로 `fix` / `reply-only` / `dismiss`를 분류한다. 합의 + 고신뢰 건은
자동으로 reply + resolve하고, 애매하거나 코드 수정이 필요한 건만 사람에게 남긴다.

목표: PR당 셀프 코드리뷰 시간 30분 → 20분.

## 구성

```
pra/
  config.py     설정 로드, AI-bot 판정
  gh.py         GitHub I/O (gh CLI + GraphQL): 수집·정규화, reply, resolve
  llm.py        Claude Code headless 래퍼 (claude -p → JSON)
  pipeline.py   fetch → review → triage → execute (+ audit, metrics)
  __main__.py   CLI
bin/review      tmux 런처 (PR당 4 패널 병렬)
config.json     설정
```

## 사전 준비 (1회)

```bash
gh auth status                       # 로그인 확인
gh auth refresh -s repo              # resolve에 Contents read/write 필요
gh extension install agynio/gh-pr-review   # (선택) 보조
brew install tmux
ln -sf "$PWD/bin/review" /usr/local/bin/review   # 전역 호출
```

Claude Code(`claude` CLI)가 로그인되어 있어야 한다. 추가 API 키 불필요.

## 사용

```bash
# 대상 레포 디렉터리에서 (repo 자동 감지)
review 1234                # tmux 4패널, dry-run
review 1234 --apply        # 고신뢰 AI-bot 코멘트 자동 reply+resolve

# tmux 없이 단일 프로세스로
python -m pra run 1234 -R wantedlab/laas-playground-api-server          # dry-run
python -m pra run 1234 -R wantedlab/laas-playground-api-server --apply  # 적용

# 단계별
python -m pra fetch 1234 -R owner/repo
python -m pra review 1234 -R owner/repo
python -m pra triage 1234 -R owner/repo
python -m pra execute 1234 -R owner/repo [--apply]
```

## 안전 규칙

- 사람(팀원) 리뷰어가 단 thread는 **절대 자동 resolve하지 않는다**. `ai_bots`에 등록된
  봇 또는 `[bot]` 계정 스레드만 자동 처리 대상.
- `fix` 분류(코드 수정 필요)는 자동 적용하지 않고 사람 큐로 보낸다.
- `confidence < confidence_threshold`(기본 0.8)는 사람 큐로.
- `--apply` 없이는 dry-run (액션 미수행, 표만 출력).
- 모든 판정·액션은 `audit/<repo>__<pr>-<ts>.jsonl`에 기록된다.

## 설정 (config.json)

| 키 | 설명 |
|----|------|
| `default_repo` | 기본 repo (owner/name). 비우면 자동 감지 |
| `confidence_threshold` | 자동 처리 최소 confidence (기본 0.8) |
| `ai_bots` | 자동 처리 대상 봇 login 목록 |
| `enable_claude` | Claude 독립 리뷰 on/off |
| `enable_pr_agent` | PR-Agent 3번째 리뷰어 (현재 off, 플러그인 예약) |
| `claude_model` | Claude 모델 지정 (비우면 기본) |
| `reply_footer` | 자동 reply 하단 푸터 (비우면 없음) |

## 메트릭

`execute` 실행마다 `metrics.csv`에 기록: 봇 스레드 수, AUTO/HUMAN 분류 수,
제3의견 수, 실제 적용 수, 소요시간. before/after 비교로 단축 효과를 측정한다.

## 한계

- review thread/comment 페이지네이션은 각 100/50개까지 (대형 PR은 추후 확장).
- `fix` 자동 적용은 미구현 (의도적). 수정 계획만 제시.
- PR-Agent는 비활성 (config로 활성화 시 LLM 백엔드 연결 필요).
