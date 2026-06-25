# pr-review-agent

PR 셀프리뷰를 **Claude Code 세션(채팅) 안에서** 가속하는 도구. wantedlab/wanteddev PR 대상.

PR에 달린 AI 리뷰어(CodeRabbit) 코멘트를 Claude 독립 리뷰와 **크로스체크**하여 코멘트별로
`fix` / `reply-only` / `dismiss`를 분류한다. 결과를 한 덩어리 요약으로 보고, 합의 + 고신뢰 건은
답변(reply) + 대화 종료(resolve)를 처리한다. 애매하거나 코드 수정이 필요한 건만 사람이 판단.

목표: PR당 셀프 코드리뷰 시간 30분 → 20분.

> 인터페이스는 **Claude Code 세션(채팅)** 이다. tmux 화면 분할은 쓰지 않는다 — 판단에 필요한 건
> 결국 한 덩어리 요약(요약 + 수정 여부 + 답변 초안)이라 채팅 한 곳에 표시하는 게 낫다.

## 구성

```
pra/
  config.py     설정 로드, AI-bot 판정
  gh.py         GitHub I/O (gh + GraphQL): 수집·정규화, reply, resolve
  llm.py        Claude Code headless 래퍼 (claude -p → JSON)
  pipeline.py   fetch → review → triage → execute (+ audit, metrics)
  __main__.py   CLI
config.json     설정
```

## 사전 준비 (1회)

```bash
gh auth status                       # 로그인 확인
gh auth refresh -s repo              # resolve에 Contents read/write 필요
```

Claude Code(`claude` CLI)가 로그인돼 있어야 한다. 추가 API 키 불필요.

## 팀원 설치 (배포)

각 팀원이 자기 머신에서 1회 설치한다. 도구에는 비밀값이 없고, 각자 **자신의** gh/claude
자격증명으로 동작한다(작성자 계정을 쓰지 않는다). 리뷰 대상 레포는 clone하지 않아도 된다 —
`gh` API로 diff/코멘트를 가져온다.

```bash
git clone <이 레포 URL> ~/Dev/pr-review-agent   # 위치는 자유
cd ~/Dev/pr-review-agent
./install.sh                                     # 의존성 확인 + review-pr 스킬 설치(clone 경로 자동 주입)
gh auth login && gh auth refresh -s repo         # (필요 시) 로그인 + resolve 권한
```

전제: 팀원이 ① 이 레포에 접근 가능(공개 또는 collaborator), ② 대상 PR 레포 접근 권한,
③ Claude Code 구독 보유. 셋 다 각자 계정 기준이다.

## 사용

### Claude Code 채팅에서 (권장)

```
/review-pr 1234            (또는 "1234번 PR 리뷰해줘, ennoia-server-framework")
```

→ Claude가 파이프라인을 돌려 **한 덩어리 요약**(코멘트별 판단·확신도·답변 초안 + Claude 단독 발견)을
채팅에 표시하고, "1번 답변 달고 resolve해줘" 식으로 채팅에서 처리한다.

### CLI 직접 (텍스트 출력)

```bash
# dry-run (GitHub 변경 없음)
python -m pra run 1234 -R wanteddev/ennoia-server-framework

# PR 생성 직후 호출 → CodeRabbit 리뷰가 달릴 때까지 대기 후 진행 (최대 10분)
python -m pra run 1234 -R wanteddev/ennoia-server-framework --wait

# 고신뢰 AI-bot 코멘트 자동 reply+resolve
python -m pra execute 1234 -R wanteddev/ennoia-server-framework --apply

# 단계별
python -m pra fetch 1234 -R owner/repo
python -m pra review 1234 -R owner/repo
python -m pra triage 1234 -R owner/repo
```

## 안전 규칙

- 사람(팀원) 리뷰어 thread는 **절대 자동 resolve하지 않는다**. `ai_bots` 등록 봇 또는 `[bot]`
  계정 스레드만 자동 처리 대상.
- `fix` 분류(코드 수정 필요)는 자동 적용하지 않고 사람 큐로.
- `confidence < confidence_threshold`(기본 0.8)는 사람 큐로.
- `--apply` 없이는 dry-run (액션 미수행).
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

`execute` 실행마다 `metrics.csv`에 기록: 봇 스레드 수, AUTO/HUMAN 분류 수, 제3의견 수, 실제 적용 수,
소요시간. before/after 비교로 단축 효과를 측정한다.

## 한계

- review thread/comment 페이지네이션은 각 100/50개까지 (대형 PR은 추후 확장).
- `fix` 자동 적용은 미구현 (의도적). 수정 계획만 제시.
- PR-Agent는 비활성 (config로 활성화 시 LLM 백엔드 연결 필요).
