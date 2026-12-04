# -*- coding: utf-8 -*-
"""Unit tests for MNP v0.2 active monitoring (ICMP, TCP, config, scheduler)."""

from __future__ import division, print_function

import errno
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

import main
from mnp.collectors.icmp import IcmpCollector, parse_ping_output
from mnp.collectors.tcp import TcpCollector
from mnp.config import ConfigError, validate_config
from mnp.scheduler import ActiveCheckScheduler

PING_OK_OUTPUT = (
    "PING 192.0.2.1 (192.0.2.1) 56(84) bytes of data.\n"
    "64 bytes from 192.0.2.1: icmp_req=1 ttl=64 time=1.23 ms\n"
    "64 bytes from 192.0.2.1: icmp_req=2 ttl=64 time=1.45 ms\n\n"
    "--- 192.0.2.1 ping statistics ---\n"
    "2 packets transmitted, 2 received, 0% packet loss, time 1001ms\n"
    "rtt min/avg/max/mdev = 1.230/1.340/1.450/0.110 ms\n"
)

PING_PARTIAL_LOSS_OUTPUT = (
    "--- 192.0.2.1 ping statistics ---\n"
    "4 packets transmitted, 2 received, 50% packet loss, time 3005ms\n"
    "rtt min/avg/max/mdev = 2.000/3.000/4.000/1.000 ms\n"
)

PING_TOTAL_LOSS_OUTPUT = (
    "--- 192.0.2.1 ping statistics ---\n"
    "2 packets transmitted, 0 received, 100% packet loss, time 1008ms\n"
)


class _FakeProcess(object):
    def __init__(self, polls, returncode, stdout=b"", stderr=b""):
        self._polls = list(polls)
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self.terminated = False
        self.killed = False

    def poll(self):
        if self._polls:
            return self._polls.pop(0)
        return self.returncode

    def communicate(self):
        return self._stdout, self._stderr

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True


class _FakeSocket(object):
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class TestActiveMonitoringV02(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mnp_v02_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_parse_ping_output_variants(self):
        ok = parse_ping_output(PING_OK_OUTPUT)
        self.assertEqual(ok["tx_packets"], 2)
        self.assertEqual(ok["rx_packets"], 2)
        self.assertAlmostEqual(ok["loss_pct"], 0.0, places=2)
        self.assertAlmostEqual(ok["rtt_min_ms"], 1.23, places=2)
        self.assertAlmostEqual(ok["rtt_avg_ms"], 1.34, places=2)
        self.assertAlmostEqual(ok["rtt_max_ms"], 1.45, places=2)

        partial = parse_ping_output(PING_PARTIAL_LOSS_OUTPUT)
        self.assertEqual(partial["tx_packets"], 4)
        self.assertEqual(partial["rx_packets"], 2)
        self.assertAlmostEqual(partial["loss_pct"], 50.0, places=2)

        total_loss = parse_ping_output(PING_TOTAL_LOSS_OUTPUT)
        self.assertEqual(total_loss["rx_packets"], 0)
        self.assertAlmostEqual(total_loss["loss_pct"], 100.0, places=2)
        self.assertIsNone(total_loss["rtt_avg_ms"])

        self.assertIsNone(parse_ping_output("unexpected output"))

    def test_icmp_collector_success_loss_timeout_and_errors(self):
        captured = {}

        def popen_ok(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return _FakeProcess([0], 0, stdout=PING_OK_OUTPUT.encode("utf-8"))

        icmp = IcmpCollector(count=2, timeout_sec=2.0, popen_fn=popen_ok)
        res = icmp.check("192.0.2.10")
        self.assertTrue(res["reachable"])
        self.assertEqual(res["status"], "ok")
        self.assertFalse(res["internal_error"])
        self.assertEqual(captured["kwargs"]["shell"], False)
        self.assertEqual(captured["kwargs"]["env"]["LC_ALL"], "C")
        self.assertEqual(captured["cmd"], ["ping", "-n", "-q", "-c", "2", "-W", "2", "192.0.2.10"])

        # Partial loss is still reachable
        icmp_partial = IcmpCollector(
            count=4,
            popen_fn=lambda cmd, **kw: _FakeProcess(
                [0], 0, stdout=PING_PARTIAL_LOSS_OUTPUT.encode("utf-8")
            ),
        )
        res_partial = icmp_partial.check("192.0.2.10")
        self.assertTrue(res_partial["reachable"])
        self.assertAlmostEqual(res_partial["loss_pct"], 50.0, places=2)

        # Total packet loss -> no_response (not internal error)
        icmp_loss = IcmpCollector(
            count=2,
            popen_fn=lambda cmd, **kw: _FakeProcess(
                [1], 1, stdout=PING_TOTAL_LOSS_OUTPUT.encode("utf-8")
            ),
        )
        res_loss = icmp_loss.check("192.0.2.10")
        self.assertFalse(res_loss["reachable"])
        self.assertEqual(res_loss["status"], "no_response")
        self.assertFalse(res_loss["internal_error"])

        # Process timeout -> kills process cleanly
        stalled_proc = _FakeProcess([None, None, None], None)
        now = [100.0]

        def step_clock():
            val = now[0]
            now[0] += 0.5
            return val

        icmp_to = IcmpCollector(
            count=1,
            timeout_sec=1.0,
            process_timeout_sec=0.4,
            popen_fn=lambda cmd, **kw: stalled_proc,
            time_fn=step_clock,
        )
        res_to = icmp_to.check("192.0.2.10")
        self.assertFalse(res_to["reachable"])
        self.assertEqual(res_to["status"], "timeout")
        self.assertTrue(stalled_proc.terminated)
        self.assertTrue(stalled_proc.killed)

        # OSError launching ping -> internal execution error
        def popen_oserr(cmd, **kw):
            raise OSError("ping binary missing")

        res_err = IcmpCollector(popen_fn=popen_oserr).check("192.0.2.10")
        self.assertFalse(res_err["reachable"])
        self.assertEqual(res_err["status"], "execution_error")
        self.assertTrue(res_err["internal_error"])

        # Unknown output format
        icmp_unk = IcmpCollector(
            popen_fn=lambda cmd, **kw: _FakeProcess([0], 0, stdout=b"garbled")
        )
        res_unk = icmp_unk.check("192.0.2.10")
        self.assertFalse(res_unk["reachable"])
        self.assertEqual(res_unk["status"], "unknown")
        self.assertTrue(res_unk["internal_error"])

    def test_scheduler_cancels_and_reaps_running_ping(self):
        started = threading.Event()

        class RunningPing(_FakeProcess):
            def poll(self):
                started.set()
                return -9 if self.killed else None

        proc = RunningPing([], None)
        collector = IcmpCollector(popen_fn=lambda *args, **kwargs: proc)
        scheduler = ActiveCheckScheduler(
            devices=[{"id": "fixture", "name": "Fixture", "ip": "192.0.2.1"}],
            icmp_collector=collector, tcp_collector=TcpCollector(),
        )
        scheduler.start()
        try:
            scheduler.maybe_schedule()
            self.assertTrue(started.wait(1.0))
        finally:
            scheduler.stop(timeout=2.0)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.killed)
        self.assertEqual(scheduler._workers, [])
        self.assertEqual(scheduler.drain_completed()["checks"], [])

    def test_tcp_collector_success_and_failures(self):
        fake_sock = _FakeSocket()
        ticks = [10.0, 10.015]

        def fake_clock():
            return ticks.pop(0)

        tcp = TcpCollector(
            timeout_sec=2.0,
            connect_fn=lambda addr, timeout: fake_sock,
            time_fn=fake_clock,
        )
        res_ok = tcp.check("192.0.2.20", 22)
        self.assertTrue(res_ok["available"])
        self.assertEqual(res_ok["status"], "ok")
        self.assertAlmostEqual(res_ok["latency_ms"], 15.0, places=2)
        self.assertTrue(fake_sock.closed)

        def raise_timeout(addr, timeout):
            raise socket.timeout("timed out")

        res_to = TcpCollector(connect_fn=raise_timeout).check("192.0.2.20", 80)
        self.assertFalse(res_to["available"])
        self.assertEqual(res_to["status"], "timeout")
        self.assertFalse(res_to["internal_error"])

        def raise_refused(addr, timeout):
            err = socket.error(errno.ECONNREFUSED, "Connection refused")
            err.errno = errno.ECONNREFUSED
            raise err

        res_ref = TcpCollector(connect_fn=raise_refused).check("192.0.2.20", 443)
        self.assertFalse(res_ref["available"])
        self.assertEqual(res_ref["status"], "refused")
        self.assertFalse(res_ref["internal_error"])

    def test_device_and_v02_config_validation(self):
        valid = validate_config(
            {
                "db_path": os.path.join(self.tmp_dir, "mnp.db"),
                "max_workers": 4,
                "devices": [
                    {
                        "id": "dev-1",
                        "name": "Switch Lab",
                        "ip": "192.0.2.10",
                        "enabled": True,
                        "icmp_enabled": True,
                        "tcp_ports": [22, 80, 22],
                    }
                ],
            }
        )
        self.assertEqual(valid["devices"][0]["tcp_ports"], [22, 80])

        bad_cases = [
            {"max_workers": 5},
            {"retention_days": 0},
            {"db_path": os.path.join(os.path.dirname(main.__file__), "bad.db")},
            {"devices": [{"id": "a", "name": "A", "ip": "hostname.local"}]},
            {"devices": [{"id": "a", "name": "A", "ip": "-192.0.2.1"}]},
            {"devices": [{"id": "a", "name": "A", "ip": "192.0.2.1", "tcp_ports": [0]}]},
            {"devices": [{"id": "a", "name": "A", "ip": "192.0.2.1", "tcp_ports": [True]}]},
            {
                "devices": [
                    {"id": "dup", "name": "A", "ip": "192.0.2.1"},
                    {"id": "dup", "name": "B", "ip": "192.0.2.2"},
                ]
            },
        ]
        for case in bad_cases:
            self.assertRaises(ConfigError, validate_config, case)

    def test_scheduler_non_overlapping_and_clean_stop(self):
        started_event = threading.Event()
        release_event = threading.Event()
        call_count = [0]

        class SlowIcmp(object):
            def check(self, ip):
                call_count[0] += 1
                started_event.set()
                release_event.wait(2.0)
                return {
                    "reachable": True,
                    "status": "ok",
                    "internal_error": False,
                    "tx_packets": 1,
                    "rx_packets": 1,
                    "loss_pct": 0.0,
                    "rtt_min_ms": 1.0,
                    "rtt_avg_ms": 1.0,
                    "rtt_max_ms": 1.0,
                    "error": None,
                }

        devices = [
            {
                "id": "dev-slow",
                "name": "Slow Device",
                "ip": "192.0.2.50",
                "enabled": True,
                "icmp_enabled": True,
                "tcp_ports": [],
            }
        ]
        scheduler = ActiveCheckScheduler(
            devices=devices,
            icmp_collector=SlowIcmp(),
            tcp_collector=TcpCollector(),
            max_workers=4,
            active_interval_sec=30.0,
        )
        scheduler.start()
        try:
            self.assertEqual(scheduler.maybe_schedule(force=True), 1)
            self.assertTrue(started_event.wait(1.0))
            # Force another schedule while dev-slow is still in flight -> must skip
            self.assertEqual(scheduler.maybe_schedule(force=True), 0)
            release_event.set()
            deadline = time.time() + 2.0
            drained = None
            while time.time() < deadline:
                drained = scheduler.drain_completed()
                if drained["checks"]:
                    break
                time.sleep(0.02)
            self.assertEqual(len(drained["checks"]), 1)
            self.assertEqual(call_count[0], 1)
        finally:
            release_event.set()
            scheduler.stop(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
