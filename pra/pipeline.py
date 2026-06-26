"""파이프라인: fetch → review → triage → execute.

각 단계는 캐시 파일을 통해 느슨하게 결합되어, tmux 패널에서 병렬로
실행하더라도 선행 산출물을 기다렸다가 이어서 동작한다.
"""
import csv
import json
import os
import time

from . import config, gh, llm, util


# --------------------------------------------------------------------------
# 0) WAIT: CodeRabbit 리뷰가 달릴 때까지 폴링 (PR 생성 직후 호출용)
# --------------------------------------------------------------------------
def wait_for_coderabbit(repo, pr, cfg):
    """CodeRabbit 리뷰 완료를 감지할 때까지 폴링.

    완료 신호: coderabbitai 요약 코멘트에 완료 마커(Actionable comments posted: /
    No actionable comments were generated)가 포함되면 완료로 본다.
    폴백: 봇 리뷰 스레드 수가 직전 폴링과 동일하면(안정화) 완료로 간주.
    timeout 시 현재 상태로 진행(False 반환).
    """
    interval = cfg.get("poll_interval", 15)
    timeout = cfg.get("poll_timeout", 600)
    grace = cfg.get("wait_grace_seconds", 60)
    markers = cfg.get("coderabbit_done_markers", [])
    start = time.time()
    prev = -1
    while True:
        comments = gh.fetch_issue_comments(repo, pr)
        cr_comments = [c for c in comments
                       if config.is_ai_bot((c.get("author") or {}).get("login"), cfg)]
        # 완료 마커 → 즉시 진행
        if any(any(m in c.get("body", "") for m in markers) for c in cr_comments):
            print("[wait] CodeRabbit 리뷰 완료 감지 ({}s)".format(int(time.time() - start)))
            return True
        threads = gh.fetch_threads(repo, pr)
        bot = [t for t in threads if config.is_ai_bot(t["author"], cfg)]
        elapsed = time.time() - start
        # CodeRabbit 활동이 전혀 없고 grace 경과 → 미설정/안 옴으로 보고 진행
        if not cr_comments and not bot and elapsed > grace:
            print("[wait] CodeRabbit 활동 없음 ({}s) — 대기 종료, 진행".format(int(elapsed)))
            return False
        # 봇 스레드 수 안정화 → 완료로 간주
        if bot and len(bot) == prev:
            print("[wait] 봇 스레드 안정화 — 진행 ({}건)".format(len(bot)))
            return True
        prev = len(bot)
        if elapsed > timeout:
            print("[wait] timeout({}s) — 현재 상태로 진행".format(timeout))
            return False
        print("[wait] CodeRabbit 대기 중... ({}s, 봇 스레드 {})".format(int(elapsed), len(bot)))
        time.sleep(interval)


# --------------------------------------------------------------------------
# 1) FETCH: GitHub에서 수집 → 정규화
# --------------------------------------------------------------------------
def cmd_fetch(repo, pr, cfg, wait=False):
    if wait:
        wait_for_coderabbit(repo, pr, cfg)
    meta = gh.fetch_meta(repo, pr)
    diff = gh.fetch_diff(repo, pr)
    checks = gh.fetch_checks(repo, pr)
    threads = gh.fetch_threads(repo, pr)

    bot_threads = [t for t in threads if config.is_ai_bot(t["author"], cfg)]
    human_threads = [t for t in threads if not config.is_ai_bot(t["author"], cfg)]

    bundle = {
        "repo": repo, "pr": pr,
        "title": meta.get("title"), "url": meta.get("url"),
        "head": meta.get("headRefName"), "base": meta.get("baseRefName"),
        "diff": diff,
        "checks": checks,
        "threads": threads,
        "bot_threads": bot_threads,
        "human_threads": human_threads,
        "fetched_at": util.now_iso(),
    }
    path = util.cache_path(cfg, repo, pr, "fetch.json")
    util.write_json(path, bundle)

    print("[data] {} #{} — {}".format(repo, pr, meta.get("title")))
    print("[data] review threads: {} (bot {}, human {}), CI checks: {}".format(
        len(threads), len(bot_threads), len(human_threads), len(checks)))
    print("[data] -> {}".format(path))
    return bundle


# --------------------------------------------------------------------------
# 2) REVIEW: Claude 독립 리뷰 (크로스체크 축)
# --------------------------------------------------------------------------
_REVIEW_PROMPT = """당신은 시니어 백엔드 리뷰어다. 아래 PR diff만 보고 실제 이슈를 찾아라.
대상: 버그/논리 오류, 보안, 동시성, 성능(N+1 등), 리소스 누수, 명백한 컨벤션 위반.
사소한 취향/스타일 지적은 제외한다. 확실하지 않으면 넣지 마라.

반드시 JSON 배열만 출력하라. 다른 텍스트, 마크다운, 코드펜스 금지.
각 항목 스키마:
[{"path": "파일경로", "line": 정수 또는 null, "severity": "high|med|low",
  "category": "범주", "issue": "문제 요약(한국어)", "suggestion": "수정 방향(한국어)"}]
이슈가 없으면 [] 를 출력하라.

=== PR diff ===
"""


def cmd_review(repo, pr, cfg):
    if not cfg.get("enable_claude", True):
        findings = []
    else:
        fpath = util.cache_path(cfg, repo, pr, "fetch.json")
        util.wait_for(fpath, label="fetch.json (data 단계 대기)")
        bundle = util.read_json(fpath)
        prompt = _REVIEW_PROMPT + bundle["diff"]
        findings = llm.ask_json(prompt, model=cfg.get("claude_model", ""))
        if not isinstance(findings, list):
            findings = []
    path = util.cache_path(cfg, repo, pr, "review.json")
    util.write_json(path, {"findings": findings, "reviewed_at": util.now_iso()})
    print("[claude] 독립 리뷰 findings: {}".format(len(findings)))
    for f in findings:
        print("  - [{}] {}:{} {}".format(
            f.get("severity", "?"), f.get("path", "?"), f.get("line", "?"),
            f.get("issue", "")))
    print("[claude] -> {}".format(path))
    return findings


# --------------------------------------------------------------------------
# 3) TRIAGE: 리뷰어 간 합의 + 코멘트별 분류
# --------------------------------------------------------------------------
_TRIAGE_PROMPT = """당신은 PR 셀프리뷰를 돕는 분류 에이전트다.
입력은 (A) 기존 AI 리뷰어가 단 코멘트 목록, (B) Claude의 독립 리뷰 findings, (C) PR diff 이다.

각 (A) 코멘트마다 다음을 판정하라:
- classification: "fix"(실제 코드 수정 필요) | "reply-only"(수정 불필요, 답변만) | "dismiss"(오탐/무의미)
- agreement: (B)의 findings 중 같은 위치·같은 이슈를 뒷받침하는 것이 있으면 true, 없으면 false
- confidence: 0~1 (agreement가 있으면 높게)
- reply_draft: PR에 달 한국어 답변. 간결하고 전문적으로. dismiss면 이유를, reply-only면 처리 설명을, fix면 수정 계획을 1~3문장.
- rationale: 판정 근거(한국어, 1문장)

반드시 JSON 객체만 출력하라. 다른 텍스트/마크다운/코드펜스 금지.
스키마:
{"triaged": [{"thread_id": "...", "author": "...", "path": "...", "line": 정수|null,
   "classification": "fix|reply-only|dismiss", "agreement": true|false,
   "confidence": 0.0, "reply_draft": "...", "rationale": "..."}],
 "claude_only": [{"path": "...", "line": 정수|null, "severity": "...",
   "issue": "...", "suggestion": "..."}]}
claude_only 는 (B) findings 중 어떤 (A) 코멘트와도 매칭되지 않는 '제3의견'만 넣어라.

=== (A) 기존 AI 리뷰어 코멘트 (JSON) ===
__BOT_COMMENTS__

=== (B) Claude 독립 findings (JSON) ===
__CLAUDE_FINDINGS__

=== (C) PR diff ===
__DIFF__
"""


def cmd_triage(repo, pr, cfg):
    fpath = util.cache_path(cfg, repo, pr, "fetch.json")
    rpath = util.cache_path(cfg, repo, pr, "review.json")
    util.wait_for(fpath, label="fetch.json")
    util.wait_for(rpath, label="review.json (claude 단계 대기)")
    bundle = util.read_json(fpath)
    review = util.read_json(rpath)

    bot = [{
        "thread_id": t["thread_id"], "author": t["author"],
        "path": t["path"], "line": t["line"],
        "is_resolved": t["is_resolved"], "body": t["body"],
    } for t in bundle["bot_threads"] if not t["is_resolved"]]

    if not bot:
        result = {"triaged": [], "claude_only": review.get("findings", []),
                  "triaged_at": util.now_iso()}
        path = util.cache_path(cfg, repo, pr, "triage.json")
        util.write_json(path, result)
        print("[triage] 미해결 봇 코멘트 없음. 제3의견 {}건.".format(len(result["claude_only"])))
        return result

    prompt = (_TRIAGE_PROMPT
              .replace("__BOT_COMMENTS__", json.dumps(bot, ensure_ascii=False, indent=2))
              .replace("__CLAUDE_FINDINGS__",
                       json.dumps(review.get("findings", []), ensure_ascii=False, indent=2))
              .replace("__DIFF__", bundle["diff"]))
    obj = llm.ask_json(prompt, model=cfg.get("claude_model", ""))
    if not isinstance(obj, dict):
        obj = {"triaged": [], "claude_only": []}
    obj.setdefault("triaged", [])
    obj.setdefault("claude_only", [])
    obj["triaged_at"] = util.now_iso()
    path = util.cache_path(cfg, repo, pr, "triage.json")
    util.write_json(path, obj)
    print("[triage] 분류 완료: {}건, 제3의견 {}건.".format(
        len(obj["triaged"]), len(obj["claude_only"])))
    return obj


# --------------------------------------------------------------------------
# 4) EXECUTE: 게이트 + (자동) reply/resolve + audit + metrics
# --------------------------------------------------------------------------
def _decide(item, bundle, cfg):
    """게이트 판정 → ('AUTO'|'HUMAN', 사유)."""
    thr = cfg.get("confidence_threshold", 0.8)
    author = item.get("author")
    cls = item.get("classification")
    conf = float(item.get("confidence", 0) or 0)

    if not config.is_ai_bot(author, cfg):
        return "HUMAN", "사람 리뷰어 스레드 (자동 처리 금지)"
    if cls == "fix":
        return "HUMAN", "코드 수정 필요 (자동 적용 안 함)"
    if conf < thr:
        return "HUMAN", "confidence {:.2f} < {:.2f}".format(conf, thr)
    if cls in ("dismiss", "reply-only"):
        return "AUTO", "{} (conf {:.2f}{})".format(
            cls, conf, ", 합의" if item.get("agreement") else "")
    return "HUMAN", "분류 미확정"


def cmd_execute(repo, pr, cfg, apply=False):
    tpath = util.cache_path(cfg, repo, pr, "triage.json")
    if not os.path.exists(tpath):
        cmd_triage(repo, pr, cfg)
    triage = util.read_json(tpath)
    bundle = util.read_json(util.cache_path(cfg, repo, pr, "fetch.json"))

    start = time.time()
    audit = []
    auto_items, human_items = [], []
    for item in triage.get("triaged", []):
        verdict, reason = _decide(item, bundle, cfg)
        rec = {"item": item, "verdict": verdict, "reason": reason,
               "applied": False, "errors": []}
        (auto_items if verdict == "AUTO" else human_items).append(rec)

    # 출력 (dry-run/apply 공통)
    mode = "APPLY" if apply else "DRY-RUN"
    print("\n=== executor [{}] {} #{} ===".format(mode, repo, pr))
    for rec in auto_items:
        it = rec["item"]
        print("[AUTO]  {}:{} {} -> {} | {}".format(
            it.get("path"), it.get("line"), it.get("author"),
            it.get("classification"), rec["reason"]))
    for rec in human_items:
        it = rec["item"]
        print("[HUMAN] {}:{} {} -> {} | {}".format(
            it.get("path"), it.get("line"), it.get("author"),
            it.get("classification"), rec["reason"]))
    for c in triage.get("claude_only", []):
        print("[제3의견] {}:{} ({}) {}".format(
            c.get("path"), c.get("line"), c.get("severity", "?"), c.get("issue", "")))

    # 실제 액션
    footer = cfg.get("reply_footer", "")
    if apply:
        for rec in auto_items:
            it = rec["item"]
            tid = it.get("thread_id")
            body = it.get("reply_draft", "").strip()
            if footer:
                body = (body + "\n\n" + footer).strip()
            try:
                if body:
                    gh.reply_thread(tid, body)
                gh.resolve_thread(tid)
                rec["applied"] = True
                print("  적용됨: reply+resolve {} {}:{}".format(
                    it.get("author"), it.get("path"), it.get("line")))
            except Exception as e:  # 액션 실패는 기록하되 진행
                rec["errors"].append(str(e))
                print("  실패: {} ({})".format(tid, e))

    audit = auto_items + human_items
    duration = time.time() - start

    # audit log
    ts = time.strftime("%Y%m%dT%H%M%S")
    adir = os.path.join(config.repo_root(), cfg["audit_dir"])
    os.makedirs(adir, exist_ok=True)
    apath = os.path.join(adir, "{}-{}.jsonl".format(util.cache_key(repo, pr), ts))
    with open(apath, "w", encoding="utf-8") as f:
        for rec in audit:
            rec_out = dict(rec)
            rec_out["mode"] = mode
            rec_out["repo"] = repo
            rec_out["pr"] = pr
            rec_out["ts"] = util.now_iso()
            f.write(json.dumps(rec_out, ensure_ascii=False) + "\n")

    # metrics
    applied_n = sum(1 for r in auto_items if r["applied"])
    _append_metrics(cfg, {
        "ts": util.now_iso(), "repo": repo, "pr": pr, "mode": mode,
        "bot_threads": len(bundle.get("bot_threads", [])),
        "auto": len(auto_items), "human": len(human_items),
        "claude_only": len(triage.get("claude_only", [])),
        "applied": applied_n, "duration_sec": round(duration, 1),
    })

    print("\n요약: AUTO {} (적용 {}), HUMAN {}, 제3의견 {}. audit -> {}".format(
        len(auto_items), applied_n, len(human_items),
        len(triage.get("claude_only", [])), apath))
    if not apply and auto_items:
        print("실제 적용: review {} {} --apply".format(pr, "-R " + repo))
    return {"auto": auto_items, "human": human_items}


_METRICS_FIELDS = ["ts", "repo", "pr", "mode", "bot_threads", "auto", "human",
                   "claude_only", "applied", "duration_sec"]


def _append_metrics(cfg, row):
    path = os.path.join(config.repo_root(), cfg["metrics_file"])
    exists = os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=_METRICS_FIELDS)
        if not exists:
            w.writeheader()
        w.writerow(row)


# --------------------------------------------------------------------------
# RUN: 단일 프로세스로 전체 파이프라인 (테스트/CI용)
# --------------------------------------------------------------------------
def cmd_run(repo, pr, cfg, apply=False, wait=False):
    cmd_fetch(repo, pr, cfg, wait=wait)
    cmd_review(repo, pr, cfg)
    cmd_triage(repo, pr, cfg)
    return cmd_execute(repo, pr, cfg, apply=apply)


# --------------------------------------------------------------------------
# INFO: 리뷰어 구성/PR 요약 (tmux info 패널용)
# --------------------------------------------------------------------------
def cmd_info(repo, pr, cfg):
    print("=== pr-review-agent ===")
    print("repo: {}  PR: #{}".format(repo, pr))
    print("리뷰어 구성:")
    print("  - CodeRabbit (PR 코멘트 소스, 현행)")
    print("  - Claude 독립 리뷰: {}".format("ON" if cfg.get("enable_claude") else "OFF"))
    print("  - PR-Agent: {}".format("ON" if cfg.get("enable_pr_agent") else "OFF (플러그인 비활성)"))
    print("confidence 임계값: {}".format(cfg.get("confidence_threshold")))
    print("AI-bot 자동 처리 대상: {}".format(", ".join(cfg.get("ai_bots", []))))
    print("안전: 사람 리뷰어 스레드는 자동 resolve하지 않음.")
