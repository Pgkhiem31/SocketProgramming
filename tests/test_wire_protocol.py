import json
import socket
import struct
import unittest
from datetime import datetime
from unittest.mock import Mock, patch
from uuid import uuid4

from backend import wire_protocol as wire


class WireProtocolTests(unittest.TestCase):
    def test_now_has_millisecond_precision(self):
        timestamp = wire.now()
        self.assertIsNotNone(datetime.fromisoformat(timestamp).tzinfo)
        self.assertEqual(len(timestamp.split(".")[1].split("+")[0]), 3)

    def test_presence_roundtrip_and_exact_utf8_format(self):
        for name in ("Bình", "An%7C%25"):
            with self.subTest(name=name):
                presence = wire.Presence(name=name, tcp_port=5000, status="online")
                packet = f"HELLO|{name}|5000|online".encode("utf-8")
                self.assertEqual(wire.encode_presence(presence), packet)
                self.assertEqual(wire.decode_presence(packet), presence)

        with self.assertRaisesRegex(ValueError, "Display name cannot contain"):
            wire.Presence(name="An|Binh", tcp_port=5000, status="online")

    def test_invalid_udp_presence(self):
        for packet in (
            b"", bytes(wire.MAX_DATAGRAM + 1), b"HELLO|An|5000", b"BYE|An|5000|online",
            b"HELLO||5000|online", b"HELLO|An|0|online", b"HELLO|An|65536|online",
            b"HELLO|An|+5000|online", b"HELLO|An|5000|offline",
            b"HELLO|An|5000|online|extra", b"HELLO|\xff|5000|online",
        ):
            with self.subTest(packet=packet[:50]), self.assertRaises(wire.ProtocolError):
                wire.decode_presence(packet)

    def test_message_body_limits_and_unicode(self):
        self.assertEqual(wire.message_body("Xin chào"), "Xin chào".encode())
        self.assertEqual(len(wire.message_body("a" * wire.Max_message)), wire.Max_message)
        for text in ("   ", "a" * (wire.Max_message + 1), "\ud800"):
            with self.subTest(text=text[:10]), self.assertRaises(wire.ProtocolError):
                wire.message_body(text)

    def test_tcp_roundtrip(self):
        body = wire.message_body("Xin chào")
        for frame, payload in (
            (wire.Bye(), b""),
            (wire.ChatMessage(message_id=uuid4(), body_length=len(body)), body),
            (wire.FileChunk(file_id=uuid4(), body_length=1024), b"x" * 1024),
        ):
            sender, receiver = socket.socketpair()
            with self.subTest(frame=frame.type), sender, receiver:
                wire.send_frame(sender, frame, payload)
                self.assertEqual(wire.read_frame(receiver), (frame, payload))

    def read_raw_header(self, raw):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(struct.pack("!I", len(raw)) + raw)
            return wire.read_frame(receiver)

    def test_tcp_identity_frame_uses_wassup_for_each_mode(self):
        for mode in ("chat", "file", "discovery"):
            with self.subTest(mode=mode):
                frame = wire.Hello(
                    peer_id=uuid4(), name="An", tcp_port=5000, status="online",
                    mode=mode, session_id=uuid4(),
                )
                sender = Mock()
                wire.send_frame(sender, frame)
                packet = sender.sendall.call_args.args[0]
                raw_header = packet[4:]
                header = json.loads(raw_header)
                self.assertEqual(header["type"], "WASSUP")
                self.assertEqual(header["avatar"], "rose")
                self.assertEqual(self.read_raw_header(raw_header), (frame, b""))

    def test_invalid_tcp_headers(self):
        for header in (
            [], {},
            {"type": "bye", "version": True, "body_length": 0},
            {"type": "bye", "version": 1, "body_length": False},
            {"type": "bye", "version": 1},
            {"type": "unknown", "version": 1, "body_length": 0},
        ):
            with self.subTest(header=header), self.assertRaises(wire.ProtocolError):
                self.read_raw_header(json.dumps(header).encode())

    def test_maximum_header_size_is_accepted(self):
        raw = wire.Bye().model_dump_json().encode()
        raw += b" " * (wire.Max_header - len(raw))
        self.assertEqual(self.read_raw_header(raw), (wire.Bye(), b""))

    def test_send_rejects_mismatched_payload(self):
        with self.assertRaises(wire.ProtocolError):
            wire.send_frame(None, wire.Bye(), b"unexpected")

    def test_read_timeout_restores_socket_timeout(self):
        sender, receiver = socket.socketpair()
        with sender, receiver, patch.object(wire, "IO_TIMEOUT", 0.03):
            for original_timeout in (None, 0.01):
                receiver.settimeout(original_timeout)
                with self.subTest(timeout=original_timeout), self.assertRaises(TimeoutError):
                    wire.recv_exact(receiver, 1)
                self.assertEqual(receiver.gettimeout(), original_timeout)

    def test_idle_waits_then_reads_fragmented_data(self):
        sock = Mock()
        sock.gettimeout.return_value = 0.01
        sock.recv.side_effect = [socket.timeout(), b"a", b"b"]
        self.assertEqual(wire.recv_exact(sock, 2, idle=True), b"ab")

    def test_partial_read_times_out_and_closed_socket_raises_eof(self):
        sender, receiver = socket.socketpair()
        with sender, receiver, patch.object(wire, "IO_TIMEOUT", 0.03):
            sender.sendall(b"a")
            receiver.settimeout(0.01)
            with self.assertRaises(TimeoutError):
                wire.recv_exact(receiver, 2)
            sender.close()
            with self.assertRaises(EOFError):
                wire.recv_exact(receiver, 1)


if __name__ == "__main__":
    unittest.main()
