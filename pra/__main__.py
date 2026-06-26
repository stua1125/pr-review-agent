"""CLI 진입점.

사용:
  python -m pra fetch   <pr> [-R owner/repo]
  python -m pra review  <pr> [-R owner/repo]
  python -m pra triage  <pr> [-R owner/repo]
  python -m pra execute <pr> [-R owner/repo] [--apply]
  python -m pra run     <pr> [-R owner/repo] [--apply]
  python -m pra info    <pr> [-R owner/repo]
"""
import argparse
import sys

from . import config, gh, pipeline


def _resolve_repo(args, cfg):
    if getattr(args, "repo", None):
        return args.repo
    if cfg.get("default_repo"):
        return cfg["default_repo"]
    detected = gh.detect_repo()
    if detected:
        return detected
    sys.exit("repo를 결정할 수 없습니다. -R owner/repo 를 지정하거나 config.json의 "
             "default_repo를 설정하거나, 대상 레포 디렉터리에서 실행하세요.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="pra", description="PR 셀프리뷰 가속 에이전트")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("fetch", "review", "triage", "execute", "run", "info"):
        sp = sub.add_parser(name)
        sp.add_argument("pr", type=int, help="PR 번호")
        sp.add_argument("-R", "--repo", help="owner/repo (생략 시 자동 감지)")
        if name in ("execute", "run"):
            sp.add_argument("--apply", action="store_true",
                            help="실제 reply/resolve 수행 (생략 시 dry-run)")
        if name in ("fetch", "run"):
            sp.add_argument("--wait", dest="wait", action="store_true", default=None,
                            help="CodeRabbit 리뷰 완료까지 대기 (기본 on)")
            sp.add_argument("--no-wait", dest="wait", action="store_false",
                            help="대기 없이 즉시 진행")

    args = p.parse_args(argv)
    cfg = config.load()
    repo = _resolve_repo(args, cfg)

    # wait: 플래그 미지정 시 config의 wait_default 사용
    if hasattr(args, "wait"):
        args.wait = cfg.get("wait_default", True) if args.wait is None else args.wait

    if args.cmd == "fetch":
        pipeline.cmd_fetch(repo, args.pr, cfg, wait=args.wait)
    elif args.cmd == "review":
        pipeline.cmd_review(repo, args.pr, cfg)
    elif args.cmd == "triage":
        pipeline.cmd_triage(repo, args.pr, cfg)
    elif args.cmd == "execute":
        pipeline.cmd_execute(repo, args.pr, cfg, apply=args.apply)
    elif args.cmd == "run":
        pipeline.cmd_run(repo, args.pr, cfg, apply=args.apply, wait=args.wait)
    elif args.cmd == "info":
        pipeline.cmd_info(repo, args.pr, cfg)


if __name__ == "__main__":
    main()
