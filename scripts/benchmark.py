"""Measure ingestion and query time on a large generated file.

    python scripts/benchmark.py --mb 100
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]

from generate_sample_data import ECOMMERCE_HEADER, ecommerce_messy, ecommerce_truth, write_csv  # noqa: E402

QUERIES = [
    "SELECT count(*) FROM big",
    "SELECT region, round(sum(revenue), 2) FROM big GROUP BY region ORDER BY 2 DESC",
    "SELECT date_trunc('month', order_date) m, round(sum(revenue), 2) FROM big GROUP BY m ORDER BY m",
    "SELECT customer_id, sum(revenue) t FROM big GROUP BY customer_id ORDER BY t DESC LIMIT 10",
    "SELECT count(DISTINCT order_id) FROM big",
    "SELECT * FROM big ORDER BY revenue DESC",
]


def peak_memory_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t)
                for name in (
                    "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                    "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                )  # fmt: skip
            ]

        counters = Counters(cb=ctypes.sizeof(Counters))
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        ctypes.windll.psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        return counters.PeakWorkingSetSize / 1024**2
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def generate(path: Path, target_mb: int) -> int:
    """Repeat the messy sample with new order ids until the file reaches the target size."""
    base = ecommerce_messy(ecommerce_truth(), duplicates=0)
    write_csv(path, ECOMMERCE_HEADER, base)
    copies = int(target_mb * 1024**2 / path.stat().st_size)

    def rows():
        for copy in range(copies):
            for i, row in enumerate(base):
                yield {**row, "order_id": f"ORD-{copy * len(base) + i:08d}"}

    write_csv(path, ECOMMERCE_HEADER, rows())
    return copies * len(base)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mb", type=int, default=100)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        os.environ.update(STORAGE_DIR=work, DATABASE_URL="", MAX_TABLE_ROWS="3000000")
        path = Path(work) / "big.csv"
        rows = generate(path, args.mb)
        print(f"file: {path.stat().st_size / 1024**2:.0f} MB, {rows:,} rows")
        before = peak_memory_mb()

        from app.agent.executor import execute
        from app.agent.validator import validate_sql
        from app.db.appdb import open_session
        from app.ingestion.pipeline import ingest_file

        started = time.perf_counter()
        with open_session() as db:
            dataset = ingest_file(db, path, "big.csv")
        print(f"ingestion (read, clean, load, profile): {time.perf_counter() - started:.1f} s")
        print(f"peak process memory: {peak_memory_mb():.0f} MB (before ingestion {before:.0f} MB)")
        for sql in QUERIES:
            started = time.perf_counter()
            execute(dataset.id, validate_sql(sql, ["big"]))
            print(f"query {1000 * (time.perf_counter() - started):7.0f} ms  {sql[:70]}")


if __name__ == "__main__":
    main()
