"""
UDP socket for SRS FEC communication.
Opens a fresh socket per exchange and closes it immediately after,
so the Qt app can always reclaim port 6007 when needed.
Blocking I/O runs in a thread-pool executor to stay uvloop-compatible.
"""
import asyncio
import socket
import logging

log = logging.getLogger(__name__)

RECV_TIMEOUT = 3.0  # seconds
BIND_PORT    = 6007  # must match fec_port in the FEC config


def _blocking_send_recv(data: bytes, dest_ip: str, dest_port: int,
                        bind_port: int, timeout: float) -> bytes | None:
    """Open socket, send, receive reply, close — all blocking, runs in executor."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except AttributeError:
            pass
        s.settimeout(timeout)
        s.bind(("", bind_port))
        s.sendto(data, (dest_ip, dest_port))
        try:
            reply, _ = s.recvfrom(4096)
            return reply
        except socket.timeout:
            log.warning("Timeout waiting for reply from %s:%d", dest_ip, dest_port)
            return None
    finally:
        s.close()


def _blocking_send_only(data: bytes, dest_ip: str, dest_port: int):
    """Fire-and-forget — no bind, no reply expected (used for broadcast ACQ)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.sendto(data, (dest_ip, dest_port))
    finally:
        s.close()


class FECSocket:
    def __init__(self, bind_port: int = BIND_PORT):
        self._bind_port = bind_port
        self._lock = asyncio.Lock()

    async def send_recv(self, data: bytes, dest_ip: str, dest_port: int) -> bytes | None:
        loop = asyncio.get_event_loop()
        async with self._lock:
            return await loop.run_in_executor(
                None,
                _blocking_send_recv,
                data, dest_ip, dest_port, self._bind_port, RECV_TIMEOUT,
            )

    async def send_only(self, data: bytes, dest_ip: str, dest_port: int):
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None, _blocking_send_only, data, dest_ip, dest_port,
        )


_fec_socket: FECSocket | None = None


def get_fec_socket() -> FECSocket:
    global _fec_socket
    if _fec_socket is None:
        _fec_socket = FECSocket()
    return _fec_socket
