# -*- coding: utf-8 -*-
"""Filesystem storage collector using os.statvfs()."""

from __future__ import division, print_function

import logging
import os

from mnp.config import filesystem_path

logger = logging.getLogger("mnp.collectors.storage")


class StorageCollector(object):
    """Collects filesystem capacity and usage via os.statvfs()."""

    def __init__(self, paths=None, statvfs_fn=None):
        self.paths = list(paths) if paths else ["/"]
        self.statvfs_fn = statvfs_fn if statvfs_fn is not None else getattr(os, "statvfs", None)

    def collect(self):
        """Query each configured path and return per-path storage metrics."""
        if self.statvfs_fn is None:
            msg = "os.statvfs is not available on this platform"
            logger.warning("Storage collection unavailable: %s", msg)
            return {
                "available": False,
                "paths": [
                    {
                        "path": path,
                        "available": False,
                        "total_bytes": None,
                        "free_bytes": None,
                        "avail_bytes": None,
                        "used_bytes": None,
                        "used_pct": None,
                        "error": msg,
                    }
                    for path in self.paths
                ],
                "error": msg,
            }

        results = []
        any_available = False
        for path in self.paths:
            try:
                st = self.statvfs_fn(filesystem_path(path))
                block_size = st.f_frsize if getattr(st, "f_frsize", 0) > 0 else st.f_bsize
                total_bytes = st.f_blocks * block_size
                free_bytes = st.f_bfree * block_size
                avail_bytes = st.f_bavail * block_size
                used_bytes = max(0, total_bytes - free_bytes)
                used_pct = (
                    round((used_bytes * 100.0) / total_bytes, 2)
                    if total_bytes > 0
                    else None
                )
                results.append(
                    {
                        "path": path,
                        "available": True,
                        "total_bytes": total_bytes,
                        "free_bytes": free_bytes,
                        "avail_bytes": avail_bytes,
                        "used_bytes": used_bytes,
                        "used_pct": used_pct,
                        "error": None,
                    }
                )
                any_available = True
            except (IOError, OSError, AttributeError, ValueError) as exc:
                logger.warning("Storage collection failed for '%s': %s", path, exc)
                results.append(
                    {
                        "path": path,
                        "available": False,
                        "total_bytes": None,
                        "free_bytes": None,
                        "avail_bytes": None,
                        "used_bytes": None,
                        "used_pct": None,
                        "error": str(exc),
                    }
                )

        return {
            "available": any_available,
            "paths": results,
            "error": None if any_available else "No configured storage paths available",
        }
