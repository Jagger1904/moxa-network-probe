# -*- coding: utf-8 -*-
"""Active ICMP reachability collector using Linux ping via subprocess."""

from __future__ import division, print_function

import logging
import math
import os
import re
import subprocess
import time

from mnp.collectors.uptime import parse_proc_uptime
from mnp.config import is_valid_ip

logger = logging.getLogger("mnp.collectors.icmp")

STATS_RE = re.compile(
    r"(\d+)\s+packets\s+transmitted,\s+(\d+)\s+(?:packets\s+)?received"
    r"(?:,\s+\+?\d+\s+errors)?,\s+([0-9]+(?:\.[0-9]+)?)%\s+packet\s+loss"
)
RTT_RE = re.compile(
    r"(?:rtt|round-trip)\s+min/avg/max(?:/[a-z]+)?\s*=\s*"
    r"([0-9]+(?:\.[0-9]+)?)/([0-9]+(?:\.[0-9]+)?)/([0-9]+(?:\.[0-9]+)?)"
)


def monotonic_time():
    """Return monotonic seconds compatible with Python 2.7.3 on Linux."""
    if hasattr(time, "monotonic"):
        return time.monotonic()
    try:
        fp = open("/proc/uptime", "r")
        try:
            uptime, _ = parse_proc_uptime(fp.readline())
            return uptime
        finally:
            fp.close()
    except (IOError, OSError, ValueError):
        return time.time()


def _to_text(raw):
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw


def parse_ping_output(output_text):
    """Parse LC_ALL=C Linux ping output into packet and RTT statistics."""
    stats_match = STATS_RE.search(output_text)
    if not stats_match:
        return None

    tx_packets = int(stats_match.group(1))
    rx_packets = int(stats_match.group(2))
    loss_pct = float(stats_match.group(3))

    rtt_min = None
    rtt_avg = None
    rtt_max = None
    rtt_match = RTT_RE.search(output_text)
    if rtt_match:
        rtt_min = float(rtt_match.group(1))
        rtt_avg = float(rtt_match.group(2))
        rtt_max = float(rtt_match.group(3))

    return {
        "tx_packets": tx_packets,
        "rx_packets": rx_packets,
        "loss_pct": loss_pct,
        "rtt_min_ms": rtt_min,
        "rtt_avg_ms": rtt_avg,
        "rtt_max_ms": rtt_max,
    }


def _build_safe_env():
    env = {}
    if "PATH" in os.environ:
        env["PATH"] = os.environ["PATH"]
    else:
        env["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return env


class IcmpCollector(object):
    """Executes bounded ICMP ping checks using validated arguments."""

    def __init__(
        self,
        count=2,
        timeout_sec=2.0,
        process_timeout_sec=None,
        popen_fn=None,
        time_fn=None,
    ):
        self.count = int(count)
        self.timeout_sec = float(timeout_sec)
        if process_timeout_sec is not None:
            self.process_timeout_sec = float(process_timeout_sec)
        else:
            self.process_timeout_sec = max(
                self.timeout_sec * self.count + 1.5, self.timeout_sec + 2.0
            )
        self.popen_fn = popen_fn if popen_fn is not None else subprocess.Popen
        self.time_fn = time_fn if time_fn is not None else monotonic_time
        self.stop_event = None

    def _build_command(self, ip):
        binary = "ping6" if ":" in ip else "ping"
        wait_sec = max(1, int(math.ceil(self.timeout_sec)))
        return [binary, "-n", "-q", "-c", str(self.count), "-W", str(wait_sec), str(ip)]

    def _stop_process(self, proc):
        try:
            proc.terminate()
        except OSError:
            pass
        time.sleep(0.05)
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        proc.communicate()

    def check(self, ip):
        """Run an ICMP ping check against a validated IP address."""
        if not is_valid_ip(ip):
            return {
                "reachable": False,
                "status": "execution_error",
                "internal_error": True,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": "Invalid IP address: %r" % ip,
            }

        cmd = self._build_command(ip)
        env = _build_safe_env()

        try:
            proc = self.popen_fn(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                env=env,
                close_fds=(os.name == "posix"),
            )
        except (OSError, IOError, ValueError) as exc:
            logger.warning("ICMP execution failed for %s: %s", ip, exc)
            return {
                "reachable": False,
                "status": "execution_error",
                "internal_error": True,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": str(exc),
            }

        timed_out = False
        cancelled = False

        try:
            deadline = float(self.time_fn()) + self.process_timeout_sec
            while proc.poll() is None:
                if self.stop_event is not None and self.stop_event.is_set():
                    cancelled = True
                    break
                if float(self.time_fn()) >= deadline:
                    timed_out = True
                    break
                time.sleep(0.05)
        except BaseException:
            self._stop_process(proc)
            raise

        if timed_out or cancelled:
            try:
                self._stop_process(proc)
            except (IOError, OSError) as exc:
                logger.warning("Failed to clean up ping process: %s", exc)
            return {
                "reachable": False,
                "status": "cancelled" if cancelled else "timeout",
                "internal_error": cancelled,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": ("ICMP check cancelled" if cancelled else
                          "ICMP ping timed out after %.1fs" % self.process_timeout_sec),
            }

        try:
            stdout_raw, stderr_raw = proc.communicate()
        except Exception as exc:
            return {
                "reachable": False,
                "status": "execution_error",
                "internal_error": True,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": str(exc),
            }

        stdout_text = _to_text(stdout_raw)
        stderr_text = _to_text(stderr_raw).strip()
        rc = proc.returncode

        if rc not in (0, 1):
            err_msg = stderr_text or ("ping exited with code %s" % rc)
            return {
                "reachable": False,
                "status": "execution_error",
                "internal_error": True,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": err_msg,
            }

        parsed = parse_ping_output(stdout_text)
        if parsed is None:
            err_msg = stderr_text or "Unrecognized ping output"
            return {
                "reachable": False,
                "status": "unknown",
                "internal_error": True,
                "tx_packets": None,
                "rx_packets": None,
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": err_msg,
            }

        reachable = parsed["rx_packets"] > 0
        status = "ok" if reachable else "no_response"
        error_msg = None if reachable else "No ICMP echo reply received"
        return {
            "reachable": reachable,
            "status": status,
            "internal_error": False,
            "tx_packets": parsed["tx_packets"],
            "rx_packets": parsed["rx_packets"],
            "loss_pct": parsed["loss_pct"],
            "rtt_min_ms": parsed["rtt_min_ms"],
            "rtt_avg_ms": parsed["rtt_avg_ms"],
            "rtt_max_ms": parsed["rtt_max_ms"],
            "error": error_msg,
        }
