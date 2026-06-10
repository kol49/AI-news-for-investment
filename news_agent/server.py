from __future__ import annotations

import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .agent import doctor, run_agent
from .config import DEFAULT_CONFIG_PATH, DEFAULT_DB_PATH, ROOT_DIR, save_config
from .db import add_feedback, connect, init_db, list_articles


STATIC_DIR = ROOT_DIR / "static"
HOST = "127.0.0.1"
PORT = int(os.environ.get("NEWS_AGENT_PORT", "8765"))


class NewsAgentHandler(BaseHTTPRequestHandler):
    server_version = "NewsAgentHTTP/0.1"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/articles":
            self.handle_articles(parsed.query)
            return
        if parsed.path == "/api/sources":
            self.write_json(json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")))
            return
        if parsed.path == "/api/doctor":
            self.write_json(doctor())
            return
        self.serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/refresh":
            self.handle_refresh()
            return
        if parsed.path == "/api/feedback":
            self.handle_feedback()
            return
        self.write_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/sources":
            payload = self.read_json()
            save_config(payload)
            self.write_json({"status": "ok"})
            return
        self.write_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def handle_articles(self, query: str) -> None:
        params = parse_qs(query)
        category = params.get("category", [None])[0]
        if category not in {None, "", "finance", "politics"}:
            self.write_json({"error": "Invalid category"}, HTTPStatus.BAD_REQUEST)
            return
        limit = int(params.get("limit", ["50"])[0])
        conn = connect(DEFAULT_DB_PATH)
        init_db(conn)
        rows = list_articles(conn, category=category or None, limit=min(limit, 200))
        conn.close()
        self.write_json({"articles": rows})

    def handle_refresh(self) -> None:
        try:
            result = run_agent()
        except Exception as exc:  # noqa: BLE001 - return visible API error.
            self.write_json({"status": "error", "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self.write_json(result)

    def handle_feedback(self) -> None:
        payload = self.read_json()
        article_id = int(payload.get("article_id", 0))
        vote = int(payload.get("vote", 0))
        note = str(payload.get("note", ""))
        if article_id <= 0 or vote not in {-1, 1}:
            self.write_json({"error": "article_id and vote are required"}, HTTPStatus.BAD_REQUEST)
            return
        conn = connect(DEFAULT_DB_PATH)
        init_db(conn)
        add_feedback(conn, article_id, vote, note)
        conn.close()
        self.write_json({"status": "ok"})

    def serve_static(self, request_path: str) -> None:
        path = STATIC_DIR / "index.html" if request_path in {"", "/"} else STATIC_DIR / request_path.lstrip("/")
        path = path.resolve()
        if STATIC_DIR.resolve() not in path.parents and path != (STATIC_DIR / "index.html").resolve():
            self.write_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
            return
        if not path.exists() or not path.is_file():
            self.write_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def write_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def main() -> int:
    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(DEFAULT_DB_PATH)
    init_db(conn)
    conn.close()
    httpd = ThreadingHTTPServer((HOST, PORT), NewsAgentHandler)
    print(f"News agent UI: http://{HOST}:{PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping news agent server")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
