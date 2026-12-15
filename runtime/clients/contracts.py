"""Client contracts. Deadlines and acquisition times use monotonic seconds."""
from dataclasses import dataclass, field
from enum import StrEnum, auto
from math import isfinite
from pathlib import Path
from threading import Event
from typing import Protocol

MAX_PIXELS = 16_000_000


class ClientState(StrEnum):
    CLOSED = auto()
    READY = auto()
    UNAVAILABLE = auto()
    FAULTED = auto()


class Code(StrEnum):
    INVALID_SOURCE = "INVALID_SOURCE"
    UNSUPPORTED = "UNSUPPORTED"
    UNAVAILABLE = "UNAVAILABLE"
    DECODE_FAILED = "DECODE_FAILED"
    FRAME_TOO_LARGE = "FRAME_TOO_LARGE"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"
    INVALID_GEOMETRY = "INVALID_GEOMETRY"
    CLOSED = "CLOSED"
    INTERNAL = "INTERNAL"


@dataclass(frozen=True, slots=True)
class ClientDescriptor:
    kind: str
    instance_id: str
    display_name: str


@dataclass(frozen=True, slots=True)
class CapabilityReport:
    saved_frame_read: bool
    reason: str
    live_capture: bool = field(default=False, init=False)
    live_input: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: Code
    operation: str
    client_kind: str
    source_id: str
    message: str
    retryable: bool = False


@dataclass(frozen=True, slots=True)
class FrameRequest:
    path: Path = field(repr=False)
    deadline: float


def finite(n):
    return type(n) in (int, float) and -1e308 < n < 1e308 and isfinite(n)


@dataclass(frozen=True, slots=True)
class Geometry:
    width: int
    height: int
    revision: int
    content: tuple[int, int, int, int] | None = None
    dpi: float | None = None

    def __post_init__(self):
        if (any(type(n) is not int or n <= 0 for n in (self.width, self.height, self.revision))
                or self.width * self.height > MAX_PIXELS):
            raise ValueError("Invalid dimensions or revision")
        if self.dpi is not None and (not finite(self.dpi) or self.dpi <= 0):
            raise ValueError("Invalid DPI")
        if self.content is not None:
            if type(self.content) is not tuple or any(type(n) is not int for n in self.content):
                raise ValueError("Invalid rectangle")
            x, y, right, bottom = self.content
            if not (0 <= x < right <= self.width and 0 <= y < bottom <= self.height):
                raise ValueError("Rectangle outside frame")

    def normalize(self, x, y, revision):
        """Map a frame-local pixel to the known half-open content rectangle."""
        if (type(revision) is int and revision == self.revision and self.content
                and type(x) is int and type(y) is int):
            left, top, right, bottom = self.content
            if left <= x < right and top <= y < bottom:
                return (x-left)/(right-left), (y-top)/(bottom-top)
        return Diagnostic(Code.INVALID_GEOMETRY, "normalize", "geometry", "frame",
                          "Unknown, stale or out-of-bounds geometry")


@dataclass(frozen=True, slots=True)
class Frame:
    rgb: bytes = field(repr=False)
    geometry: Geometry
    source_id: str
    sequence: int
    acquired: float
    original_timestamp: float | None = None

    def __post_init__(self):
        if (type(self.geometry) is not Geometry or type(self.rgb) is not bytes
                or len(self.rgb) != self.geometry.width * self.geometry.height * 3
                or type(self.source_id) is not str or not self.source_id
                or type(self.sequence) is not int or self.sequence < 1
                or not finite(self.acquired)
                or self.original_timestamp is not None and not finite(self.original_timestamp)):
            raise ValueError("Invalid frame")


class Client(Protocol):
    descriptor: ClientDescriptor
    capabilities: CapabilityReport
    state: ClientState

    def open(self) -> Diagnostic | None: ...
    def read_frame(self, request: FrameRequest, cancellation: Event) -> Frame | Diagnostic: ...
    def close(self) -> None: ...
