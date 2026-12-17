"""Standalone Django backend launcher for the Compta.ma desktop app (Tauri sidecar).

Runs the existing Django application against a SQLite database stored in the desktop
app's persistent app-data directory, automatically applies Django migrations using the
existing `manage.py migrate` command, and serves HTTP on 127.0.0.1:<port> using a
threaded WSGI server.

Usage:
    compta-backend --host 127.0.0.1 --port 0 --data-dir "C:/Users/.../AppData/Roaming/ma.comptapro.desktop"
"""
from __future__ import annotations

import argparse
import os
import secrets
import signal
import socket
import sys
import threading
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer


class ThreadedWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


class QuietWSGIHandler(WSGIRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        sys.stderr.write(f"[compta-backend] {self.address_string()} - {format % args}\n")
        sys.stderr.flush()


def _ensure_repo_on_path() -> None:
    """In unfrozen (dev/test) mode, add the Django project root to sys.path."""
    if not getattr(sys, "frozen", False):
        repo_root = Path(__file__).resolve().parents[2]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))


def _load_or_create_secret_key(data_dir: Path) -> str:
    key_file = data_dir / "secret.key"
    if key_file.is_file():
        key = key_file.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    key = secrets.token_urlsafe(48)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def _pick_free_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _configure_environment(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = (data_dir / "compta.sqlite3").resolve()
    media_dir = (data_dir / "media").resolve()
    media_dir.mkdir(parents=True, exist_ok=True)

    # config/settings.py parses sqlite URLs via `unquote(u.path[1:])`.
    # Path.as_posix():
    #   Windows: "C:/Users/..." -> "sqlite:///C:/Users/..." -> u.path[1:] == "C:/Users/..."
    #   POSIX:   "/home/..."    -> "sqlite:////home/..."    -> u.path[1:] == "/home/..."
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    os.environ["MEDIA_ROOT"] = str(media_dir)
    os.environ.setdefault("SECRET_KEY", _load_or_create_secret_key(data_dir))
    os.environ.setdefault("ALLOWED_HOSTS", "127.0.0.1,localhost")
    os.environ["DEBUG"] = "0"
    os.environ["SECURE_COOKIES"] = "0"
    os.environ["SECURE_SSL_REDIRECT"] = "0"
    os.environ.setdefault("DEPLOY_MODE", "onprem")
    return db_path


def _watch_parent_stdin(server: ThreadedWSGIServer) -> None:
    """Exit cleanly if the parent Tauri process closes stdin (prevents orphan sidecars)."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return
        while True:
            chunk = sys.stdin.read(1)
            if chunk == "":
                break
    except Exception:
        pass
    try:
        server.shutdown()
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compta.ma standalone local Django backend")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 = pick an available local port)")
    parser.add_argument("--data-dir", required=True, help="Persistent app-data directory for SQLite DB and media")
    parser.add_argument("--skip-migrate", action="store_true", help="Skip automatic Django migrations")
    parser.add_argument("--watch-stdin", action="store_true", help="Shut down automatically when stdin closes")
    args = parser.parse_args(argv)

    _ensure_repo_on_path()
    data_dir = Path(args.data_dir).expanduser().resolve()
    db_path = _configure_environment(data_dir)

    import django
    from django.core.management import call_command

    django.setup()

    if not args.skip_migrate:
        sys.stderr.write(f"[compta-backend] Running Django migrations on {db_path}...\n")
        sys.stderr.flush()
        call_command("migrate", interactive=False, verbosity=1, stdout=sys.stderr, stderr=sys.stderr)

    from config.wsgi import application

    port = args.port if args.port > 0 else _pick_free_port(args.host)
    server = ThreadedWSGIServer((args.host, port), QuietWSGIHandler)
    server.set_app(application)
    bound_port = int(server.server_address[1])

    def _handle_signal(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    if args.watch_stdin:
        threading.Thread(target=_watch_parent_stdin, args=(server,), daemon=True).start()

    # Structured readiness line parsed by the Tauri desktop host and smoke tests.
    print(f"COMPTA_SIDECAR_READY port={bound_port} url=http://{args.host}:{bound_port} db={db_path}", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
