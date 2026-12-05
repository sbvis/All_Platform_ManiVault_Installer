"""Machine-aware parallelism shared by the app and build engine."""
from __future__ import annotations
import os
from pathlib import Path

try:
    import psutil
except ImportError:  # Keep the scheduler usable for embedded/manual launches.
    psutil = None


def automatic_jobs(cores: int | None = None, memory_bytes: int | None = None) -> int:
    if cores is None:
        try:
            cores = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            cores = psutil.cpu_count() if psutil else None
    cores = cores or os.cpu_count() or 2
    if memory_bytes is None:
        memory_bytes = psutil.virtual_memory().available if psutil else 0
    # Respect Linux container limits as well as host-wide CPU/RAM figures.
    cpu_limit = Path('/sys/fs/cgroup/cpu.max')
    try:
        quota, period = map(int, cpu_limit.read_text().split())
        if quota > 0 and period > 0:
            cores = min(cores, max(1, (quota + period - 1) // period))
    except (OSError, ValueError):
        pass
    memory_limit = Path('/sys/fs/cgroup/memory.max')
    memory_current = Path('/sys/fs/cgroup/memory.current')
    try:
        limit = int(memory_limit.read_text())
        used = int(memory_current.read_text())
        if limit > 0:
            memory_bytes = min(memory_bytes or limit, max(0, limit - used))
    except (OSError, ValueError):
        pass
    # Qt/WebEngine compiles can be memory-heavy. Use currently available RAM,
    # reserve about 4 GiB per compiler, and allow larger build hosts to scale.
    memory_jobs = max(1, memory_bytes // (4 * 1024**3)) if memory_bytes else 2
    return max(1, min(cores, memory_jobs, 128))


def vcpkg_parallelism(total_jobs: int | None = None,
                      port_jobs: int | None = None) -> tuple[int, int]:
    """Split one total CPU budget between parallel ports and each port's build."""
    total = max(1, int(total_jobs or automatic_jobs()))
    requested = int(port_jobs or 0)
    concurrent_ports = min(total, requested) if requested else min(4, max(1, total // 2))
    compiler_jobs = max(1, total // concurrent_ports)
    return concurrent_ports, compiler_jobs
