"QuY trình đóng , mở , đọc , đọc , nhận cấc gói"


from __future__ import annotations

import socket
import struct
import time
from datetime import datetime , timezone
"Lưu tgian lúc nhận hoặc gửi tin"
from typing import Annotated , Literal
"annotated : gắn quy tắc , Lit : gắn giá trị cho phép"
from uuid import UUID
"Tạo mã riêng cho device tin nhắn , ..... -> phân biệt trùng nhau"

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
"Kiểm tra"

VERSION = 2
"giúp lọc những thiết bị dùng giao thức tương thích"
Max_header = 8192
"Giới hạn 8 KiB cho header TCP dạng văn bản"
Chunk_Size = 64*1024
"Gửi file , chia file thành các khối 64 "
Max_message = 16*1024
"nội dung tnhan tối đa 16384byte sau mã hóa UTF-8"
IO_TIMEOUT = 6.0
"giúp thoát khỏi hệ thống khi bên gửi một frame TCP rồi dừng"
MAX_DATAGRAM = 2048
"đặt giới hạn 2 KiB cho một gói UDP"
Port = Annotated[int , Field(ge = 1 , le = 65535)]
"cổng nằm từ 1 -> 65355"
PresenceStatus = Literal["online", "away"]
Avatar = Literal["teal", "blue", "amber", "rose"]
"Bốn màu cho ava"
DEFAULT_AVATAR: Avatar = "rose"

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")
"Lấy giờ hiện tại theo UTC . độ chính xác mili giây"

class ProtocolError(ValueError):
    pass

"Gửi gói UDP để báo là đang online hay away"
class Presence(BaseModel):
    model_config = ConfigDict(extra="forbid" , strict = True , str_strip_whitespace = True)

    name: str = Field(min_length = 1 , max_length = 40)
    tcp_port: Port
    status: PresenceStatus

    @field_validator("name")
    @classmethod
    def visible_name(identity_class , value: str)->str:
        if not value.isprintable():
            raise ValueError("Use a printable display name")
        if "|" in value:
            raise ValueError("Display name cannot contain '|'")
        return value

class Identity(Presence):
    version: Literal[2] = VERSION
    peer_id: UUID
    avatar: Avatar = DEFAULT_AVATAR

def encode_presence(presence : Presence) -> bytes:
    return f"HELLO|{presence.name}|{presence.tcp_port}|{presence.status}".encode("utf-8")

def decode_presence(packet: bytes) -> Presence:
    if not 0 < len(packet) <= MAX_DATAGRAM:
        raise ProtocolError("Invalid presence size")
    try:
        kind, name, port, status = packet.decode("utf-8").split("|")
        if kind != "HELLO" or not port.isascii() or not port.isdecimal() or len(port) > 5:
            raise ProtocolError("Invalid presence fields")
        return Presence(name=name, tcp_port=int(port), status=status)
    except ValueError as exc:
        raise ProtocolError("Invalid presence") from exc
    "Đọc bản tin UDP dạng HELLO|tên|cổng TCP|trạng thái"

class Frame(BaseModel):
    model_config = ConfigDict(extra = "forbid" , strict = True)
    version: Literal[2] = VERSION
    body_length: Literal[0] = 0

SessionMode = Literal["chat", "file", "discovery"]

class Hello(Identity):
    type: Literal["WASSUP"] = "WASSUP"
    body_length: Literal[0] = 0
    mode: SessionMode
    session_id : UUID
    "Frame WASSUP được trao đổi sau khi mở kết nối TCP."

class ChatMessage(Frame):
    type: Literal["chat_message"] = "chat_message"
    message_id: UUID
    body_length: int = Field(ge=1, le=Max_message)


class ChatAck(Frame):
    type: Literal["chat_ack"] = "chat_ack"
    message_id: UUID


class Bye(Frame):
    type: Literal["bye"] = "bye"


class FileStart(Frame):
    type: Literal["file_start"] = "file_start"
    file_id: UUID
    filename: str = Field(min_length=1, max_length=240)
    size: int = Field(ge=0, le=2**40)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FileChunk(Frame):
    type: Literal["file_chunk"] = "file_chunk"
    file_id: UUID
    body_length: int = Field(ge=1, le=Chunk_Size)


class FileReady(Frame):
    type: Literal["file_ready"] = "file_ready"
    file_id: UUID


class FileEnd(Frame):
    type: Literal["file_end"] = "file_end"
    file_id: UUID


class FileAck(Frame):
    type: Literal["file_ack"] = "file_ack"
    file_id: UUID


class FileError(Frame):
    type: Literal["file_error"] = "file_error"
    file_id: UUID
    reason: Literal["invalid_filename", "file_limit", "integrity", "storage", "interrupted", "busy"]

Header = Hello | ChatMessage | ChatAck | Bye | FileStart | FileChunk | FileReady | FileEnd | FileAck | FileError
HEADERS = TypeAdapter(Annotated[Header , Field(discriminator="type")])
"Pydantic nhìn vào type để chọn lớp"

# Mọi header dùng type|version|body_length trước các trường riêng.
HEADER_FIELDS = {
    "WASSUP": ("mode", "session_id", "peer_id", "name", "tcp_port", "status", "avatar"),
    "chat_message": ("message_id",),
    "chat_ack": ("message_id",),
    "bye": (),
    "file_start": ("file_id", "filename", "size", "sha256"),
    "file_chunk": ("file_id",),
    "file_ready": ("file_id",),
    "file_end": ("file_id",),
    "file_ack": ("file_id",),
    "file_error": ("file_id", "reason"),
}
INTEGER_FIELDS = {"version", "body_length", "tcp_port", "size"}
UUID_FIELDS = {"session_id", "peer_id", "message_id", "file_id"}
TEXT_FIELDS = {"name", "filename"}


def encode_header(frame: Header) -> bytes:
    fields = ("type", "version", "body_length", *HEADER_FIELDS[frame.type])
    parts = []
    for field in fields:
        value = str(getattr(frame, field))
        if field in TEXT_FIELDS:
            value = value.replace("%", "%25").replace("|", "%7C")
        parts.append(value)
    return "|".join(parts).encode("utf-8")


def decode_header(raw: bytes) -> Header:
    try:
        parts = raw.decode("utf-8").split("|")
        fields = ("type", "version", "body_length", *HEADER_FIELDS[parts[0]])
        if len(parts) != len(fields):
            raise ValueError("Incorrect number of header fields")
        values: dict[str, str | int | UUID] = {}
        for field, value in zip(fields, parts):
            if field in INTEGER_FIELDS:
                if len(value) > 13 or not value.isascii() or not value.isdecimal():
                    raise ValueError("Expected an unsigned decimal field")
                values[field] = int(value)
            elif field in UUID_FIELDS:
                values[field] = UUID(value)
            elif field in TEXT_FIELDS:
                values[field] = value.replace("%7C", "|").replace("%25", "%")
            else:
                values[field] = value
        return HEADERS.validate_python(values)
    except (KeyError, ValueError) as exc:
        raise ProtocolError("Invalid frame header") from exc


def recv_exact(sock : socket.socket , length: int , * , idle : bool = False) -> bytes:
    "Đọc dữ liệu cần đọc trong frame theo số byte , idle dùng để tiếp tục chờ tin nhắn bên kia"
    "Dữ liu gửi đi đc bâm ra thành các segment nhỏ(tùy) nên hàm dùng để đọc những dữ liệu theo segment rồi ghép lại hoàn chỉnh"
    if not 0 <= length <= Chunk_Size:
        raise ProtocolError("Invalid section length")
    result = bytearray()
    deadline = time.monotonic() + IO_TIMEOUT
    original_timeout = sock.gettimeout()
    try:
        while len(result) < length:
            if not idle:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Frame read timed out")
                timeout = remaining
                if original_timeout is not None:
                    timeout = min(original_timeout, remaining)
                sock.settimeout(timeout)
            try:
                block = sock.recv(length - len(result))
            except socket.timeout:
                # Chưa có byte đầu tiên: tiếp tục chờ nếu được phép idle.
                if idle or time.monotonic() < deadline:
                    continue
                raise TimeoutError("Frame read timed out") from None
            if not block:
                raise EOFError("Connection closed during read")
            result.extend(block)
            if idle:
                deadline = time.monotonic() + IO_TIMEOUT
                idle = False
    finally:
        sock.settimeout(original_timeout)
    return bytes(result)

def read_frame(sock: socket.socket, *, idle: bool = False) -> tuple[Header, bytes]:
    (length,) = struct.unpack("!I", recv_exact(sock, 4, idle=idle))
    if not 0 < length <= Max_header:
        raise ProtocolError("Invalid header length")
    frame = decode_header(recv_exact(sock, length))
    body = recv_exact(sock, frame.body_length)
    return frame, body

def send_frame(sock: socket.socket , frame: Header, body : bytes = b"") -> None:
    if frame.body_length != len(body):
        raise ProtocolError("Payload length dont match header")
    header = encode_header(frame)
    if len(header) > Max_header:
        raise ProtocolError("Header too large")
    sock.sendall(struct.pack("!I", len(header)) + header + body)

def message_body(text : str) -> bytes:
    try:
        body = text.encode("utf-8")
    except UnicodeError as exc:
        raise ProtocolError("message_invalid") from exc
    if not text.strip():
        raise ProtocolError("message_empty")
    if len(body) > Max_message:
        raise ProtocolError("message_limit")
    return body
