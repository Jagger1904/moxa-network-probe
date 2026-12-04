# -*- coding: utf-8 -*-
"""Lightweight bounded HTTP server for MNP v0.3 (Python 2.7.3 & 3.x)."""

from __future__ import division, print_function

import json
import logging
import os
import select
import socket
import threading

try:
    import BaseHTTPServer as http_server_mod
    import SocketServer as socketserver_mod
    from urlparse import urlparse, parse_qs
except ImportError:
    import http.server as http_server_mod
    import socketserver as socketserver_mod
    from urllib.parse import urlparse, parse_qs

from mnp.collectors.icmp import monotonic_time
from mnp.config import VALID_WEB_HOSTS
from mnp.web.api import dispatch_api

logger = logging.getLogger("mnp.web.server")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

STATIC_ALLOWLIST = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
}

MAX_REQUEST_LINE_BYTES = 2048
MAX_HEADER_COUNT = 64
MAX_HEADER_BYTES = 8192

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'"
)


def _to_bytes(text):
    if isinstance(text, bytes):
        return text
    return text.encode("utf-8")


class _RequestLimit(Exception):
    pass


class _BoundedRequestReader(object):
    """Read one request head with a fixed byte budget and absolute deadline."""

    def __init__(self, sock, timeout, stop_event):
        self.sock = sock
        self.stop_event = stop_event
        self.deadline = monotonic_time() + timeout
        self.pending = b""
        self.lines = 0
        self.header_bytes = 0
        self.hosts = []

    def readline(self, size=-1):
        first = self.lines == 0
        limit = MAX_REQUEST_LINE_BYTES if first else MAX_HEADER_BYTES - self.header_bytes
        while not self.stop_event.is_set():
            end = self.pending.find(b"\n") + 1
            if end:
                if end > limit:
                    raise _RequestLimit(414 if first else 431)
                line, self.pending = self.pending[:end], self.pending[end:]
                self.lines += 1
                if not first:
                    self.header_bytes += len(line)
                    if self.lines > MAX_HEADER_COUNT + 1 and line not in (b"\r\n", b"\n"):
                        raise _RequestLimit(431)
                    if line.lower().startswith(b"host:"):
                        self.hosts.append(line[5:].strip().lower().decode("latin-1"))
                return line
            if len(self.pending) >= limit:
                raise _RequestLimit(414 if first else 431)
            remaining = self.deadline - monotonic_time()
            if remaining <= 0:
                raise socket.timeout("HTTP request deadline exceeded")
            readable, _, _ = select.select([self.sock], [], [], min(0.1, remaining))
            if not readable:
                continue
            chunk = self.sock.recv(min(1024, limit - len(self.pending)))
            if not chunk:
                return b""
            self.pending += chunk
        return b""


class _BoundedThreadingHTTPServer(
    socketserver_mod.ThreadingMixIn, http_server_mod.HTTPServer
):
    """Threading HTTP server enforcing a strict concurrent connection cap."""

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 5

    def __init__(
        self,
        server_address,
        RequestHandlerClass,
        probe,
        max_connections=3,
        request_timeout_sec=5.0,
    ):
        self.probe = probe
        self.max_connections = max(1, min(3, int(max_connections)))
        self.request_timeout_sec = float(request_timeout_sec)
        self._conn_semaphore = threading.Semaphore(self.max_connections)
        self._workers_lock = threading.Lock()
        self._workers = {}
        self._stop_workers = threading.Event()
        if ":" in server_address[0]:
            self.address_family = socket.AF_INET6
        http_server_mod.HTTPServer.__init__(
            self, server_address, RequestHandlerClass
        )

    def process_request(self, request, client_address):
        acquired = self._conn_semaphore.acquire(False)
        if not acquired:
            try:
                request.settimeout(1.0)
                body = _to_bytes(json.dumps({"error": "Too many concurrent connections"}))
                header = _to_bytes(
                    "HTTP/1.1 503 Service Unavailable\r\n"
                    "Content-Type: application/json; charset=utf-8\r\n"
                    "Content-Length: %d\r\n"
                    "Connection: close\r\n"
                    "\r\n" % len(body)
                )
                request.sendall(header + body)
                request.shutdown(socket.SHUT_WR)
                request.settimeout(0.05)
                request.recv(MAX_REQUEST_LINE_BYTES + MAX_HEADER_BYTES)
            except (IOError, OSError, socket.error):
                pass
            self.shutdown_request(request)
            return

        t = threading.Thread(
            target=self._process_request_guarded,
            args=(request, client_address),
        )
        t.daemon = self.daemon_threads
        with self._workers_lock:
            self._workers[request] = t
            try:
                t.start()
            except Exception:
                del self._workers[request]
                self._conn_semaphore.release()
                raise

    def _process_request_guarded(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except (IOError, OSError, socket.error):
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                with self._workers_lock:
                    del self._workers[request]
                self._conn_semaphore.release()

    def stop_workers(self, timeout):
        self._stop_workers.set()
        with self._workers_lock:
            workers = list(self._workers.items())
        for request, _ in workers:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except socket.error:
                pass
        deadline = monotonic_time() + timeout
        for _, worker in workers:
            worker.join(max(0.0, deadline - monotonic_time()))
        return not any(worker.is_alive() for _, worker in workers)


class MnpRequestHandler(http_server_mod.BaseHTTPRequestHandler):
    """HTTP request handler with strict path, size, and method validation."""

    protocol_version = "HTTP/1.1"
    server_version = "MNP-Web"
    sys_version = ""

    def setup(self):
        self.request.settimeout(self.server.request_timeout_sec)
        http_server_mod.BaseHTTPRequestHandler.setup(self)

    def handle_one_request(self):
        stream = self.rfile
        self.rfile = _BoundedRequestReader(
            self.request, self.server.request_timeout_sec, self.server._stop_workers
        )
        try:
            http_server_mod.BaseHTTPRequestHandler.handle_one_request(self)
        except _RequestLimit as exc:
            self.requestline = ""
            self.request_version = "HTTP/1.0"
            self.command = ""
            self._send_json(exc.args[0], {"error": "HTTP request head too large"})
        finally:
            self.close_connection = True
            self.rfile = stream

    def log_message(self, format, *args):
        logger.debug("HTTP %s - %s", self.client_address[0], format % args)

    def _send_security_headers(self, no_store=False):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP_POLICY)
        self.send_header("Connection", "close")
        if no_store:
            self.send_header("Cache-Control", "no-store")

    def _send_json(self, status_code, payload):
        body = _to_bytes(json.dumps(payload, sort_keys=True))
        self.request.settimeout(min(0.5, self.server.request_timeout_sec))
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers(no_store=True)
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, filename, content_type):
        full_path = os.path.join(STATIC_DIR, filename)
        try:
            fp = open(full_path, "rb")
            try:
                body = fp.read()
            finally:
                fp.close()
        except (IOError, OSError):
            self._send_json(404, {"error": "Static asset not found"})
            return

        self.request.settimeout(min(0.5, self.server.request_timeout_sec))
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers(no_store=False)
        self.end_headers()
        self.wfile.write(body)

    def _validate_request_bounds(self):
        hosts = self.rfile.hosts
        host, port = self.server.server_address[:2]
        authority = "[::1]" if host == "::1" else "127.0.0.1"
        allowed = (authority, "%s:%d" % (authority, port),
                   "localhost", "localhost:%d" % port)
        if len(hosts) != 1 or hosts[0] not in allowed:
            self._send_json(400, {"error": "Invalid Host header"})
            return False

        content_len = self.headers.get("Content-Length")
        if content_len is not None:
            try:
                if int(content_len) != 0:
                    self._send_json(400, {"error": "Request body not allowed on GET"})
                    return False
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header"})
                return False

        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json(400, {"error": "Transfer-Encoding is not supported"})
            return False
        return True

    def _method_not_allowed(self):
        self.request.settimeout(min(0.5, self.server.request_timeout_sec))
        body = _to_bytes(json.dumps({"error": "Method not allowed"}))
        self.send_response(405)
        self.send_header("Allow", "GET")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers(no_store=True)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.server._stop_workers.is_set():
            return
        if not self._validate_request_bounds():
            return

        parsed = urlparse(self.path)
        clean_path = parsed.path

        if parsed.scheme or parsed.netloc or not self.path.startswith("/") or (
            ".." in clean_path or "\\" in clean_path or "\x00" in clean_path
        ):
            self._send_json(400, {"error": "Invalid request path"})
            return

        if clean_path in STATIC_ALLOWLIST:
            filename, content_type = STATIC_ALLOWLIST[clean_path]
            self._send_static(filename, content_type)
            return

        if clean_path.startswith("/api/"):
            try:
                query_params = parse_qs(parsed.query, keep_blank_values=False)
                code, payload = dispatch_api(self.server.probe, clean_path, query_params)
            except Exception as exc:
                logger.exception("Unhandled API error on %s: %s", clean_path, exc)
                code, payload = 500, {"error": "Internal server error"}
            self._send_json(code, payload)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        self._method_not_allowed()

    def do_PUT(self):
        self._method_not_allowed()

    def do_DELETE(self):
        self._method_not_allowed()

    def do_PATCH(self):
        self._method_not_allowed()

    def do_OPTIONS(self):
        self._method_not_allowed()


class MnpWebServer(object):
    """Manages the embedded HTTP server lifecycle in a background thread."""

    def __init__(
        self,
        probe,
        host="127.0.0.1",
        port=8080,
        max_connections=3,
        request_timeout_sec=5.0,
    ):
        self.probe = probe
        if host not in VALID_WEB_HOSTS:
            raise ValueError("Web server must bind to loopback")
        self.host = host
        self.port = int(port)
        self.max_connections = int(max_connections)
        self.request_timeout_sec = float(request_timeout_sec)
        self._httpd = None
        self._thread = None

    @property
    def bound_port(self):
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.port

    def start(self):
        """Bind loopback socket and start serving in a daemon thread."""
        if self._httpd is not None:
            return
        self._httpd = _BoundedThreadingHTTPServer(
            (self.host, self.port),
            MnpRequestHandler,
            probe=self.probe,
            max_connections=self.max_connections,
            request_timeout_sec=self.request_timeout_sec,
        )
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.5},
            name="mnp-web-server",
        )
        self._thread.daemon = True
        self._thread.start()
        logger.info(
            "Web dashboard listening on http://%s:%d (max_connections=%d)",
            self.host,
            self.bound_port,
            self.max_connections,
        )

    def stop(self, timeout=2.0):
        """Shut down HTTP server and join its thread cleanly."""
        if self._httpd is None:
            return
        try:
            self._httpd._stop_workers.set()
            self._httpd.shutdown()
            self._httpd.server_close()
            if not self._httpd.stop_workers(timeout):
                logger.warning("HTTP workers still finishing after shutdown deadline")
        except Exception as exc:
            logger.warning("Error shutting down web server: %s", exc)
        if self._thread is not None:
            self._thread.join(timeout)
        self._httpd = None
        self._thread = None
