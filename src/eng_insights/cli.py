from __future__ import annotations

import argparse
import ipaddress
import sys
from collections.abc import Sequence
from pathlib import Path

from eng_insights import db
from eng_insights.identity_cli import add_identity_parsers, run_discovery, run_engineers
from eng_insights.ingestion.clone import cache_path_for
from eng_insights.ingestion.sync import sync_repo
from eng_insights.report_cli import add_report_parser, run_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="eng-insights")
    parser.add_argument("--db", default="eng_insights.db")
    parser.add_argument("--cache-dir", default=".cache/repos")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add-repo")
    add.add_argument("url")
    sync = sub.add_parser("sync")
    sync.add_argument("--repo")
    add_identity_parsers(sub)
    add_report_parser(sub)
    serve = sub.add_parser("serve", help="start the local web UI")
    # SUPPRESS keeps a value given before the subcommand from being reset to the default.
    serve.add_argument("--db", default=argparse.SUPPRESS)
    serve.add_argument("--cache-dir", default=argparse.SUPPRESS)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    demo = sub.add_parser("demo-db", help="create a database of made-up activity")
    demo.add_argument("path")
    return parser


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn

        from eng_insights.web.app import create_app
    except ModuleNotFoundError as exc:
        print(
            f"error: the web UI needs extra packages ({exc.name} is missing); "
            "run: pip install -e '.[web]'",
            file=sys.stderr,
        )
        return 1
    app = create_app(args.db, args.cache_dir)
    if not _is_loopback(args.host):
        print(
            f"warning: the UI has no authentication and --host {args.host} "
            "exposes its data to the network",
            file=sys.stderr,
        )
    host = f"[{args.host}]" if ":" in args.host else args.host
    print(f"serving {args.db} at http://{host}:{args.port}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _demo_db(path: str) -> int:
    from eng_insights.web.demo import make_demo_db

    if Path(path).exists():
        print(f"error: {path} already exists", file=sys.stderr)
        return 1
    make_demo_db(path)
    print(f"created {path}; view it with: eng-insights serve --db {path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        return _serve(args)
    if args.command == "demo-db":
        return _demo_db(args.path)
    conn = db.connect(args.db)
    try:
        db.init_schema(conn)
        if args.command == "add-repo":
            local_path = cache_path_for(Path(args.cache_dir), args.url)
            with conn:
                db.register_repo(conn, args.url, str(local_path))
            print(f"registered {db.repo_name_from_url(args.url)}")
            return 0

        if args.command == "discover":
            run_discovery(conn)
            return 0
        if args.command == "engineers":
            return run_engineers(args, conn)
        if args.command == "report":
            return run_report(args, conn)

        if args.repo:
            row = db.find_repo_by_url(conn, args.repo)
            if row is None:
                print(f"error: repository not registered: {args.repo}", file=sys.stderr)
                return 1
            repos = [row]
        else:
            repos = db.list_repos(conn)
            if not repos:
                print("no repositories registered")
                return 0

        failed = False
        for repo in repos:
            try:
                r = sync_repo(conn, repo["id"])
            except Exception as exc:  # noqa: BLE001 - keep going; report at the end
                print(f"error: {repo['name']}: {exc}", file=sys.stderr)
                failed = True
                continue
            suffix = " [full resync]" if r.full_resync else ""
            print(f"synced {repo['name']}: {r.new_commits} new commits ({r.total_commits} total){suffix}")
        run_discovery(conn)
        return 1 if failed else 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
