"""설정 로드. 레포 루트의 config.json을 읽어 기본값과 병합한다."""
import json
import os

_DEFAULTS = {
    "default_repo": "",
    "confidence_threshold": 0.8,
    "cache_dir": ".cache",
    "audit_dir": "audit",
    "metrics_file": "metrics.csv",
    "ai_bots": [
        "coderabbitai", "coderabbitai[bot]",
        "github-actions", "github-actions[bot]",
        "pr-agent", "qodo-merge-pro[bot]", "sonarcloud[bot]",
    ],
    "enable_claude": True,
    "enable_pr_agent": False,
    "claude_model": "",
    "reply_footer": "",
    "wait_default": True,
    "wait_grace_seconds": 60,
    "poll_interval": 15,
    "poll_timeout": 600,
    "coderabbit_done_markers": [
        "Actionable comments posted:",
        "No actionable comments were generated",
    ],
}


def repo_root():
    """이 패키지의 상위 디렉터리(레포 루트)."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    cfg = dict(_DEFAULTS)
    path = os.path.join(repo_root(), "config.json")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    return cfg


def is_ai_bot(login, cfg):
    """author login이 자동 처리 대상 AI 봇인지 판정.

    설정된 ai_bots 목록에 있거나 '[bot]'으로 끝나면 봇으로 본다.
    사람 팀원 스레드는 절대 자동 처리 대상이 아니다.
    """
    if not login:
        return False
    low = login.lower()
    bots = [b.lower() for b in cfg.get("ai_bots", [])]
    if low in bots:
        return True
    if low.endswith("[bot]"):
        return True
    return False
