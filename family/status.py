"""Cross-check GitHub Pages deployments, stable tags and npm provenance metadata."""
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

from .catalog import PRODUCTS, OUT, SHA, version, require
from .github import GitHub
from .versions import encode, package_version


def registry(path):
    url = "https://registry.npmjs.org/" + path
    with urlopen(Request(url, headers={"Cache-Control": "no-cache"}), timeout=35) as res:
        return json.load(res)


def provenance(p, entry, latest):
    """Compare SLSA statement fields. This is not a cryptographic signature verifier."""
    dist = entry["dist"]
    path = "-/npm/v1/attestations/" + quote(p.package, safe="@").replace("%2F", "%2f") + "@" + latest
    if (entry.get("_npmUser", {}).get("trustedPublisher", {}).get("id") != "github" or
            dist.get("attestations", {}).get("url", "").lower() !=
            ("https://registry.npmjs.org/" + path).lower()):
        return None
    items = [s for s in registry(path)["attestations"]
             if s["predicateType"] == "https://slsa.dev/provenance/v1"]
    if len(items) != 1:
        return None
    payload = items[0]["bundle"]["dsseEnvelope"]["payload"]
    statement = json.loads(base64.b64decode(payload))
    definition = statement["predicate"]["buildDefinition"]
    workflow = definition["externalParameters"]["workflow"]
    sha = definition["resolvedDependencies"][0]["digest"]["gitCommit"]
    integrity = "sha512-" + base64.b64encode(
        bytes.fromhex(statement["subject"][0]["digest"]["sha512"])).decode()
    if (workflow["repository"] == p.web and workflow["ref"] == "refs/heads/main" and
            workflow["path"] == ".github/workflows/npm-publish.yml" and
            integrity == dist["integrity"] and SHA.fullmatch(sha)):
        return sha
    return None


def npm_state(p):
    data = registry(quote(p.package, safe="@").replace("%2F", "%2f"))
    latest = version(data["dist-tags"]["latest"])
    entry = data["versions"][latest]
    require(data["name"] == entry["name"] == p.package and latest == entry["version"],
            f"Unexpected npm metadata for {p.repo}")
    return dict(latest=latest, sha=provenance(p, entry, latest),
                published=data["time"][latest], deprecated=bool(entry.get("deprecated")))


def dependencies(package):
    result = []
    for section, label in (("dependencies", "実行時"), ("optionalDependencies", "任意"),
                           ("devDependencies", "開発時"), ("peerDependencies", "peer")):
        for dep in PRODUCTS:
            pin = package.get(section, {}).get(dep.package)
            if pin is not None:
                result.append(dict(id=dep.id, spec=pin, kind=label))
    return result


def inspect(p, gh):
    head = gh.head(p)
    text = gh.file(p, head, "package.json")
    current = package_version(p, text)
    release = gh.call(p, "releases/latest")
    tag = version(release["tag_name"])
    obj = gh.call(p, f"git/ref/tags/{tag}")["object"]
    if obj["type"] == "tag":
        obj = gh.call(p, "git/tags/" + obj["sha"])["object"]
    require(obj["type"] == "commit" and SHA.fullmatch(obj["sha"]), f"Invalid {p.repo} tag")
    stable = not release["draft"] and not release["prerelease"] and bool(release["assets"])
    dep = gh.call(p, "deployments?environment=github-pages&per_page=1")
    state = {}
    if dep:
        latest = gh.call(p, f"deployments/{int(dep[0]['id'])}/statuses?per_page=1")
        state = latest[0] if latest else {}
    pages = dict(sha=dep[0]["sha"] if dep else None, state=state.get("state", "missing"),
                 target=state.get("environment_url") == p.app)
    rel = dict(tag=tag, sha=obj["sha"], published=release["published_at"], stable=stable)
    npm = npm_state(p)
    checks = dict(pages=pages["state"] == "success" and pages["target"] and pages["sha"] == head,
                  release=stable and tag == current and rel["sha"] == head,
                  npm=npm["latest"] == current and npm["sha"] == head and not npm["deprecated"])
    return dict(id=p.id, repo=p.repo, name=p.name, commit=head, version=current,
                pages=pages, release=rel, npm=npm, checks=checks, verified=all(checks.values()),
                dependencies=dependencies(json.loads(text)))


def snapshot(products=PRODUCTS, gh=None):
    gh = gh or GitHub()
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda p: inspect(p, gh), products))
    return dict(checked=datetime.now(timezone.utc).isoformat(timespec="seconds"), products=rows)


def report(data):
    OUT.mkdir(exist_ok=True)
    (OUT / "status.json").write_text(encode(data))
    print("ID  Product         Main      Package  Pages     Release  npm    All match")
    for r in data["products"]:
        print(f"{r['id']}  {r['repo']:<14}  {r['commit'][:8]}  {r['version']:<7}  "
              f"{r['pages']['state']:<8}  {r['release']['tag']:<7}  {r['npm']['latest']:<5}  "
              f"{'OK' if r['verified'] else 'REVIEW'}")
