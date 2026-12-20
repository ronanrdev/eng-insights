"""The `discover` and `engineers` commands."""

from __future__ import annotations

import argparse
import sqlite3
import sys

from eng_insights import identity
from eng_insights.tables import print_table


def add_identity_parsers(subparsers: argparse._SubParsersAction) -> None:
    subparsers.add_parser("discover", help="match new author emails to engineers")
    engineers = subparsers.add_parser("engineers", help="inspect and correct engineers")
    actions = engineers.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    merge = actions.add_parser("merge", help="move all of B's emails to A and remove B")
    merge.add_argument("keep", type=int, metavar="A")
    merge.add_argument("remove", type=int, metavar="B")
    rename = actions.add_parser("rename")
    rename.add_argument("id", type=int)
    rename.add_argument("name")
    unmerge = actions.add_parser("unmerge", help="give an email its own engineer")
    unmerge.add_argument("email")
    for action in ("mark-bot", "unmark-bot"):
        actions.add_parser(action).add_argument("id", type=int)


def run_discovery(conn: sqlite3.Connection) -> None:
    with conn:
        result = identity.discover_engineers(conn)
    print(f"{result.created} new engineers, {result.name_merged} emails joined by author name")


def run_engineers(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    try:
        with conn:
            if args.action == "list":
                print_table(
                    ("id", "name", "bot", "commits", "emails"),
                    [
                        (e["id"], e["display_name"], "bot" if e["is_bot"] else "",
                         e["commit_count"], e["emails"])
                        for e in identity.list_engineers(conn)
                    ],
                    empty="no engineers yet",
                )  # fmt: skip
            elif args.action == "merge":
                identity.merge_engineers(conn, args.keep, args.remove)
                print(f"merged engineer {args.remove} into {args.keep}")
            elif args.action == "rename":
                identity.rename_engineer(conn, args.id, args.name)
                print(f"renamed engineer {args.id}")
            elif args.action == "unmerge":
                print(f"created engineer {identity.unmerge_email(conn, args.email)}")
            else:
                identity.set_bot(conn, args.id, args.action == "mark-bot")
                print(f"updated engineer {args.id}")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
