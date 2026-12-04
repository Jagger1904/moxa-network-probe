# -*- coding: utf-8 -*-
"""Unit tests for MNP v0.3 web server, REST API, history queries, and security."""

from __future__ import division, print_function

import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

try:
    import urllib2 as url_mod
    HTTPError = url_mod.HTTPError
except ImportError:
    import urllib.request as url_mod
    import urllib.error as url_err
    HTTPError = url_err.HTTPError

from mnp.config import ConfigError, validate_config
from mnp.probe import LocalProbe
from mnp.storage_db import StorageDB
from mnp.web.server import MnpWebServer


class _StaticCollector(object):
    def __init__(self, payload):
        self.payload = payload

    def collect(self):
        return dict(self.payload)


class _FakeStatVfs(object):
    def __init__(self, f_frsize, f_bavail):
        self.f_frsize = f_frsize
        self.f_bsize = f_frsize
        self.f_bavail = f_bavail


class TestWebDashboardV03(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mnp_web_test_")
        self.db_path = os.path.join(self.tmp_dir, "web_test.db")
        self.db = StorageDB(
            db_path=self.db_path,
            retention_days=30,
            max_bytes=10485760,
            min_free_bytes=0,
            statvfs_fn=lambda p: _FakeStatVfs(4096, 100000),
        )
        self.cfg = validate_config(
            {
                "interval_sec": 5,
                "active_interval_sec": 30,
                "db_path": self.db_path,
                "log_file": os.path.join(self.tmp_dir, "mnp.log"),
                "web_enabled": False,
                "web_host": "127.0.0.1",
                "web_port": 8080,
                "web_max_connections": 3,
                "web_history_max_points": 100,
                "devices": [
                    {
                        "id": "gw",
                        "name": "Gateway",
                        "ip": "192.0.2.1",
                        "enabled": True,
                        "icmp_enabled": True,
                        "tcp_ports": [22, 80],
                    },
                    {
                        "id": "sw-off",
                        "name": "Disabled Switch",
                        "ip": "192.0.2.2",
                        "enabled": False,
                        "icmp_enabled": True,
                        "tcp_ports": [],
                    },
                ],
            }
        )
        now = time.time()
        self.probe = LocalProbe(
            config=self.cfg,
            cpu_collector=_StaticCollector(
                {"available": True, "usage_pct": 18.5, "status": "ok", "error": None}
            ),
            memory_collector=_StaticCollector(
                {
                    "available": True,
                    "total_bytes": 500000000,
                    "used_bytes": 200000000,
                    "available_bytes": 300000000,
                    "used_pct": 40.0,
                    "swap_used_bytes": 0,
                }
            ),
            storage_collector=_StaticCollector(
                {
                    "available": True,
                    "paths": [
                        {
                            "path": "/",
                            "available": True,
                            "total_bytes": 1000000000,
                            "used_bytes": 250000000,
                            "used_pct": 25.0,
                        }
                    ],
                }
            ),
            uptime_collector=_StaticCollector(
                {
                    "available": True,
                    "uptime_seconds": 7200.0,
                    "load_1m": 0.12,
                    "load_5m": 0.15,
                    "load_15m": 0.18,
                }
            ),
            network_collector=_StaticCollector(
                {
                    "available": True,
                    "interfaces": [
                        {
                            "name": "eth0",
                            "available": True,
                            "operstate": "up",
                            "carrier": True,
                            "rx_bytes": 102400,
                            "tx_bytes": 204800,
                            "rx_errors": 0,
                            "tx_errors": 0,
                            "rx_drop": 0,
                            "tx_drop": 0,
                            "rx_bytes_per_sec": 1500.0,
                            "tx_bytes_per_sec": 3000.0,
                            "rx_bps": 12000.0,
                            "tx_bps": 24000.0,
                            "rate_status": "ok",
                        }
                    ],
                }
            ),
            storage_db=self.db,
            time_fn=lambda: now,
        )
        # Seed snapshot and historical samples
        snap = self.probe.collect_once()
        snap["devices"] = [
            {
                "device_id": "gw",
                "name": "Gateway",
                "ip": "192.0.2.1",
                "timestamp": snap["timestamp"],
                "timestamp_epoch": snap["timestamp_epoch"],
                "icmp": {
                    "reachable": True,
                    "status": "ok",
                    "internal_error": False,
                    "loss_pct": 0.0,
                    "rtt_min_ms": 1.0,
                    "rtt_avg_ms": 1.5,
                    "rtt_max_ms": 2.0,
                    "error": None,
                },
                "tcp": [
                    {
                        "port": 22,
                        "available": True,
                        "status": "ok",
                        "internal_error": False,
                        "latency_ms": 2.1,
                        "error": None,
                    },
                    {
                        "port": 80,
                        "available": False,
                        "status": "refused",
                        "internal_error": False,
                        "latency_ms": None,
                        "error": "refused",
                    },
                ],
            }
        ]
        with self.probe._snapshot_lock:
            self.probe._latest_snapshot = snap

        for idx in range(15):
            s_copy = dict(snap)
            s_copy["timestamp_epoch"] = now - 300 + (idx * 10)
            self.db.persist_cycle(
                s_copy,
                active_checks=snap["devices"] if idx % 3 == 0 else [],
                events=(
                    [
                        {
                            "timestamp_epoch": now - 60,
                            "timestamp_utc": "2026-12-04T03:00:00Z",
                            "device_id": "gw",
                            "device_name": "Gateway",
                            "ip": "192.0.2.1",
                            "check_type": "tcp",
                            "port": 80,
                            "event_type": "alert",
                            "state": "alert",
                            "message": "Gateway TCP:80 failed 3 times",
                        }
                    ]
                    if idx == 0
                    else []
                ),
            )

        self.server = MnpWebServer(
            probe=self.probe,
            host="127.0.0.1",
            port=0,
            max_connections=3,
            request_timeout_sec=3.0,
        )
        self.server.start()
        self.base_url = "http://127.0.0.1:%d" % self.server.bound_port

    def tearDown(self):
        self.server.stop(timeout=2.0)
        if self.probe.scheduler is not None:
            self.probe.scheduler.stop(timeout=2.0)
        self.db.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _get(self, path):
        resp = url_mod.urlopen(self.base_url + path, timeout=3.0)
        try:
            body = resp.read().decode("utf-8")
            return resp.getcode(), dict(resp.info()), body
        finally:
            resp.close()

    def test_web_config_validation(self):
        bad_cases = [
            {"web_enabled": "yes"},
            {"web_host": "0.0.0.0"},
            {"web_host": "192.0.2.10"},
            {"web_port": 80},
            {"web_port": 70000},
            {"web_max_connections": 4},
            {"web_max_connections": 0},
            {"web_history_max_points": 1001},
            {"web_request_timeout_sec": 0.5},
        ]
        for case in bad_cases:
            self.assertRaises(ConfigError, validate_config, case)

        ok = validate_config({"web_enabled": True, "web_host": "::1", "web_port": 8088})
        self.assertTrue(ok["web_enabled"])
        self.assertEqual(ok["web_host"], "::1")
        self.assertRaises(ValueError, MnpWebServer, self.probe, host="0.0.0.0")

    def test_http_host_and_header_limits(self):
        heads = [
            (b"Host: example.invalid\r\n", b"400"),
            (b"Host: 127.0.0.1\r\nHost: 127.0.0.1\r\n", b"400"),
            (b"Host: 127.0.0.1\r\n" + b"X-Test: 1\r\n" * 64, b"431"),
        ]
        for head, expected in heads:
            sock = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
            try:
                sock.sendall(b"GET /api/status HTTP/1.1\r\n" + head + b"\r\n")
                line = sock.makefile("rb")
                try:
                    self.assertEqual(line.readline().split()[1], expected)
                finally:
                    line.close()
            finally:
                sock.close()

    def test_stop_closes_pending_http_connections(self):
        sock = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
        httpd = self.server._httpd
        try:
            sock.sendall(b"GET /api/status ")
            self._wait_for_workers(1)
            self.server.stop(timeout=2.0)
            self.assertEqual(httpd._workers, {})
        finally:
            sock.close()

    def test_api_endpoints_and_sanitization(self):
        code, headers, body = self._get("/api/status")
        self.assertEqual(code, 200)
        self.assertEqual(headers.get("x-content-type-options") or headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("x-frame-options") or headers.get("X-Frame-Options"), "DENY")
        self.assertNotIn("access-control-allow-origin", [k.lower() for k in headers])
        status = json.loads(body)
        self.assertEqual(status["version"], "0.3.0")
        self.assertTrue(status["db_enabled"])
        self.assertNotIn("db_path", status["config"])
        self.assertNotIn("log_file", status["config"])
        self.assertNotIn("storage_paths", status["config"])
        self.assertNotIn("interfaces", status["config"])
        self.assertNotIn(self.db_path, body)

        _, _, sys_body = self._get("/api/system")
        sys_data = json.loads(sys_body)
        self.assertAlmostEqual(sys_data["cpu"]["usage_pct"], 18.5, places=1)

        _, _, if_body = self._get("/api/interfaces")
        if_data = json.loads(if_body)
        self.assertEqual(if_data["interfaces"][0]["name"], "eth0")

        _, _, dev_body = self._get("/api/devices")
        dev_data = json.loads(dev_body)
        self.assertEqual(len(dev_data["devices"]), 2)
        self.assertEqual(dev_data["devices"][0]["overall_status"], "degraded")
        self.assertEqual(dev_data["devices"][0]["icmp"]["state"], "available")
        self.assertEqual(dev_data["devices"][0]["tcp"][1]["state"], "unavailable")
        self.assertEqual(dev_data["devices"][1]["overall_status"], "disabled")

        _, _, ev_body = self._get("/api/events?limit=10")
        ev_data = json.loads(ev_body)
        self.assertTrue(ev_data["available"])
        self.assertEqual(len(ev_data["events"]), 1)

    def test_history_downsampling_and_param_validation(self):
        _, _, hist_body = self._get("/api/history?range=15m&limit=5")
        hist = json.loads(hist_body)
        self.assertTrue(hist["available"])
        self.assertLessEqual(len(hist["system"]), 5)
        self.assertIn("eth0", hist["interfaces"])
        self.assertLessEqual(len(hist["interfaces"]["eth0"]), 5)

        bad_paths = [
            "/api/history?range=7d",
            "/api/history?limit=101",
            "/api/history?limit=abc",
            "/api/history?iface=../eth0",
            "/api/history?device_id=gw;DROP",
            "/api/events?limit=999",
            "/api/nonexistent",
        ]
        for path in bad_paths:
            try:
                resp = url_mod.urlopen(self.base_url + path, timeout=3.0)
                resp.close()
                self.fail("Expected HTTPError for %s" % path)
            except HTTPError as err:
                try:
                    self.assertIn(err.code, (400, 404))
                finally:
                    if hasattr(err, "close"):
                        err.close()

    def test_static_assets_and_security_controls(self):
        code, headers, html = self._get("/")
        self.assertEqual(code, 200)
        self.assertIn("Moxa Network Probe", html)
        csp = headers.get("content-security-policy") or headers.get("Content-Security-Policy")
        self.assertIn("default-src 'self'", csp)

        code_css, _, css = self._get("/static/style.css")
        self.assertEqual(code_css, 200)
        self.assertIn("--bg:", css)

        code_js, _, js = self._get("/static/app.js")
        self.assertEqual(code_js, 200)
        self.assertIn("/api/status", js)

        # POST method rejected with 405
        req = url_mod.Request(self.base_url + "/api/status", data=b"{}")
        try:
            resp = url_mod.urlopen(req, timeout=3.0)
            resp.close()
            self.fail("Expected 405 for POST")
        except HTTPError as err:
            try:
                self.assertEqual(err.code, 405)
            finally:
                if hasattr(err, "close"):
                    err.close()

        # Traversal & oversized URI rejected over raw socket
        sock = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
        try:
            sock.sendall(b"GET /static/../api.py HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            resp_raw = sock.recv(4096)
            self.assertIn(b"400", resp_raw.splitlines()[0])
        finally:
            sock.close()

        sock2 = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
        try:
            huge_uri = b"/api/status?" + (b"a" * 2200)
            sock2.sendall(b"GET " + huge_uri + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            resp_raw2 = sock2.recv(4096)
            self.assertIn(b"414", resp_raw2.splitlines()[0])
        finally:
            sock2.close()

    def test_concurrency_limit_enforced_with_503(self):
        # Hold all 3 slots open with incomplete HTTP requests, then verify 4th gets 503
        holders = []
        try:
            for _ in range(3):
                s = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
                s.sendall(b"GET /api/status ")
                holders.append(s)
            self._wait_for_workers(3)

            overflow = socket.create_connection(("127.0.0.1", self.server.bound_port), 2.0)
            try:
                overflow.sendall(b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                response = overflow.makefile("rb")
                try:
                    self.assertEqual(response.readline().split()[1], b"503")
                finally:
                    response.close()
            finally:
                overflow.close()
        finally:
            for s in holders:
                try:
                    s.close()
                except Exception:
                    pass

    def _wait_for_workers(self, count):
        httpd = self.server._httpd
        deadline = time.time() + 1.0
        while time.time() < deadline:
            with httpd._workers_lock:
                if len(httpd._workers) == count:
                    return
            time.sleep(0.01)
        self.fail("Expected %d HTTP workers" % count)


if __name__ == "__main__":
    unittest.main()
