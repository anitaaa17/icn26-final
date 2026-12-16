"""Team board: who is working on which story, and for how long.

Usage:
    python scripts/board.py                 # repo of the current folder
    python scripts/board.py -R owner/name   # any repo you can read

Needs the GitHub CLI (`gh`) logged in. Reads only; changes nothing on GitHub.
The output is plain text, so it can be pasted into a group chat as is.
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

STALE_AFTER = timedelta(hours=24)  # docs/PROCESS.md: 24 小時沒有 push 視為停住

QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, labels: ["story"], orderBy: {field: CREATED_AT, direction: ASC}) {
      nodes {
        number title body state stateReason closedAt
        labels(first: 10) { nodes { name } }
        assignees(first: 5) { nodes { login } }
        timelineItems(itemTypes: [ASSIGNED_EVENT], last: 20) {
          nodes { ... on AssignedEvent { createdAt assignee { ... on User { login } } } }
        }
      }
    }
    pullRequests(first: 50, states: OPEN) {
      nodes {
        number headRefName isDraft reviewDecision
        closingIssuesReferences(first: 5) { nodes { number } }
      }
    }
    refs(refPrefix: "refs/heads/", first: 100) {
      nodes { name target { ... on Commit { committedDate } } }
    }
  }
}
"""

BRANCH_ISSUE_RE = re.compile(r"^[a-z]+/(\d+)-")
STORY_NO_RE = re.compile(r"^S(\d+)")
DEPS_RE = re.compile(r"需要先完成：(.*)")


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def fmt_duration(delta):
    minutes = max(int(delta.total_seconds() // 60), 0)
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} 天 {hours} 小時"
    if hours:
        return f"{hours} 小時 {mins} 分"
    return f"{mins} 分"


def story_no(title):
    m = STORY_NO_RE.match(title)
    return int(m.group(1)) if m else 999


def claim_started(issue, login):
    """When the current assignee was (last) assigned."""
    times = [parse_time(n["createdAt"]) for n in issue["timelineItems"]["nodes"]
             if n and (n.get("assignee") or {}).get("login") == login]
    return max(times) if times else None


def depends_on(issue):
    m = DEPS_RE.search(issue.get("body") or "")
    if not m or m.group(1).strip().startswith("無"):  # 「無，可以先用假資料開始（S03 …）」不算依賴
        return []
    return sorted({int(x) for x in re.findall(r"S(\d+)", m.group(1))})


def pr_status(pr):
    if pr["isDraft"]:
        return f"PR #{pr['number']} 草稿"
    return {
        "APPROVED": f"PR #{pr['number']} 已 Approve，可以 merge",
        "CHANGES_REQUESTED": f"PR #{pr['number']} 被要求修改",
    }.get(pr["reviewDecision"], f"PR #{pr['number']} 待 review")


def build_board(data, now):
    issues = data["issues"]["nodes"]
    prs = data["pullRequests"]["nodes"]

    last_commit = {}
    for ref in data["refs"]["nodes"]:
        m = BRANCH_ISSUE_RE.match(ref["name"])
        if m and ref.get("target") and ref["target"].get("committedDate"):
            n, t = int(m.group(1)), parse_time(ref["target"]["committedDate"])
            last_commit[n] = max(t, last_commit.get(n, t))

    pr_for = {}
    for pr in prs:
        linked = [i["number"] for i in pr["closingIssuesReferences"]["nodes"]]
        m = BRANCH_ISSUE_RE.match(pr["headRefName"])
        if m:
            linked.append(int(m.group(1)))
        for n in linked:
            pr_for.setdefault(n, pr)

    issues = sorted(issues, key=lambda i: story_no(i["title"]))
    done_s = {story_no(i["title"]) for i in issues if i["state"] == "CLOSED" and i["stateReason"] != "NOT_PLANNED"}
    counted = [i for i in issues if i["stateReason"] != "NOT_PLANNED"]

    doing, ready, waiting, blocked, done = [], [], [], [], []
    per_person = {}
    for issue in counted:
        labels = {l["name"] for l in issue["labels"]["nodes"]}
        who = [a["login"] for a in issue["assignees"]["nodes"]]
        name = f"{issue['title']} (#{issue['number']})"
        if issue["state"] == "CLOSED":
            done.append(name)
        elif "blocked" in labels:
            blocked.append(f"{name}｜{'、'.join(who) or '沒人認領'}")
        elif who:
            for w in who:
                per_person.setdefault(w, []).append(issue["title"].split()[0])
            start = min(filter(None, (claim_started(issue, w) for w in who)), default=None)
            parts = ["、".join(who), f"認領 {fmt_duration(now - start)}" if start else "認領時間不明"]
            commit = last_commit.get(issue["number"])
            parts.append(f"最後 commit {fmt_duration(now - commit)} 前" if commit else "還沒有 commit")
            if issue["number"] in pr_for:
                parts.append(pr_status(pr_for[issue["number"]]))
            active = max(filter(None, (start, commit)), default=None)
            line = f"{name}\n      {'｜'.join(parts)}"
            if active and now - active > STALE_AFTER and issue["number"] not in pr_for:
                line += "\n      ⚠ 超過 24 小時沒有進度"
            doing.append(line)
        else:
            missing = [f"S{d:02d}" for d in depends_on(issue) if d not in done_s]
            (waiting if missing else ready).append(f"{name}" + (f"｜等 {'、'.join(missing)}" if missing else ""))

    out = [f"團隊看板　{now.astimezone():%m/%d %H:%M}", f"完成 {len(done)} / {len(counted)} 張", ""]

    def section(title, rows):
        out.append(f"▶ {title}（{len(rows)}）")
        out.extend(f"  {r}" for r in rows) if rows else out.append("  （無）")
        out.append("")

    section("進行中", doing)
    section("可以拿", ready)
    section("等前置完成", waiting)
    section("卡住", blocked)
    section("完成", done)
    out.append("▶ 每人手上")
    if per_person:
        for w, items in sorted(per_person.items()):
            warn = "　⚠ 超過 1 張" if len(items) > 1 else ""
            out.append(f"  {w}：{'、'.join(items)}{warn}")
    else:
        out.append("  （還沒有人認領）")
    return "\n".join(out)


def fetch(repo):
    if not repo:
        repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
                              check=True, capture_output=True, text=True).stdout.strip()
    owner, name = repo.split("/")
    out = subprocess.run(["gh", "api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}"],
                         check=True, capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)["data"]["repository"]


def main():
    parser = argparse.ArgumentParser(description="顯示團隊看板")
    parser.add_argument("-R", "--repo", help="owner/name，預設為目前資料夾的 repo")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        data = fetch(args.repo)
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        sys.exit(f"讀取 GitHub 失敗：請確認已安裝並登入 gh（gh auth login）。\n{getattr(e, 'stderr', '') or e}")
    print(build_board(data, datetime.now(timezone.utc)))


if __name__ == "__main__":
    main()
