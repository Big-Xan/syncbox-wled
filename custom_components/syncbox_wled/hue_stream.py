"""Minimal Philips Hue Entertainment streaming client (DTLS 1.2, PSK, AES-128-GCM).

Pure Python on top of ``cryptography`` (already shipped with Home Assistant), so no
compiled DTLS dependency is needed. Implements only what the Hue bridge requires:
cipher suite TLS_PSK_WITH_AES_128_GCM_SHA256 (0x00A8), no fragmentation of our own
messages, no renegotiation, no resumption.

Usage (blocking; run the handshake in an executor):

    s = HueStream(bridge_ip, app_key, client_key_hex, config_id)
    s.connect()                       # bridge must already have the area started
    s.send({0: (255, 0, 0), 1: (0, 0, 255)})
    s.close()
"""
from __future__ import annotations

import hashlib
import hmac
import os
import socket
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PORT = 2100
VERSION = b"\xfe\xfd"  # DTLS 1.2
SUITE = 0x00A8         # TLS_PSK_WITH_AES_128_GCM_SHA256

CT_CCS, CT_ALERT, CT_HANDSHAKE, CT_APP = 20, 21, 22, 23
HT_CLIENT_HELLO, HT_SERVER_HELLO, HT_HELLO_VERIFY = 1, 2, 3
HT_SERVER_KEY_EXCHANGE, HT_SERVER_HELLO_DONE = 12, 14
HT_CLIENT_KEY_EXCHANGE, HT_FINISHED = 16, 20


class HueStreamError(Exception):
    pass


def _prf(secret: bytes, label: bytes, seed: bytes, size: int) -> bytes:
    """TLS 1.2 PRF with SHA-256."""
    seed = label + seed
    out, a = b"", seed
    while len(out) < size:
        a = hmac.new(secret, a, hashlib.sha256).digest()
        out += hmac.new(secret, a + seed, hashlib.sha256).digest()
    return out[:size]


def _u24(n: int) -> bytes:
    return n.to_bytes(3, "big")


class HueStream:
    def __init__(self, host: str, app_key: str, client_key_hex: str, config_id: str, timeout: float = 3.0) -> None:
        self.host = host
        self.identity = app_key.encode()
        self.psk = bytes.fromhex(client_key_hex)
        self.config_id = config_id.encode()
        self.timeout = timeout
        self.sock: socket.socket | None = None
        self._epoch = 0
        self._seq = 0
        self._msg_seq = 0
        self._transcript = b""
        self._key: AESGCM | None = None
        self._iv = b""
        self._stream_seq = 0

    # ------------------------------------------------------------- records
    def _record(self, ctype: int, payload: bytes) -> bytes:
        seq48 = self._seq.to_bytes(6, "big")
        self._seq += 1
        hdr_epoch = struct.pack(">H", self._epoch) + seq48
        if self._key is not None and self._epoch > 0:
            explicit = hdr_epoch  # 8 bytes, unique per record
            aad = hdr_epoch + bytes([ctype]) + VERSION + struct.pack(">H", len(payload))
            payload = explicit + self._key.encrypt(self._iv + explicit, payload, aad)
        return bytes([ctype]) + VERSION + hdr_epoch + struct.pack(">H", len(payload)) + payload

    def _handshake(self, htype: int, body: bytes, *, hash_it: bool = True) -> bytes:
        msg = bytes([htype]) + _u24(len(body)) + struct.pack(">H", self._msg_seq) + _u24(0) + _u24(len(body)) + body
        self._msg_seq += 1
        if hash_it:
            self._transcript += msg
        return msg

    def _recv_records(self) -> list[tuple[int, int, bytes, bytes]]:
        """(content_type, epoch, fragment, epoch+seq header bytes)"""
        data = self.sock.recv(4096)  # type: ignore[union-attr]
        out, i = [], 0
        while i + 13 <= len(data):
            ctype = data[i]
            epoch = struct.unpack(">H", data[i + 3:i + 5])[0]
            ln = struct.unpack(">H", data[i + 11:i + 13])[0]
            out.append((ctype, epoch, data[i + 13:i + 13 + ln], data[i + 3:i + 11]))
            i += 13 + ln
        return out

    @staticmethod
    def _split_handshakes(frag: bytes) -> list[tuple[int, bytes, bytes]]:
        msgs, i = [], 0
        while i + 12 <= len(frag):
            htype = frag[i]
            ln = int.from_bytes(frag[i + 1:i + 4], "big")
            msgs.append((htype, frag[i + 12:i + 12 + ln], frag[i:i + 12 + ln]))
            i += 12 + ln
        return msgs

    # ------------------------------------------------------------- handshake
    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect((self.host, PORT))

        client_random = os.urandom(32)

        def client_hello(cookie: bytes) -> bytes:
            return (VERSION + client_random + b"\x00" + bytes([len(cookie)]) + cookie
                    + struct.pack(">HH", 2, SUITE) + b"\x01\x00")

        # Flight 1: ClientHello without cookie (not part of the transcript)
        self.sock.send(self._record(CT_HANDSHAKE, self._handshake(HT_CLIENT_HELLO, client_hello(b""), hash_it=False)))
        cookie = None
        for ctype, _, frag, _h in self._recv_records():
            for htype, body, _raw in self._split_handshakes(frag) if ctype == CT_HANDSHAKE else []:
                if htype == HT_HELLO_VERIFY:
                    cookie = body[3:3 + body[2]]
        if cookie is None:
            raise HueStreamError("no HelloVerifyRequest from bridge")

        # Flight 3: ClientHello with cookie (transcript starts here)
        self.sock.send(self._record(CT_HANDSHAKE, self._handshake(HT_CLIENT_HELLO, client_hello(cookie))))

        server_random, done = None, False
        while not done:
            for ctype, _, frag, _h in self._recv_records():
                if ctype == CT_ALERT:
                    raise HueStreamError(f"bridge alert {frag.hex()}")
                if ctype != CT_HANDSHAKE:
                    continue
                for htype, body, raw in self._split_handshakes(frag):
                    self._transcript += raw
                    if htype == HT_SERVER_HELLO:
                        server_random = body[2:34]
                        sid_len = body[34]
                        suite = struct.unpack(">H", body[35 + sid_len:37 + sid_len])[0]
                        if suite != SUITE:
                            raise HueStreamError(f"unexpected cipher suite {suite:#06x}")
                    elif htype == HT_SERVER_HELLO_DONE:
                        done = True
        if server_random is None:
            raise HueStreamError("no ServerHello")

        # Keys (RFC 4279 PSK premaster, RFC 5246 PRF)
        n = len(self.psk)
        premaster = struct.pack(">H", n) + bytes(n) + struct.pack(">H", n) + self.psk
        master = _prf(premaster, b"master secret", client_random + server_random, 48)
        kb = _prf(master, b"key expansion", server_random + client_random, 40)
        client_key, server_key, client_iv, server_iv = kb[0:16], kb[16:32], kb[32:36], kb[36:40]

        # Flight 5: ClientKeyExchange, ChangeCipherSpec, Finished
        cke = self._handshake(HT_CLIENT_KEY_EXCHANGE, struct.pack(">H", len(self.identity)) + self.identity)
        self.sock.send(self._record(CT_HANDSHAKE, cke))
        self.sock.send(self._record(CT_CCS, b"\x01"))
        self._epoch, self._seq = 1, 0
        self._key, self._iv = AESGCM(client_key), client_iv
        verify = _prf(master, b"client finished", hashlib.sha256(self._transcript).digest(), 12)
        self.sock.send(self._record(CT_HANDSHAKE, self._handshake(HT_FINISHED, verify)))

        # Flight 6: server ChangeCipherSpec + encrypted Finished -> verify it
        client_finished_hash = hashlib.sha256(self._transcript).digest()
        expected = _prf(master, b"server finished", client_finished_hash, 12)
        server_aead = AESGCM(server_key)
        for _ in range(4):
            for ctype, epoch, frag, hdr in self._recv_records():
                if ctype == CT_ALERT:
                    raise HueStreamError(f"bridge alert {frag.hex()} (wrong app key / clientkey?)")
                if ctype == CT_HANDSHAKE and epoch == 1:
                    plain_len = len(frag) - 8 - 16
                    aad = hdr + bytes([ctype]) + VERSION + struct.pack(">H", plain_len)
                    try:
                        plain = server_aead.decrypt(server_iv + frag[:8], frag[8:], aad)
                    except Exception as err:  # noqa: BLE001
                        raise HueStreamError("could not decrypt server Finished (bad key)") from err
                    if plain[0] != HT_FINISHED or plain[12:24] != expected:
                        raise HueStreamError("server Finished did not verify")
                    return
        raise HueStreamError("handshake did not complete")

    # ------------------------------------------------------------- streaming
    def send(self, channels: dict[int, tuple[int, int, int]]) -> None:
        """Send one frame. Colours are 8-bit RGB; sent as 16-bit."""
        self._stream_seq = (self._stream_seq + 1) & 0xFF
        msg = bytearray(b"HueStream\x02\x00" + bytes([self._stream_seq]) + b"\x00\x00\x00\x00")
        msg += self.config_id
        for ch, (r, g, b) in channels.items():
            msg += bytes([ch]) + struct.pack(">HHH", r * 257, g * 257, b * 257)
        self.sock.send(self._record(CT_APP, bytes(msg)))  # type: ignore[union-attr]

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.send(self._record(CT_ALERT, b"\x01\x00"))  # close_notify
            except OSError:
                pass
            self.sock.close()
            self.sock = None
