"""Serial, explicitly selected local image reads. No client discovery."""
from pathlib import Path
from threading import Event
from time import monotonic
from PIL import Image
from .contracts import (CapabilityReport, ClientDescriptor, ClientState, Code,
                        Diagnostic, Frame, FrameRequest, Geometry, MAX_PIXELS, finite)


def oversized_webp(stream):
    """Screen the first WebP canvas before Pillow creates its decoder."""
    header = stream.read(30)
    stream.seek(0)
    if len(header) < 30 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
        return False
    kind = header[12:16]
    if kind == b"VP8X":
        width = int.from_bytes(header[24:27], "little")+1
        height = int.from_bytes(header[27:30], "little")+1
    elif kind == b"VP8L":
        packed = int.from_bytes(header[21:25], "little")
        width = (packed & 16383)+1
        height = ((packed >> 14) & 16383)+1
    elif kind == b"VP8 ":
        width = int.from_bytes(header[26:28], "little") & 16383
        height = int.from_bytes(header[28:30], "little") & 16383
    else:
        return False
    return width * height > MAX_PIXELS


class ReplayClient:
    descriptor = ClientDescriptor("replay", "offline", "Saved screenshots")
    capabilities = CapabilityReport(True, "Local PNG, JPEG and WebP only")

    def __init__(self, clock=monotonic):
        self.clock = clock
        self.state = ClientState.CLOSED
        self.sequence = self.attempt = 0

    def open(self):
        self.state = ClientState.READY

    def close(self):
        self.state = ClientState.CLOSED

    def read_frame(self, request, cancellation):
        self.attempt += 1
        source_id = f"image-{self.attempt}"

        def error(code, message):
            return Diagnostic(code, "read_frame", self.descriptor.kind, source_id,
                              message, code == Code.TIMEOUT)

        def interrupted():
            if cancellation.is_set():
                return error(Code.CANCELLED, "Stopped")
            if self.clock() >= request.deadline:
                return error(Code.TIMEOUT, "Time limit reached")
            if self.state != ClientState.READY:
                return error(Code.CLOSED, "Replay closed")

        if self.state == ClientState.FAULTED:
            return error(Code.UNAVAILABLE, "Reopen replay after failure")
        if self.state != ClientState.READY:
            return error(Code.CLOSED, "Replay closed")
        if (not isinstance(request, FrameRequest) or not isinstance(request.path, Path)
                or not isinstance(cancellation, Event)):
            return error(Code.INVALID_SOURCE, "Invalid replay request")
        if not finite(request.deadline):
            return error(Code.TIMEOUT, "A finite deadline is required")
        path = request.path
        if path.drive.startswith("\\\\") or str(path).startswith("//"):
            return error(Code.INVALID_SOURCE, "Select a local file")
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            return error(Code.UNSUPPORTED, "Unsupported screenshot format")
        try:
            if failure := interrupted():
                return failure
            if not path.is_file():
                return error(Code.INVALID_SOURCE, "Screenshot unavailable")
            with path.open("rb") as stream:
                if oversized_webp(stream):
                    return error(Code.FRAME_TOO_LARGE, "Image exceeds 16 MP")
                with Image.open(stream, formats=("PNG", "JPEG", "WEBP")) as image:
                    if image.width * image.height > MAX_PIXELS:
                        return error(Code.FRAME_TOO_LARGE, "Image exceeds 16 MP")
                    if image.width <= 0 or image.height <= 0:
                        return error(Code.INVALID_GEOMETRY, "Invalid image dimensions")
                    if failure := interrupted():
                        return failure
                    geometry = Geometry(*image.size, self.attempt)
                    with image.convert("RGB") as decoded:
                        data = decoded.tobytes()
            if failure := interrupted():
                return failure
            result = Frame(data, geometry, source_id, self.sequence+1, self.clock())
            self.sequence += 1
            return result
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            return error(Code.FRAME_TOO_LARGE, "Image exceeds 16 MP")
        except (OSError, ValueError, SyntaxError, EOFError):
            return error(Code.DECODE_FAILED, "Cannot decode screenshot")
        except Exception:
            self.state = ClientState.FAULTED
            return error(Code.INTERNAL, "Replay failed")
