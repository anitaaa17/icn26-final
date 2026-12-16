"""Check a pull request against docs/PROCESS.md.

Runs in GitHub Actions. Reads the PR from the event payload and fails with a
list of problems when the branch name, PR body, commits, or reviews break the
rules. Pass --reviews-only to check only for an approval.
"""
import json
import os
import re
import subprocess
import sys

BRANCH_RE = re.compile(r"^(feat|fix|docs|chore|test|refactor)/\d+-[a-z0-9]+(-[a-z0-9]+)*$")
CLOSES_RE = re.compile(r"\b(close[sd]?|fix(e[sd])?|resolve[sd]?) #\d+", re.IGNORECASE)
COMMIT_RE = re.compile(r"^(feat|fix|docs|refactor|test|chore|build)(\([a-z0-9-]+\))?: \S.*[^.]$")


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def gh_api(path):
    out = subprocess.run(["gh", "api", "--paginate", path], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def check_process(pr):
    problems = []
    branch = pr["head"]["ref"]
    if not BRANCH_RE.match(branch):
        problems.append(f"branch 名稱 `{branch}` 不符規則，應為 `feat/<issue 編號>-<英文小寫名稱>`（或 fix/ docs/ chore/ test/ refactor/）")

    body = pr.get("body") or ""
    if not CLOSES_RE.search(body):
        problems.append("PR 內文沒有 `Closes #<issue 編號>`")

    base, head = pr["base"]["sha"], pr["head"]["sha"]
    log = git("log", "--no-merges", "--format=%H%x00%s", f"{base}..{head}")
    for line in log.splitlines():
        sha, subject = line.split("\x00", 1)
        if len(subject) > 72:
            problems.append(f"commit {sha[:7]} 第一行超過 72 字元：{subject}")
        elif not COMMIT_RE.match(subject):
            problems.append(f"commit {sha[:7]} 不符 `<type>(<scope>): <subject>`：{subject}")
    return problems


def check_reviews(pr, repo):
    author = pr["user"]["login"]
    reviews = gh_api(f"repos/{repo}/pulls/{pr['number']}/reviews")
    latest = {}
    for r in reviews:
        if r["user"]["login"] != author and r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[r["user"]["login"]] = r["state"]
    if "CHANGES_REQUESTED" in latest.values():
        return ["有 reviewer 要求修改（Request changes），改完請對方重新 review"]
    if "APPROVED" not in latest.values():
        return ["還沒有作者以外的組員 Approve"]
    return []


def main():
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        pr = json.load(f)["pull_request"]
    if "--reviews-only" in sys.argv:
        problems = check_reviews(pr, os.environ["GITHUB_REPOSITORY"])
    else:
        problems = check_process(pr)
    if problems:
        print("不符合 docs/PROCESS.md：")
        for p in problems:
            print(f"  - {p}")
            print(f"::error::{p}")
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
