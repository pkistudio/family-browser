"""Build a narrowly scoped, reproducible version diff without executing remote code."""
import base64
import hashlib
import json
from pathlib import Path

from .catalog import require, version, next_version
from .source import run


def encode(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def package_version(p, data):
    package = json.loads(data)
    require(package.get("name") == p.package and not package.get("private"),
            f"Invalid package for {p.repo}")
    return version(package.get("version"))


def metadata(p, read, bump):
    """read(path) returns text or None for missing files. All paths are controlled here."""
    old = package_version(p, read("package.json"))
    new = next_version(old, bump)
    changes = {}
    for name in ("package.json", "package-lock.json"):
        text = read(name)
        obj = json.loads(text)
        require(text == encode(obj), f"Unexpected JSON formatting in {name}")
        items = [obj]
        if name == "package-lock.json":
            items.append(obj["packages"][""])
        for entry in items:
            require(entry["name"] == p.package and entry["version"] == old,
                    f"Out-of-sync {name} in {p.repo}")
            entry["version"] = new
        changes[name] = encode(obj)

    def update(path, pattern):
        text = changes[path] if path in changes else read(path)
        before = pattern.format(v=old)
        require(text and text.count(before) == 1, f"Unexpected version marker in {p.repo}/{path}")
        changes[path] = text.replace(before, pattern.format(v=new))

    if p.kind != "radar":
        update("README.md", "Current version: {v}\n")
    if p.kind == "vite":
        update("src/version.ts", ": '{v}';")
    if p.kind in ("static", "resolver"):
        update(f"app/static/{p.repo}-core.js", "const VERSION = '{v}';")
        identifier = "APP_VERSION" if p.kind == "static" else "VERSION"
        update(f"app/static/{p.repo}.js", "const " + identifier + " = '{v}';")
        update("docs/api-specification.md", "Version: {v}\n")
        update("docs/api-specification.md", "The current value is `{v}`.")
    if p.kind == "static":
        for name in ("docs/development-process", "docs/feature-specification",
                     "docs/github-prerequisites", "docs/npm-publishing", "docs/release-process",
                     "manuals/dereditor-developer-guide", "manuals/dereditor-user-manual"):
            update(f"{name}.md", "Version: {v}\n")
        update("manuals/dereditor-developer-guide.md", "pkistudio-dereditor-{v}.tgz")
    if p.kind == "resolver":
        update("docs/architecture.md", "Version: {v}\n")
        update("README.md", "[the v{v} release notes](docs/releases/v{v}.md)")
        notes = f"docs/releases/v{new}.md"
        require(read(notes) is None, f"Existing notes at {notes}. Review the release manually.")
        changes[notes] = (f"# ASN.1 Resolver v{new}\n\n"
                          f"This release updates the viewer and Core version from v{old} to v{new}.\n"
                          "The version preparation keeps dependencies and API contracts intact.\n\n"
                          "See the [release process](../release-process.md) for distribution details.\n")
    return old, new, changes


def local_reader(root: Path):
    def read(path):
        file = root / path
        require(file.resolve() == root.resolve() / path, f"Refusing a symlink at {path}")
        return file.read_text() if file.is_file() else None
    return read


def fingerprint(changes):
    return hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()


def additions(changes):
    return [{"path": path, "contents": base64.b64encode(text.encode()).decode()}
            for path, text in changes.items()]


def prepare(p, root, bump):
    """Compare our exact patch with the product's own preparation in a disposable clone."""
    read = local_reader(root)
    old, new, changes = metadata(p, read, bump)
    if p.kind == "static":
        impact = run("node", "scripts/release-impact.js", *changes, cwd=root, capture=True)
        require(json.loads(impact)["releaseRequired"], "DerEditor classified this as merge-only")
    if p.kind == "radar":
        run("npm", "version", new, "--no-git-tag-version", "--ignore-scripts", cwd=root)
    else:
        script = "scripts/prepare-release." + ("js" if p.kind == "static" else "mjs")
        if p.kind == "resolver":
            notes = f"docs/releases/v{new}.md"
            (root / notes).write_text(changes[notes])
            (root / "README.md").write_text(changes["README.md"])
        run("node", script, "apply", new, cwd=root)
    actual = set(run("git", "diff", "--name-only", "HEAD", cwd=root, capture=True).splitlines())
    actual.update(run("git", "ls-files", "--others", "--exclude-standard", cwd=root,
                      capture=True).splitlines())
    require(actual == set(changes), f"Unexpected version diff for {p.repo}: {actual ^ set(changes)}")
    for path, text in changes.items():
        require(read(path) == text, f"Version scripts differ for {p.repo}/{path}")
    run("git", "diff", "--check", "HEAD", cwd=root)
    print(f"Rehearsal {old} -> {new}, {len(changes)} files, no remote writes", flush=True)
    return new, fingerprint(changes)
