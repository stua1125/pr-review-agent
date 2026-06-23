"""Claude Code headless 래퍼.

`claude -p`를 서브프로세스로 호출해 구조화된 JSON 응답을 받는다.
프롬프트는 stdin으로 전달해 큰 diff에서도 argv 길이 제한을 피한다.
"""
import json
import re
import subprocess

from . import config


class LlmError(RuntimeError):
    pass


def _claude(full_prompt, model="", timeout=900):
    cmd = ["claude", "-p"]
    if model:
        cmd += ["--model", model]
    res = subprocess.run(cmd, input=full_prompt, capture_output=True,
                         text=True, timeout=timeout)
    if res.returncode != 0:
        raise LlmError("claude 실행 실패:\n{}".format(res.stderr.strip()))
    return res.stdout


def extract_json(text):
    """모델 출력에서 JSON(객체/배열)을 견고하게 추출."""
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if fence:
        t = fence.group(1).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    for start_ch, end_ch in (("{", "}"), ("[", "]")):
        i = t.find(start_ch)
        if i == -1:
            continue
        depth = 0
        for j in range(i, len(t)):
            if t[j] == start_ch:
                depth += 1
            elif t[j] == end_ch:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[i:j + 1])
                    except Exception:
                        break
    raise LlmError("JSON 파싱 실패. 원문 앞부분:\n{}".format(text[:500]))


def ask_json(prompt, model=""):
    cfg = config.load()
    mdl = model or cfg.get("claude_model", "")
    return extract_json(_claude(prompt, model=mdl))
