# -*- coding: utf-8 -*-
"""Probe orchestrator for MNP local and active monitoring."""

from __future__ import division, print_function

import logging
import socket
import time

from mnp import __version__
from mnp.alerts import AlertManager
from mnp.collectors.cpu import CpuCollector
from mnp.collectors.icmp import IcmpCollector
from mnp.collectors.memory import MemoryCollector
from mnp.collectors.network import NetworkCollector
from mnp.collectors.storage import StorageCollector
from mnp.collectors.tcp import TcpCollector
from mnp.collectors.uptime import UptimeCollector
from mnp.scheduler import ActiveCheckScheduler
from mnp.storage_db import StorageDB

logger = logging.getLogger("mnp.probe")


def _safe_collect(name, collector):
    try:
        return collector.collect()
    except Exception as exc:
        logger.exception("Unexpected error in '%s' collector: %s", name, exc)
        return {"available": False, "error": str(exc)}


class LocalProbe(object):
    """Coordinates periodic local collection, active checks, and persistence."""

    def __init__(
        self,
        config,
        cpu_collector=None,
        memory_collector=None,
        storage_collector=None,
        uptime_collector=None,
        network_collector=None,
        scheduler=None,
        storage_db=None,
        time_fn=None,
    ):
        self.config = config
        self.time_fn = time_fn if time_fn is not None else time.time
        self._sample_index = 0

        self.cpu = cpu_collector or CpuCollector()
        self.memory = memory_collector or MemoryCollector()
        self.storage = storage_collector or StorageCollector(
            paths=config.get("storage_paths")
        )
        self.uptime = uptime_collector or UptimeCollector()
        self.network = network_collector or NetworkCollector(
            interfaces=config.get("interfaces"),
        )

        self.scheduler = scheduler
        if self.scheduler is None and any(
            dev.get("enabled", True) for dev in config.get("devices", [])
        ):
            icmp = IcmpCollector(
                count=config.get("icmp_count", 2),
                timeout_sec=config.get("icmp_timeout_sec", 2.0),
            )
            tcp = TcpCollector(timeout_sec=config.get("tcp_timeout_sec", 2.0))
            alerts = AlertManager(
                failure_threshold=config.get("alert_failure_threshold", 3)
            )
            self.scheduler = ActiveCheckScheduler(
                devices=config.get("devices", []),
                icmp_collector=icmp,
                tcp_collector=tcp,
                max_workers=config.get("max_workers", 4),
                active_interval_sec=config.get("active_interval_sec", 30.0),
                alert_manager=alerts,
                wall_time_fn=self.time_fn,
            )

        self.storage_db = storage_db
        if self.storage_db is None and config.get("db_path"):
            try:
                self.storage_db = StorageDB(
                    db_path=config["db_path"],
                    retention_days=config.get("retention_days", 30),
                    max_bytes=config.get("db_max_bytes", 536870912),
                    min_free_bytes=config.get("db_min_free_bytes", 20971520),
                    journal_limit_bytes=config.get("db_journal_limit_bytes", 1048576),
                )
            except Exception as exc:
                logger.error("Failed to initialize SQLite storage: %s", exc)
                self.storage_db = None

    def start(self):
        """Start background active check scheduler and sync devices to DB."""
        if self.storage_db is not None:
            try:
                self.storage_db.sync_devices(
                    self.config.get("devices", []),
                    now_epoch=float(self.time_fn()),
                )
            except Exception as exc:
                logger.warning("Failed to sync devices to SQLite: %s", exc)
        if self.scheduler is not None:
            self.scheduler.start()

    def stop(self):
        """Stop active check scheduler and close SQLite storage cleanly."""
        if self.scheduler is not None:
            self.scheduler.stop()
        if self.storage_db is not None:
            self.storage_db.close()

    def collect_once(self):
        """Collect local snapshot, drain non-blocking active checks, and persist."""
        self._sample_index += 1
        now = float(self.time_fn())
        utc_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        try:
            hostname = socket.gethostname()
        except Exception:
            hostname = "unknown"

        completed_checks = []
        events = []
        latest_devices = []

        if self.scheduler is not None:
            self.scheduler.maybe_schedule()
            active = self.scheduler.drain_completed()
            completed_checks = active["checks"]
            events = active["events"]
            latest_devices = active["latest"]

        snapshot = {
            "version": __version__,
            "sample_index": self._sample_index,
            "timestamp": utc_iso,
            "timestamp_epoch": round(now, 3),
            "hostname": hostname,
            "cpu": _safe_collect("cpu", self.cpu),
            "memory": _safe_collect("memory", self.memory),
            "storage": _safe_collect("storage", self.storage),
            "uptime": _safe_collect("uptime", self.uptime),
            "network": _safe_collect("network", self.network),
            "devices": latest_devices,
            "events": events,
        }

        if self.storage_db is not None:
            try:
                self.storage_db.persist_cycle(
                    snapshot,
                    active_checks=completed_checks,
                    events=events,
                )
            except Exception as exc:
                logger.error("Failed to persist cycle to SQLite: %s", exc)

        return snapshot
