# -*- coding: utf-8 -*-
"""Unit tests for MNP v0.1 configuration, probe orchestration, output, and CLI."""

from __future__ import division, print_function

import json
import os
import shutil
import signal
import tempfile
import unittest

try:
    from StringIO import StringIO
except ImportError:
    from io import StringIO

import main
from mnp.collectors.cpu import CpuCollector
from mnp.collectors.memory import MemoryCollector
from mnp.collectors.network import NetworkCollector
from mnp.collectors.storage import StorageCollector
from mnp.collectors.uptime import UptimeCollector
from mnp.config import ConfigError, DEFAULT_CONFIG, load_config, validate_config
from mnp.logger import configure_logging
from mnp.output import emit_snapshot, format_console, format_json
from mnp.probe import LocalProbe


class _FakeStatVfs(object):
    def __init__(self, f_frsize, f_blocks, f_bfree, f_bavail):
        self.f_frsize = f_frsize
        self.f_bsize = f_frsize
        self.f_blocks = f_blocks
        self.f_bfree = f_bfree
        self.f_bavail = f_bavail


class TestConfigAndOutput(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mnp_cfg_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _write_file(self, name, content):
        path = os.path.join(self.tmp_dir, name)
        parent = os.path.dirname(path)
        if not os.path.isdir(parent):
            os.makedirs(parent)
        fp = open(path, "w")
        try:
            fp.write(content)
        finally:
            fp.close()
        return path

    def test_load_default_config(self):
        cfg = load_config(None)
        self.assertEqual(cfg, DEFAULT_CONFIG)

    def test_load_valid_json_config(self):
        cfg_path = self._write_file(
            "mnp.json",
            json.dumps(
                {
                    "interval_sec": 2,
                    "storage_paths": ["/", "/var"],
                    "interfaces": ["eth0"],
                    "output_format": "JSON",
                    "log_level": "debug",
                }
            ),
        )
        cfg = load_config(cfg_path)
        self.assertEqual(cfg["interval_sec"], 2.0)
        self.assertEqual(cfg["storage_paths"], ["/", "/var"])
        self.assertEqual(cfg["interfaces"], ["eth0"])
        self.assertEqual(cfg["output_format"], "json")
        self.assertEqual(cfg["log_level"], "DEBUG")

    def test_invalid_configs_raise_config_error(self):
        bad_cases = [
            {"interval_sec": 0.1},
            {"interval_sec": True},
            {"interval_sec": float("nan")},
            {"interval_sec": float("inf")},
            {"interval_sec": 10 ** 400},
            {"unknown_key": 1},
            {"storage_paths": []},
            {"output_format": "xml"},
            {"log_level": "TRACE"},
            {"log_backup_count": -1},
            {"log_max_bytes": 1048577},
            {"log_file": os.path.join(os.path.dirname(main.__file__), "local.log")},
            {"log_file": os.path.join(self.tmp_dir, "mnp.log"), "log_backup_count": 0},
        ]
        for case in bad_cases:
            self.assertRaises(ConfigError, validate_config, case)

        bad_json = self._write_file("bad.json", "{not valid json")
        self.assertRaises(ConfigError, load_config, bad_json)
        nan_json = self._write_file("nan.json", '{"interval_sec": NaN}')
        self.assertRaises(ConfigError, load_config, nan_json)
        self.assertRaises(ConfigError, load_config, os.path.join(self.tmp_dir, "none.json"))

    def test_probe_and_output_formatting(self):
        stat_p = self._write_file("stat", "cpu  100 0 50 850 0 0 0 0\n")
        mem_p = self._write_file(
            "meminfo",
            "MemTotal: 102400 kB\nMemFree: 51200 kB\nBuffers: 0 kB\nCached: 0 kB\n",
        )
        up_p = self._write_file("uptime", "3600.0 3000.0\n")
        load_p = self._write_file("loadavg", "0.10 0.20 0.30 1/20 100\n")
        net_p = self._write_file(
            "netdev",
            "Inter-|Receive|Transmit\n"
            " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
            "  eth0: 1000 10 0 0 0 0 0 0 2000 20 0 0 0 0 0 0\n",
        )
        sys_net = os.path.join(self.tmp_dir, "sysnet")
        self._write_file("sysnet/eth0/operstate", "up\n")
        self._write_file("sysnet/eth0/carrier", "1\n")

        now_holder = [1700000000.0]

        def fake_time():
            return now_holder[0]

        probe = LocalProbe(
            config=DEFAULT_CONFIG,
            cpu_collector=CpuCollector(stat_path=stat_p),
            memory_collector=MemoryCollector(meminfo_path=mem_p),
            storage_collector=StorageCollector(
                paths=["/"], statvfs_fn=lambda p: _FakeStatVfs(4096, 100, 50, 40)
            ),
            uptime_collector=UptimeCollector(uptime_path=up_p, loadavg_path=load_p),
            network_collector=NetworkCollector(
                interfaces=["eth0"],
                net_dev_path=net_p,
                sys_net_dir=sys_net,
                time_fn=fake_time,
            ),
            time_fn=fake_time,
        )

        snap1 = probe.collect_once()
        self.assertEqual(snap1["sample_index"], 1)
        self.assertIsNone(snap1["cpu"]["usage_pct"])
        self.assertEqual(snap1["network"]["interfaces"][0]["rate_status"], "initial_sample")

        console_text = format_console(snap1)
        self.assertIn("CPU     : n/a (initial_sample)", console_text)
        self.assertIn("Net [eth0]: state=up carrier=up | rates=n/a (initial_sample)", console_text)

        # Second sample with updated counters
        now_holder[0] = 1700000002.0
        self._write_file("stat", "cpu  150 0 50 900 0 0 0 0\n")
        self._write_file(
            "netdev",
            "Inter-|Receive|Transmit\n"
            " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
            "  eth0: 3000 30 0 0 0 0 0 0 6000 40 0 0 0 0 0 0\n",
        )
        snap2 = probe.collect_once()
        self.assertEqual(snap2["sample_index"], 2)
        self.assertAlmostEqual(snap2["cpu"]["usage_pct"], 50.0, places=2)
        self.assertAlmostEqual(
            snap2["network"]["interfaces"][0]["rx_bytes_per_sec"], 1000.0, places=2
        )

        json_text = format_json(snap2)
        decoded = json.loads(json_text)
        self.assertEqual(decoded["sample_index"], 2)
        self.assertAlmostEqual(decoded["cpu"]["usage_pct"], 50.0, places=2)

        buf = StringIO()
        emit_snapshot(snap2, output_format="both", stream=buf)
        emitted = buf.getvalue()
        self.assertIn("CPU     : 50.00%", emitted)
        self.assertIn('"sample_index": 2', emitted)

    def test_cli_example_config_is_valid(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        example_path = os.path.join(repo_root, "config", "example.json")
        cfg = load_config(example_path)
        self.assertEqual(cfg["interfaces"], ["eth0", "eth1"])

    def test_cli_invalid_count_returns_nonzero(self):
        code = main.main(["--count", "-1"])
        self.assertEqual(code, 1)

    def test_unicode_config_output_and_log_rotation(self):
        storage_path = u"/datos/medici\u00f3n"
        log_path = os.path.join(self.tmp_dir, u"medici\u00f3n.log")
        cfg = load_config(self._write_file("unicode.json", json.dumps({
            "storage_paths": [storage_path],
            "log_file": log_path,
            "log_max_bytes": 1024,
            "log_backup_count": 1,
        })))
        self.assertEqual(cfg["storage_paths"], [storage_path])
        self.assertEqual(cfg["log_file"], log_path)
        snapshot = {"storage": {"paths": [{"path": storage_path, "available": False}]}}
        self.assertIn(storage_path, format_console(snapshot))
        self.assertEqual(json.loads(format_json(snapshot))["storage"]["paths"][0]["path"],
                         storage_path)

        logger = configure_logging(log_file=cfg["log_file"], max_bytes=cfg["log_max_bytes"],
                                   backup_count=cfg["log_backup_count"], logger_name="test.rotation")
        try:
            logger.handlers[0].setLevel(100)
            for _ in range(6):
                logger.info("%s", u"medici\u00f3n " * 60)
        finally:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()
        self.assertTrue(os.path.isfile(log_path + ".1"))
        self.assertFalse(os.path.exists(log_path + ".2"))
        self.assertLessEqual(os.path.getsize(log_path), 1024)

    def test_cli_rejects_nan(self):
        self.assertEqual(main.main(["--count", "2", "--interval", "nan"]), 1)

    def test_cli_stops_after_sigint_during_wait(self):
        original_sleep = main.time.sleep
        original_emit = main.emit_snapshot
        original_probe = main.LocalProbe
        original_sigint = signal.getsignal(signal.SIGINT)
        original_sigterm = signal.getsignal(signal.SIGTERM)
        samples = []

        def interrupt(seconds):
            self.assertEqual(seconds, 0.5)
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

        class FakeProbe(object):
            def __init__(self, config):
                pass

            def collect_once(self):
                return {}

        try:
            main.time.sleep = interrupt
            main.emit_snapshot = lambda snapshot, output_format: samples.append(snapshot)
            main.LocalProbe = FakeProbe
            self.assertEqual(main.main(["--count", "2"]), 0)
            self.assertEqual(len(samples), 1)
        finally:
            main.time.sleep = original_sleep
            main.emit_snapshot = original_emit
            main.LocalProbe = original_probe
            signal.signal(signal.SIGINT, original_sigint)
            signal.signal(signal.SIGTERM, original_sigterm)


if __name__ == "__main__":
    unittest.main()
