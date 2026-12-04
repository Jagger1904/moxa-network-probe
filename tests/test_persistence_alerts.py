# -*- coding: utf-8 -*-
"""Unit tests for MNP v0.2 alert transitions, SQLite persistence, and retention."""

from __future__ import division, print_function

import os
import shutil
import tempfile
import unittest

import main
from mnp.alerts import AlertManager
from mnp.storage_db import StorageDB


class _FakeStatVfs(object):
    def __init__(self, f_frsize, f_bavail):
        self.f_frsize = f_frsize
        self.f_bsize = f_frsize
        self.f_bavail = f_bavail


def _make_snapshot(ts_epoch, sample_index=1):
    return {
        "version": "0.2.0",
        "sample_index": sample_index,
        "timestamp": "2026-12-04T00:00:00Z",
        "timestamp_epoch": ts_epoch,
        "hostname": "test-moxa",
        "cpu": {"available": True, "usage_pct": 12.5, "status": "ok", "error": None},
        "memory": {
            "available": True,
            "total_bytes": 500000000,
            "used_bytes": 200000000,
            "available_bytes": 300000000,
            "used_pct": 40.0,
            "swap_used_bytes": 0,
        },
        "storage": {"available": True, "paths": [{"path": "/", "used_pct": 25.0}]},
        "uptime": {
            "available": True,
            "uptime_seconds": 1234.0,
            "load_1m": 0.1,
            "load_5m": 0.2,
            "load_15m": 0.3,
        },
        "network": {
            "available": True,
            "interfaces": [
                {
                    "name": "eth0",
                    "available": True,
                    "operstate": "up",
                    "carrier": True,
                    "rx_bytes": 1000,
                    "tx_bytes": 2000,
                    "rx_errors": 0,
                    "tx_errors": 0,
                    "rx_drop": 0,
                    "tx_drop": 0,
                    "rx_bytes_per_sec": 100.0,
                    "tx_bytes_per_sec": 200.0,
                    "rate_status": "ok",
                }
            ],
        },
    }


class TestPersistenceAndAlerts(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="mnp_db_test_")
        self.db_path = os.path.join(self.tmp_dir, "mnp_test.db")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_alert_transitions_no_duplicates_and_independent_checks(self):
        mgr = AlertManager(failure_threshold=3)

        # 2 failures -> no alert yet
        for i in range(2):
            evt = mgr.record_result(
                "dev1", "Router", "192.0.2.1", "icmp", None,
                False, False, "no_response", "timeout", 1000 + i, "2026-12-04T00:00:00Z"
            )
            self.assertIsNone(evt)

        # Internal monitor error must NOT count toward connectivity alert
        evt_internal = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "icmp", None,
            False, True, "execution_error", "ping missing", 1002, "2026-12-04T00:00:02Z"
        )
        self.assertIsNone(evt_internal)
        self.assertEqual(mgr.get_state("dev1", "icmp", None)["failures"], 2)

        # TCP port 22 independent state succeeds
        evt_tcp_ok = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "tcp", 22,
            True, False, "ok", None, 1002, "2026-12-04T00:00:02Z"
        )
        self.assertIsNone(evt_tcp_ok)

        # 3rd connectivity failure -> triggers alert
        evt_alert = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "icmp", None,
            False, False, "no_response", "timeout", 1003, "2026-12-04T00:00:03Z"
        )
        self.assertIsNotNone(evt_alert)
        self.assertEqual(evt_alert["event_type"], "alert")

        # 4th failure -> no duplicate alert
        evt_dup = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "icmp", None,
            False, False, "no_response", "timeout", 1004, "2026-12-04T00:00:04Z"
        )
        self.assertIsNone(evt_dup)

        # TCP port 22 still independent; 3 failures trigger TCP alert separately
        for i in range(2):
            self.assertIsNone(
                mgr.record_result(
                    "dev1", "Router", "192.0.2.1", "tcp", 22,
                    False, False, "refused", "refused", 1005 + i, "2026-12-04T00:00:05Z"
                )
            )
        evt_tcp_alert = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "tcp", 22,
            False, False, "refused", "refused", 1007, "2026-12-04T00:00:07Z"
        )
        self.assertEqual(evt_tcp_alert["event_type"], "alert")
        self.assertEqual(evt_tcp_alert["port"], 22)

        # Recovery on ICMP -> emits recovery once, next ok emits nothing
        evt_rec = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "icmp", None,
            True, False, "ok", None, 1008, "2026-12-04T00:00:08Z"
        )
        self.assertEqual(evt_rec["event_type"], "recovery")
        evt_ok_again = mgr.record_result(
            "dev1", "Router", "192.0.2.1", "icmp", None,
            True, False, "ok", None, 1009, "2026-12-04T00:00:09Z"
        )
        self.assertIsNone(evt_ok_again)

    def test_sqlite_persistence_retention_and_events_query(self):
        db = StorageDB(
            db_path=self.db_path,
            retention_days=30,
            max_bytes=10485760,
            min_free_bytes=1024,
            statvfs_fn=lambda p: _FakeStatVfs(4096, 100000),
        )
        try:
            db.sync_devices(
                [
                    {
                        "id": "gw",
                        "name": "Gateway",
                        "ip": "192.0.2.1",
                        "enabled": True,
                        "icmp_enabled": True,
                        "tcp_ports": [22],
                    }
                ],
                now_epoch=1000.0,
            )

            old_ts = 1000.0
            new_ts = old_ts + (31 * 86400.0)

            old_check = [
                {
                    "device_id": "gw",
                    "ip": "192.0.2.1",
                    "timestamp_epoch": old_ts,
                    "icmp": {
                        "reachable": False,
                        "status": "no_response",
                        "tx_packets": 2,
                        "rx_packets": 0,
                        "loss_pct": 100.0,
                        "rtt_min_ms": None,
                        "rtt_avg_ms": None,
                        "rtt_max_ms": None,
                        "error": "No reply",
                    },
                    "tcp": [
                        {
                            "port": 22,
                            "available": True,
                            "status": "ok",
                            "latency_ms": 2.5,
                            "error": None,
                        }
                    ],
                }
            ]
            old_event = [
                {
                    "timestamp_epoch": old_ts,
                    "timestamp_utc": "2026-11-01T00:00:00Z",
                    "device_id": "gw",
                    "device_name": "Gateway",
                    "ip": "192.0.2.1",
                    "check_type": "icmp",
                    "port": None,
                    "event_type": "alert",
                    "state": "alert",
                    "message": "Old alert",
                }
            ]
            new_event = [
                {
                    "timestamp_epoch": new_ts,
                    "timestamp_utc": "2026-12-04T00:00:00Z",
                    "device_id": "gw",
                    "device_name": "Gateway",
                    "ip": "192.0.2.1",
                    "check_type": "icmp",
                    "port": None,
                    "event_type": "recovery",
                    "state": "ok",
                    "message": "Recent recovery",
                }
            ]

            self.assertTrue(
                db.persist_cycle(
                    _make_snapshot(old_ts, 1), active_checks=old_check, events=old_event
                )
            )
            self.assertTrue(
                db.persist_cycle(
                    _make_snapshot(new_ts, 2), active_checks=[], events=new_event
                )
            )

            counts_before = db.get_table_counts()
            self.assertEqual(counts_before["devices"], 1)
            self.assertEqual(counts_before["system_metrics"], 2)
            self.assertEqual(counts_before["interface_metrics"], 2)
            self.assertEqual(counts_before["icmp_results"], 1)
            self.assertEqual(counts_before["tcp_results"], 1)
            self.assertEqual(counts_before["events"], 2)

            deleted = db.prune_expired(now_epoch=new_ts)
            self.assertGreater(deleted, 0)
            counts_after = db.get_table_counts()
            self.assertEqual(counts_after["system_metrics"], 1)
            self.assertEqual(counts_after["events"], 1)

            recent = db.get_recent_events(limit=10)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0]["message"], "Recent recovery")
        finally:
            db.close()

    def test_low_free_space_skips_write_and_size_limit_trims(self):
        # Low disk space test
        db_low = StorageDB(
            db_path=self.db_path,
            min_free_bytes=1024 * 1024,
            statvfs_fn=lambda p: _FakeStatVfs(4096, 10),  # 40960 bytes < 1 MiB
        )
        try:
            self.assertFalse(db_low.persist_cycle(_make_snapshot(1000.0)))
            self.assertEqual(db_low.get_table_counts()["system_metrics"], 0)
        finally:
            db_low.close()

        # Size limit enforcement test (small quota to trigger trimming)
        db_cap = StorageDB(
            db_path=os.path.join(self.tmp_dir, "cap.db"),
            max_bytes=1,
            min_free_bytes=0,
            statvfs_fn=lambda p: _FakeStatVfs(4096, 100000),
        )
        try:
            for i in range(5):
                db_cap.persist_cycle(_make_snapshot(2000.0 + i, i + 1))
            # max_bytes=1 forces trimming all telemetry rows after persist_cycle
            counts = db_cap.get_table_counts()
            self.assertEqual(counts["system_metrics"], 0)
        finally:
            db_cap.close()

    def test_cli_events_command(self):
        db = StorageDB(db_path=self.db_path, statvfs_fn=lambda p: _FakeStatVfs(4096, 100000))
        try:
            db.persist_cycle(
                _make_snapshot(3000.0, 1),
                events=[
                    {
                        "timestamp_epoch": 3000.0,
                        "timestamp_utc": "2026-12-04T00:50:00Z",
                        "device_id": "gw",
                        "device_name": "Gateway",
                        "ip": "192.0.2.1",
                        "check_type": "icmp",
                        "port": None,
                        "event_type": "alert",
                        "state": "alert",
                        "message": "Gateway unreachable",
                    }
                ],
            )
        finally:
            db.close()

        code = main.main(["--db-path", self.db_path, "--events", "5", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(main.main(["--events", "0"]), 1)
        self.assertEqual(main.main(["--events", "5"]), 1)

    def test_sqlite_quota_includes_events_and_journal(self):
        quota = 1024 * 1024
        db = StorageDB(db_path=self.db_path, max_bytes=quota, min_free_bytes=0)
        try:
            event = {
                "timestamp_epoch": 1000.0,
                "timestamp_utc": "2026-12-04T00:00:00Z",
                "device_id": "gw",
                "check_type": "icmp",
                "event_type": "alert",
                "state": "alert",
                "message": "X" * 4096,
            }
            for idx in range(160):
                event["timestamp_epoch"] += 1
                self.assertTrue(db.persist_active([], [event]))
                self.assertLessEqual(db._db_and_journal_bytes(), quota)
            counts = db.get_table_counts()
            self.assertEqual(counts["system_metrics"], 0)
            self.assertGreater(counts["events"], 0)
            self.assertLess(counts["events"], 160)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
