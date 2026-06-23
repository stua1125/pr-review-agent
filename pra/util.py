"""공용 유틸: 캐시 경로, 파일 대기, JSON 입출력, 시간."""
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

from . import config


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cache_key(repo, pr):
    """repo(owner/name) + pr → 충돌 없는 캐시 키."""
    safe = re.sub(r"[^A-Za-z0-9]+", "_", repo or "norepo")
    return "{}__{}".format(safe, pr)


def cache_dir(cfg, repo, pr):
    d = os.path.join(config.repo_root(), cfg["cache_dir"], cache_key(repo, pr))
    os.makedirs(d, exist_ok=True)
    return d


def cache_path(cfg, repo, pr, name):
    return os.path.join(cache_dir(cfg, repo, pr), name)


def write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def read_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def wait_for(path, timeout=600, poll=2.0, label=""):
    """선행 단계가 만든 캐시 파일이 생길 때까지 폴링 대기."""
    start = time.time()
    while not os.path.exists(path):
        if time.time() - start > timeout:
            raise TimeoutError("대기 시간 초과: {} ({})".format(path, label))
        if label:
            sys.stderr.write("[대기] {} ...\n".format(label))
            sys.stderr.flush()
        time.sleep(poll)
    return path


def eprint(*args):
    print(*args, file=sys.stderr)
    sys.stderr.flush()
