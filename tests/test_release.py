"""Simulate the complete write path, including failures, without a real release."""
import base64
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import os
from unittest import TestCase
from unittest.mock import patch

from family.catalog import FamilyError, select
from family.release import execute, checked, wait_for
from family.versions import encode, fingerprint, metadata


BASE, HEAD, MERGED = "a" * 40, "b" * 40, "c" * 40


class FakeHub:
    def __init__(self, products):
        self.files = {}
        self.prs = {}
        self.writes = []
        self.merged = []
        self.failed = None
        self.delayed = None
        self.changed = None
        self.bad_npm = None
        rows = []
        for p in products:
            package = dict(name=p.package, version="1.2.3")
            files = {"package.json": encode(package),
                     "package-lock.json": encode({**package, "packages": {"": package}}),
                     "src/version.ts": "export const fallback = v ? v : '1.2.3';\n",
                     "README.md": "Current version: 1.2.3\n"}
            self.files[p.repo] = files
            old, new, changes = metadata(p, files.get, "patch")
            rows.append(dict(id=p.id, repo=p.repo, current=old, next=new,
                             diff=fingerprint(changes), base=BASE))
        self.plan = dict(entries=rows, bump="patch")

    def reader(self, p, sha):
        return self.files[p.repo].get

    def head(self, p):
        return MERGED if p.id in self.merged else BASE

    def state(self, p, gh):
        delivered = p.id in self.merged
        sha = self.head(p)
        current = "1.2.4" if delivered else "1.2.3"
        return dict(commit=sha, version=current, verified=not (delivered and p.id == self.bad_npm),
                    release=dict(sha=sha, tag=current, stable=True),
                    npm=dict(sha=sha, latest=current, deprecated=False), checks=dict(pages=True))

    def api(self, endpoint, body):
        assert endpoint == "graphql"
        if "input" in body["variables"]:
            req = body["variables"]["input"]
            assert req["expectedHeadOid"] == BASE
            assert req["branch"]["branchName"].startswith("agent/issue-10-")
            additions = {a["path"]: base64.b64decode(a["contents"]).decode()
                         for a in req["fileChanges"]["additions"]}
            assert "1.2.4" in additions["package.json"]
            assert all(not f.startswith(".github/") for f in additions)
            self.writes.append("commit")
            return dict(createCommitOnBranch=dict(commit=dict(oid=HEAD)))
        self.writes.append("ready")
        return dict(markPullRequestReadyForReview=dict(pullRequest=dict(isDraft=False,
                                                                        headRefOid=HEAD)))

    def call(self, p, path, body=None, method=None):
        if body is not None:
            self.writes.append(path)
        if path.startswith("actions/workflows/"):
            return dict(state="active", path=".github/workflows/" + path.split("/")[-1])
        if path.startswith(("git/matching-refs", "issues?", "pulls?")):
            return []
        if path == "issues":
            return dict(number=10)
        if path == "git/refs":
            assert body["sha"] == BASE
            return {}
        if path == "pulls":
            assert body["draft"] and "Closes #10" in body["body"]
            self.prs[p.id] = dict(state="open", number=11, node_id=p.id, draft=True,
                                  head=dict(sha=HEAD, ref=body["head"]),
                                  base=dict(sha=BASE, ref="main"))
            return self.prs[p.id]
        if path == "pulls/11":
            if self.changed == p.id:
                return {**self.prs[p.id], "head": {"sha": "f"*40}}
            return self.prs[p.id]
        if path == "pulls/11/merge":
            assert method == "PUT" and body["sha"] == HEAD and body["merge_method"] == "squash"
            self.merged.append(p.id)
            return dict(merged=True, sha=MERGED)
        if path.startswith("actions/runs?"):
            pushed = "event=push" in path
            sha = MERGED if pushed else HEAD
            runs = [dict(id=123, head_sha=sha, head_repository=dict(full_name=p.full),
                         head_branch="main" if pushed else self.prs[p.id]["head"]["ref"],
                         path=name, event="push" if pushed else "pull_request", status="completed",
                         conclusion="failure" if p.id == self.failed else "success")
                    for name in p.checks]
            if self.delayed == p.id:
                runs.pop()
            return dict(total_count=len(runs), workflow_runs=runs)
        raise AssertionError(path)


class Controller(TestCase):
    def setUp(self):
        self.products = select("02,06")
        self.hub = FakeHub(self.products)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.dict(os.environ, {"GITHUB_ACTIONS": "false",
                                                    "GITHUB_STEP_SUMMARY": ""}))
        stack.enter_context(patch("family.release.inspect", side_effect=self.hub.state))
        self.registry = stack.enter_context(patch("family.release.registry",
                                                  return_value={"versions": {}}))
        # A missing check or a failed postcondition must never become a long-running unit test.
        stack.enter_context(patch("family.release.time.sleep", side_effect=FamilyError("waiting")))

    def process(self, approval="RELEASE 02,06 patch", **kwargs):
        return execute(self.hub, self.products, self.hub.plan, "02,06", "patch", approval, **kwargs)

    def test_full_batch_waits_for_all_drafts_before_first_merge(self):
        self.process()
        self.assertEqual(self.hub.merged, ["02", "06"])
        self.assertEqual(self.hub.writes, ["issues", "git/refs", "commit", "pulls"] * 2 +
                         ["ready", "pulls/11/merge"] * 2)

    def test_read_only_preflight(self):
        self.process("", access_only=True)
        self.assertEqual(self.hub.writes, [])

    def test_no_confirmation_no_writes(self):
        with self.assertRaises(FamilyError):
            self.process("RELEASE all patch")
        self.assertEqual(self.hub.writes, [])

    def test_changed_second_product_blocks_all_writes(self):
        self.hub.plan["entries"][1]["base"] = "f" * 40
        with self.assertRaises(FamilyError):
            self.process()
        self.assertEqual(self.hub.writes, [])

    def test_modifying_a_rehearsed_file_blocks_writes(self):
        self.hub.files["x509gadgets"]["README.md"] += "new text\n"
        with self.assertRaises(FamilyError):
            self.process()
        self.assertEqual(self.hub.writes, [])

    def test_occupied_npm_version_blocks_all_writes(self):
        self.registry.return_value = {"versions": {"1.2.4": {}}}
        with self.assertRaises(FamilyError):
            self.process()
        self.assertEqual(self.hub.writes, [])

    def test_failed_final_pr_blocks_every_merge(self):
        self.hub.failed = "06"
        with self.assertRaisesRegex(FamilyError, "failure"):
            self.process()
        self.assertEqual(self.hub.merged, [])

    def test_missing_required_workflow_is_not_success(self):
        self.hub.delayed = "02"
        with self.assertRaisesRegex(FamilyError, "waiting"):
            self.process()
        self.assertEqual(self.hub.merged, [])

    def test_wrong_head_ignored(self):
        p = self.products[0]
        self.hub.prs[p.id] = {"head": {"ref": "same-branch"}}
        self.assertFalse(checked(self.hub, p, "d" * 40, "pull_request", "same-branch"))

    def test_changed_pr_blocks_merge(self):
        self.hub.changed = "06"
        with self.assertRaisesRegex(FamilyError, "PR or main changed"):
            self.process()
        self.assertEqual(self.hub.merged, [])

    def test_failed_delivery_blocks_next_product(self):
        self.hub.bad_npm = "02"
        with self.assertRaisesRegex(FamilyError, "waiting"):
            self.process()
        self.assertEqual(self.hub.merged, ["02"])

    def test_expired_deadline(self):
        with self.assertRaisesRegex(FamilyError, "Timed out"):
            wait_for("PR", lambda: True, -1)
