# -*- coding: utf-8 -*-
"""Alert state machine for ICMP and TCP checks."""

from __future__ import division, print_function

import logging

logger = logging.getLogger("mnp.alerts")


class AlertManager(object):
    """Tracks consecutive connectivity failures independently per check."""

    def __init__(self, failure_threshold=3):
        self.failure_threshold = max(1, int(failure_threshold))
        self._states = {}

    def get_state(self, device_id, check_type, port=None):
        """Return current state dict for (device_id, check_type, port)."""
        key = (device_id, check_type, port)
        entry = self._states.get(key)
        if entry is None:
            return {"state": "unknown", "failures": 0}
        return dict(entry)

    def record_result(
        self,
        device_id,
        device_name,
        ip,
        check_type,
        port,
        success,
        internal_error,
        status,
        error,
        timestamp_epoch,
        timestamp_utc,
    ):
        """Process a single check result and emit an alert/recovery event if needed."""
        key = (device_id, check_type, port)
        entry = self._states.get(key)
        if entry is None:
            entry = {"state": "unknown", "failures": 0}
            self._states[key] = entry

        target_desc = (
            "ICMP" if check_type == "icmp" else ("TCP:%s" % port)
        )

        if internal_error:
            logger.warning(
                "Internal monitor error on %s (%s) %s: %s (%s)",
                device_id,
                ip,
                target_desc,
                status,
                error or "unknown error",
            )
            return None

        if success:
            prev_state = entry["state"]
            entry["failures"] = 0
            entry["state"] = "ok"
            if prev_state == "alert":
                msg = "%s (%s) %s recovered" % (device_name, ip, target_desc)
                logger.info("RECOVERY: %s", msg)
                return {
                    "timestamp_epoch": timestamp_epoch,
                    "timestamp_utc": timestamp_utc,
                    "device_id": device_id,
                    "device_name": device_name,
                    "ip": ip,
                    "check_type": check_type,
                    "port": port,
                    "event_type": "recovery",
                    "state": "ok",
                    "message": msg,
                }
            return None

        entry["failures"] += 1
        if entry["failures"] >= self.failure_threshold and entry["state"] != "alert":
            entry["state"] = "alert"
            reason = status or "failed"
            msg = "%s (%s) %s failed %d consecutive checks (%s)" % (
                device_name,
                ip,
                target_desc,
                entry["failures"],
                reason,
            )
            logger.warning("ALERT: %s", msg)
            return {
                "timestamp_epoch": timestamp_epoch,
                "timestamp_utc": timestamp_utc,
                "device_id": device_id,
                "device_name": device_name,
                "ip": ip,
                "check_type": check_type,
                "port": port,
                "event_type": "alert",
                "state": "alert",
                "message": msg,
            }

        return None
