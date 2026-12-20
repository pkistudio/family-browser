"""Source selection never resets or installs dependencies into a user's checkout."""
import os
from pathlib import Path
import subprocess
import tempfile
from contextlib import contextmanager

from .catalog import ORG, ROOT, require


def run(*args, cwd=ROOT, capture=False, timeout=600):
    # No GitHub or npm credentials, workflow output paths or OIDC handles in child tools.
    allow = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "CI", "CHROMIUM_PATH",
             "PLAYWRIGHT_BROWSERS_PATH", "npm_config_cache", "NPM_CONFIG_CACHE",
             "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
             "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "GIT_SSL_CAINFO"}
    env = {k: v for k, v in os.environ.items() if k in allow}
    env.update(GIT_TERMINAL_PROMPT="0", NPM_CONFIG_USERCONFIG=os.devnull,
               npm_config_update_notifier="false", npm_config_audit="false",
               npm_config_fund="false")
    result = subprocess.run(args, cwd=cwd, check=True, text=True, env=env,
                            stdout=subprocess.PIPE if capture else None, timeout=timeout)
    return result.stdout.strip() if capture else None


def clone(repo, target):
    run("git", "clone", "--quiet", "--depth=1", "--no-tags", "--branch", "main",
        f"https://github.com/{ORG}/{repo}.git", str(target), timeout=180)


def check_origin(repo, path):
    require((path / ".git").exists(), f"{path} is not a Git checkout")
    url = run("git", "remote", "get-url", "origin", cwd=path, capture=True)
    require(url.removesuffix(".git") in (f"https://github.com/{ORG}/{repo}",
            f"git@github.com:{ORG}/{repo}", f"ssh://git@github.com/{ORG}/{repo}"),
            f"Unexpected origin for {path}. Check the repository or use --remote.")


def bootstrap(products, workspace):
    workspace.mkdir(parents=True, exist_ok=True)
    for repo in ["managedrules", *(p.repo for p in products)]:
        target = workspace / repo
        if target.exists() or target.is_symlink():
            check_origin(repo, target)
            print(f"Keep   {target}")
        else:
            clone(repo, target)
            print(f"Cloned {target}")


def head(path):
    return run("git", "rev-parse", "--verify", "HEAD", cwd=path, capture=True)


@contextmanager
def checkout(p, workspace, remote=False, expected=None):
    with tempfile.TemporaryDirectory(prefix=f"family-{p.repo}-") as tmp:
        path = Path(tmp) / p.repo
        if remote:
            clone(p.repo, path)
        else:
            source = workspace / p.repo
            require(source.exists(), f"{source} missing. Run npm run bootstrap or use --remote.")
            check_origin(p.repo, source)
            sha = head(source)
            run("git", "clone", "--quiet", "--no-checkout", "--no-hardlinks", str(source), str(path))
            run("git", "checkout", "--quiet", "--detach", sha, cwd=path)
            expected = expected or sha
        actual = head(path)
        require(not expected or expected == actual, f"{p.repo} moved. Generate a new plan.")
        print(f"\n[{p.id}] {p.name} @ {actual}", flush=True)
        yield path, actual
