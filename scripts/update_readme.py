from datetime import datetime, timezone
import json
import os
import re
import sys
import urllib.parse
import urllib.request

USERNAME = os.environ["GH_USERNAME"]
TOKEN = os.environ.get("GITHUB_TOKEN", "")
START_MARKER = "<!-- CONTRIBUTED_REPOS:START -->"
END_MARKER = "<!-- CONTRIBUTED_REPOS:END -->"


def req_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-readme-updater",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    return headers


def search_all(query: str) -> list[dict]:
    items: list[dict] = []
    base_url = "https://api.github.com/search/issues"
    headers = req_headers()

    page = 1
    while True:
        params = urllib.parse.urlencode({"q": query, "per_page": 100, "page": page})
        req = urllib.request.Request(f"{base_url}?{params}", headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        batch = data.get("items", [])
        if not batch:
            break
        items.extend(batch)
        if len(batch) < 100 or len(items) >= 1000:
            break
        page += 1
    return items


def repo_full_name(item: dict) -> str:
    repo_url = item.get("repository_url", "")
    parts = repo_url.rstrip("/").split("/")
    return "/".join(parts[-2:]) if len(parts) >= 2 else ""


def fetch_repo_metadata(repo: str) -> dict:
    url = f"https://api.github.com/repos/{repo}"

    req = urllib.request.Request(url, headers=req_headers())
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "stars": int(data.get("stargazers_count", 0))
        }
    except Exception:
        return {}


def format_stars(stars: int | None) -> str:
    if stars is None:
        return ""
    if stars >= 1_000_000:
        return f" (⭐ {stars / 1_000_000:.1f}M)"
    if stars >= 1_000:
        return f" (⭐ {stars / 1_000:.1f}k)"
    return f" (⭐ {stars})"


def format_count_cell(count: int, repo: str, kind: str) -> str:
    if count == 0:
        return "-"

    if kind == "issues":
        query = urllib.parse.quote(
            f"is:issue state:closed reason:completed author:{USERNAME}"
        )
        url = f"https://github.com/{repo}/issues?q={query}"
    elif kind == "prs":
        query = urllib.parse.quote(f"is:pr is:merged author:{USERNAME}")
        url = f"https://github.com/{repo}/pulls?q={query}"
    else:
        raise ValueError(f"Unsupported count kind: {kind}")

    return f"[{count}]({url})"


def main() -> None:
    issue_query = (
        f"author:{USERNAME} is:issue is:closed reason:completed is:public -user:{USERNAME}"
    )
    pr_query = f"author:{USERNAME} is:pr is:merged is:public -user:{USERNAME}"

    repos: dict[str, dict[str, int | None]] = {}

    for item in search_all(issue_query):
        repo = repo_full_name(item)
        if repo:
            entry = repos.setdefault(repo, {"issues": 0, "prs": 0, "stars": None})
            entry["issues"] = (entry["issues"] or 0) + 1

    for item in search_all(pr_query):
        repo = repo_full_name(item)
        if repo:
            entry = repos.setdefault(repo, {"issues": 0, "prs": 0, "stars": None})
            entry["prs"] = (entry["prs"] or 0) + 1

    for repo, entry in repos.items():
        metadata = fetch_repo_metadata(repo)
        if "stars" in metadata:
            entry["stars"] = metadata["stars"]

    rows = []
    total_issues = 0
    total_prs = 0
    for repo, counts in sorted(
        repos.items(),
        key=lambda kv: (
            kv[1]["stars"] is None,
            -(kv[1]["stars"] or 0),
            -(kv[1]["issues"] + kv[1]["prs"]),
            kv[0].lower(),
        ),
    ):
        issues = counts["issues"]
        prs = counts["prs"]
        stars_suffix = format_stars(counts["stars"])
        issues_cell = format_count_cell(issues, repo, "issues")
        prs_cell = format_count_cell(prs, repo, "prs")
        total_issues += issues
        total_prs += prs
        rows.append(
            f"| [{repo}](https://github.com/{repo}){stars_suffix} | {issues_cell} | {prs_cell} |"
        )

    if rows:
        totals_row = f"| **Total** | **{total_issues}** | **{total_prs}** |"
        table = "\n".join(
            [
                "| Repository | Accepted Issues | Merged PRs |",
                "| :--- | ---: | ---: |",
                *rows,
                totals_row,
            ]
        )
    else:
        table = "_No matching public repositories found yet._"

    updated_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    footer = (
        f"<sub>This table updates automatically via GitHub Actions. "
        f"Last updated on: {updated_date}</sub>"
    )
    block = f"{table}\n\n{footer}"

    readme_path = "README.md"
    with open(readme_path, "r", encoding="utf-8") as f:
        content = f.read()

    pattern = re.compile(
        rf"{re.escape(START_MARKER)}.*?{re.escape(END_MARKER)}",
        re.DOTALL,
    )
    if not pattern.search(content):
        print("Markers not found in README.md", file=sys.stderr)
        sys.exit(1)

    replacement = f"{START_MARKER}\n{block}\n{END_MARKER}"
    updated = pattern.sub(replacement, content, count=1)

    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(updated)


if __name__ == "__main__":
    main()