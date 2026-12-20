"""Command line shared by Cloud, local development and GitHub Actions."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from .build import build
from .catalog import BUMP, FamilyError, OUT, ROOT, require, select
from .github import GitHub
from .plan import MODES, authorize, make_plan, validate
from .portal import render
from .release import execute
from .source import bootstrap
from .status import report, snapshot


def parser():
    cli = argparse.ArgumentParser(prog="python3 -m family")
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("bootstrap", "build", "test", "verify", "rehearse", "status",
                 "portal", "plan", "access", "release"):
        cmd = commands.add_parser(name)
        if name != "portal":
            cmd.add_argument("--products", required=name == "release", default="all",
                             help="all or comma-separated IDs, e.g. 01,06")
        if name in ("bootstrap", "build", "test", "verify", "rehearse"):
            cmd.add_argument("--workspace", type=Path, default=ROOT.parent)
        if name in ("build", "test", "verify", "rehearse"):
            cmd.add_argument("--remote", action="store_true", help="Use fresh GitHub main clones")
            cmd.add_argument("--sha", help="Require this main commit for a single product")
            cmd.add_argument("--browser", choices=("none", "web", "full"), default="none")
        if name in ("plan", "rehearse", "release", "access"):
            cmd.add_argument("--bump", choices=BUMP, required=name == "release", default="patch")
        if name == "plan":
            cmd.add_argument("--mode", choices=MODES, default="rehearse")
        if name in ("plan", "release"):
            cmd.add_argument("--confirm", default="")
        if name == "status":
            cmd.add_argument("--strict", action="store_true")
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    command = args.command
    raw = getattr(args, "products", "all")
    products = select(raw)
    if command == "bootstrap":
        bootstrap(products, args.workspace.resolve())
    elif command in ("status", "portal"):
        data = snapshot(products)
        report(data)
        if command == "portal":
            render(data)
        elif args.strict:
            require(all(r["verified"] for r in data["products"]), "A release needs review")
    elif command == "plan":
        if args.mode == "release":
            authorize(raw, args.bump, args.confirm)
        make_plan(products, args.bump, args.mode)
    elif command in ("release", "access"):
        live = command == "release"
        confirmation = getattr(args, "confirm", "")
        if live:
            authorize(raw, args.bump, confirmation)
        actions = os.environ.get("GITHUB_ACTIONS") == "true"
        if actions:
            plan = json.loads(os.environ["FAMILY_PLAN"])
        else:
            require((OUT / "plan.json").is_file(), "Run npm run plan first")
            plan = json.loads((OUT / "plan.json").read_text())
        rows = validate(plan, products, args.bump)
        if live and not actions:
            # On Actions the isolated, read-only matrix already rehearsed these exact commits.
            for p, row in zip(products, rows):
                result = build(p, "rehearse", ROOT.parent, True, args.bump, "web", row["base"])
                require(row["diff"] == result["diff"], f"Rehearsal mismatch for {p.repo}")
        gh = GitHub()
        if actions:
            repos = gh.api("installation/repositories?per_page=100")
            require(repos["total_count"] == len(products) and
                    {item["full_name"] for item in repos["repositories"]} == {p.full for p in products},
                    "The installation token must be limited to the selected products")
        execute(gh, products, plan, raw, args.bump, confirmation, access_only=not live)
    else:
        require(not args.sha or len(products) == 1, "--sha accepts a single product")
        for p in products:
            result = build(p, command, args.workspace.resolve(), args.remote,
                           getattr(args, "bump", "patch"), args.browser, args.sha)
            expected = os.environ.get("EXPECTED_DIFF")
            if expected:
                require(result.get("diff") == expected, "Rehearsed patch differs from the plan")


if __name__ == "__main__":
    try:
        main()
    except (FamilyError, KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        sys.exit(1)
