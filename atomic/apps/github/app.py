"""GitHub: repositories, READMEs, starred & saved repos, issues, and pull requests."""
from __future__ import annotations

import base64

from atomic.core.api import App, Setting, Tool, ToolError

SAVED_TABLE = "github_saved"


def _repo(h, repo: str | None) -> str:
    r = (repo or h.setting("default_repo") or "").strip().removeprefix("https://github.com/").strip("/")
    if r.count("/") != 1:
        raise ToolError("Say which repository, as owner/name (or set a default repository in Settings, Apps).")
    return r


def _repo_summary(i: dict) -> dict:
    return {
        "name": i["full_name"],
        "private": bool(i.get("private", False)),
        "description": (i.get("description") or "")[:200],
        "stars": i.get("stargazers_count", 0),
        "forks": i.get("forks_count", 0),
        "open_issues": i.get("open_issues_count", 0),
        "language": i.get("language") or "",
        "default_branch": i.get("default_branch") or "",
        "updated": (i.get("updated_at") or "")[:10],
        "url": i.get("html_url") or f"https://github.com/{i['full_name']}",
    }


def _issue(i: dict) -> dict:
    return {"number": i["number"], "title": i["title"], "state": i["state"], "author": (i.get("user") or {}).get("login"),
            "labels": [lb["name"] for lb in i.get("labels") or []],
            "assignees": [u["login"] for u in i.get("assignees") or []], "comments": i.get("comments", 0), "updated": (i.get("updated_at") or "")[:10]}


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


async def open_item(h, repo: str = "", number: int = 0, kind: str = "") -> dict:
    r = _repo(h, repo)
    if not number:
        await h.call("github.read", path=f"repos/{r}")
        kind = kind if kind in ("issues", "prs") else "readme"
        await h.call("ui.open", panel="github", params={"repo": r, "kind": kind, "number": None})
        return {"opened": r}
    i = await h.call("github.read", path=f"repos/{r}/issues/{int(number)}")   # pull requests are issues here too
    kind = "prs" if "pull_request" in i else "issues"
    await h.call("ui.open", panel="github", params={"repo": r, "kind": kind, "number": int(number)})
    return {"opened": f"{'pull request' if kind == 'prs' else 'issue'} #{int(number)} {i.get('title', '')} in {r}"}


def render_opened(result: dict, args: dict) -> str:
    return f"Opened {result['opened']}."


async def create_issue(h, title: str, body: str = "", repo: str = "") -> dict:
    r = _repo(h, repo)
    i = await h.call("github.write", path=f"repos/{r}/issues", body={"title": title, "body": body}, what=f"Open an issue in {r}: {title}")
    return {"created": i["number"], "url": i.get("html_url")}


async def add_comment(h, number: int, body: str, repo: str = "") -> dict:
    r = _repo(h, repo)
    c = await h.call("github.write", path=f"repos/{r}/issues/{int(number)}/comments", body={"body": body}, what=f"Comment on #{number} in {r}")
    return {"commented": number, "url": c.get("html_url")}


async def close_issue(h, number: int, repo: str = "", reopen: bool = False) -> dict:
    r = _repo(h, repo)
    state = "open" if reopen else "closed"
    i = await h.call("github.write", path=f"repos/{r}/issues/{int(number)}", method="PATCH", body={"state": state},
                     what=f"{'Reopen' if reopen else 'Close'} #{number} in {r}")
    return {"issue": number, "state": i.get("state", state), "title": i.get("title", "")}


async def list_prs(h, repo: str = "", state: str = "open") -> dict:
    r = _repo(h, repo)
    items = await h.call("github.read", path=f"repos/{r}/pulls", params={"state": state, "per_page": 30})
    return {"repo": r, "pulls": [{"number": p["number"], "title": p["title"], "author": (p.get("user") or {}).get("login"),
                                  "draft": p.get("draft", False), "branch": (p.get("head") or {}).get("ref")} for p in items]}


async def list_review_requests(h) -> dict:
    """Open pull requests waiting for my review and open issues or pull requests assigned to me, in every repository."""
    out, seen = [], set()
    for why, q in (("review requested", "review-requested:@me"), ("assigned", "assignee:@me")):
        r = await h.call("github.read", path="search/issues", params={"q": f"is:open {q}", "per_page": 30, "sort": "updated"})
        for i in r.get("items") or []:
            repo = (i.get("repository_url") or "").split("/repos/")[-1]
            if (repo, i["number"]) in seen:
                continue
            seen.add((repo, i["number"]))
            out.append({"repo": repo, "number": i["number"], "title": i["title"], "author": (i.get("user") or {}).get("login"),
                        "why": why, "kind": "pull request" if "pull_request" in i else "issue", "updated": (i.get("updated_at") or "")[:10]})
    return {"items": out}


def render_review_requests(result: dict, args: dict) -> str:
    if not result["items"]:
        return "Nothing is waiting for you on GitHub."
    return "Waiting for you on GitHub:\n" + "\n".join(f"- {i['repo']}#{i['number']} {i['title']} ({i['why']}, by {i['author']})"
                                                        for i in result["items"])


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
            "assignees": [u["login"] for u in p.get("assignees") or []], "reviewers": [u["login"] for u in p.get("requested_reviewers") or []],
            "labels": [lb["name"] for lb in p.get("labels") or []], "branch": (p.get("head") or {}).get("ref"),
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
    return [_repo_summary(i) for i in items]


async def starred_repos(h) -> list[dict]:
    items = await h.call("github.read", path="user/starred", params={"sort": "updated", "per_page": 50})
    return [_repo_summary(i) for i in items]


def render_repos(result: list[dict], args: dict) -> str:
    if not result:
        return "No repositories found."
    lines = []
    for r in result[:40]:
        meta = [x for x in (r.get("language"), f"★ {r['stars']}" if r.get("stars") else "") if x]
        desc = f" — {r['description']}" if r.get("description") else ""
        lines.append(f"- **{r['name']}**" + (f" ({', '.join(meta)})" if meta else "") + desc)
    return "\n".join(lines)


async def read_repo(h, repo: str = "") -> dict:
    r = _repo(h, repo)
    d = await h.call("github.read", path=f"repos/{r}")
    return _repo_summary(d)


async def read_readme(h, repo: str = "") -> dict:
    r = _repo(h, repo)
    d = await h.call("github.read", path=f"repos/{r}/readme")
    raw = d.get("content") or ""
    if d.get("encoding") == "base64":
        try:
            text = base64.b64decode(raw).decode("utf-8", errors="replace")
        except Exception:
            text = ""
    else:
        text = raw
    return {"repo": r, "path": d.get("path") or "README.md", "content": text[:30000],
            "url": d.get("html_url") or f"https://github.com/{r}"}


def render_readme(result: dict, args: dict) -> str:
    body = (result.get("content") or "").strip()
    if not body:
        return f"No README content in {result['repo']}."
    snippet = body[:3000] + ("\n\n…[truncated]" if len(body) > 3000 else "")
    return f"**{result['repo']} ({result.get('path', 'README.md')})**\n\n{snippet}"


async def saved_repos(h) -> list[dict]:
    rows = await h.call("db.query", table=SAVED_TABLE)
    items = [r["value"] for r in rows if isinstance(r.get("value"), dict) and r["value"].get("name")]
    items.sort(key=lambda x: x["name"].lower())
    return items


async def save_repo(h, repo: str, description: str = "", stars: int = 0, language: str = "") -> dict:
    r = _repo(h, repo)
    entry = {
        "name": r,
        "private": False,
        "description": description[:200],
        "stars": int(stars or 0),
        "forks": 0,
        "open_issues": 0,
        "language": language,
        "default_branch": "",
        "updated": "",
        "url": f"https://github.com/{r}",
    }
    if not (description or stars or language):
        try:
            entry = await read_repo(h, r)
        except ToolError as e:
            msg = str(e)
            if "not connected" not in msg.lower():
                raise
    await h.call("db.put", table=SAVED_TABLE, key=r, value=entry)
    return entry


async def unsave_repo(h, repo: str) -> dict:
    r = _repo(h, repo)
    await h.call("db.delete", table=SAVED_TABLE, key=r)
    return {"removed": r}


REPO = {"type": "string", "description": "owner/name; empty for the default repository"}
NUM = {"type": "integer"}

APP = App(
    id="github",
    name="GitHub",
    category="Developer",
    icon="github",
    description="Repositories, READMEs, starred & saved repos, issues, and pull requests on GitHub.",
    keywords=("github", "issue", "issues", "pull request", "pull requests", "pr", "prs", "repo", "repository", "repos",
              "starred", "star", "readme", "saved", "bookmark", "merge", "review", "assigned"),
    uses={"ui.open": {"panel": ["github"]}, "github.read": {}, "github.write": {}, "github.merge": {}, "db.query": {}, "db.put": {}, "db.delete": {}},
    tools=[
        Tool("list_issues", "List issues in a repository.", list_issues, {"repo": REPO, "state": {"type": "string", "enum": ["open", "closed", "all"]}},
             render=render_issues),
        Tool("read_issue", "Read an issue and its comments.", read_issue, {"number": NUM, "repo": REPO}, ("number",)),
        Tool("open_pr_or_issue", "Open an issue, pull request or repository on screen. For 'open pull request 12'.", open_item,
             {"repo": {"type": "string", "description": "owner/name from the request"}, "number": {"type": "integer", "description": "issue or pull request number; leave out to open the repository"},
              "kind": {"type": "string", "enum": ["readme", "issues", "prs"]}}, render=render_opened),
        Tool("create_issue", "Open a new issue.", create_issue, {"title": {"type": "string"}, "body": {"type": "string"}, "repo": REPO}, ("title",)),
        Tool("add_comment", "Comment on an issue or pull request.", add_comment, {"number": NUM, "body": {"type": "string"}, "repo": REPO}, ("number", "body")),
        Tool("close_issue", "Close an issue or pull request, or reopen it.", close_issue,
             {"number": NUM, "repo": REPO, "reopen": {"type": "boolean", "description": "true to reopen"}}, ("number",)),
        Tool("list_prs", "List pull requests in a repository.", list_prs, {"repo": REPO, "state": {"type": "string", "enum": ["open", "closed", "all"]}},
             render=render_prs),
        Tool("list_review_requests", "List pull requests waiting for my review and issues assigned to me, in all repositories.",
             list_review_requests, render=render_review_requests),
        Tool("read_pr", "Read a pull request and its changed files.", read_pr, {"number": NUM, "repo": REPO}, ("number",)),
        Tool("merge_pr", "Merge a pull request.", merge_pr, {"number": NUM, "repo": REPO, "method": {"type": "string", "enum": ["merge", "squash", "rebase"]}},
             ("number",)),
        Tool("starred_repos", "List your starred GitHub repositories.", starred_repos, render=render_repos, cache=True),
        Tool("read_readme", "Read a repository's README.", read_readme, {"repo": REPO}, render=render_readme, cache=True),
        Tool("saved_repos", "List repositories saved for quick access.", saved_repos, render=render_repos),
        Tool("save_repo", "Save a repository (owner/name) for quick access.", save_repo, {"repo": REPO}, ("repo",)),
        Tool("unsave_repo", "Remove a repository from quick access.", unsave_repo, {"repo": REPO}, ("repo",)),
        Tool("read_repo", "Repository summary details.", read_repo, {"repo": REPO}, model=False, cache=True),
        Tool("my_repos", "Your repositories.", my_repos, model=False, cache=True),
    ],
    settings=[Setting("default_repo", "Default repository (owner/name)", "text", "")],
)
