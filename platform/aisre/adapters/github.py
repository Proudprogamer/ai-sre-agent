"""GitHub adapter. Reads: GET allowlist (NFR-20 layer 4). The only write is a git push to a fix/* branch.

GET allowlist (anchored): /repos/{o}/{r}   /repos/{o}/{r}/commits/{sha}   /repos/{o}/{r}/compare/{base}...{head}
  /repos/{o}/{r}/contents/{path}   (path segments [A-Za-z0-9._-], no '..'; ref passed as query)
Push: `git push origin refs/heads/<b>:refs/heads/<b>` only for ^fix/[A-Za-z0-9._/-]+$ with no '..'.
No GitHub API write endpoints exist here. Token from env GITHUB_TOKEN, read per call.
"""
import os
import re
import subprocess

from .core import Client, DependencyError, MissingCredentials, Refused

_N = r"[A-Za-z0-9_.-]+"
_REF = r"[A-Za-z0-9_.-]+"
ALLOWLIST = [re.compile(p) for p in (
    rf"/repos/{_N}/{_N}", rf"/repos/{_N}/{_N}/commits/[A-Fa-f0-9]{{7,40}}",
    rf"/repos/{_N}/{_N}/compare/{_REF}\.\.\.{_REF}", rf"/repos/{_N}/{_N}/contents/(?:{_N}/)*{_N}")]
FIX_BRANCH = re.compile(r"fix/[A-Za-z0-9._/-]+")


def _headers():
    tok = os.environ.get("GITHUB_TOKEN")
    if not tok:
        raise MissingCredentials("GITHUB_TOKEN not set")
    return {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "aisre"}


def push_command(branch):
    """The exact argv for a fix-branch push; raises Refused for anything else."""
    if (not FIX_BRANCH.fullmatch(branch) or ".." in branch or "//" in branch
            or branch.endswith(("/", ".", ".lock")) or "/." in branch):
        raise Refused(f"push refused: {branch!r} is not an allowed fix/* branch")
    return ["git", "push", "origin", f"refs/heads/{branch}:refs/heads/{branch}"]


class GitHubAdapter:
    def __init__(self, repo, **kw):
        if not re.fullmatch(rf"{_N}/{_N}", repo) or ".." in repo:
            raise ValueError("repo must be owner/name")
        self.repo = repo
        self.client = Client("github", "https://api.github.com", _headers, **kw)

    def request(self, method, path, query=None, incident_id=None):
        if method != "GET" or "?" in path or ".." in path.replace("...", "") \
                or not any(p.fullmatch(path) for p in ALLOWLIST):
            self.client.refuse(method, path, incident_id)
        return self.client.get(path, query, incident_id)

    def get_repo(self, **kw):
        return self.request("GET", f"/repos/{self.repo}", **kw)

    def get_commit(self, sha, **kw):
        return self.request("GET", f"/repos/{self.repo}/commits/{sha}", **kw)

    def compare(self, base, head, **kw):
        return self.request("GET", f"/repos/{self.repo}/compare/{base}...{head}", **kw)

    def get_contents(self, path, ref, **kw):
        return self.request("GET", f"/repos/{self.repo}/contents/{path}", {"ref": ref}, **kw)

    def push_fix_branch(self, repo_dir, branch, incident_id=None, run=subprocess.run):
        log = self.client.log
        try:
            cmd = push_command(branch)
        except Refused:
            log.record("github", "PUSH", "origin", f"refs/heads/{branch}", "refused", None, incident_id)
            raise
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            r = run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=60, env=env)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.record("github", "PUSH", "origin", f"refs/heads/{branch}", "error", None, incident_id)
            raise DependencyError(f"git push failed: {type(e).__name__}")
        log.record("github", "PUSH", "origin", f"refs/heads/{branch}",
                   "ok" if r.returncode == 0 else "error", r.returncode, incident_id)
        if r.returncode:
            raise DependencyError("git push failed (exit %d)" % r.returncode)
        return cmd
