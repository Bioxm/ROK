from dataclasses import dataclass
from pathlib import Path
import json
import re
import time

from PIL import Image, ImageOps
from gathering_calibration import engine
from resource_session import balances
from clients.contracts import Diagnostic, FrameRequest
from clients.replay import ReplayClient


@dataclass(frozen=True)
class Reading:
    reason: str
    values: tuple = ()


def classify(text):
    words = re.sub(r"[^a-z]+", " ", text.lower())
    if re.search(r"captcha|verif(?:ication|y)|security check|third party|abnormal activity|anti cheat|unauthorized software", words):
        return "Manual review required"
    if re.search(r"connection (?:lost|failed|interrupted)|disconnected from server|network error",words):
        return "Connection lost"
    return ""


def inspect_frame(path, stopped):
    reader = ReplayClient()
    try:
        reader.open()
        frame = reader.read_frame(FrameRequest(Path(path), time.monotonic()+30), stopped)
        if isinstance(frame, Diagnostic):
            return Reading(frame.message)
        return inspect_rgb(frame, stopped)
    finally:
        reader.close()


def inspect_rgb(record, stopped):
    if stopped.is_set():
        return Reading("Stopped")
    size = record.geometry.width, record.geometry.height
    with Image.frombytes("RGB", size, record.rgb) as frame:
        return inspect_image(frame, stopped)


def inspect_image(frame, stopped):
    ocr = engine()
    deadline = time.monotonic() + 6
    # Two views of one decoded frame. Grayscale can erase colored dialog text.
    with ImageOps.grayscale(frame) as preview:
        preview.thumbnail((1800, 1100))
        for view in (preview, frame):
            if stopped.is_set():
                return Reading("Stopped")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return Reading("Warning scan timed out")
            try:
                text = ocr.image_to_string(view, config="--psm 11", timeout=remaining)
            except RuntimeError:
                return Reading("Stopped" if stopped.is_set() else "Warning scan failed")
            reason = classify(text)
            if reason or stopped.is_set():
                return Reading(reason or "Stopped")
    values = balances(frame)
    if stopped.is_set():
        return Reading("Stopped")
    return Reading("Balances read", values) if values else Reading("Unknown screen or unreadable balances")


class Session:
    def __init__(self, folder, limit, clock=time.monotonic):
        self.clock = clock
        self.start = clock()
        self.limit = limit
        self.reason = ""
        self.baseline = None
        self.delta = None
        self.accepted = self.rejected = 0
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"replay-{time.time_ns()}.jsonl"
        self.record("Start", limit_seconds=limit)

    def record(self, event, **fields):
        try:
            with self.path.open("a", encoding="utf8") as stream:
                stream.write(json.dumps(dict(time=time.time(), event=event, **fields)) + "\n")
        except OSError:
            self.reason = "Diagnostic write failed"

    def stop(self, reason):
        if not self.reason:
            self.reason = reason
            self.record(reason, accepted=self.accepted, rejected=self.rejected)

    def permits(self, action):
        if not self.reason and self.clock() - self.start >= self.limit:
            self.stop("Time limit reached")
        if action != "read_image" and not self.reason:
            self.rejected += 1
            self.stop("Action blocked")
        return not self.reason

    def apply(self, name, reading):
        if not self.permits("read_image"):
            return
        if reading.reason != "Balances read" or len(reading.values) != 4:
            self.rejected += 1
            self.record("Rejected", file=name, reason=reading.reason)
            self.stop(reading.reason or "Unknown screen")
            return
        self.accepted += 1
        self.baseline = self.baseline or reading.values
        self.delta = tuple(v-b for v,b in zip(reading.values,self.baseline))
        self.record("Read", file=name, values=reading.values, net=self.delta)
