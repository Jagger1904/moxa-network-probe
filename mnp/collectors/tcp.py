# -*- coding: utf-8 -*-
"""Active TCP port availability collector using socket.create_connection."""

from __future__ import division, print_function

import errno
import logging
import socket

from mnp.collectors.icmp import monotonic_time
from mnp.config import is_valid_ip

logger = logging.getLogger("mnp.collectors.tcp")


class TcpCollector(object):
    """Checks TCP port reachability and connection latency."""

    def __init__(self, timeout_sec=2.0, connect_fn=None, time_fn=None):
        self.timeout_sec = float(timeout_sec)
        self.connect_fn = (
            connect_fn if connect_fn is not None else socket.create_connection
        )
        self.time_fn = time_fn if time_fn is not None else monotonic_time

    def check(self, ip, port):
        """Attempt a TCP handshake to (ip, port) and always close the socket."""
        if not is_valid_ip(ip) or isinstance(port, bool) or not (1 <= int(port) <= 65535):
            return {
                "port": port,
                "available": False,
                "status": "execution_error",
                "internal_error": True,
                "latency_ms": None,
                "error": "Invalid target %r:%r" % (ip, port),
            }

        port_int = int(port)
        sock = None
        start = float(self.time_fn())
        try:
            sock = self.connect_fn((ip, port_int), self.timeout_sec)
            elapsed_ms = round(max(0.0, (float(self.time_fn()) - start) * 1000.0), 2)
            return {
                "port": port_int,
                "available": True,
                "status": "ok",
                "internal_error": False,
                "latency_ms": elapsed_ms,
                "error": None,
            }
        except socket.timeout as exc:
            return {
                "port": port_int,
                "available": False,
                "status": "timeout",
                "internal_error": False,
                "latency_ms": None,
                "error": str(exc) or "TCP connection timed out",
            }
        except socket.error as exc:
            err_no = getattr(exc, "errno", None)
            status = "refused" if err_no == errno.ECONNREFUSED else "error"
            return {
                "port": port_int,
                "available": False,
                "status": status,
                "internal_error": False,
                "latency_ms": None,
                "error": str(exc),
            }
        except Exception as exc:
            logger.warning("Unexpected TCP check error for %s:%s: %s", ip, port_int, exc)
            return {
                "port": port_int,
                "available": False,
                "status": "execution_error",
                "internal_error": True,
                "latency_ms": None,
                "error": str(exc),
            }
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
