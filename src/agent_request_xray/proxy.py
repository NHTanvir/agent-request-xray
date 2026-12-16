"""Threaded reverse proxy on 127.0.0.1: forward, stream the answer back as it arrives, tee to a callback."""

from __future__ import annotations

import http.client
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


@dataclass
class Exchange:
    method: str
    path: str
    request_headers: dict[str, str]
    request_body: bytes
    status: int
    response_headers: dict[str, str]
    response_body: bytes
    started: float
    ended: float


OnExchange = Callable[[Exchange], None]


def _read_chunked(rfile: Any) -> bytes:
    out = bytearray()
    while True:
        size = int(rfile.readline().split(b";")[0].strip() or b"0", 16)
        if size == 0:
            while rfile.readline().strip():
                pass
            return bytes(out)
        out += rfile.read(size)
        rfile.readline()


def make_server(upstream: str, on_exchange: OnExchange, port: int = 0) -> ThreadingHTTPServer:
    parts = urlsplit(upstream)
    https = parts.scheme == "https"
    host = parts.hostname or ""
    up_port = parts.port or (443 if https else 80)
    prefix = parts.path.rstrip("/")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _forward(self) -> None:
            started = time.time()
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                body = _read_chunked(self.rfile)
            else:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            headers["Accept-Encoding"] = "identity"
            conn_cls = http.client.HTTPSConnection if https else http.client.HTTPConnection
            conn = conn_cls(host, up_port, timeout=900)
            try:
                conn.request(self.command, prefix + self.path, body=body or None, headers=headers)
                resp = conn.getresponse()
            except OSError as error:
                msg = f"agent-request-xray: upstream unreachable ({error})".encode()
                self.send_response(502)
                self.send_header("Content-Length", str(len(msg)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(msg)
                self.close_connection = True
                conn.close()
                return
            self.send_response_only(resp.status, resp.reason)
            out_headers = {k: v for k, v in resp.getheaders() if k.lower() not in HOP}
            for k, v in out_headers.items():
                self.send_header(k, v)
            if resp.getheader("Content-Length") is not None:
                self.send_header("Content-Length", resp.getheader("Content-Length") or "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            seen = bytearray()
            try:
                while True:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    seen += chunk
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                conn.close()
            try:
                on_exchange(
                    Exchange(
                        self.command,
                        self.path,
                        dict(self.headers.items()),
                        body,
                        resp.status,
                        out_headers,
                        bytes(seen),
                        started,
                        time.time(),
                    )
                )
            except Exception:  # capture must never break the agent
                pass

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _forward

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve_in_thread(server: ThreadingHTTPServer) -> threading.Thread:
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return t
