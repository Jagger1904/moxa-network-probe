# -*- coding: utf-8 -*-
"""Ethernet interface statistics and RX/TX rate collector."""

from __future__ import division, print_function

import logging
import math
import os
import time

from mnp.collectors.uptime import parse_proc_uptime

logger = logging.getLogger("mnp.collectors.network")


def _monotonic_time():
    if hasattr(time, "monotonic"):
        return time.monotonic()
    with open("/proc/uptime", "r") as uptime_file:
        uptime, _ = parse_proc_uptime(uptime_file.readline())
    return uptime


def parse_proc_net_dev(content):
    """Parse /proc/net/dev into a mapping of interface name to counter dicts."""
    lines = content.splitlines()
    if len(lines) < 2:
        raise ValueError("Malformed /proc/net/dev header")

    interfaces = {}
    for line in lines[2:]:
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        iface, rest = stripped.split(":", 1)
        iface = iface.strip()
        fields = rest.split()
        if len(fields) < 16:
            raise ValueError("Malformed /proc/net/dev line for '%s'" % iface)
        nums = [int(val) for val in fields[:16]]
        interfaces[iface] = {
            "rx_bytes": nums[0],
            "rx_packets": nums[1],
            "rx_errors": nums[2],
            "rx_drop": nums[3],
            "tx_bytes": nums[8],
            "tx_packets": nums[9],
            "tx_errors": nums[10],
            "tx_drop": nums[11],
        }
    return interfaces


def _is_safe_iface_name(iface):
    if not iface or "/" in iface or "\\" in iface or ".." in iface:
        return False
    return True


def read_sys_link_state(iface, sys_net_dir="/sys/class/net"):
    """Read operstate and carrier from /sys/class/net/<iface> when available."""
    operstate = None
    carrier = None
    if not sys_net_dir or not _is_safe_iface_name(iface):
        return operstate, carrier

    iface_dir = os.path.join(sys_net_dir, iface)
    operstate_path = os.path.join(iface_dir, "operstate")
    carrier_path = os.path.join(iface_dir, "carrier")

    try:
        fp = open(operstate_path, "r")
        try:
            raw_state = fp.read().strip()
            if raw_state:
                operstate = raw_state
        finally:
            fp.close()
    except (IOError, OSError):
        pass

    try:
        fp = open(carrier_path, "r")
        try:
            raw_carrier = fp.read().strip()
            if raw_carrier == "1":
                carrier = True
            elif raw_carrier == "0":
                carrier = False
        finally:
            fp.close()
    except (IOError, OSError):
        # On Linux 3.2, reading carrier on a down interface may raise EINVAL.
        pass

    return operstate, carrier


class NetworkCollector(object):
    """Collects /proc/net/dev stats, /sys link state, and RX/TX rates."""

    def __init__(
        self,
        interfaces=None,
        net_dev_path="/proc/net/dev",
        sys_net_dir="/sys/class/net",
        time_fn=None,
    ):
        self.interfaces = list(interfaces) if interfaces else []
        self.net_dev_path = net_dev_path
        self.sys_net_dir = sys_net_dir
        self.time_fn = time_fn if time_fn is not None else _monotonic_time
        self._prev_samples = {}

    def _compute_rates(self, iface, timestamp, rx_bytes, tx_bytes):
        if timestamp is None:
            return {
                "rx_bytes_per_sec": None,
                "tx_bytes_per_sec": None,
                "rx_bps": None,
                "tx_bps": None,
                "rate_status": "clock_unavailable",
            }
        prev = self._prev_samples.get(iface)
        self._prev_samples[iface] = (timestamp, rx_bytes, tx_bytes)

        if prev is None:
            return {
                "rx_bytes_per_sec": None,
                "tx_bytes_per_sec": None,
                "rx_bps": None,
                "tx_bps": None,
                "rate_status": "initial_sample",
            }

        prev_ts, prev_rx, prev_tx = prev
        dt = timestamp - prev_ts
        if dt <= 0:
            logger.warning(
                "Invalid sampling interval dt=%s for interface '%s'", dt, iface
            )
            return {
                "rx_bytes_per_sec": None,
                "tx_bytes_per_sec": None,
                "rx_bps": None,
                "tx_bps": None,
                "rate_status": "invalid_interval",
            }

        rx_reset = rx_bytes < prev_rx
        tx_reset = tx_bytes < prev_tx
        if rx_reset or tx_reset:
            logger.warning("Counter reset/decrease detected on '%s'", iface)

        if rx_reset:
            rx_Bps = None
            rx_bps = None
        else:
            rx_delta = rx_bytes - prev_rx
            rx_Bps = round(rx_delta / dt, 2)
            rx_bps = round((rx_delta * 8.0) / dt, 2)

        if tx_reset:
            tx_Bps = None
            tx_bps = None
        else:
            tx_delta = tx_bytes - prev_tx
            tx_Bps = round(tx_delta / dt, 2)
            tx_bps = round((tx_delta * 8.0) / dt, 2)

        status = "counter_reset" if (rx_reset or tx_reset) else "ok"
        return {
            "rx_bytes_per_sec": rx_Bps,
            "tx_bytes_per_sec": tx_Bps,
            "rx_bps": rx_bps,
            "tx_bps": tx_bps,
            "rate_status": status,
        }

    def collect(self):
        """Read interface statistics and compute RX/TX rates."""
        try:
            fp = open(self.net_dev_path, "r")
            try:
                content = fp.read()
            finally:
                fp.close()
            parsed = parse_proc_net_dev(content)
        except (IOError, OSError, ValueError) as exc:
            logger.warning(
                "Network collection failed (%s): %s", self.net_dev_path, exc
            )
            self._prev_samples.clear()
            return {
                "available": False,
                "interfaces": [],
                "error": str(exc),
            }

        try:
            now = float(self.time_fn())
            if math.isnan(now) or math.isinf(now):
                raise ValueError("Non-finite monotonic timestamp")
        except (IOError, OSError, ValueError) as exc:
            logger.warning("Network rate clock unavailable: %s", exc)
            self._prev_samples.clear()
            now = None

        for iface in list(self._prev_samples):
            if iface not in parsed:
                del self._prev_samples[iface]

        target_names = self.interfaces if self.interfaces else sorted(parsed.keys())
        results = []
        any_available = False

        for iface in target_names:
            operstate, carrier = read_sys_link_state(iface, self.sys_net_dir)
            counters = parsed.get(iface)
            if counters is None:
                self._prev_samples.pop(iface, None)
                logger.warning("Interface '%s' not found in %s", iface, self.net_dev_path)
                results.append(
                    {
                        "name": iface,
                        "available": False,
                        "operstate": operstate,
                        "carrier": carrier,
                        "rx_bytes": None,
                        "rx_packets": None,
                        "rx_errors": None,
                        "rx_drop": None,
                        "tx_bytes": None,
                        "tx_packets": None,
                        "tx_errors": None,
                        "tx_drop": None,
                        "rx_bytes_per_sec": None,
                        "tx_bytes_per_sec": None,
                        "rx_bps": None,
                        "tx_bps": None,
                        "rate_status": "unavailable",
                        "error": "Interface not found in %s" % self.net_dev_path,
                    }
                )
                continue

            rates = self._compute_rates(
                iface, now, counters["rx_bytes"], counters["tx_bytes"]
            )
            entry = {
                "name": iface,
                "available": True,
                "operstate": operstate,
                "carrier": carrier,
                "rx_bytes": counters["rx_bytes"],
                "rx_packets": counters["rx_packets"],
                "rx_errors": counters["rx_errors"],
                "rx_drop": counters["rx_drop"],
                "tx_bytes": counters["tx_bytes"],
                "tx_packets": counters["tx_packets"],
                "tx_errors": counters["tx_errors"],
                "tx_drop": counters["tx_drop"],
                "rx_bytes_per_sec": rates["rx_bytes_per_sec"],
                "tx_bytes_per_sec": rates["tx_bytes_per_sec"],
                "rx_bps": rates["rx_bps"],
                "tx_bps": rates["tx_bps"],
                "rate_status": rates["rate_status"],
                "error": None,
            }
            results.append(entry)
            any_available = True

        return {
            "available": any_available,
            "interfaces": results,
            "error": None if any_available else "No monitored interfaces available",
        }
