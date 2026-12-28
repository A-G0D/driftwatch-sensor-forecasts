"""Local-only, stateless HTTP entry point."""

import argparse
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from engine import LIMIT, Invalid, Settings, evaluate
from report import archive, encode

ROOT = Path(__file__).parent
ASSETS = {
    "/": ("web/index.html", "text/html"),
    "/app.js": ("web/app.js", "text/javascript"),
    "/style.css": ("web/style.css", "text/css"),
}
for name in ("pump", "drift", "beijing"):
    ASSETS[f"/{name}.csv"] = (f"data/{name}.csv", "text/csv")
SLOTS = threading.BoundedSemaphore(2)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, *args):
        pass

    def send(self, data, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'",
        )
        if mime == "application/zip":
            self.send_header(
                "Content-Disposition", "attachment; filename=driftwatch.zip"
            )
        self.end_headers()
        self.wfile.write(data)

    def error(self, message, code=400):
        self.send(encode({"error": message}), status=code)

    def local(self):
        host = self.headers.get("Host", "")
        return (
            bool(re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::\d+)?", host))
            and self.headers.get("Origin", "http://" + host) == "http://" + host
        )

    def do_GET(self):
        if not self.local():
            return self.error("Use localhost.", 403)
        if self.path not in ASSETS:
            return self.error("Unknown resource.", 404)
        path, mime = ASSETS[self.path]
        self.send((ROOT / path).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        if not self.local():
            return self.error("Use localhost.", 403)
        if self.headers.get_content_type() != "text/csv":
            return self.error("Use text/csv.", 415)
        if not SLOTS.acquire(blocking=False):
            return self.error("Busy. Try again shortly.", 503)
        try:
            url = urlsplit(self.path)
            if url.path not in ("/api/run", "/api/export"):
                return self.error("Unknown operation.", 404)
            size = int(self.headers.get("Content-Length", "-1"))
            if size < 0 or self.headers.get("Transfer-Encoding"):
                return self.error("Provide a content length.", 411)
            if size > LIMIT:
                return self.error("CSV exceeds 3 MiB.", 413)
            pairs = parse_qsl(
                url.query, strict_parsing=True, max_num_fields=5, keep_blank_values=True
            )
            options = {
                key: int(v) for key, v in pairs if key in Settings.__dataclass_fields__
            }
            if len(options) != len(pairs):
                raise Invalid("Check parameter names and remove duplicates.")
            settings = Settings(**options)
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise Invalid("Incomplete upload.")
            result = evaluate(raw, settings)
            if url.path == "/api/export":
                self.send(archive(raw, result), "application/zip")
            else:
                self.send(encode(result))
        except Invalid as exc:
            self.error(str(exc), 422)
        except (ValueError, OverflowError):
            self.error("Check numeric settings and request format.")
        except OSError:
            self.close_connection = True
        except Exception:  # noqa: BLE001 - keep server errors free of user data
            self.error("Evaluation failed. Check the input range and try again.", 500)
        finally:
            SLOTS.release()


def serve(port=8000):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Driftwatch • http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    serve(parser.parse_args().port)
