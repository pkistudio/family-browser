from contextlib import redirect_stdout
import base64
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from family.build import normalize_package_files
from family.catalog import PRODUCTS, FamilyError, HUB, ROOT, next_version, select
from family.plan import authorize, validate
from family.portal import render
from family.source import bootstrap, run
from family.status import dependencies, provenance
from family.versions import encode, local_reader, metadata


class Controls(unittest.TestCase):
    def test_targets_are_an_ordered_allowlist(self):
        self.assertEqual([p.id for p in select("06,01,04")], ["01", "04", "06"])
        self.assertEqual(len(select("all")), 6)
        for raw in ("", "01,01", "07", "1", "all,06", "06\n", "02, 03", "01;echo", "../01"):
            with self.subTest(raw=raw), self.assertRaises(FamilyError):
                select(raw)

    def test_increment(self):
        for bump, expected in (("patch", "1.2.10"), ("minor", "1.3.0"), ("major", "2.0.0")):
            self.assertEqual(next_version("1.2.9", bump), expected)
        for invalid in ("1.0", "01.2.3", "x", "1.2.3-rc1", 42, "1.0.0\n"):
            with self.assertRaises(FamilyError):
                next_version(invalid, "patch")

    def test_approval_is_exact_and_manual(self):
        env = dict(GITHUB_ACTIONS="true", GITHUB_REPOSITORY=HUB,
                   GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME="workflow_dispatch",
                   GITHUB_RUN_ATTEMPT="1")
        authorize("all", "patch", "RELEASE all patch", env)
        for field, value in (("GITHUB_REF", "refs/tags/main"), ("GITHUB_EVENT_NAME", "push"),
                             ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REPOSITORY", "fork/repo")):
            with self.assertRaises(FamilyError):
                authorize("all", "patch", "RELEASE all patch", {**env, field: value})
        for confirmation in ("", "RELEASE all patch", "RELEASE 06 major", "RELEASE 06 patch "):
            with self.assertRaises(FamilyError):
                authorize("06", "patch", confirmation, env)
        with self.assertRaises(FamilyError):
            authorize("06,01", "patch", "RELEASE 06,01 patch", env)

    def test_modified_plan(self):
        row = dict(id="01", repo="dereditor", base="a" * 40)
        for bad in ([], [row, row], [{**row, "id": "02"}], [{**row, "repo": "test"}],
                    [{**row, "base": "main"}]):
            with self.assertRaises(FamilyError):
                validate(dict(entries=bad, bump="patch"), select("01"), "patch")

    def test_keep_dependencies_even_if_version_matches(self):
        p = PRODUCTS[1]
        obj = dict(name=p.package, version="0.1.4", dependencies={"@pkistudio/dereditor": "0.1.4"})
        files = {"package.json": encode(obj),
                 "package-lock.json": encode({**obj, "packages": {"": obj, "lib": obj}}),
                 "README.md": "Current version: 0.1.4\nOther 0.1.4\n",
                 "src/version.ts": "x ? v : '0.1.4';\n"}
        old, new, changes = metadata(p, files.get, "patch")
        self.assertEqual((old, new), ("0.1.4", "0.1.5"))
        lock = json.loads(changes["package-lock.json"])
        self.assertEqual(lock["packages"][""]["version"], new)
        self.assertEqual(lock["packages"]["lib"], obj)
        self.assertEqual(json.loads(changes["package.json"])["dependencies"], obj["dependencies"])
        self.assertIn("Other 0.1.4", changes["README.md"])
        files["src/version.ts"] += files["src/version.ts"]
        with self.assertRaises(FamilyError):
            metadata(p, files.get, "patch")

    def test_no_writes_into_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "managedrules").mkdir()
            (path / "managedrules" / "keep").write_text("unchanged")
            with self.assertRaises(FamilyError):
                bootstrap(PRODUCTS, path)
            self.assertEqual((path / "managedrules" / "keep").read_text(), "unchanged")
            (path / "link").symlink_to(path / "managedrules")
            with self.assertRaises(FamilyError):
                local_reader(path)("link/keep")

    def test_normalize_only_pack_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("package.json", "untouched", "bin"):
                file = root / name
                file.write_text("x")
                file.chmod(0o700 if name == "bin" else 0o600)
            normalize_package_files(root, [{"path": "package.json"}, {"path": "bin"}])
            self.assertEqual((root / "package.json").stat().st_mode & 0o777, 0o644)
            self.assertEqual((root / "bin").stat().st_mode & 0o777, 0o755)
            self.assertEqual((root / "untouched").stat().st_mode & 0o777, 0o600)
            (root / "link").symlink_to(root / "untouched")
            for name in ("link", "../outside", str(root / "untouched")):
                with self.assertRaises(FamilyError):
                    normalize_package_files(root, [{"path": name}])

    def test_no_action_credentials_passed_to_product_process(self):
        with patch.dict(os.environ, {"GH_TOKEN": "test", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "test",
                                     "NPM_TOKEN": "test", "GITHUB_OUTPUT": "test"}):
            leaked = run("python3", "-c",
                         "import os;print(set(os.environ) & {'GITHUB_OUTPUT','NPM_TOKEN',"
                         "'GH_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN'})", capture=True)
            self.assertEqual(leaked, "set()")

    def test_provenance_requires_matching_subject_and_workflow(self):
        p = PRODUCTS[0]
        sha = "a" * 40
        integrity = base64.b64encode(bytes.fromhex("ab" * 64)).decode()
        source = "https://registry.npmjs.org/-/npm/v1/attestations/@pkistudio%2fdereditor@1.0.1"
        obj = {"_npmUser": {"trustedPublisher": {"id": "github"}},
               "dist": {"attestations": {"url": source}, "integrity": "sha512-" + integrity}}
        wf = dict(repository=p.web, ref="refs/heads/main", path=".github/workflows/npm-publish.yml")
        def response():
            definition = dict(externalParameters=dict(workflow=wf),
                              resolvedDependencies=[dict(digest=dict(gitCommit=sha))])
            payload = dict(subject=[dict(digest={"sha512": "ab" * 64})],
                           predicate=dict(buildDefinition=definition))
            envelope = dict(payload=base64.b64encode(json.dumps(payload).encode()).decode())
            return dict(attestations=[dict(predicateType="https://slsa.dev/provenance/v1",
                                           bundle=dict(dsseEnvelope=envelope))])
        with patch("family.status.registry", side_effect=lambda _: response()):
            self.assertEqual(provenance(p, obj, "1.0.1"), sha)
            wf["ref"] = "refs/heads/dev"
            self.assertIsNone(provenance(p, obj, "1.0.1"))
            wf["ref"] = "refs/heads/main"
            obj["dist"]["integrity"] = "sha512-wrong"
            self.assertIsNone(provenance(p, obj, "1.0.1"))

    def test_portal_includes_only_the_six_apps_and_escapes_values(self):
        rows = [dict(id=p.id, version="0.2.1", verified=True, release=dict(tag="0.2.1"),
                     npm=dict(latest="0.2.1"), checks=dict(pages=True, release=True, npm=True),
                     dependencies=[]) for p in PRODUCTS]
        rows[-1]["dependencies"] = dependencies(
            {"devDependencies": {"@pkistudio/dereditor": "<script>", "other": "*"}})
        rows[-1]["verified"] = rows[-1]["checks"]["npm"] = False
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            dest = Path(tmp)
            render(dict(checked="2026-01-01T18:00:00+00:00", products=rows), dest)
            html = (dest / "index.html").read_text()
            self.assertIn("5 / 6", html)
            self.assertIn("2026.01.02 03:00 JST", html)
            self.assertIn("&lt;script&gt;", html)
            self.assertNotIn("<script", html)
            self.assertEqual(html.count("<article"), 6)
            self.assertIn('aria-label="依存関係の比較表" tabindex="0"', html)
            self.assertEqual(html.count('>Pages<span class="sr">'), 6)
            for p in PRODUCTS:
                self.assertIn(f'href="{p.app}"', html)
                self.assertIn(f'href="{p.web}/releases/tag/0.2.1"', html)
            self.assertEqual({f.name for f in dest.iterdir()},
                             {"index.html", "family.css", "mark.svg", "status.json"})

    def test_workflow_keeps_privileged_job_isolated(self):
        source = (ROOT / ".github/workflows/family.yml").read_text()
        untrusted, controller = source.split("  controller:\n")
        controller = controller.split("  refresh:\n")[0]
        self.assertNotIn("FAMILY_APP_CLIENT_ID", untrusted)
        self.assertIn("environment: family-release", controller)
        self.assertIn("github.ref == 'refs/heads/main'", controller)
        self.assertIn("needs.products.result == 'success'", controller)
        self.assertNotIn("download-artifact", controller)
        self.assertNotIn("npm run", controller)
        self.assertNotIn("private-key:", source)
        self.assertNotIn("pull_request_target:", source)
