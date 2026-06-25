---
name: review-pr
description: PR 셀프리뷰를 Claude Code 세션(채팅) 안에서 처리한다. CodeRabbit 코멘트를 Claude 독립 리뷰와 크로스체크해 코멘트별 fix/reply/dismiss로 분류한 한 덩어리 요약을 채팅에 표시하고, 사용자 확인을 받아 답변(reply)·대화 종료(resolve)를 채팅에서 바로 실행한다. 사용자가 "PR 리뷰", "셀프리뷰", "리뷰 에이전트 돌려줘", "review-pr", PR 번호와 함께 코드리뷰 자동화를 요청할 때 사용한다.
---

# review-pr

`__PRA_HOME__` 도구를 헤드리스로 돌려, 지정 PR의 리뷰 결과를 **이 채팅에 한 덩어리 요약으로
표시**하고, 사용자가 채팅에서 처리(답변/종료)까지 끝내게 한다. tmux/창 분할은 쓰지 않는다.

엔진: CodeRabbit 코멘트 + Claude 독립 리뷰 크로스체크 → 코멘트별 fix/reply/dismiss + confidence +
답변 초안. AI-bot 스레드 + confidence>=0.8 건은 자동 처리 후보, 나머지는 사람 판단.

## 1. 입력 파싱

- PR 번호 (필수). 없으면 사용자에게 묻는다.
- repo (owner/repo). PR 번호만으로는 모호하므로 확정한다:
  - 사용자가 명시 → 사용. 직전 대화에서 확정됨 → 사용. 둘 다 없으면 묻는다. (GitHub org `wanteddev`)
- `--wait` 여부: PR을 막 생성한 직후라 CodeRabbit 리뷰가 아직 안 달렸으면 `--wait`를 붙인다.

## 2. 실행 (dry-run)

도구 디렉터리에서 전체 파이프라인을 dry-run으로 돌린다(GitHub 변경 없음):

```bash
cd __PRA_HOME__ && python -m pra run <PR번호> -R <owner/repo>
```

PR 생성 직후라 CodeRabbit을 기다려야 하면 `--wait`를 붙인다(완료 감지 후 진행, 최대 10분):

```bash
cd __PRA_HOME__ && python -m pra run <PR번호> -R <owner/repo> --wait
```

같은 PR 재실행으로 stale 캐시가 우려되면 먼저 비운다:

```bash
rm -rf __PRA_HOME__/.cache/*__<PR번호>
```

## 3. 채팅에 한 덩어리 요약 표시

`.cache/<repo>__<pr>/triage.json`(과 fetch.json)을 읽어 아래 한 블록으로 정리한다:

- 헤더: `PR #<번호> 리뷰 요약 — <repo>` / CodeRabbit N건 · Claude 크로스체크 · 오탐 수
- 표: `# | 위치(file:line) | 판단(수정 필요/답변/무시) | 확신도 | Claude 동의 | 한 줄 요약`
- 제3의견(Claude 단독 발견)
- 권장 액션 1줄 + 각 항목 답변 초안은 요청 시 펼침

## 4. 채팅에서 처리 (사용자 확인 후 실제 쓰기)

코멘트별로 어떻게 할지 묻고, 확인받은 것만 실행한다.

- 게이트가 AUTO로 판정한 건 일괄 적용:
  ```bash
  cd __PRA_HOME__ && python -m pra execute <PR번호> -R <owner/repo> --apply
  ```
- 특정 스레드만: triage.json의 thread_id와 reply_draft로 python에서
  `from pra import gh; gh.reply_thread(thread_id, body); gh.resolve_thread(thread_id)` 호출.

## 5. 마무리

처리한 스레드/남긴 항목을 채팅에 요약한다. 모든 액션은 `__PRA_HOME__/audit/`와
`metrics.csv`에 기록된다.

## 안전 규칙

- 사람(팀원) 리뷰어 스레드는 자동 resolve 금지. AI-bot 스레드만 자동 처리 대상.
- `fix` 분류(코드 수정 필요)는 자동 적용하지 않는다. 답변/종료는 사용자 지시 시에만.
- 실제 GitHub 쓰기(reply/resolve)는 사용자 확인 후에만. 기본은 dry-run.
