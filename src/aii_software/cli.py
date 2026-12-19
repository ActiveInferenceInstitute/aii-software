"""Command-line interface. Reserve stdout for machine-readable results."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .catalog import load, runtime_profiles
from .editions import compare_editions
from .inventory import report
from .payloads import compare_payloads
from .propose import ProposalError, propose
from .wheel import compare_wheel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aii-software", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="inventory each checkout's HEAD")
    scan.add_argument("roots", type=Path, nargs="+", metavar="REPO")
    scan.add_argument("--catalog", type=Path, help="curated candidate releases (JSON)")
    scan.add_argument("--baseline-python", help="full Python version for the baseline profile")
    scan.add_argument(
        "--advancement-python", help="full Python version for the advancement profile"
    )
    scan.add_argument(
        "--files", action="store_true", help="inspect top-level fixture files without Git"
    )
    delta = commands.add_parser("compare", help="compare committed inventories at two revisions")
    delta.add_argument("root", type=Path, metavar="REPO")
    delta.add_argument("--before", required=True, help="full earlier commit ID")
    delta.add_argument("--after", help="full later commit ID, default HEAD")
    proposal = commands.add_parser("propose", help="emit a diff for one standalone pin")
    proposal.add_argument("root", type=Path, metavar="REPO")
    proposal.add_argument("--path", required=True, choices=["requirements.txt"])
    proposal.add_argument("--package", required=True)
    proposal.add_argument("--sha256", required=True, help="file digest from scan")
    proposal.add_argument("--catalog", required=True, type=Path)
    pair = commands.add_parser(
        "payloads", help="compare the raw hashes and members of two archives"
    )
    pair.add_argument("before", type=Path)
    pair.add_argument("after", type=Path)
    pair.add_argument(
        "--summary", action="store_true", help="show counts without member or owner names"
    )
    wheel = commands.add_parser("wheel", help="compare a local wheel with committed requirements")
    wheel.add_argument("root", type=Path, metavar="REPO")
    wheel.add_argument("artifact", type=Path, metavar="WHEEL")
    wheel.add_argument("--commit", help="full commit ID, default HEAD")
    wheel.add_argument("--package", help="also compare Python files in src/PACKAGE")
    args = parser.parse_args(argv)

    try:
        if args.command == "payloads":
            result = compare_payloads(args.before, args.after, summary=args.summary)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["byte_identical"] else 1
        if args.command == "compare":
            result = compare_editions(args.root, args.before, args.after)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["complete"] else 1
        if args.command == "wheel":
            result = compare_wheel(args.root, args.artifact, args.commit, package=args.package)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0 if result["matched"] else 1
        catalog, digest = load(args.catalog) if args.catalog else ({}, None)
        if args.command == "scan":
            profiles = None
            if args.baseline_python is not None or args.advancement_python is not None:
                if (
                    args.baseline_python is None
                    or args.advancement_python is None
                    or digest is None
                ):
                    print(
                        "aii-software: profile review requires --catalog, --baseline-python "
                        "and --advancement-python",
                        file=sys.stderr,
                    )
                    return 2
                profiles = runtime_profiles(args.baseline_python, args.advancement_python)
            result = report(args.roots, catalog, digest, args.files, profiles=profiles)
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            sys.stdout.write(propose(args.root, args.path, args.package, args.sha256, catalog))
    except ProposalError as error:
        print(f"aii-software: {error}", file=sys.stderr)
        return 2
    except (TypeError, ValueError, OSError, subprocess.SubprocessError, RecursionError) as error:
        # Some parser diagnostics embed source text and URLs.
        print(f"aii-software: {args.command} failed ({type(error).__name__})", file=sys.stderr)
        return 2
    return 0
