"""GitHub adapter. Reads: GET allowlist (NFR-20 layer 4). The only write is a git push to a fix/* branch.

GET allowlist (anchored): /repos/{o}/{r}   /repos/{o}/{r}/commits/{sha}   /repos/{o}/{r}/compare/{base}...{head}
  /repos/{o}/{r}/contents/{path}   (path segments [A-Za-z0-9._-], no '..'; ref passed as query)
Push: `git push origin refs/heads/<b>:refs/heads/<b>` only for ^fix/[A-Za-z0-9._/-]+$ with no '..'.
No GitHub API write endpoints exist here. Token from env GITHUB_TOKEN, read per call.
"""
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .core import Client, DependencyError, MissingCredentials, Refused

_N = r"(?!\.{1,2}(?:/|$))[A-Za-z0-9_.-]+"  # a segment, never "." or ".."
_REF = r"(?!\.)(?:[A-Za-z0-9_/-]|\.(?!\.))+"  # no ".." inside a ref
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


_HELPER = '!f() { echo username=x-access-token; echo password=$GITHUB_TOKEN; }; f'  # token only in child env


def push_command(branch, hooks_dir):
    """The exact argv for a fix-branch push; raises Refused for anything else."""
    if (not FIX_BRANCH.fullmatch(branch) or ".." in branch or "//" in branch
            or branch.endswith(("/", ".", ".lock")) or "/." in branch):
        raise Refused(f"push refused: {branch!r} is not an allowed fix/* branch")
    return ["git", "-c", f"core.hooksPath={hooks_dir}", "-c", "credential.helper=",
            "-c", f"credential.helper={_HELPER}", "push", "--no-verify", "origin",
            f"refs/heads/{branch}:refs/heads/{branch}"]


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

    def push_fix_branch(self, repo_dir, branch, incident_id=None, run=subprocess.run, allowed_push_url=None):
        log, ref = self.client.log, f"refs/heads/{branch}"

        def rec(outcome, status=None):
            log.record("github", "PUSH", "origin", ref, outcome, status, incident_id)

        with tempfile.TemporaryDirectory() as tmp:
            hooks = Path(tmp, "hooks")
            hooks.mkdir()
            cfg = Path(tmp, "gitconfig")
            cfg.write_text("")
            try:
                cmd = push_command(branch, hooks)
            except Refused:
                rec("refused")
                raise
            token = os.environ.get("GITHUB_TOKEN")
            if not token:
                rec("no_credentials")
                raise MissingCredentials("GITHUB_TOKEN not set")
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(cfg), GIT_TERMINAL_PROMPT="0",
                       GITHUB_TOKEN=token)
            ok_urls = {allowed_push_url} if allowed_push_url else {f"https://github.com/{self.repo}",
                                                                   f"https://github.com/{self.repo}.git"}
            try:
                u = run(["git", "remote", "get-url", "--push", "origin"], cwd=repo_dir, capture_output=True,
                        text=True, timeout=30, env=env)
                if u.returncode or u.stdout.strip() not in ok_urls:
                    rec("refused")
                    raise Refused("push refused: origin push URL is not the configured repository")
                r = run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=60, env=env)
            except (OSError, subprocess.TimeoutExpired) as e:
                rec("error")
                raise DependencyError(f"git push failed: {type(e).__name__}")
        rec("ok" if r.returncode == 0 else "error", r.returncode)
        if r.returncode:
            raise DependencyError("git push failed (exit %d)" % r.returncode)
        return cmd
