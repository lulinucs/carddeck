"""Windows system telemetry collector (psutil + NVIDIA GPU via nvidia-smi when available)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

import psutil

from ..base import TelemetryBackend

logger = logging.getLogger("carddeck.windows.telemetry")


class WindowsTelemetryBackend(TelemetryBackend):
    """Collects real host telemetry without inventing unavailable sensors."""

    def __init__(self) -> None:
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._last_net_io = psutil.net_io_counters()
        self._last_net_ts = time.monotonic()
        self._cpu_count = max(1, psutil.cpu_count(logical=True) or 1)
        self._system_drive = os.environ.get("SystemDrive", "C:") + "\\"

        # Prime non-blocking CPU percent counters
        psutil.cpu_percent(interval=None)
        self._prime_processes()

    def _prime_processes(self) -> None:
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                proc.cpu_percent(interval=None)
            except Exception:
                continue

    def _poll_nvidia_gpu(self) -> Tuple[int, int]:
        """Return (gpu_util_pct, gpu_temp_c) or (-1, -1) if unavailable."""
        if not self._nvidia_smi:
            return (-1, -1)
        try:
            res = subprocess.run(
                [
                    self._nvidia_smi,
                    "--query-gpu=utilization.gpu,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=1.5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode != 0 or not res.stdout.strip():
                return (-1, -1)
            first_line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) < 2:
                return (-1, -1)
            util = int(float(parts[0])) if parts[0] not in ("", "N/A", "[N/A]") else -1
            temp = int(float(parts[1])) if parts[1] not in ("", "N/A", "[N/A]") else -1
            return (max(-1, min(100, util)), temp)
        except Exception as exc:
            logger.debug("nvidia-smi query skipped: %s", exc)
            return (-1, -1)

    def _poll_top_processes(self, limit: int = 4) -> List[Dict[str, Any]]:
        entries: List[Tuple[float, int, str]] = []
        for proc in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                name = proc.info.get("name") or ""
                if not name or name.lower() in ("system idle process", "system", "registry"):
                    continue
                cpu_raw = proc.cpu_percent(interval=None)
                cpu_norm = min(100.0, cpu_raw / self._cpu_count)
                mem_info = proc.info.get("memory_info")
                mem_mb = int(mem_info.rss / (1024 * 1024)) if mem_info else 0
                clean_name = name[:-4] if name.lower().endswith(".exe") else name
                entries.append((cpu_norm, mem_mb, clean_name))
            except Exception:
                continue

        # Sort primarily by CPU%, breaking ties by RAM MB
        entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [
            {"n": name, "c": int(round(cpu)), "m": mem_mb}
            for cpu, mem_mb, name in entries[:limit]
        ]

    def poll(self) -> Optional[Dict[str, Any]]:
        now = time.monotonic()

        cpu_pct = int(round(psutil.cpu_percent(interval=None)))
        vm = psutil.virtual_memory()
        ram_pct = int(round(vm.percent))
        ram_used_gb = round(vm.used / (1024 ** 3), 1)
        ram_total_gb = round(vm.total / (1024 ** 3), 1)

        disk = psutil.disk_usage(self._system_drive)
        disk_free_gb = int(round(disk.free / (1024 ** 3)))
        disk_pct = int(round(disk.percent))

        net_io = psutil.net_io_counters()
        dt = max(0.2, now - self._last_net_ts)
        rx_kbps = int(max(0.0, (net_io.bytes_recv - self._last_net_io.bytes_recv) / 1024.0 / dt))
        tx_kbps = int(max(0.0, (net_io.bytes_sent - self._last_net_io.bytes_sent) / 1024.0 / dt))
        self._last_net_io = net_io
        self._last_net_ts = now

        gpu_pct, gpu_temp = self._poll_nvidia_gpu()
        uptime_s = max(0, int(time.time() - psutil.boot_time()))

        return {
            "cpu": max(0, min(100, cpu_pct)),
            "gpu": gpu_pct,
            "ram": max(0, min(100, ram_pct)),
            "ram_u": ram_used_gb,
            "ram_t": ram_total_gb,
            "ctemp": -1,       # Unavailable on Windows without kernel driver (honest N/A)
            "gtemp": gpu_temp,
            "rx": rx_kbps,
            "tx": tx_kbps,
            "disk_f": disk_free_gb,
            "disk_p": max(0, min(100, disk_pct)),
            "up": uptime_s,
            "top": self._poll_top_processes(limit=4),
        }
