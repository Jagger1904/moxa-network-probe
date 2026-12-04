# -*- coding: utf-8 -*-
"""Uptime and load average collector reading /proc/uptime and /proc/loadavg."""

from __future__ import division, print_function

import logging

logger = logging.getLogger("mnp.collectors.uptime")


def parse_proc_uptime(content):
    """Parse uptime and idle seconds from /proc/uptime content."""
    parts = content.strip().split()
    if len(parts) < 2:
        raise ValueError("Malformed /proc/uptime content")
    uptime_seconds = float(parts[0])
    idle_seconds = float(parts[1])
    if uptime_seconds < 0 or idle_seconds < 0:
        raise ValueError("Negative value in /proc/uptime")
    return uptime_seconds, idle_seconds


def parse_proc_loadavg(content):
    """Parse 1, 5, and 15 minute load averages from /proc/loadavg content."""
    parts = content.strip().split()
    if len(parts) < 3:
        raise ValueError("Malformed /proc/loadavg content")
    load_1m = float(parts[0])
    load_5m = float(parts[1])
    load_15m = float(parts[2])
    return load_1m, load_5m, load_15m


class UptimeCollector(object):
    """Collects system uptime and load averages."""

    def __init__(self, uptime_path="/proc/uptime", loadavg_path="/proc/loadavg"):
        self.uptime_path = uptime_path
        self.loadavg_path = loadavg_path

    def _read_file(self, path):
        fp = open(path, "r")
        try:
            return fp.read()
        finally:
            fp.close()

    def collect(self):
        """Read /proc/uptime and /proc/loadavg independently."""
        uptime_seconds = None
        idle_seconds = None
        load_1m = None
        load_5m = None
        load_15m = None
        errors = []

        try:
            uptime_seconds, idle_seconds = parse_proc_uptime(
                self._read_file(self.uptime_path)
            )
        except (IOError, OSError, ValueError) as exc:
            logger.warning("Uptime collection failed (%s): %s", self.uptime_path, exc)
            errors.append("uptime: %s" % exc)

        try:
            load_1m, load_5m, load_15m = parse_proc_loadavg(
                self._read_file(self.loadavg_path)
            )
        except (IOError, OSError, ValueError) as exc:
            logger.warning("Loadavg collection failed (%s): %s", self.loadavg_path, exc)
            errors.append("loadavg: %s" % exc)

        available = uptime_seconds is not None or load_1m is not None
        return {
            "available": available,
            "uptime_seconds": uptime_seconds,
            "idle_seconds": idle_seconds,
            "load_1m": load_1m,
            "load_5m": load_5m,
            "load_15m": load_15m,
            "error": "; ".join(errors) if errors else None,
        }
