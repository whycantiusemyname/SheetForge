"""Loopback-only local UI with bounded bodies, same-origin POST and temporary exports."""

import argparse
import hashlib
import json
import re
import secrets
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, perf_counter
from urllib.parse import urlsplit

from ..inputs import parse_inputs
from ..ir import ForgeError
from ..v2.book import bind_ports, export
from ..v2.diagnostics import cost, diagnostic
from ..v2.layout import MAX_WORK
from ..v2.plan import plan
from ..v2.python import compile_python
from ..v2.runtime import Machine

ROOT = Path(__file__).resolve().parents[2]
ASSETS = Path(__file__).parent / "static"
MAX_BODY = 1_048_576
MAX_DOWNLOADS = 8
EXAMPLES = {
    "qr_v3": ("QR code", {"bitmap": "matrix"}),
    "weighted": ("Weighted score", {}),
    "routes": ("Shortest routes", {"steps": 1100}),
    "diamond": ("Diamond outline", {"bitmap": "matrix"}),
}


def example_request(name, options):
    base = ROOT / "examples" / "v2" / name
    return {
        "source": base.with_suffix(".py").read_text("utf-8"),
        "values": json.loads(base.with_suffix(".json").read_text("utf-8")),
        **options,
    }


def example_key(request):
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()


def interface(module):
    fn = next(f for f in module.functions if f.name == module.entry)

    def port(p):
        return {
            "name": p.name,
            "type": str(p.type),
            "kind": p.type.kind,
            "shape": p.type.shape,
            "capacity": p.type.width,
        }

    return {
        "name": fn.name,
        "inputs": list(map(port, fn.inputs)),
        "outputs": list(map(port, fn.outputs)),
    }


def compile_request(data, destination=None):
    if type(data) is not dict or set(data) - {"source", "values", "steps", "bitmap", "max_rows"}:
        raise ForgeError("Supply source, values and optional steps, bitmap or max_rows fields.")
    module = compile_python(data.get("source"))
    values = data.get("values")
    steps, bitmap = data.get("steps"), data.get("bitmap")
    if bitmap is not None and (type(bitmap) is not str or len(bitmap) > 128):
        raise ForgeError("Choose the name of a two-dimensional result for bitmap output.")
    started = perf_counter()
    # A bad input should never tie up the compilation slot planning a large sheet.
    entry = next(f for f in module.functions if f.name == module.entry)
    bind_ports(entry.inputs, values)
    # Export returns its own single plan: do not plan the same download twice.
    if destination is not None:
        grid = export(
            module, values, destination, bitmap=bitmap, steps=steps, max_rows=data.get("max_rows")
        )
    else:
        grid = plan(module, bitmap=bitmap, steps=steps, max_rows=data.get("max_rows"))
    # Studio has already planned the workbook. Give the reference run the same
    # bounded work budget as the planner, including for large static arrays.
    result = Machine(module).run(
        values, work=MAX_WORK, **({"steps": steps} if steps is not None else {})
    )
    return {
        "interface": interface(module),
        "status": result.status,
        "outputs": result.outputs,
        "steps": result.steps,
        "work": result.work,
        "fault": asdict(result.fault) if result.fault else None,
        "cost": cost(grid),
        "elapsed_s": round(perf_counter() - started, 4),
    }


class Studio(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        if address[0] != "127.0.0.1":
            raise ValueError("Studio binds only to 127.0.0.1.")
        self.token = secrets.token_urlsafe(32)
        self.work = threading.Lock()
        self.exports = {}
        self.guard = threading.Lock()
        self.closed = False
        super().__init__(address, Handler)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"

    def prune(self, *, incoming=False):
        with self.guard:
            cutoff = monotonic() - 1800
            expired = [key for key, (_, at) in self.exports.items() if at < cutoff]
            for key in expired:
                self.exports.pop(key)[0].cleanup()
            if incoming and len(self.exports) >= MAX_DOWNLOADS:
                oldest = next(iter(self.exports))
                self.exports.pop(oldest)[0].cleanup()

    def server_close(self):
        with self.guard:
            self.closed = True
            for directory, _ in self.exports.values():
                directory.cleanup()
            self.exports.clear()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *_):
        pass  # Never log pasted source or input values.

    def send(self, status, body, mime="application/json; charset=utf-8", **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        for key, value in headers.items():
            self.send_header(key.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        return self.headers.get("Host") == urlsplit(self.server.origin).netloc and (
            self.headers.get("Sec-Fetch-Site", "same-origin") in ("none", "same-origin")
            or (
                self.command == "GET"
                and self.path == "/"
                and self.headers.get("Sec-Fetch-Mode") == "navigate"
            )
        )

    def do_GET(self):
        if self.server.closed:
            return self.send(503, {"error": "This Studio session ended."}, Connection="close")
        if not self.local():
            return self.send(403, {"error": "Use this studio's local address."})
        path = urlsplit(self.path).path
        files = {
            "/": ("index.html", "text/html"),
            "/app.js": ("app.js", "text/javascript"),
            "/style.css": ("style.css", "text/css"),
        }
        if path in files:
            name, mime = files[path]
            return self.send(200, (ASSETS / name).read_bytes(), mime + "; charset=utf-8")
        if path in ("/manrope.woff2", "/jetbrains-mono.woff2"):
            return self.send(200, (ASSETS / path[1:]).read_bytes(), "font/woff2")
        if path == "/api/config":
            # Only bundled examples have a saved illustration. User edits always
            # go through inspect, preview and export without a result cache.
            previews = ROOT / "examples" / "v2" / "studio_previews.json"
            samples = json.loads(previews.read_text("utf-8")) if previews.exists() else {}
            examples = []
            for name, (title, options) in EXAMPLES.items():
                data = example_request(name, options)
                examples.append(
                    {
                        "id": name,
                        "title": title,
                        **data,
                        "sample": samples.get(example_key(data)),
                    }
                )
            return self.send(200, {"token": self.server.token, "examples": examples})
        if re.fullmatch(r"/download/[a-f0-9]{32}", path):
            self.server.prune()
            with self.server.guard:
                entry = self.server.exports.get(path.rsplit("/", 1)[-1])
                blob = (Path(entry[0].name) / "workbook.xlsx").read_bytes() if entry else None
            if blob is not None:
                return self.send(
                    200,
                    blob,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    Content_Disposition='attachment; filename="SheetForge.xlsx"',
                )
        self.send(404, {"error": "This resource is unavailable or the export has expired."})

    def do_POST(self):
        # Consume an accepted-size fixed body before a policy rejection. Closing
        # a socket with an unread body can turn a useful 403 into a Windows RST.
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            return self.send(415, {"error": "Send a fixed-length JSON request."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BODY:
            self.close_connection = True
            return self.send(413, {"error": "Request must be 1–1048576 bytes."})
        try:
            raw = self.rfile.read(size)
        except TimeoutError:
            self.close_connection = True
            return self.send(408, {"error": "The request body timed out."})
        if len(raw) != size:
            self.close_connection = True
            return self.send(400, {"error": "The request body was incomplete."})
        if self.server.closed:
            return self.send(503, {"error": "This Studio session ended."}, Connection="close")
        if (
            not self.local()
            or self.headers.get("Origin") != self.server.origin
            or not secrets.compare_digest(
                self.headers.get("X-SheetForge-Token", ""), self.server.token
            )
        ):
            return self.send(403, {"error": "Compile from the studio's own local page."})
        path = urlsplit(self.path).path
        if path not in ("/api/inspect", "/api/preview", "/api/export"):
            return self.send(404, {"error": "Unknown operation."})
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.send(415, {"error": "Send a fixed-length JSON request."})
        try:
            data = parse_inputs(raw.decode("utf-8"), limit=MAX_BODY)
        except ForgeError as exc:
            return self.send(400, {"error": diagnostic(exc)})
        except UnicodeError:
            return self.send(400, {"error": "Provide valid UTF-8 JSON."})
        if not self.server.work.acquire(blocking=False):
            return self.send(409, {"error": "A compilation is running. Wait for it to finish."})
        try:
            status, result = self._compile(path, data)
        except (ForgeError, OSError, UnicodeError, ValueError, RecursionError) as exc:
            status, result = 400, {"error": diagnostic(exc)}
        except Exception:
            status, result = (
                500,
                {"error": "Internal compiler error. No new download was published."},
            )
        finally:
            # A client can issue its next request as soon as the response arrives.
            self.server.work.release()
        self.send(status, result)

    def _compile(self, path, data):
        directory = None
        try:
            if path == "/api/inspect":
                if type(data) is not dict or set(data) != {"source"}:
                    raise ForgeError("Supply only the source field.")
                result = interface(compile_python(data["source"]))
            else:
                if path == "/api/export":
                    directory = TemporaryDirectory(prefix="sheetforge-studio-")
                result = compile_request(
                    data, Path(directory.name) / "workbook.xlsx" if directory else None
                )
                if directory:
                    self.server.prune(incoming=True)
                    key = secrets.token_hex(16)
                    with self.server.guard:
                        closed = self.server.closed
                        if not closed:
                            self.server.exports[key] = directory, monotonic()
                    if closed:
                        return 503, {"error": "Studio closed before export completed."}
                    directory = None
                    result["download"] = "/download/" + key
            return 200, result
        finally:
            if directory:
                directory.cleanup()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Choose a port in [0, 65535].")
    try:
        server = Studio(("127.0.0.1", args.port))
    except OSError as exc:
        parser.error(f"Cannot bind the local port: {exc}. Try --port 0 for a free port.")
    with server:
        print(f"SheetForge Studio: {server.origin}\nCtrl+C closes the local service.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
