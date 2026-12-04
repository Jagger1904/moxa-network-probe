# -*- coding: utf-8 -*-
"""CPU usage collector reading /proc/stat."""

from __future__ import division, print_function

import logging

logger = logging.getLogger("mnp.collectors.cpu")


def parse_proc_stat(content):
    """Parse aggregate CPU total and idle jiffies from /proc/stat content."""
    for line in content.splitlines():
        parts = line.split()
        if parts and parts[0] == "cpu":
            raw_fields = parts[1:]
            if len(raw_fields) < 4:
                raise ValueError("Malformed 'cpu' line in /proc/stat")
            # Linux /proc/stat fields: user, nice, system, idle, iowait, irq,
            # softirq, steal (guest/guest_nice are already included in user/nice).
            fields = [int(value) for value in raw_fields[:8]]
            if any(value < 0 for value in fields):
                raise ValueError("Negative CPU counter in /proc/stat")
            idle = fields[3]
            iowait = fields[4] if len(fields) > 4 else 0
            idle_all = idle + iowait
            total = sum(fields)
            return total, idle_all
    raise ValueError("Missing aggregate 'cpu' line in /proc/stat")


class CpuCollector(object):
    """Collects CPU utilization percentage using deltas between samples."""

    def __init__(self, stat_path="/proc/stat"):
        self.stat_path = stat_path
        self._prev_sample = None

    def collect(self):
        """Read /proc/stat and compute CPU usage since the previous sample."""
        try:
            fp = open(self.stat_path, "r")
            try:
                content = fp.read()
            finally:
                fp.close()
            total, idle_all = parse_proc_stat(content)
        except (IOError, OSError, ValueError) as exc:
            logger.warning("CPU collection failed (%s): %s", self.stat_path, exc)
            return {
                "available": False,
                "usage_pct": None,
                "status": "unavailable",
                "error": str(exc),
            }

        if self._prev_sample is None:
            self._prev_sample = (total, idle_all)
            return {
                "available": True,
                "usage_pct": None,
                "status": "initial_sample",
                "error": None,
            }

        prev_total, prev_idle = self._prev_sample
        self._prev_sample = (total, idle_all)

        if total < prev_total or idle_all < prev_idle:
            logger.warning("CPU counter reset detected")
            return {
                "available": True,
                "usage_pct": None,
                "status": "counter_reset",
                "error": None,
            }

        total_delta = total - prev_total
        idle_delta = idle_all - prev_idle
        if total_delta <= 0 or idle_delta > total_delta:
            return {
                "available": True,
                "usage_pct": None,
                "status": "invalid_delta",
                "error": None,
            }

        busy_delta = total_delta - idle_delta
        usage_pct = round((busy_delta * 100.0) / total_delta, 2)
        return {
            "available": True,
            "usage_pct": usage_pct,
            "status": "ok",
            "error": None,
        }
