from __future__ import annotations

import argparse
import json

from .agent import doctor, run_agent
from .config import DEFAULT_DB_PATH
from .db import connect, init_db, list_articles


def main() -> int:
    parser = argparse.ArgumentParser(prog="news-agent")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("run", help="Fetch, analyze and store news")
    subparsers.add_parser("doctor", help="Check configuration and database")
    list_parser = subparsers.add_parser("list", help="List stored articles")
    list_parser.add_argument("--category", choices=["finance", "politics"])
    list_parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    if args.command == "run":
        print(json.dumps(run_agent(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "doctor":
        print(json.dumps(doctor(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "list":
        conn = connect(DEFAULT_DB_PATH)
        init_db(conn)
        rows = list_articles(conn, category=args.category, limit=args.limit)
        conn.close()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    parser.print_help()
    return 0
