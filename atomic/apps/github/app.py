"""GitHub: issues and pull requests in your repositories."""
from __future__ import annotations

from atomic.core.api import App, Setting, Tool, ToolError


def _repo(h, repo: str | None) -> str:
    r = (repo or h.setting("default_repo") or "").strip().removeprefix("https://github.com/").strip("/")
    if r.count("/") != 1:
        raise ToolError("Say which repository, as owner/name (or set a default repository in Settings, Apps).")
    return r


def _issue(i: dict) -> dict:
    return {"number": i["number"], "title": i["title"], "state": i["state"], "author": (i.get("user") or {}).get("login"),
            "labels": [lb["name"] for lb in i.get("labels") or []], "comments": i.get("comments", 0), "updated": (i.get("updated_at") or "")[:10]}


async def list_issues(h, repo: str = "", state: str = "open") -> dict:
    r = _repo(h, repo)
    items = await h.call("github.read", path=f"repos/{r}/issues", params={"state": state, "per_page": 30})
    return {"repo": r, "issues": [_issue(i) for i in items if "pull_request" not in i]}


def render_issues(result: dict, args: dict) -> str:
    if not result["issues"]:
        return f"No {args.get('state', 'open')} issues in {result['repo']}."
    return f"Issues in {result['repo']}:\n" + "\n".join(f"- #{i['number']} {i['title']}" + (f" [{', '.join(i['labels'])}]" if i["labels"] else "")
                                                         for i in result["issues"])


async def read_issue(h, number: int, repo: str = "") -> dict:
    r = _repo(h, repo)
    i = await h.call("github.read", path=f"repos/{r}/issues/{int(number)}")
    comments = await h.call("github.read", path=f"repos/{r}/issues/{int(number)}/comments", params={"per_page": 20})
    return {**_issue(i), "repo": r, "body": (i.get("body") or "")[:6000],
            "thread": [{"author": (c.get("user") or {}).get("login"), "body": (c.get("body") or "")[:1500]} for c in comments]}


async def create_issue(h, title: str, body: str = "", repo: str = "") -> dict:
    r = _repo(h, repo)
    i = await h.call("github.write", path=f"repos/{r}/issues", body={"title": title, "body": body}, what=f"Open an issue in {r}: {title}")
    return {"created": i["number"], "url": i.get("html_url")}


async def add_comment(h, number: int, body: str, repo: str = "") -> dict:
    r = _repo(h, repo)
    c = await h.call("github.write", path=f"repos/{r}/issues/{int(number)}/comments", body={"body": body}, what=f"Comment on #{number} in {r}")
    return {"commented": number, "url": c.get("html_url")}


async def list_prs(h, repo: str = "", state: str = "open") -> dict:
    r = _repo(h, repo)
    items = await h.call("github.read", path=f"repos/{r}/pulls", params={"state": state, "per_page": 30})
    return {"repo": r, "pulls": [{"number": p["number"], "title": p["title"], "author": (p.get("user") or {}).get("login"),
                                  "draft": p.get("draft", False), "branch": (p.get("head") or {}).get("ref")} for p in items]}


def render_prs(result: dict, args: dict) -> str:
    if not result["pulls"]:
        return f"No {args.get('state', 'open')} pull requests in {result['repo']}."
    return f"Pull requests in {result['repo']}:\n" + "\n".join(f"- #{p['number']} {p['title']} ({p['author']}{', draft' if p['draft'] else ''})"
                                                                for p in result["pulls"])


async def read_pr(h, number: int, repo: str = "") -> dict:
    r = _repo(h, repo)
    p = await h.call("github.read", path=f"repos/{r}/pulls/{int(number)}")
    files = await h.call("github.read", path=f"repos/{r}/pulls/{int(number)}/files", params={"per_page": 50})
    return {"number": p["number"], "title": p["title"], "state": p["state"], "author": (p.get("user") or {}).get("login"),
            "body": (p.get("body") or "")[:5000], "mergeable": p.get("mergeable"), "additions": p.get("additions"), "deletions": p.get("deletions"),
            "files": [{"file": f["filename"], "changes": f"+{f['additions']} -{f['deletions']}"} for f in files][:50]}


async def merge_pr(h, number: int, repo: str = "", method: str = "merge") -> dict:
    r = _repo(h, repo)
    p = await h.call("github.read", path=f"repos/{r}/pulls/{int(number)}")
    res = await h.call("github.merge", repo=r, number=int(number), method=method, title=p.get("title", ""))
    return {"merged": res.get("merged", True), "number": number, "message": res.get("message")}


async def my_repos(h) -> list[dict]:
    """Panel only."""
    items = await h.call("github.read", path="user/repos", params={"sort": "updated", "per_page": 50})
    return [{"name": i["full_name"], "private": i["private"]} for i in items]


REPO = {"type": "string", "description": "owner/name; empty for the default repository"}
NUM = {"type": "integer"}

APP = App(
    id="github",
    name="GitHub",
    icon="github",
    description="Issues and pull requests on GitHub.",
    keywords=("github", "issue", "issues", "pull request", "pull requests", "pr", "prs", "repo", "repository", "merge"),
    uses={"github.read": {}, "github.write": {}, "github.merge": {}},
    tools=[
        Tool("list_issues", "List issues in a repository.", list_issues, {"repo": REPO, "state": {"type": "string", "enum": ["open", "closed", "all"]}},
             render=render_issues),
        Tool("read_issue", "Read an issue and its comments.", read_issue, {"number": NUM, "repo": REPO}, ("number",)),
        Tool("create_issue", "Open a new issue.", create_issue, {"title": {"type": "string"}, "body": {"type": "string"}, "repo": REPO}, ("title",)),
        Tool("add_comment", "Comment on an issue or pull request.", add_comment, {"number": NUM, "body": {"type": "string"}, "repo": REPO}, ("number", "body")),
        Tool("list_prs", "List pull requests in a repository.", list_prs, {"repo": REPO, "state": {"type": "string", "enum": ["open", "closed", "all"]}},
             render=render_prs),
        Tool("read_pr", "Read a pull request and its changed files.", read_pr, {"number": NUM, "repo": REPO}, ("number",)),
        Tool("merge_pr", "Merge a pull request.", merge_pr, {"number": NUM, "repo": REPO, "method": {"type": "string", "enum": ["merge", "squash", "rebase"]}},
             ("number",)),
        Tool("my_repos", "Your repositories.", my_repos, model=False),
    ],
    settings=[Setting("default_repo", "Default repository (owner/name)", "text", "")],
)
