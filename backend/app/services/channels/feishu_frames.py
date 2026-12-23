"""Feishu's pbbp2 wire format. Only the connection owns partial messages."""

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol, cast

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory, text_format
from google.protobuf.message import DecodeError

MAX_PAYLOAD = 1_000_000
MAX_PARTS = 128
MAX_PENDING = 16


class FrameError(ValueError):
    """The peer sent an invalid or oversized frame."""


class _Header(Protocol):
    key: str
    value: str


class _Headers(Protocol):
    def add(self, *, key: str, value: str) -> _Header: ...
    def __iter__(self) -> Iterator[_Header]: ...


class Frame(Protocol):
    service: int
    method: int
    headers: _Headers
    payload: bytes

    def ParseFromString(self, data: bytes) -> int: ...
    def SerializeToString(self) -> bytes: ...
    def IsInitialized(self) -> bool: ...


# Wire numbers from larksuite/oapi-sdk-python, ws/pb/pbbp2_pb2.py. Keep the
# received frame for the ACK so unknown fields and correlation IDs survive.
_SCHEMA = """
name: "agenticos/feishu.proto" package: "agenticos.feishu" syntax: "proto2"
message_type {
  name: "Header"
  field { name: "key" number: 1 type: TYPE_STRING label: LABEL_REQUIRED }
  field { name: "value" number: 2 type: TYPE_STRING label: LABEL_REQUIRED }
}
message_type {
  name: "Frame"
  field { name: "seq_id" number: 1 type: TYPE_UINT64 label: LABEL_REQUIRED }
  field { name: "log_id" number: 2 type: TYPE_UINT64 label: LABEL_REQUIRED }
  field { name: "service" number: 3 type: TYPE_INT32 label: LABEL_REQUIRED }
  field { name: "method" number: 4 type: TYPE_INT32 label: LABEL_REQUIRED }
  field { name: "headers" number: 5 type: TYPE_MESSAGE type_name: "Header" label: LABEL_REPEATED }
  field { name: "payload" number: 8 type: TYPE_BYTES label: LABEL_OPTIONAL }
}
"""
_FILE = message_factory.GetMessageClass(
    descriptor_pb2.DESCRIPTOR.message_types_by_name["FileDescriptorProto"]
)
_DESCRIPTOR = descriptor_pool.Default().Add(text_format.Parse(_SCHEMA, _FILE()))
_FRAME = message_factory.GetMessageClass(_DESCRIPTOR.message_types_by_name["Frame"])


def ping(service: int) -> bytes:
    frame = _FRAME(seq_id=0, log_id=0, service=service, method=0)
    frame.headers.add(key="type", value="ping")
    return frame.SerializeToString()


def parse(raw: str | bytes) -> Frame:
    if not isinstance(raw, bytes):
        raise FrameError("expected a binary frame")
    frame = cast(Frame, _FRAME())
    try:
        frame.ParseFromString(raw)
    except DecodeError:
        raise FrameError("invalid protobuf") from None
    if not frame.IsInitialized() or frame.method not in (0, 1):
        raise FrameError("invalid frame")
    return frame


def reply(frame: Frame, code: int, elapsed_ms: int) -> bytes:
    frame.headers.add(key="biz_rt", value=str(elapsed_ms))
    frame.payload = json.dumps({"code": code}).encode()
    return frame.SerializeToString()


@dataclass
class _Parts:
    count: int
    expires: float
    chunks: dict[int, bytes] = field(default_factory=dict)
    size: int = 0


class Fragments:
    """Bound both incomplete deliveries and their aggregate memory per connection."""

    def __init__(self) -> None:
        self._pending: dict[str, _Parts] = {}

    def assemble(self, headers: dict[str, str], payload: bytes) -> bytes | None:
        key = headers.get("message_id")
        count, seq = int(headers.get("sum", "1")), int(headers.get("seq", "0"))
        if not key or not 0 <= seq < count <= MAX_PARTS or len(payload) > MAX_PAYLOAD:
            raise FrameError("invalid message or fragment limits")
        if count == 1:
            return payload
        now = time.monotonic()
        self._pending = {k: p for k, p in self._pending.items() if p.expires > now}
        if key not in self._pending and len(self._pending) >= MAX_PENDING:
            raise FrameError("too many incomplete messages")
        parts = self._pending.setdefault(key, _Parts(count, now + 5))
        if parts.count != count or parts.chunks.get(seq, payload) != payload:
            raise FrameError("conflicting fragments")
        if seq not in parts.chunks:
            parts.size += len(payload)
            if parts.size > MAX_PAYLOAD:
                raise FrameError("message too large")
            parts.chunks[seq] = payload
        if len(parts.chunks) < count:
            return None
        del self._pending[key]
        return b"".join(parts.chunks[i] for i in range(count))
