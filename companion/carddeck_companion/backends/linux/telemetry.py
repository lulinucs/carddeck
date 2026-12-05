"""Low-overhead Linux system telemetry collector.

Collects real host metrics with tiered refresh cadences matching WindowsTelemetryBackend:
- Fast tier (2s): CPU %, RAM, Network RX/TX, real CPU temperature (hwmon / k10temp / coretemp), Uptime
- Medium tier (3s): NVIDIA GPU via zero-subprocess `libnvidia-ml.so.1` ctypes (fallback: nvidia-smi / DRM sysfs)
- Medium tier (4s): Top 8 processes via fast direct `/proc` scan (~5-10 ms, zero fork)
- Slow tier (15s): Root filesystem disk usage
"""

from __future__ import annotations

import ctypes
import glob
import logging
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

import psutil

from ..base import TelemetryBackend

logger = logging.getLogger("carddeck.linux.telemetry")

_GPU_INTERVAL_S = 3.0
_PROCS_INTERVAL_S = 4.0
_DISK_INTERVAL_S = 15.0

_CLK_TCK = float(os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else 100.0
_PAGE_SIZE = int(os.sysconf("SC_PAGE_SIZE")) if hasattr(os, "sysconf") else 4096

_CPU_HWMON_PRIORITY = (
    "k10temp",
    "coretemp",
    "zenpower",
    "amdgpu_cpu",
    "cpu_thermal",
    "x86_pkg_temp",
    "acpitz",
)


class _NvmlUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _LinuxNvmlReader:
    """Zero-subprocess NVIDIA GPU telemetry via libnvidia-ml.so.1 when available."""

    def __init__(self) -> None:
        self._nvml = None
        self._dev = None
        for lib_name in ("libnvidia-ml.so.1", "libnvidia-ml.so"):
            try:
                nvml = ctypes.CDLL(lib_name)
                if nvml.nvmlInit_v2() == 0:
                    dev = ctypes.c_void_p()
                    if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev)) == 0:
                        self._nvml = nvml
                        self._dev = dev
                        break
                    nvml.nvmlShutdown()
            except Exception:
                continue

    @property
    def available(self) -> bool:
        return self._nvml is not None and self._dev is not None

    def query(self) -> Tuple[int, int]:
        if not self.available:
            return (-1, -1)
        try:
            util = _NvmlUtilization()
            temp = ctypes.c_uint(0)
            u_ok = self._nvml.nvmlDeviceGetUtilizationRates(self._dev, ctypes.byref(util)) == 0
            t_ok = self._nvml.nvmlDeviceGetTemperature(self._dev, 0, ctypes.byref(temp)) == 0
            return (
                max(0, min(100, int(util.gpu))) if u_ok else -1,
                int(temp.value) if t_ok else -1,
            )
        except Exception:
            return (-1, -1)

    def close(self) -> None:
        if self._nvml is not None:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml = None
            self._dev = None


def _find_cpu_temp_path() -> Optional[Path]:
    """Discover the best sysfs hwmon temperature sensor file for the CPU."""
    candidates: List[Tuple[int, Path]] = []
    for hwmon_dir in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            name = (hwmon_dir / "name").read_text(encoding="utf-8", errors="ignore").strip().lower()
        except OSError:
            continue
        if name not in _CPU_HWMON_PRIORITY:
            continue
        prio = _CPU_HWMON_PRIORITY.index(name)
        for temp_input in sorted(hwmon_dir.glob("temp*_input")):
            label_path = temp_input.with_name(temp_input.name.replace("_input", "_label"))
            label = ""
            try:
                if label_path.exists():
                    label = label_path.read_text(encoding="utf-8", errors="ignore").strip().lower()
            except OSError:
                pass
            # Prefer Tctl / Tdie / Package id 0 over individual cores
            bonus = 0 if any(k in label for k in ("tctl", "tdie", "package", "cpu")) else 1
            candidates.append((prio * 10 + bonus, temp_input))

    if candidates:
        candidates.sort(key=lambda c: c[0])
        return candidates[0][1]

    # Fallback: thermal_zone with x86_pkg_temp or cpu
    for tz in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        try:
            tz_type = (tz / "type").read_text(encoding="utf-8", errors="ignore").strip().lower()
            if "pkg" in tz_type or "cpu" in tz_type or "x86" in tz_type:
                tpath = tz / "temp"
                if tpath.exists():
                    return tpath
        except OSError:
            continue
    return None


def _proc_snapshot() -> Dict[int, Tuple[str, int, int]]:
    """Fast direct /proc process snapshot: pid -> (comm, cpu_jiffies, rss_bytes)."""
    out: Dict[int, Tuple[str, int, int]] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return out

    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        try:
            with open(f"/proc/{pid}/stat", "r", encoding="utf-8", errors="replace") as f:
                stat_line = f.read()
            lp = stat_line.find("(")
            rp = stat_line.rfind(")")
            if lp < 0 or rp <= lp:
                continue
            comm = stat_line[lp + 1 : rp]
            rest = stat_line[rp + 2 :].split()
            if len(rest) < 22:
                continue
            # rest[0] is field 3 (state); utime=field 14 (idx 11), stime=field 15 (idx 12), rss=field 24 (idx 21)
            utime = int(rest[11])
            stime = int(rest[12])
            rss_pages = int(rest[21])
            if rss_pages <= 0:
                continue  # Skip kernel threads
            out[pid] = (comm, utime + stime, rss_pages * _PAGE_SIZE)
        except (OSError, ValueError, IndexError):
            continue
    return out


class LinuxTelemetryBackend(TelemetryBackend):
    """Collects real Linux host telemetry with tiered refresh cadences and minimal CPU footprint."""

    def __init__(self) -> None:
        self._nvml = _LinuxNvmlReader()
        self._nvidia_smi = None if self._nvml.available else shutil.which("nvidia-smi")
        self._drm_busy_paths = sorted(glob.glob("/sys/class/drm/card*/device/gpu_busy_percent"))
        self._cpu_temp_path = _find_cpu_temp_path()

        self._last_net_io = psutil.net_io_counters()
        self._last_net_ts = time.monotonic()
        self._cpu_count = max(1, psutil.cpu_count(logical=True) or 1)

        self._last_gpu_ts = 0.0
        self._gpu_pct = -1
        self._gpu_temp = -1

        self._last_disk_ts = 0.0
        self._disk_free_gb = -1
        self._disk_pct = -1

        self._last_procs_ts = 0.0
        self._prev_proc_snap: Dict[int, Tuple[str, int, int]] = _proc_snapshot()
        self._prev_proc_snap_ts = time.monotonic()
        self._top_procs: List[Dict[str, Any]] = []

        # Prime non-blocking CPU percent
        psutil.cpu_percent(interval=None)

    def close(self) -> None:
        self._nvml.close()

    def _read_cpu_temp(self) -> int:
        if self._cpu_temp_path is not None:
            try:
                raw = int(self._cpu_temp_path.read_text(encoding="utf-8").strip())
                c = int(round(raw / 1000.0)) if raw > 200 else raw
                if 0 <= c <= 130:
                    return c
            except (OSError, ValueError):
                pass
        try:
            temps = psutil.sensors_temperatures()
            if temps:
                for key in _CPU_HWMON_PRIORITY:
                    if key in temps and temps[key]:
                        val = int(round(temps[key][0].current))
                        if 0 <= val <= 130:
                            return val
        except Exception:
            pass
        return -1

    def _poll_gpu(self) -> Tuple[int, int]:
        if self._nvml.available:
            return self._nvml.query()
        if self._nvidia_smi:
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
                )
                if res.returncode == 0 and res.stdout.strip():
                    parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
                    if len(parts) >= 2:
                        util = int(float(parts[0])) if parts[0] not in ("", "N/A", "[N/A]") else -1
                        temp = int(float(parts[1])) if parts[1] not in ("", "N/A", "[N/A]") else -1
                        return (max(-1, min(100, util)), temp)
            except Exception as exc:
                logger.debug("nvidia-smi query skipped: %s", exc)

        # AMD/Intel DRM sysfs fallback
        for busy_path in self._drm_busy_paths:
            try:
                util = int(Path(busy_path).read_text(encoding="utf-8").strip())
                temp = -1
                dev_dir = Path(busy_path).parent
                for tp in sorted(dev_dir.glob("hwmon/hwmon*/temp1_input")):
                    raw = int(tp.read_text(encoding="utf-8").strip())
                    temp = int(round(raw / 1000.0)) if raw > 200 else raw
                    break
                return (max(0, min(100, util)), temp)
            except Exception:
                continue
        return (-1, -1)

    def _poll_top_processes(self, limit: int = 8) -> List[Dict[str, Any]]:
        now = time.monotonic()
        snap = _proc_snapshot()
        prev = self._prev_proc_snap
        dt_jiffies = max(1.0, (now - self._prev_proc_snap_ts) * _CLK_TCK) * self._cpu_count
        self._prev_proc_snap = snap
        self._prev_proc_snap_ts = now

        entries: List[Tuple[float, int, str]] = []
        for pid, (comm, cpu_j, rss_b) in snap.items():
            cpu_pct = 0.0
            if pid in prev:
                prev_comm, prev_j, _ = prev[pid]
                if prev_comm == comm and cpu_j >= prev_j:
                    cpu_pct = min(100.0, ((cpu_j - prev_j) / dt_jiffies) * 100.0)
            mem_mb = int(rss_b // (1024 * 1024))
            entries.append((cpu_pct, mem_mb, comm))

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
        cpu_temp = self._read_cpu_temp()

        net_io = psutil.net_io_counters()
        dt = max(0.2, now - self._last_net_ts)
        rx_kbps = int(max(0.0, (net_io.bytes_recv - self._last_net_io.bytes_recv) / 1024.0 / dt))
        tx_kbps = int(max(0.0, (net_io.bytes_sent - self._last_net_io.bytes_sent) / 1024.0 / dt))
        self._last_net_io = net_io
        self._last_net_ts = now

        if self._last_gpu_ts == 0.0 or (now - self._last_gpu_ts) >= _GPU_INTERVAL_S:
            self._last_gpu_ts = now
            self._gpu_pct, self._gpu_temp = self._poll_gpu()

        if self._last_procs_ts == 0.0 or (now - self._last_procs_ts) >= _PROCS_INTERVAL_S:
            self._last_procs_ts = now
            self._top_procs = self._poll_top_processes(limit=8)

        if self._last_disk_ts == 0.0 or (now - self._last_disk_ts) >= _DISK_INTERVAL_S:
            self._last_disk_ts = now
            disk = psutil.disk_usage("/")
            self._disk_free_gb = int(round(disk.free / (1024 ** 3)))
            self._disk_pct = int(round(disk.percent))

        uptime_s = max(0, int(time.time() - psutil.boot_time()))

        return {
            "cpu": max(0, min(100, cpu_pct)),
            "gpu": self._gpu_pct,
            "ram": max(0, min(100, ram_pct)),
            "ram_u": ram_used_gb,
            "ram_t": ram_total_gb,
            "ctemp": cpu_temp,
            "gtemp": self._gpu_temp,
            "rx": rx_kbps,
            "tx": tx_kbps,
            "disk_f": self._disk_free_gb,
            "disk_p": max(-1, min(100, self._disk_pct)),
            "up": uptime_s,
            "top": list(self._top_procs),
        }
