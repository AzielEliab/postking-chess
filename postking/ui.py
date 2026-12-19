"""Local Post-King Chess UI. Bind 127.0.0.1 only. No CDN.

Screens: start (title, motto, difficulties, New game, Philosophy),
board (click-to-move, cluster/influence/collapse meters).
GET /philosophy is the in-game README from docs/philosophy.md.
"""

from __future__ import annotations

import sys

import os

import errno

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from postking import __version__
from postking.continuity import DIFFICULTIES, normalize_difficulty
from postking.game import Game, GameError
from postking.markdown import markdown_to_html

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
WEB = files("postking") / "web"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
}
DEFAULT_PORT = 8844


def _web_bytes(name: str) -> bytes:
    return (WEB / name).read_bytes()


def _philosophy_text() -> str:
    candidates = []
    try:
        candidates.append(files("postking") / "docs" / "philosophy.md")
    except Exception:
        pass
    root = Path(__file__).resolve().parents[1]
    candidates.append(root / "docs" / "philosophy.md")
    candidates.append(Path.cwd() / "docs" / "philosophy.md")
    for path in candidates:
        try:
            return path.read_text(encoding="utf-8")
        except Exception:
            continue
    return (
        "# Post-King Chess\n\n"
        "The goal is not to win. The goal is to remain.\n\n"
        "Continuity Loop R = S²C\n"
        "If it cannot continue without you, it was not redeemed.\n"
    )


def _philosophy_html() -> bytes:
    body = markdown_to_html(_philosophy_text())
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Post-King Chess — Philosophy</title>
<link rel="stylesheet" href="/style.css">
</head>
<body class="philosophy">
  <header class="topbar">
    <p class="brand">Post-King Chess</p>
    <p class="by">Aziel Eliab</p>
  </header>
  <p><a class="text-link" href="/">Back to the board</a></p>
  <h1>Philosophy</h1>
  <p class="motto">The goal is not to win. The goal is to remain.</p>
  <article class="readme doc">{body}</article>
</body>
</html>
"""
    return page.encode("utf-8")


def _prefers_json(header: str | None) -> bool:
    if not header:
        return False
    first = header.split(",", 1)[0].split(";", 1)[0].strip().lower()
    return first == "application/json"


class Handler(BaseHTTPRequestHandler):
    server_version = f"PostKing/{__version__}"
    game: Game | None = None

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _wants_json(self) -> bool:
        return _prefers_json(self.headers.get("Accept"))

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj: object) -> None:
        body = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _html_miss(self) -> None:
        page = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Post-King Chess</title>
<link rel="stylesheet" href="/style.css">
</head>
<body>
  <header class="topbar">
    <p class="brand">Post-King Chess</p>
    <p class="by">Aziel Eliab</p>
  </header>
  <h1>That page is not here.</h1>
  <p class="lede">The board is on this computer.</p>
  <p><a class="text-link" href="/">Back to the board</a></p>
</body>
</html>
"""
        self._send(404, page.encode("utf-8"), MIME[".html"])

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in {"/", "/index.html"}:
            if self._wants_json():
                game = Handler.game
                self._json(
                    200,
                    {
                        "name": "postking",
                        "version": __version__,
                        "motto": "The goal is not to win. The goal is to remain.",
                        "port": DEFAULT_PORT,
                        "game": None if game is None else game.to_dict(),
                    },
                )
                return
            self._send(200, _web_bytes("index.html"), MIME[".html"])
            return
        if path == "/style.css":
            self._send(200, _web_bytes("style.css"), MIME[".css"])
            return
        if path == "/app.js":
            self._send(200, _web_bytes("app.js"), MIME[".js"])
            return
        if path in {"/philosophy", "/philosophy.html"}:
            self._send(200, _philosophy_html(), MIME[".html"])
            return
        if path == "/philosophy.md":
            self._send(200, _philosophy_text().encode("utf-8"), MIME[".md"])
            return
        if path == "/api/version":
            self._json(
                200,
                {
                    "name": "postking",
                    "version": __version__,
                    "motto": "The goal is not to win. The goal is to remain.",
                    "port": DEFAULT_PORT,
                },
            )
            return
        if path == "/api/difficulties":
            payload = {
                key: {
                    "id": key,
                    "label": val["label"],
                    "n": val["n"],
                    "m": val["m"],
                    "threshold": val["threshold"],
                    "search": val["search"],
                    "blurb": val["blurb"],
                }
                for key, val in DIFFICULTIES.items()
            }
            self._json(200, {"difficulties": payload})
            return
        if path == "/api/state":
            game = Handler.game
            if game is None:
                self._json(200, {"game": None})
                return
            self._json(200, {"game": game.to_dict()})
            return
        if path.startswith("/api/") or self._wants_json():
            self._json(404, {"error": "not found"})
            return
        self._html_miss()

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._json(400, {"error": "JSON body required"})
            return
        if not isinstance(payload, dict):
            payload = {}

        if path == "/api/new":
            difficulty = str(payload.get("difficulty") or "steward")
            seed = int(payload.get("seed") or 1)
            try:
                normalize_difficulty(difficulty)
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
                return
            Handler.game = Game.new(difficulty=difficulty, seed=seed)
            self._json(200, {"game": Handler.game.to_dict()})
            return

        if path == "/api/move":
            if Handler.game is None:
                self._json(400, {"error": "no game; start a new game"})
                return
            uci = str(payload.get("uci") or payload.get("move") or "").strip()
            if not uci:
                self._json(400, {"error": "uci required"})
                return
            try:
                played = Handler.game.human_move(uci)
            except GameError as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"played": played, "game": Handler.game.to_dict()})
            return

        if path == "/api/load":
            try:
                Handler.game = Game.from_dict(payload)
            except (KeyError, TypeError, ValueError, GameError) as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, {"game": Handler.game.to_dict()})
            return

        if path == "/api/resign":
            if Handler.game is None:
                self._json(400, {"error": "no game; start a new game"})
                return
            self._json(200, {"game": Handler.game.resign()})
            return

        self._json(404, {"error": "not found"})


# --- Port fallback (ARCH-001 port collisions) ---------------------------------
# The documented default port stays the first try. When the caller did not pick a
# port and the default is taken (EADDRINUSE on bind), bind the next free port in
# default..default+PORT_FALLBACK_SPAN directly (no connect_ex probe). An explicit
# --port never moves: it fails with an accurate "already in use" message.
PORT_FALLBACK_SPAN = 20


def port_in_use(exc: OSError) -> bool:
    return exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10048


def bind_with_fallback(factory, host: str, port: int, fallback: bool):
    """Call factory(host, candidate) which binds; return (server, bound_port).

    factory must raise OSError (or the app's own bind error) when the port is taken.
    """
    port = int(port)
    if not fallback or port <= 0:
        return factory(host, port), port
    last_exc: OSError | None = None
    for candidate in range(port, min(port + PORT_FALLBACK_SPAN, 65535) + 1):
        try:
            return factory(host, candidate), candidate
        except OSError as exc:
            if not port_in_use(exc):
                raise
            last_exc = exc
    raise OSError(
        errno.EADDRINUSE,
        f"no free port in {port}-{min(port + PORT_FALLBACK_SPAN, 65535)} ({last_exc})",
    )


def cli_port_choice(port, default_port: int, argv=None, env_names=()):
    """Return (port, fallback). fallback is False when --port (or a port env var) was given."""
    # argv=None means the process arguments; pass the argv that argparse parsed.
    args = list(sys.argv[1:] if argv is None else argv)
    if any(a == "--port" or a.startswith("--port=") for a in args):
        return (default_port if port is None else int(port)), False
    for name in env_names:
        raw = (os.environ.get(name) or "").strip()
        if raw:
            try:
                return int(raw), False
            except ValueError:
                raise ValueError(f"{name} must be an integer port (got {raw!r}).") from None
    return (default_port if port is None else int(port)), True
# --- end port fallback --------------------------------------------------------


def make_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    if host not in LOOPBACK:
        raise ValueError(
            "Post-King Chess UI binds loopback only (127.0.0.1). Try: postking ui"
        )
    Handler.game = None
    return ThreadingHTTPServer((host, port), Handler)


def _open_url(host: str, port: int) -> str:
    shown = f"[{host}]" if ":" in host else host
    return f"http://{shown}:{port}/"


def serve(host: str = "127.0.0.1", port: int = DEFAULT_PORT, *, fallback: bool = False) -> None:
    requested_port = port
    httpd, _bound = bind_with_fallback(make_server, host, port, fallback)
    if int(httpd.server_address[1]) != int(requested_port):
        print(
            f"Port {requested_port} is already in use (by Post-King Chess or another local app); "
            f"using port {int(httpd.server_address[1])} instead.",
            flush=True,
        )
    bound_host, bound_port = httpd.server_address[:2]
    print(f"Open {_open_url(str(bound_host), int(bound_port))}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
