import importlib.util
import pathlib
from datetime import datetime, timezone

spec = importlib.util.spec_from_file_location(
    "board", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "board.py")
board = importlib.util.module_from_spec(spec)
spec.loader.exec_module(board)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def issue(number, title, deps="無", who=(), assigned_at=None, state="OPEN", reason=None, labels=()):
    return {
        "number": number, "title": title, "body": f"## 依賴\n- 需要先完成：{deps}",
        "state": state, "stateReason": reason, "closedAt": None,
        "labels": {"nodes": [{"name": "story"}] + [{"name": l} for l in labels]},
        "assignees": {"nodes": [{"login": w} for w in who]},
        "timelineItems": {"nodes": [{"createdAt": assigned_at, "assignee": {"login": w}} for w in who]},
    }


def data(issues, prs=(), refs=()):
    return {"issues": {"nodes": list(issues)}, "pullRequests": {"nodes": list(prs)}, "refs": {"nodes": list(refs)}}


def test_fmt_duration():
    assert board.fmt_duration(NOW - datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)) == "1 天 3 小時"
    assert board.fmt_duration(NOW - datetime(2026, 12, 18, 9, 30, tzinfo=timezone.utc)) == "2 小時 30 分"
    assert board.fmt_duration(NOW - NOW) == "0 分"


def test_in_progress_shows_owner_claim_time_commit_and_pr():
    d = data(
        [issue(3, "S01 封包", who=["amy"], assigned_at="2026-12-17T09:00:00Z")],
        prs=[{"number": 20, "headRefName": "feat/3-framing", "isDraft": False, "reviewDecision": "REVIEW_REQUIRED",
              "closingIssuesReferences": {"nodes": [{"number": 3}]}}],
        refs=[{"name": "feat/3-framing", "target": {"committedDate": "2026-12-18T07:00:00Z"}}],
    )
    out = board.build_board(d, NOW)
    assert "amy｜認領 1 天 3 小時｜最後 commit 5 小時 0 分 前｜PR #20 待 review" in out
    assert "amy：S01" in out


def test_stale_claim_without_commit_is_flagged():
    d = data([issue(5, "S03 規則", who=["bob"], assigned_at="2026-12-17T06:00:00Z")])
    out = board.build_board(d, NOW)
    assert "還沒有 commit" in out and "⚠ 超過 24 小時沒有進度" in out


def test_dependencies_and_not_planned():
    d = data([
        issue(3, "S01 封包", state="CLOSED", reason="COMPLETED"),
        issue(4, "S02 大廳", deps="S01"),
        issue(7, "S05 介面", deps="無，可以先用假資料開始（S03 merge 後改用真的盤面）"),
        issue(8, "S06 串接", deps="S01、S02"),
        issue(12, "S10 報告", state="CLOSED", reason="NOT_PLANNED"),
    ])
    out = board.build_board(d, NOW)
    ready = out.split("▶ 可以拿")[1].split("▶")[0]
    waiting = out.split("▶ 等前置完成")[1].split("▶")[0]
    assert "S02 大廳" in ready and "S05 介面" in ready
    assert "S06 串接 (#8)｜等 S02" in waiting
    assert "完成 1 / 4 張" in out and "S10" not in out


def test_two_cards_for_one_person_warns():
    d = data([issue(3, "S01 a", who=["amy"], assigned_at="2026-12-18T10:00:00Z"),
              issue(5, "S03 b", who=["amy"], assigned_at="2026-12-18T11:00:00Z")])
    assert "amy：S01、S03　⚠ 超過 1 張" in board.build_board(d, NOW)
