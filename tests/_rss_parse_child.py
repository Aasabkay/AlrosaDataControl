import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.pipeline.parser import parse_file
from app.rules.loader import load_rules


def peak_rss_bytes() -> int:
    if sys.platform == "win32":
        import ctypes
        import os
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (name, ctypes.c_size_t)
                for name in ("PeakWorkingSetSize", "WorkingSetSize",
                             "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                             "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                             "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")
            ]

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, os.getpid())
        try:
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(ProcessMemoryCounters)
            ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb)
            return counters.PeakWorkingSetSize
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)

    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak * 1024 if sys.platform.startswith("linux") else peak


def main() -> None:
    result = parse_file(Path(sys.argv[1]), 1, 1, load_rules())
    print(len(result.records))
    print(peak_rss_bytes())


if __name__ == "__main__":
    main()
