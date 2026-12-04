# -*- coding: utf-8 -*-
"""SQLite 3.7.13 persistence layer with retention and bounded storage."""

from __future__ import division, print_function

import json
import logging
import os
import sqlite3
import threading
import time

from mnp.config import filesystem_path

logger = logging.getLogger("mnp.storage_db")

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS devices (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        ip TEXT NOT NULL,
        enabled INTEGER NOT NULL,
        icmp_enabled INTEGER NOT NULL,
        tcp_ports_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS system_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp_epoch REAL NOT NULL,
        timestamp_utc TEXT NOT NULL,
        hostname TEXT,
        cpu_pct REAL,
        cpu_status TEXT,
        mem_total_bytes INTEGER,
        mem_used_bytes INTEGER,
        mem_avail_bytes INTEGER,
        mem_used_pct REAL,
        swap_used_bytes INTEGER,
        uptime_seconds REAL,
        load_1m REAL,
        load_5m REAL,
        load_15m REAL,
        storage_json TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_system_metrics_ts ON system_metrics(timestamp_epoch)",
    """
    CREATE TABLE IF NOT EXISTS interface_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp_epoch REAL NOT NULL,
        iface TEXT NOT NULL,
        available INTEGER NOT NULL,
        operstate TEXT,
        carrier INTEGER,
        rx_bytes INTEGER,
        tx_bytes INTEGER,
        rx_errors INTEGER,
        tx_errors INTEGER,
        rx_drop INTEGER,
        tx_drop INTEGER,
        rx_bytes_per_sec REAL,
        tx_bytes_per_sec REAL,
        rate_status TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_interface_metrics_ts ON interface_metrics(timestamp_epoch)",
    "CREATE INDEX IF NOT EXISTS idx_interface_metrics_iface_ts ON interface_metrics(iface, timestamp_epoch)",
    """
    CREATE TABLE IF NOT EXISTS icmp_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp_epoch REAL NOT NULL,
        device_id TEXT NOT NULL,
        ip TEXT NOT NULL,
        reachable INTEGER NOT NULL,
        status TEXT NOT NULL,
        tx_packets INTEGER,
        rx_packets INTEGER,
        loss_pct REAL,
        rtt_min_ms REAL,
        rtt_avg_ms REAL,
        rtt_max_ms REAL,
        error TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_icmp_results_ts ON icmp_results(timestamp_epoch)",
    "CREATE INDEX IF NOT EXISTS idx_icmp_results_dev_ts ON icmp_results(device_id, timestamp_epoch)",
    """
    CREATE TABLE IF NOT EXISTS tcp_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp_epoch REAL NOT NULL,
        device_id TEXT NOT NULL,
        ip TEXT NOT NULL,
        port INTEGER NOT NULL,
        available INTEGER NOT NULL,
        status TEXT NOT NULL,
        latency_ms REAL,
        error TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tcp_results_ts ON tcp_results(timestamp_epoch)",
    "CREATE INDEX IF NOT EXISTS idx_tcp_results_dev_ts ON tcp_results(device_id, timestamp_epoch)",
    """
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp_epoch REAL NOT NULL,
        timestamp_utc TEXT NOT NULL,
        device_id TEXT NOT NULL,
        device_name TEXT,
        ip TEXT,
        check_type TEXT NOT NULL,
        port INTEGER,
        event_type TEXT NOT NULL,
        state TEXT NOT NULL,
        message TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_events_ts ON events(timestamp_epoch)",
    "CREATE INDEX IF NOT EXISTS idx_events_dev_ts ON events(device_id, timestamp_epoch)",
)

TELEMETRY_TABLES = (
    "system_metrics",
    "interface_metrics",
    "icmp_results",
    "tcp_results",
)

RETENTION_TABLES = TELEMETRY_TABLES + ("events",)


class StorageDB(object):
    """Single-writer SQLite persistence compatible with SQLite 3.7.13."""

    def __init__(
        self,
        db_path,
        retention_days=30,
        max_bytes=536870912,
        min_free_bytes=20971520,
        journal_limit_bytes=1048576,
        maintenance_every=60,
        statvfs_fn=None,
    ):
        self.db_path = db_path
        self.retention_days = int(retention_days)
        self.max_bytes = int(max_bytes)
        self.min_free_bytes = int(min_free_bytes)
        self.journal_limit_bytes = int(journal_limit_bytes)
        self.maintenance_every = max(1, int(maintenance_every))
        self.statvfs_fn = (
            statvfs_fn if statvfs_fn is not None else getattr(os, "statvfs", None)
        )

        self._lock = threading.Lock()
        self._conn = None
        self._write_count = 0
        self._init_db()

    def _init_db(self):
        fs_path = filesystem_path(self.db_path)
        parent = os.path.dirname(os.path.abspath(fs_path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)

        conn = sqlite3.connect(fs_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        # Configure incremental auto_vacuum before creating tables on a new DB.
        conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
        conn.execute("PRAGMA journal_mode = TRUNCATE")
        conn.execute("PRAGMA journal_size_limit = %d" % self.journal_limit_bytes)
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")

        with conn:
            for stmt in SCHEMA_STATEMENTS:
                conn.execute(stmt)
        self._conn = conn

    def close(self):
        """Close the SQLite connection cleanly."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None

    def _db_and_journal_bytes(self):
        total = 0
        fs_path = filesystem_path(self.db_path)
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = fs_path + suffix
            try:
                if os.path.exists(candidate):
                    total += os.path.getsize(candidate)
            except OSError:
                pass
        return total

    def _free_disk_bytes(self):
        if self.statvfs_fn is None:
            return None
        fs_path = filesystem_path(self.db_path)
        target_dir = os.path.dirname(os.path.abspath(fs_path)) or "."
        try:
            st = self.statvfs_fn(target_dir)
            block_size = st.f_frsize if getattr(st, "f_frsize", 0) > 0 else st.f_bsize
            return int(st.f_bavail * block_size)
        except (IOError, OSError, AttributeError, ValueError):
            return None

    def sync_devices(self, devices, now_epoch=None):
        """Store current configured device inventory."""
        ts = float(now_epoch if now_epoch is not None else time.time())
        rows = [
            (
                dev["id"],
                dev["name"],
                dev["ip"],
                1 if dev.get("enabled", True) else 0,
                1 if dev.get("icmp_enabled", True) else 0,
                json.dumps(dev.get("tcp_ports", [])),
                ts,
            )
            for dev in (devices or [])
        ]
        with self._lock:
            if self._conn is None:
                return
            with self._conn:
                self._conn.execute("DELETE FROM devices")
                if rows:
                    self._conn.executemany(
                        "INSERT INTO devices "
                        "(id, name, ip, enabled, icmp_enabled, tcp_ports_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        rows,
                    )

    def _delete_oldest_batch(self, batch_size=200):
        deleted_any = False
        with self._conn:
            for table in TELEMETRY_TABLES:
                cur = self._conn.execute(
                    "DELETE FROM %s WHERE id IN ("
                    "SELECT id FROM %s ORDER BY timestamp_epoch ASC, id ASC LIMIT ?"
                    ")" % (table, table),
                    (int(batch_size),),
                )
                if cur.rowcount and cur.rowcount > 0:
                    deleted_any = True
        if deleted_any:
            self._conn.execute("PRAGMA incremental_vacuum(200)")
        return deleted_any

    def prune_expired(self, now_epoch=None):
        """Delete records older than retention_days."""
        now = float(now_epoch if now_epoch is not None else time.time())
        cutoff = now - (self.retention_days * 86400.0)
        total_deleted = 0
        with self._lock:
            if self._conn is None:
                return 0
            with self._conn:
                for table in RETENTION_TABLES:
                    cur = self._conn.execute(
                        "DELETE FROM %s WHERE timestamp_epoch < ?" % table,
                        (cutoff,),
                    )
                    if cur.rowcount and cur.rowcount > 0:
                        total_deleted += cur.rowcount
            if total_deleted > 0:
                self._conn.execute("PRAGMA incremental_vacuum(200)")
        return total_deleted

    def enforce_storage_limits(self, batch_size=200):
        """Trim oldest telemetry rows while DB + journal exceeds max_bytes."""
        trimmed = 0
        with self._lock:
            if self._conn is None:
                return 0
            while self._db_and_journal_bytes() > self.max_bytes:
                if not self._delete_oldest_batch(batch_size=batch_size):
                    break
                trimmed += 1
        return trimmed

    def persist_cycle(self, snapshot, active_checks=None, events=None):
        """Persist local snapshot, active results, and events in one short transaction."""
        free_bytes = self._free_disk_bytes()
        if free_bytes is not None and free_bytes < self.min_free_bytes:
            logger.warning(
                "Low disk space (%d bytes free < %d bytes min); skipping DB write",
                free_bytes,
                self.min_free_bytes,
            )
            return False

        ts_epoch = float(snapshot.get("timestamp_epoch", time.time()))
        ts_utc = snapshot.get("timestamp", "")
        hostname = snapshot.get("hostname", "")
        cpu = snapshot.get("cpu", {})
        mem = snapshot.get("memory", {})
        up = snapshot.get("uptime", {})
        storage = snapshot.get("storage", {})
        net = snapshot.get("network", {})

        iface_rows = []
        for iface in net.get("interfaces", []):
            carrier = iface.get("carrier")
            carrier_val = 1 if carrier is True else (0 if carrier is False else None)
            iface_rows.append(
                (
                    ts_epoch,
                    iface.get("name", ""),
                    1 if iface.get("available") else 0,
                    iface.get("operstate"),
                    carrier_val,
                    iface.get("rx_bytes"),
                    iface.get("tx_bytes"),
                    iface.get("rx_errors"),
                    iface.get("tx_errors"),
                    iface.get("rx_drop"),
                    iface.get("tx_drop"),
                    iface.get("rx_bytes_per_sec"),
                    iface.get("tx_bytes_per_sec"),
                    iface.get("rate_status"),
                )
            )

        icmp_rows = []
        tcp_rows = []
        for check in (active_checks or []):
            check_ts = float(check.get("timestamp_epoch", ts_epoch))
            dev_id = check["device_id"]
            ip = check["ip"]
            icmp = check.get("icmp")
            if icmp is not None:
                icmp_rows.append(
                    (
                        check_ts,
                        dev_id,
                        ip,
                        1 if icmp.get("reachable") else 0,
                        icmp.get("status", "unknown"),
                        icmp.get("tx_packets"),
                        icmp.get("rx_packets"),
                        icmp.get("loss_pct"),
                        icmp.get("rtt_min_ms"),
                        icmp.get("rtt_avg_ms"),
                        icmp.get("rtt_max_ms"),
                        icmp.get("error"),
                    )
                )
            for tcp in check.get("tcp", []):
                tcp_rows.append(
                    (
                        check_ts,
                        dev_id,
                        ip,
                        int(tcp["port"]),
                        1 if tcp.get("available") else 0,
                        tcp.get("status", "unknown"),
                        tcp.get("latency_ms"),
                        tcp.get("error"),
                    )
                )

        event_rows = [
            (
                float(evt["timestamp_epoch"]),
                evt["timestamp_utc"],
                evt["device_id"],
                evt.get("device_name"),
                evt.get("ip"),
                evt["check_type"],
                evt.get("port"),
                evt["event_type"],
                evt["state"],
                evt["message"],
            )
            for evt in (events or [])
        ]

        with self._lock:
            if self._conn is None:
                return False
            with self._conn:
                self._conn.execute(
                    "INSERT INTO system_metrics ("
                    "timestamp_epoch, timestamp_utc, hostname, cpu_pct, cpu_status, "
                    "mem_total_bytes, mem_used_bytes, mem_avail_bytes, mem_used_pct, "
                    "swap_used_bytes, uptime_seconds, load_1m, load_5m, load_15m, storage_json"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ts_epoch,
                        ts_utc,
                        hostname,
                        cpu.get("usage_pct"),
                        cpu.get("status"),
                        mem.get("total_bytes"),
                        mem.get("used_bytes"),
                        mem.get("available_bytes"),
                        mem.get("used_pct"),
                        mem.get("swap_used_bytes"),
                        up.get("uptime_seconds"),
                        up.get("load_1m"),
                        up.get("load_5m"),
                        up.get("load_15m"),
                        json.dumps(storage.get("paths", [])),
                    ),
                )
                if iface_rows:
                    self._conn.executemany(
                        "INSERT INTO interface_metrics ("
                        "timestamp_epoch, iface, available, operstate, carrier, "
                        "rx_bytes, tx_bytes, rx_errors, tx_errors, rx_drop, tx_drop, "
                        "rx_bytes_per_sec, tx_bytes_per_sec, rate_status"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        iface_rows,
                    )
                if icmp_rows:
                    self._conn.executemany(
                        "INSERT INTO icmp_results ("
                        "timestamp_epoch, device_id, ip, reachable, status, "
                        "tx_packets, rx_packets, loss_pct, rtt_min_ms, rtt_avg_ms, "
                        "rtt_max_ms, error"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        icmp_rows,
                    )
                if tcp_rows:
                    self._conn.executemany(
                        "INSERT INTO tcp_results ("
                        "timestamp_epoch, device_id, ip, port, available, status, "
                        "latency_ms, error"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        tcp_rows,
                    )
                if event_rows:
                    self._conn.executemany(
                        "INSERT INTO events ("
                        "timestamp_epoch, timestamp_utc, device_id, device_name, ip, "
                        "check_type, port, event_type, state, message"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        event_rows,
                    )

        self._write_count += 1
        if self._write_count % self.maintenance_every == 0:
            self.prune_expired(now_epoch=ts_epoch)
            self.enforce_storage_limits()
        elif self._db_and_journal_bytes() > self.max_bytes:
            self.enforce_storage_limits()

        return True

    def get_recent_events(self, limit=20):
        """Return the most recent alert/recovery events ordered newest first."""
        safe_limit = max(1, min(1000, int(limit)))
        with self._lock:
            if self._conn is None:
                return []
            rows = self._conn.execute(
                "SELECT timestamp_utc, timestamp_epoch, device_id, device_name, ip, "
                "check_type, port, event_type, state, message "
                "FROM events ORDER BY timestamp_epoch DESC, id DESC LIMIT ?",
                (safe_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_table_counts(self):
        """Return row counts per table for diagnostics and tests."""
        counts = {}
        with self._lock:
            if self._conn is None:
                return counts
            for table in ("devices",) + RETENTION_TABLES:
                row = self._conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()
                counts[table] = int(row[0])
        return counts
