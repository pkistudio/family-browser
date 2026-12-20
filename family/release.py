"""Controller for explicit, version-only releases via the existing product workflows.

This module only reads metadata and calls APIs. It never runs product code, uploads
npm tarballs, stores tokens or force-updates a ref.
"""
from dataclasses import dataclass
import os
import time

from .catalog import FamilyError, Product, SHA, require, select
from .plan import authorize, validate
from .status import inspect, registry
from .versions import additions, fingerprint, metadata


def log(message):
    print(message, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            summary.write(f"- {message}\n")


@dataclass
class Candidate:
    product: Product
    base: str
    version: str
    changes: dict
    branch: str = ""
    head: str = ""
    number: int = 0
    node: str = ""


def preflight(gh, p, row, bump):
    status = inspect(p, gh)
    require(status["commit"] == row["base"], f"{p.repo} moved after planning")
    release, npm = status["release"], status["npm"]
    require(status["checks"]["pages"] and release["stable"] and not npm["deprecated"]
            and status["version"] == release["tag"] == npm["latest"] and release["sha"] == npm["sha"],
            f"{p.repo} has an incomplete release. Reconcile it first.")
    if release["sha"] != status["commit"]:
        # Permit normal development on main since the last successfully published tag.
        comparison = gh.call(p, f"compare/{release['sha']}...{status['commit']}?per_page=1")
        require(comparison["status"] == "ahead", f"{p.repo} has diverged from its release tag")
    old, new, changes = metadata(p, gh.reader(p, row["base"]), bump)
    require((old, new, fingerprint(changes)) == (row["current"], row["next"], row["diff"]),
            f"{p.repo} does not match the rehearsed patch")
    require(new not in registry(f"@pkistudio%2f{p.repo}")["versions"],
            f"{p.repo}@{new} already exists on npm")
    tags = gh.call(p, f"git/matching-refs/tags/{new}")
    require(all(t["ref"] != f"refs/tags/{new}" for t in tags), f"{p.repo} tag {new} already exists")
    for path in sorted(p.checks):
        config = gh.call(p, "actions/workflows/" + path.split("/")[-1])
        require(config["state"] == "active" and config["path"] == path, f"Disabled workflow {path}")
    pulls = gh.call(p, "pulls?state=open&base=main&per_page=100")
    require(len(pulls) < 100 and not any("-family-release-" in pr["head"]["ref"] for pr in pulls),
            f"Review outstanding release PRs in {p.repo}")
    issues = gh.call(p, "issues?state=open&per_page=100")
    require(len(issues) < 100 and not any(i["title"] == f"Release {p.name} {new}" for i in issues),
            f"Review outstanding release issues in {p.repo}")
    log(f"{p.id} {p.name} {old} → {new} verified against {row['base'][:12]}")
    return Candidate(p, row["base"], new, changes)


CREATE_COMMIT = """
mutation ($input: CreateCommitOnBranchInput!) {
  createCommitOnBranch(input: $input) { commit { oid } }
}"""
READY = """
mutation ($id: ID!) {
  markPullRequestReadyForReview(input: {pullRequestId: $id}) {
    pullRequest { isDraft headRefOid }
  }
}"""


def open_draft(gh, c):
    p = c.product
    require(gh.head(p) == c.base, f"{p.repo} changed before issue creation")
    title = f"Release {p.name} {c.version}"
    body = (f"PKI Studio Family Browser release from `{c.base}`.\n\n"
            "Update version metadata only. Keep all dependency versions unchanged. "
            "Validate the pull request, then merge and verify Pages, GitHub Release and npm.")
    issue = gh.call(p, "issues", dict(title=title, body=body))
    number = int(issue["number"])
    log(f"{p.id} [Issue #{number}]({p.web}/issues/{number})")
    c.branch = f"agent/issue-{number}-family-release-" + c.version.replace(".", "-")
    gh.call(p, "git/refs", dict(ref=f"refs/heads/{c.branch}", sha=c.base))
    commit = dict(branch=dict(repositoryNameWithOwner=p.full, branchName=c.branch),
                  expectedHeadOid=c.base, message=dict(headline=title),
                  fileChanges=dict(additions=additions(c.changes)))
    data = gh.api("graphql", dict(query=CREATE_COMMIT, variables=dict(input=commit)))
    c.head = data["createCommitOnBranch"]["commit"]["oid"]
    require(SHA.fullmatch(c.head), "Missing release commit")
    pr = gh.call(p, "pulls", dict(title=title, body=body + f"\n\nCloses #{number}",
                                  head=c.branch, base="main", draft=True))
    c.number = int(pr["number"])
    c.node = pr["node_id"]
    log(f"{p.id} [Draft PR #{c.number}]({p.web}/pull/{c.number}) at {c.head[:12]}")
    require(pr["head"]["sha"] == c.head and pr["base"]["sha"] == c.base, "Unexpected PR revision")


def checked(gh, p, sha, event, branch):
    result = gh.call(p, f"actions/runs?head_sha={sha}&event={event}&per_page=100")
    require(result["total_count"] <= 100, f"Too many checks for {sha}")
    found = {}
    for run in result["workflow_runs"]:
        if (run["head_sha"] == sha and run["head_branch"] == branch and run["event"] == event
                and (run.get("head_repository") or {}).get("full_name") == p.full):
            found.setdefault(run["path"], run)
    for run in found.values():
        if run["status"] == "completed" and run["conclusion"] != "success":
            raise FamilyError(f"{p.repo} {run['conclusion']} at {p.web}/actions/runs/{run['id']}")
    return p.checks <= found.keys() and all(r["status"] == "completed" for r in found.values())


def wait_for(label, condition, deadline, seconds=900):
    end = min(deadline, time.monotonic() + seconds)
    while time.monotonic() < end:
        if condition():
            log(f"{label} OK")
            return
        time.sleep(15)
    raise FamilyError(f"Timed out at {label}. Inspect the existing run before retrying.")


def check_pr(gh, c):
    p = c.product
    pr = gh.call(p, f"pulls/{c.number}")
    require(pr["state"] == "open" and pr["head"]["sha"] == c.head and pr["draft"]
            and pr["base"]["ref"] == "main" and pr["base"]["sha"] == gh.head(p) == c.base,
            f"PR or main changed in {p.repo}")
    require(checked(gh, p, c.head, "pull_request", c.branch), f"{p.repo} checks changed")


def merge(gh, c):
    p = c.product
    check_pr(gh, c)
    data = gh.api("graphql", dict(query=READY, variables={"id": c.node}))
    ready = data["markPullRequestReadyForReview"]["pullRequest"]
    require(not ready["isDraft"] and ready["headRefOid"] == c.head, "PR head changed")
    require(gh.head(p) == c.base, f"{p.repo} main changed before merge")
    merged = gh.call(p, f"pulls/{c.number}/merge",
                     dict(merge_method="squash", sha=c.head,
                          commit_title=f"Release {p.name} {c.version} (#{c.number})"), "PUT")
    require(merged["merged"] and SHA.fullmatch(merged["sha"]), f"Merge failed for {p.repo}")
    sha = merged["sha"]
    log(f"{p.id} [Merged {sha[:12]}]({p.web}/commit/{sha})")
    require(gh.head(p) == sha, f"{p.repo} main changed after merge")
    return sha


def published(gh, c, sha):
    state = inspect(c.product, gh)
    require(state["commit"] == sha and state["version"] == c.version,
            f"{c.product.repo} changed after publication")
    return state["verified"]


def execute(gh, products, plan, raw, bump, confirmation, *, access_only=False):
    require(tuple(products) == select(raw), "The requested targets differ from the release plan")
    if not access_only:
        authorize(raw, bump, confirmation)
    rows = validate(plan, products, bump)
    deadline = time.monotonic() + 50 * 60
    candidates = [preflight(gh, p, row, bump) for p, row in zip(products, rows)]
    if access_only:
        log("Read-only preflight complete. No issues, branches, merges or releases created.")
        return
    for c in candidates:
        open_draft(gh, c)
    # All Draft PRs must pass before any product may merge.
    for c in candidates:
        wait_for(f"{c.product.id} PR checks",
                 lambda: checked(gh, c.product, c.head, "pull_request", c.branch), deadline)
    for c in candidates:
        check_pr(gh, c)
    for c in candidates:
        p = c.product
        require(deadline - time.monotonic() > 300, "Too little time to start another merge")
        sha = merge(gh, c)
        wait_for(f"{p.id} main checks", lambda: checked(gh, p, sha, "push", "main"), deadline)
        wait_for(f"{p.id} Pages, GitHub Release, npm",
                 lambda: published(gh, c, sha), deadline, seconds=240)
        log(f"{p.id} [{p.name} {c.version}]({p.web}/releases/tag/{c.version}) published and verified")
