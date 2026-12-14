"""Bounded local rehearsal history and Windows resource sampling."""
from collections import deque
import ctypes as c
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile


class History:
    def __init__(self, path, limit=50):
        self.path, self.limit = path, limit

    def read(self):
        try:
            with self.path.open(encoding="utf8") as stream:
                tail = deque(stream, maxlen=self.limit)
        except FileNotFoundError:
            return []
        rows = []
        for line in tail:
            try:
                row = json.loads(line)
                if isinstance(row, dict):
                    rows.append(row)
            except ValueError:
                continue
        return rows

    def append(self, row):
        rows = (self.read() + [row])[-self.limit:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf8",
                                    delete=False) as stream:
                temp = Path(stream.name)
                for entry in rows:
                    stream.write(json.dumps(entry) + "\n")
            temp.replace(self.path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


class ProcessMemory(c.Structure):
    _fields_ = [("size", c.c_uint32), ("faults", c.c_uint32),
                ("peak", c.c_size_t), ("working", c.c_size_t),
                ("other", c.c_size_t * 6)]


class Resources:
    def __init__(self):
        self.previous = None

    def sample(self):
        cpu = ram = process = drive = "Unavailable"
        try:
            idle, kernel, user = (c.c_uint64() for _ in range(3))
            if c.windll.kernel32.GetSystemTimes(c.byref(idle), c.byref(kernel), c.byref(user)):
                current = idle.value, kernel.value + user.value
                if self.previous:
                    idle_delta = current[0] - self.previous[0]
                    total_delta = current[1] - self.previous[1]
                    if total_delta > 0 and 0 <= idle_delta <= total_delta:
                        cpu = f"{1-idle_delta/total_delta:.1%}"
                self.previous = current
            memory = (c.c_uint64 * 8)()
            memory[0] = c.sizeof(memory)
            if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(memory)):
                ram = f"{(memory[1]-memory[2])/2**30:.1f} / {memory[1]/2**30:.1f} GiB"
            counters = ProcessMemory()
            counters.size = c.sizeof(counters)
            if c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1), c.byref(counters), counters.size):
                process = f"{counters.working/2**20:.1f} MiB"
        except (OSError, AttributeError):
            pass
        try:
            disk = shutil.disk_usage(Path(__file__).resolve().parent)
            drive = f"{disk.used/2**30:.1f} / {disk.total/2**30:.1f} GiB used"
        except OSError:
            pass
        return cpu, ram, process, drive
