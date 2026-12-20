"""Read-only product builds. Never publish, push or write into sibling checkouts."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from .catalog import OUT, require
from .source import checkout, run
from .versions import encode, package_version, prepare


def browser_tests(p, root, browser):
    if p.kind not in ("vite", "radar") or browser == "none":
        return
    if os.environ.get("GITHUB_ACTIONS") == "true":
        run("node_modules/.bin/playwright", "install", "--with-deps", "chromium", cwd=root)
    if p.kind == "vite":
        args = []
        chromium = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
        if chromium and os.environ.get("GITHUB_ACTIONS") != "true":
            # Use the product config with the system browser, bound to loopback.
            config = root / "family.playwright.config.ts"
            config.write_text(
                "import base from './playwright.config.ts';\n"
                "export default { ...base, webServer: { ...base.webServer,\n"
                "  command: 'npm run preview -- --host 127.0.0.1 --port 4173 --strictPort',\n"
                "  reuseExistingServer: false }, use: { ...base.use, launchOptions: {\n"
                f"  executablePath: {json.dumps(chromium)}"
                " } } };\n")
            args = ["--config", config.name]
        run("npm", "run", "test:e2e", "--", "--workers=1", *args, cwd=root)
    else:
        run("npm", "run", "test:browser", "--", "--workers=1", cwd=root)
        if browser == "full":
            run("npm", "run", "test:browser:offline", "--", "--workers=1", cwd=root)


def normalize_package_files(root, entries):
    """Match hosted GitHub file modes even in Cloud with umask 0077.

    Only touch regular pack inputs in the private disposable checkout.
    """
    for entry in entries:
        relative = Path(entry["path"])
        require(not relative.is_absolute() and ".." not in relative.parts, "Invalid npm input path")
        file = root / relative
        require(file.resolve() == root.resolve() / relative and file.is_file()
                and file.stat().st_nlink == 1, f"Refusing linked npm input {relative}")
        mode = file.stat().st_mode & 0o777
        public = 0o755 if mode & 0o111 else 0o644
        if mode != public:
            file.chmod(public)


def stage(p, root, result):
    site = root / p.site
    require((site / "index.html").is_file(), f"{p.repo} has no site entry")
    require(site.resolve() == root.resolve() / p.site and
            not any(f.is_symlink() for f in site.rglob("*")), "Refusing symlinks in site")
    dest = OUT / result["mode"]
    dest.mkdir(parents=True, exist_ok=True)
    artifact = Path(tempfile.mkdtemp(prefix=f"{p.id}-{p.repo}-", dir=dest))
    [preview] = json.loads(run("npm", "pack", "--dry-run", "--json", "--ignore-scripts",
                               cwd=root, capture=True))
    normalize_package_files(root, preview["files"])
    [package] = json.loads(run("npm", "pack", "--json", "--ignore-scripts",
                               "--pack-destination", str(artifact), cwd=root, capture=True))
    name = f"pkistudio-{p.repo}-{result['version']}.tgz"
    require((package["name"], package["version"], package["filename"]) ==
            (p.package, result["version"], name), f"Unexpected tarball for {p.repo}")
    require([f["path"] for f in package["files"]] == [f["path"] for f in preview["files"]],
            f"Tarball input list changed for {p.repo}")
    archive = (artifact / name).read_bytes()
    integrity = "sha512-" + base64.b64encode(hashlib.sha512(archive).digest()).decode()
    require(integrity == package["integrity"], f"Tarball integrity mismatch for {p.repo}")
    shutil.copytree(site, artifact / "site")
    result["integrity"] = integrity
    (artifact / "result.json").write_text(encode(result))
    print(f"Artifacts: {artifact}", flush=True)


def build(p, mode, workspace, remote=False, bump="patch", browser="none", expected=None):
    require(mode in ("test", "build", "verify", "rehearse"), "Unknown build mode")
    with checkout(p, workspace, remote, expected) as (root, sha):
        current = package_version(p, (root / "package.json").read_text())
        result = dict(id=p.id, repo=p.repo, base=sha, version=current, mode=mode)
        if mode == "rehearse":
            result["version"], result["diff"] = prepare(p, root, bump)

        def script(name):
            run("npm", "run", name, cwd=root)

        run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=root)
        if p.kind == "radar":
            if mode == "build":
                script("build")
            else:
                script("verify")  # type checks, build, core tests and web audit
                script("test:package")
        else:
            if mode != "build":
                script("test")
            if p.kind == "vite":
                if mode != "test" or browser != "none":
                    script("build")  # includes check
                else:
                    script("check")
            else:
                script("check")
                if p.kind == "resolver":
                    if mode != "build":
                        script("test:package")
                        script("audit:offline")
                    if mode != "test":
                        script("pages:prepare")
        if mode != "build":
            browser_tests(p, root, browser)
        if mode != "test":
            stage(p, root, result)
        print(f"PASS {p.id} {p.repo} {result['version']} {mode}", flush=True)
        return result
