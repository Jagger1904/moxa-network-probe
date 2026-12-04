# -*- coding: utf-8 -*-
"""Memory usage collector reading /proc/meminfo."""

from __future__ import division, print_function

import logging

logger = logging.getLogger("mnp.collectors.memory")


def parse_proc_meminfo(content):
    """Parse /proc/meminfo content into byte-level memory metrics."""
    values_kb = {}
    for line in content.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        tokens = rest.strip().split()
        if not tokens:
            continue
        try:
            values_kb[key.strip()] = int(tokens[0])
        except ValueError:
            continue

    if "MemTotal" not in values_kb or "MemFree" not in values_kb:
        raise ValueError("Missing MemTotal or MemFree in /proc/meminfo")

    total_bytes = values_kb["MemTotal"] * 1024
    free_bytes = values_kb["MemFree"] * 1024
    buffers_bytes = values_kb.get("Buffers", 0) * 1024
    cached_bytes = values_kb.get("Cached", 0) * 1024

    if "MemAvailable" in values_kb:
        available_bytes = values_kb["MemAvailable"] * 1024
        available_source = "MemAvailable"
    else:
        # Linux 3.2 does not expose MemAvailable; approximate from free+buffers+cached.
        available_bytes = min(total_bytes, free_bytes + buffers_bytes + cached_bytes)
        available_source = "estimated"

    if available_bytes < 0:
        available_bytes = 0
    if available_bytes > total_bytes:
        available_bytes = total_bytes

    used_bytes = max(0, total_bytes - available_bytes)
    used_pct = round((used_bytes * 100.0) / total_bytes, 2) if total_bytes > 0 else None

    swap_total_bytes = values_kb.get("SwapTotal", 0) * 1024
    swap_free_bytes = values_kb.get("SwapFree", 0) * 1024
    swap_used_bytes = max(0, swap_total_bytes - swap_free_bytes)

    return {
        "available": True,
        "total_bytes": total_bytes,
        "free_bytes": free_bytes,
        "available_bytes": available_bytes,
        "used_bytes": used_bytes,
        "used_pct": used_pct,
        "buffers_bytes": buffers_bytes,
        "cached_bytes": cached_bytes,
        "swap_total_bytes": swap_total_bytes,
        "swap_free_bytes": swap_free_bytes,
        "swap_used_bytes": swap_used_bytes,
        "available_source": available_source,
        "error": None,
    }


class MemoryCollector(object):
    """Collects RAM and swap statistics from /proc/meminfo."""

    def __init__(self, meminfo_path="/proc/meminfo"):
        self.meminfo_path = meminfo_path

    def collect(self):
        """Read and parse /proc/meminfo."""
        try:
            fp = open(self.meminfo_path, "r")
            try:
                content = fp.read()
            finally:
                fp.close()
            return parse_proc_meminfo(content)
        except (IOError, OSError, ValueError) as exc:
            logger.warning("Memory collection failed (%s): %s", self.meminfo_path, exc)
            return {
                "available": False,
                "total_bytes": None,
                "free_bytes": None,
                "available_bytes": None,
                "used_bytes": None,
                "used_pct": None,
                "buffers_bytes": None,
                "cached_bytes": None,
                "swap_total_bytes": None,
                "swap_free_bytes": None,
                "swap_used_bytes": None,
                "available_source": None,
                "error": str(exc),
            }
