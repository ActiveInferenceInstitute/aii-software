"""Command-line interface. Reserve stdout for machine-readable results."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .catalog import load
from .inventory import report
from .propose import ProposalError, propose


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aii-software", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("scan", help="inventory each checkout's HEAD")
    scan.add_argument("roots", type=Path, nargs="+", metavar="REPO")
    scan.add_argument("--catalog", type=Path, help="curated candidate releases (JSON)")
    scan.add_argument(
        "--files", action="store_true", help="inspect top-level fixture files without Git"
    )
    proposal = commands.add_parser("propose", help="emit a diff for one standalone pin")
    proposal.add_argument("root", type=Path, metavar="REPO")
    proposal.add_argument("--path", required=True, choices=["requirements.txt"])
    proposal.add_argument("--package", required=True)
    proposal.add_argument("--sha256", required=True, help="file digest from scan")
    proposal.add_argument("--catalog", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        catalog, digest = load(args.catalog) if args.catalog else ({}, None)
        if args.command == "scan":
            result = report(args.roots, catalog, digest, args.files)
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
