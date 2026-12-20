"""Pin a single ordered set of product revisions before starting any build or write."""
from concurrent.futures import ThreadPoolExecutor
import json
import os

from .catalog import HUB, ROOT, OUT, SHA, BUMP, require, select
from .source import checkout
from .versions import encode, fingerprint, local_reader, metadata, package_version

MODES = ("verify", "test", "build", "rehearse", "access", "release")


def authorize(raw, bump, confirmation, env=None):
    # No default target for a release. The confirmation covers the chosen set and increment.
    env = os.environ if env is None else env
    products = select(raw)
    require(bump in BUMP, "Invalid increment")
    canonical = "all" if raw == "all" else ",".join(p.id for p in products)
    require(raw == canonical and confirmation == f"RELEASE {canonical} {bump}",
            "Explicit release approval required: RELEASE <all or sorted IDs> <increment>")
    if env.get("GITHUB_ACTIONS") == "true":
        require(env.get("GITHUB_REPOSITORY") == HUB and env.get("GITHUB_REF") == "refs/heads/main"
                and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
                and env.get("GITHUB_RUN_ATTEMPT") == "1",
                "Release requires a new manual dispatch from the hub's main branch")


def product_plan(p, bump, mode):
    with checkout(p, ROOT.parent, remote=True) as (root, sha):
        read = local_reader(root)
        current = package_version(p, read("package.json"))
        row = dict(id=p.id, repo=p.repo, base=sha, current=current)
        if mode in ("release", "rehearse", "access"):
            _, upcoming, changes = metadata(p, read, bump)
            row.update(next=upcoming, diff=fingerprint(changes))
        return row


def make_plan(products, bump, mode):
    require(mode in MODES and bump in BUMP, "Invalid plan")
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda p: product_plan(p, bump, mode), products))
    plan = dict(bump=bump, entries=rows)
    OUT.mkdir(exist_ok=True)
    (OUT / "plan.json").write_text(encode(plan))
    for row in rows:
        print(f"{row['id']} {row['repo']} @ {row['base'][:8]} "
              f"{row['current']} -> {row.get('next', row['current'])}")
    if os.environ.get("GITHUB_OUTPUT"):
        values = dict(matrix=dict(include=rows), plan=plan, repos=",".join(p.repo for p in products))
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for name, value in values.items():
                text = json.dumps(value, separators=(",", ":")) if isinstance(value, dict) else value
                output.write(f"{name}={text}\n")
    return plan


def validate(plan, products, bump):
    rows = plan["entries"]
    require(plan["bump"] == bump and len(rows) == len(products), "Plan selection changed")
    for p, row in zip(products, rows):
        require(row["id"] == p.id and row["repo"] == p.repo and SHA.fullmatch(row["base"]),
                f"Wrong product or commit for {p.repo}")
    return rows
