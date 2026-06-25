"""GitHub I/O 글루 (결정론적, LLM 없음).

gh CLI + GraphQL로 PR 메타/diff/CI/review thread를 수집·정규화하고,
review thread에 reply를 달거나 resolve한다.
"""
import json
import subprocess


class GhError(RuntimeError):
    pass


def _run(args, input_text=None):
    res = subprocess.run(
        args, input=input_text, capture_output=True, text=True
    )
    if res.returncode != 0:
        raise GhError("명령 실패: {}\n{}".format(" ".join(args), res.stderr.strip()))
    return res.stdout


def _graphql(query, str_vars=None, int_vars=None):
    args = ["gh", "api", "graphql", "-f", "query=" + query]
    for k, v in (str_vars or {}).items():
        args += ["-f", "{}={}".format(k, v)]
    for k, v in (int_vars or {}).items():
        args += ["-F", "{}={}".format(k, int(v))]
    out = _run(args)
    return json.loads(out)


def split_repo(repo):
    if "/" not in repo:
        raise GhError("repo는 owner/name 형식이어야 합니다: {}".format(repo))
    owner, name = repo.split("/", 1)
    return owner, name


def detect_repo():
    """현재 디렉터리의 git 레포에서 owner/name 추출 (없으면 None)."""
    try:
        out = _run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"])
        return out.strip() or None
    except GhError:
        return None


def fetch_meta(repo, pr):
    out = _run([
        "gh", "pr", "view", str(pr), "-R", repo,
        "--json", "number,title,body,author,headRefName,baseRefName,url,state,isDraft",
    ])
    return json.loads(out)


def fetch_diff(repo, pr):
    return _run(["gh", "pr", "diff", str(pr), "-R", repo])


def fetch_issue_comments(repo, pr):
    """PR 레벨(이슈) 코멘트 목록. CodeRabbit 요약 코멘트가 여기 달린다."""
    out = _run(["gh", "pr", "view", str(pr), "-R", repo, "--json", "comments"])
    return json.loads(out).get("comments", [])


def fetch_checks(repo, pr):
    """CI 체크 상태. 체크가 없으면 빈 리스트."""
    try:
        out = _run(["gh", "pr", "checks", str(pr), "-R", repo, "--json",
                    "name,state,bucket,link"])
        return json.loads(out)
    except GhError:
        return []


_THREADS_QUERY = """
query($owner:String!, $name:String!, $pr:Int!) {
  repository(owner:$owner, name:$name) {
    pullRequest(number:$pr) {
      reviewThreads(first:100) {
        nodes {
          id
          isResolved
          isOutdated
          comments(first:50) {
            nodes {
              id
              databaseId
              author { login }
              body
              path
              line
              originalLine
              diffHunk
              createdAt
            }
          }
        }
      }
    }
  }
}
"""


def fetch_threads(repo, pr):
    """review thread를 정규화된 리스트로 반환.

    각 thread: {thread_id, is_resolved, is_outdated, author, path, line,
                body, diff_hunk, comment_count, comment_ids}
    author/body는 스레드의 첫 코멘트 기준.
    """
    owner, name = split_repo(repo)
    data = _graphql(_THREADS_QUERY, str_vars={"owner": owner, "name": name},
                    int_vars={"pr": pr})
    nodes = (data.get("data", {}).get("repository", {})
             .get("pullRequest", {}).get("reviewThreads", {}).get("nodes", []))
    threads = []
    for t in nodes:
        comments = t.get("comments", {}).get("nodes", [])
        if not comments:
            continue
        first = comments[0]
        author = (first.get("author") or {}).get("login")
        threads.append({
            "thread_id": t.get("id"),
            "is_resolved": t.get("isResolved", False),
            "is_outdated": t.get("isOutdated", False),
            "author": author,
            "path": first.get("path"),
            "line": first.get("line") or first.get("originalLine"),
            "body": first.get("body", ""),
            "diff_hunk": first.get("diffHunk", ""),
            "comment_count": len(comments),
            "comment_ids": [c.get("databaseId") for c in comments],
        })
    return threads


_REPLY_MUTATION = """
mutation($threadId:ID!, $body:String!) {
  addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$threadId, body:$body}) {
    comment { id url }
  }
}
"""

_RESOLVE_MUTATION = """
mutation($threadId:ID!) {
  resolveReviewThread(input:{threadId:$threadId}) {
    thread { isResolved }
  }
}
"""


def reply_thread(thread_id, body):
    data = _graphql(_REPLY_MUTATION, str_vars={"threadId": thread_id, "body": body})
    return data.get("data", {}).get("addPullRequestReviewThreadReply", {}).get("comment", {})


def resolve_thread(thread_id):
    data = _graphql(_RESOLVE_MUTATION, str_vars={"threadId": thread_id})
    return data.get("data", {}).get("resolveReviewThread", {}).get("thread", {})
