"""Descriptors only. No platform libraries or fallback paths."""
from .contracts import CapabilityReport, ClientDescriptor, ClientState, Code, Diagnostic


class UnavailableClient:
    state = ClientState.UNAVAILABLE
    capabilities = CapabilityReport(False, "Client integration is unavailable in this build")

    def __init__(self, kind):
        name = {"native_pc": "Native PC", "ldplayer": "LDPlayer"}[kind]
        self.descriptor = ClientDescriptor(kind, "unavailable", name)

    def open(self):
        return Diagnostic(Code.UNAVAILABLE, "open", self.descriptor.kind, "none",
                          self.capabilities.reason)

    def read_frame(self, request, cancellation):
        return Diagnostic(Code.UNSUPPORTED, "read_frame", self.descriptor.kind, "none",
                          self.capabilities.reason)

    def close(self):
        pass
