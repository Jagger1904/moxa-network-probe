# -*- coding: utf-8 -*-
"""Deterministic unit tests for MNP v0.1 local collectors."""

from __future__ import division, print_function

import os
import shutil
import tempfile
import unittest

from mnp.collectors.cpu import CpuCollector
from mnp.collectors.memory import MemoryCollector
from mnp.collectors.network import NetworkCollector
from mnp.collectors.storage import StorageCollector
from mnp.collectors.uptime import UptimeCollector


PROC_STAT_SAMPLE_1 = (
    "cpu  1000 0 500 8500 0 0 0 0 0 0\n"
    "cpu0 1000 0 500 8500 0 0 0 0 0 0\n"
)
# Delta: total +1000 (user +200, sys +100, idle +700) -> 30.0% busy
PROC_STAT_SAMPLE_2 = (
    "cpu  1200 0 600 9200 0 0 0 0 0 0\n"
    "cpu0 1200 0 600 9200 0 0 0 0 0 0\n"
)
# Counter reset (lower values)
PROC_STAT_RESET = "cpu  100 0 50 400 0 0 0 0 0 0\n"

# Linux 3.2 style /proc/meminfo (no MemAvailable)
MEMINFO_LINUX_32 = (
    "MemTotal:         511000 kB\n"
    "MemFree:          200000 kB\n"
    "Buffers:           20000 kB\n"
    "Cached:            80000 kB\n"
    "SwapTotal:        100000 kB\n"
    "SwapFree:          90000 kB\n"
)

# Newer kernel /proc/meminfo (with MemAvailable)
MEMINFO_WITH_AVAILABLE = (
    "MemTotal:         511000 kB\n"
    "MemFree:          100000 kB\n"
    "MemAvailable:     255500 kB\n"
    "Buffers:           10000 kB\n"
    "Cached:            50000 kB\n"
)

NET_DEV_SAMPLE_1 = (
    "Inter-|   Receive                                                |  Transmit\n"
    " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
    "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
    "  eth0: 10000 100 1 2 0 0 0 0 20000 200 3 4 0 0 0 0\n"
    "  eth1: 5000 50 0 0 0 0 0 0 6000 60 0 0 0 0 0 0\n"
)

# +2000 RX, +4000 TX on eth0 over 2.0s => 1000 B/s (8000 bps), 2000 B/s (16000 bps)
NET_DEV_SAMPLE_2 = (
    "Inter-|   Receive                                                |  Transmit\n"
    " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
    "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
    "  eth0: 12000 110 1 2 0 0 0 0 24000 220 3 4 0 0 0 0\n"
    "  eth1: 5000 50 0 0 0 0 0 0 6000 60 0 0 0 0 0 0\n"
)

# Counter decrease on eth0 RX (12000 -> 500) and normal TX increase (24000 -> 26000)
NET_DEV_RESET = (
    "Inter-|   Receive                                                |  Transmit\n"
    " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
    "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
    "  eth0: 500 5 0 0 0 0 0 0 26000 230 3 4 0 0 0 0\n"
    "  eth1: 5000 50 0 0 0 0 0 0 6000 60 0 0 0 0 0 0\n"
)


class _FakeStatVfs(object):
    def __init__(self, f_frsize, f_blocks, f_bfree, f_bavail):
        self.f_frsize = f_frsize
        self.f_bsize = f_frsize
        self.f_blocks = f_blocks
        self.f_bfree = f_bfree
        self.f_bavail = f_bavail


class _FakeClock(object):
    def __init__(self, initial=1000.0):
        self.now = initial

    def __call__(self):
        return self.now


class TestCollectors(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mnp_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _write_fixture(self, rel_path, content):
        full_path = os.path.join(self.tmp_dir, rel_path)
        parent = os.path.dirname(full_path)
        if not os.path.isdir(parent):
            os.makedirs(parent)
        fp = open(full_path, "w")
        try:
            fp.write(content)
        finally:
            fp.close()
        return full_path

    def test_cpu_collector_samples_and_reset(self):
        stat_path = self._write_fixture("proc/stat", PROC_STAT_SAMPLE_1)
        collector = CpuCollector(stat_path=stat_path)

        first = collector.collect()
        self.assertTrue(first["available"])
        self.assertIsNone(first["usage_pct"])
        self.assertEqual(first["status"], "initial_sample")

        self._write_fixture("proc/stat", PROC_STAT_SAMPLE_2)
        second = collector.collect()
        self.assertTrue(second["available"])
        self.assertEqual(second["status"], "ok")
        self.assertAlmostEqual(second["usage_pct"], 30.0, places=2)

        self._write_fixture("proc/stat", PROC_STAT_RESET)
        reset = collector.collect()
        self.assertTrue(reset["available"])
        self.assertIsNone(reset["usage_pct"])
        self.assertEqual(reset["status"], "counter_reset")

    def test_cpu_collector_missing_file(self):
        collector = CpuCollector(stat_path=os.path.join(self.tmp_dir, "missing"))
        res = collector.collect()
        self.assertFalse(res["available"])
        self.assertIsNone(res["usage_pct"])
        self.assertEqual(res["status"], "unavailable")
        self.assertTrue(bool(res["error"]))

    def test_memory_collector_linux32_and_memavailable(self):
        mem_path = self._write_fixture("proc/meminfo", MEMINFO_LINUX_32)
        collector = MemoryCollector(meminfo_path=mem_path)
        res = collector.collect()

        self.assertTrue(res["available"])
        self.assertEqual(res["available_source"], "estimated")
        self.assertEqual(res["total_bytes"], 511000 * 1024)
        self.assertEqual(res["available_bytes"], 300000 * 1024)
        self.assertEqual(res["used_bytes"], 211000 * 1024)
        self.assertEqual(res["swap_used_bytes"], 10000 * 1024)

        self._write_fixture("proc/meminfo", MEMINFO_WITH_AVAILABLE)
        res2 = collector.collect()
        self.assertTrue(res2["available"])
        self.assertEqual(res2["available_source"], "MemAvailable")
        self.assertEqual(res2["available_bytes"], 255500 * 1024)
        self.assertAlmostEqual(res2["used_pct"], 50.0, places=2)

    def test_storage_collector_with_mock_statvfs(self):
        def fake_statvfs(path):
            if path == "/":
                return _FakeStatVfs(4096, 1000, 250, 200)
            raise OSError("No such mount: %s" % path)

        collector = StorageCollector(paths=["/", "/missing"], statvfs_fn=fake_statvfs)
        res = collector.collect()
        self.assertTrue(res["available"])
        self.assertEqual(len(res["paths"]), 2)

        root = res["paths"][0]
        self.assertTrue(root["available"])
        self.assertEqual(root["total_bytes"], 4096 * 1000)
        self.assertEqual(root["free_bytes"], 4096 * 250)
        self.assertEqual(root["avail_bytes"], 4096 * 200)
        self.assertEqual(root["used_bytes"], 4096 * 750)
        self.assertAlmostEqual(root["used_pct"], 75.0, places=2)

        missing = res["paths"][1]
        self.assertFalse(missing["available"])
        self.assertIsNone(missing["total_bytes"])

    def test_uptime_and_loadavg_collector(self):
        up_path = self._write_fixture("proc/uptime", "3661.50 7100.25\n")
        load_path = self._write_fixture("proc/loadavg", "0.15 0.25 0.35 1/45 1234\n")
        collector = UptimeCollector(uptime_path=up_path, loadavg_path=load_path)
        res = collector.collect()

        self.assertTrue(res["available"])
        self.assertAlmostEqual(res["uptime_seconds"], 3661.50, places=2)
        self.assertAlmostEqual(res["idle_seconds"], 7100.25, places=2)
        self.assertAlmostEqual(res["load_1m"], 0.15, places=2)
        self.assertAlmostEqual(res["load_5m"], 0.25, places=2)
        self.assertAlmostEqual(res["load_15m"], 0.35, places=2)
        self.assertIsNone(res["error"])

    def test_uptime_partial_failure(self):
        up_path = self._write_fixture("proc/uptime", "120.0 100.0\n")
        collector = UptimeCollector(
            uptime_path=up_path,
            loadavg_path=os.path.join(self.tmp_dir, "missing_loadavg"),
        )
        res = collector.collect()
        self.assertTrue(res["available"])
        self.assertAlmostEqual(res["uptime_seconds"], 120.0, places=2)
        self.assertIsNone(res["load_1m"])
        self.assertTrue(bool(res["error"]))

    def test_network_restarts_rates_after_disappearance_or_read_failure(self):
        net_dev_path = self._write_fixture("netdev", NET_DEV_SAMPLE_1)
        clock = _FakeClock()
        collector = NetworkCollector(net_dev_path=net_dev_path, sys_net_dir=None, time_fn=clock)
        collector.collect()
        self._write_fixture("netdev", "\n".join(
            line for line in NET_DEV_SAMPLE_1.splitlines() if "eth0:" not in line
        ))
        clock.now += 2
        collector.collect()
        self.assertNotIn("eth0", collector._prev_samples)

        self._write_fixture("netdev", NET_DEV_SAMPLE_2)
        clock.now += 2
        result = collector.collect()
        self.assertEqual(result["interfaces"][0]["rate_status"], "initial_sample")
        os.remove(net_dev_path)
        self.assertFalse(collector.collect()["available"])

        self._write_fixture("netdev", NET_DEV_SAMPLE_2)
        clock.now += 2
        result = collector.collect()
        self.assertEqual(result["interfaces"][0]["rate_status"], "initial_sample")

    def test_network_default_clock_is_independent_of_wall_time(self):
        from mnp.collectors import network

        net_dev_path = self._write_fixture("netdev", NET_DEV_SAMPLE_1)
        wall_clock = _FakeClock()
        rate_clock = _FakeClock()

        class FakeTime(object):
            time = wall_clock
            monotonic = rate_clock

        original_time = network.time
        try:
            network.time = FakeTime()
            collector = NetworkCollector(interfaces=["eth0"], net_dev_path=net_dev_path,
                                         sys_net_dir=None)
            collector.collect()
            wall_clock.now -= 3600
            rate_clock.now += 2
            self._write_fixture("netdev", NET_DEV_SAMPLE_2)
            iface = collector.collect()["interfaces"][0]
            self.assertEqual(iface["rx_bytes_per_sec"], 1000.0)
            self.assertEqual(iface["tx_bytes_per_sec"], 2000.0)
        finally:
            network.time = original_time

    def test_network_rates_with_unavailable_or_nonincreasing_clock(self):
        net_dev_path = self._write_fixture("netdev", NET_DEV_SAMPLE_1)
        clock = _FakeClock()
        collector = NetworkCollector(interfaces=["eth0"], net_dev_path=net_dev_path,
                                     sys_net_dir=None, time_fn=clock)
        collector.collect()
        clock.now -= 2
        self._write_fixture("netdev", NET_DEV_SAMPLE_2)
        iface = collector.collect()["interfaces"][0]
        self.assertEqual(iface["rate_status"], "invalid_interval")
        self.assertIsNone(iface["rx_bps"])

        clock.now = float("nan")
        iface = collector.collect()["interfaces"][0]
        self.assertEqual(iface["rate_status"], "clock_unavailable")
        self.assertEqual(iface["rx_bytes"], 12000)
        clock.now = 1004.0
        self.assertEqual(collector.collect()["interfaces"][0]["rate_status"], "initial_sample")

    def test_network_collector_rates_link_state_and_reset(self):
        net_dev_path = self._write_fixture("proc/net/dev", NET_DEV_SAMPLE_1)
        sys_net_dir = os.path.join(self.tmp_dir, "sys/class/net")
        self._write_fixture("sys/class/net/eth0/operstate", "up\n")
        self._write_fixture("sys/class/net/eth0/carrier", "1\n")
        self._write_fixture("sys/class/net/eth1/operstate", "down\n")

        clock = _FakeClock(1000.0)
        collector = NetworkCollector(
            interfaces=["eth0", "eth1", "eth2"],
            net_dev_path=net_dev_path,
            sys_net_dir=sys_net_dir,
            time_fn=clock,
        )

        # Sample 1: initial sample -> rates must be None
        s1 = collector.collect()
        self.assertTrue(s1["available"])
        ifaces_s1 = dict((item["name"], item) for item in s1["interfaces"])

        eth0_1 = ifaces_s1["eth0"]
        self.assertTrue(eth0_1["available"])
        self.assertEqual(eth0_1["operstate"], "up")
        self.assertIs(eth0_1["carrier"], True)
        self.assertEqual(eth0_1["rate_status"], "initial_sample")
        self.assertIsNone(eth0_1["rx_bytes_per_sec"])
        self.assertIsNone(eth0_1["tx_bytes_per_sec"])

        eth1_1 = ifaces_s1["eth1"]
        self.assertEqual(eth1_1["operstate"], "down")
        self.assertIsNone(eth1_1["carrier"])

        eth2_1 = ifaces_s1["eth2"]
        self.assertFalse(eth2_1["available"])
        self.assertEqual(eth2_1["rate_status"], "unavailable")

        # Sample 2 after 2.0 seconds
        clock.now = 1002.0
        self._write_fixture("proc/net/dev", NET_DEV_SAMPLE_2)
        s2 = collector.collect()
        ifaces_s2 = dict((item["name"], item) for item in s2["interfaces"])
        eth0_2 = ifaces_s2["eth0"]
        self.assertEqual(eth0_2["rate_status"], "ok")
        self.assertAlmostEqual(eth0_2["rx_bytes_per_sec"], 1000.0, places=2)
        self.assertAlmostEqual(eth0_2["tx_bytes_per_sec"], 2000.0, places=2)
        self.assertAlmostEqual(eth0_2["rx_bps"], 8000.0, places=2)
        self.assertAlmostEqual(eth0_2["tx_bps"], 16000.0, places=2)
        self.assertEqual(eth0_2["rx_errors"], 1)
        self.assertEqual(eth0_2["tx_drop"], 4)

        # Sample 3: RX counter decreases, TX continues increasing
        clock.now = 1004.0
        self._write_fixture("proc/net/dev", NET_DEV_RESET)
        s3 = collector.collect()
        ifaces_s3 = dict((item["name"], item) for item in s3["interfaces"])
        eth0_3 = ifaces_s3["eth0"]
        self.assertEqual(eth0_3["rate_status"], "counter_reset")
        self.assertIsNone(eth0_3["rx_bytes_per_sec"])
        self.assertIsNone(eth0_3["rx_bps"])
        self.assertAlmostEqual(eth0_3["tx_bytes_per_sec"], 1000.0, places=2)


if __name__ == "__main__":
    unittest.main()
