# -*- coding: utf-8 -*-
"""Probe orchestrator for MNP v0.1 local monitoring."""

from __future__ import division, print_function

import logging
import socket
import time

from mnp import __version__
from mnp.collectors.cpu import CpuCollector
from mnp.collectors.memory import MemoryCollector
from mnp.collectors.network import NetworkCollector
from mnp.collectors.storage import StorageCollector
from mnp.collectors.uptime import UptimeCollector

logger = logging.getLogger("mnp.probe")


def _safe_collect(name, collector):
    try:
        return collector.collect()
    except Exception as exc:
        logger.exception("Unexpected error in '%s' collector: %s", name, exc)
        return {"available": False, "error": str(exc)}


class LocalProbe(object):
    """Coordinates periodic collection of local system and network metrics."""

    def __init__(
        self,
        config,
        cpu_collector=None,
        memory_collector=None,
        storage_collector=None,
        uptime_collector=None,
        network_collector=None,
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

    def collect_once(self):
        """Collect a single snapshot across all local collectors."""
        self._sample_index += 1
        now = float(self.time_fn())
        utc_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        try:
            hostname = socket.gethostname()
        except Exception:
            hostname = "unknown"

        return {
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
        }
