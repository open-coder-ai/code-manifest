"""The links of a page, made from what the program knows. Nothing a draft says becomes an address."""

from __future__ import annotations

import re

from .ids import git, norm_file, read_source, resolve

_HOST = r"(?P<host>[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)"
_ORIGIN = (
    re.compile(rf"https?://(?:[^/@\s]*@)?{_HOST}(?::\d+)?/(?P<path>\S+)"),
    re.compile(rf"ssh://(?:[^/@\s]*@)?{_HOST}(?::\d+)?/(?P<path>\S+)"),
    re.compile(rf"(?:[\w.-]+@){_HOST}:(?P<path>\S+)"),
)
_PART = re.compile(r"[A-Za-z0-9._~-]+")
_LAYOUTS = {
    "github": ("/blob/{commit}/{file}#{lines}", "/pull/"),
    "gitlab": ("/-/blob/{commit}/{file}#{lines}", "/-/merge_requests/"),
}
_HOSTS = {"github.com": "github", "gitlab.com": "gitlab"}


def web_address(repo: str) -> tuple[str, str] | None:
    """(https address of the origin repository, its host); None when origin names no web host."""
    origin = (git(repo, "config", "--get", "remote.origin.url") or "").strip()
    found = next((m for p in _ORIGIN if (m := p.fullmatch(origin))), None)
    if not found:
        return None
    path = found["path"].strip("/").removesuffix(".git")
    parts = path.split("/")
    if len(parts) < 2 or not all(_PART.fullmatch(p) and p not in (".", "..") for p in parts):
        return None
    host = found["host"].lower()
    return f"https://{host}/{path}", host


def _template(base: str, host: str, asked: object) -> str | None:
    """The line link of the origin repository. On a host that is not known, the draft only picks a layout."""
    if not isinstance(asked, str):
        return None
    if kind := _HOSTS.get(host):
        return base + _LAYOUTS[kind][0]
    return next(
        (base + line for line, _ in _LAYOUTS.values() if asked.lower() == (base + line).lower()), None
    )


def _request_link(base: str, given: object) -> dict | None:
    """The link to a pull request of the origin repository, rebuilt from its number."""
    href = given.get("href") if isinstance(given, dict) else None
    if not isinstance(href, str):
        return None
    for _, request in _LAYOUTS.values():
        found = re.fullmatch(re.escape(base + request) + r"([0-9]{1,9})/?", href, re.IGNORECASE)
        if found:
            return {"href": base + request + found[1], "text": "Pull request #" + found[1]}
    return None


def _cite_text(c: dict) -> str:
    start, end = c.get("start_line"), c.get("end_line")
    return f"{c.get('file')}:{start}" + ("" if end in (None, start) else f"-{end}")


def _known(c: object, repo: str, commits: tuple[str, str]) -> bool:
    """True when a citation inside a sentence names one of the two commits and a file that is in it."""
    if not isinstance(c, dict) or not isinstance(c.get("file"), str):
        return False
    commit = resolve(repo, c.get("commit"))
    if commit not in commits or {".", ".."} & set(norm_file(c["file"]).split("/")):
        return False
    if read_source(repo, commit, c["file"]) is None:
        return False
    c["commit"] = commit
    return True


def _check_cites(value: object, repo: str, commits: tuple[str, str]) -> object:
    """A rich text with every citation the program cannot stand behind turned into its words."""
    if isinstance(value, list):
        return [_check_cites(v, repo, commits) for v in value]
    if isinstance(value, dict):
        if set(value) == {"cite"}:
            c = value["cite"]
            return (
                value if _known(c, repo, commits) else {"code": _cite_text(c if isinstance(c, dict) else {})}
            )
        return {k: _check_cites(v, repo, commits) for k, v in value.items()}
    return value


def ours(report: dict, repo: str, base: str, head: str) -> None:
    """Replace what a draft said about links with what the program knows of the repository."""
    where = web_address(repo)
    asked = report.pop("repo", None)
    if where and isinstance(asked, dict) and (template := _template(*where, asked.get("url_template"))):
        report["repo"] = {"url_template": template}
    if isinstance(page := report.get("page"), dict):
        given = page.pop("header_link", None)
        if where and (link := _request_link(where[0], given)):
            page["header_link"] = link
    for key in ("note", "footer", "sections", "rail"):
        if key in report:
            report[key] = _check_cites(report[key], repo, (base, head))


def without_links(value: object) -> object:
    """A draft without any address: no citation url, and each link item only its words."""
    if isinstance(value, list):
        return [without_links(v) for v in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"link"} and isinstance(value["link"], dict):
        return str(value["link"].get("text") or "")
    return {k: without_links(v) for k, v in value.items() if not (k == "url" and "file" in value)}
