"""
UDP command socket for SRS FECs.

A fresh socket is opened per exchange and closed right after, so that vmmsc can use the reply port
when this program is idle. One process-wide lock covers every exchange, including the three-step
I2C reads, so commands can never overlap.
"""
import asyncio
import logging
import socket
import threading
import time

from core.command_log import command_log
from core.settings import settings

log = logging.getLogger(__name__)

MIN_REPLY_SIZE = 16     # same check as FECConfigModule::CheckIpPortSize

# Re-entrant: a multi-step transaction holds it around several exchanges.
command_lock = threading.RLock()


def exchange(data: bytes, dest_ip: str, dest_port: int) -> bytes | None:
    """
    Send one command and return the reply, or None on timeout. Blocking.
    Datagrams from any other address or port are ignored.
    """
    fec_port, dest_port = dest_port, dest_port + settings.port_offset
    with command_lock, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        try:
            s.bind(("", settings.reply_port))
            s.sendto(data, (dest_ip, dest_port))
        except OSError as exc:
            log.error("Cannot send to %s:%d: %s", dest_ip, dest_port, exc)
            command_log.record("error", dest_ip, fec_port, data, f"not sent: {exc}")
            return None
        command_log.record("send", dest_ip, fec_port, data)
        deadline = time.monotonic() + settings.reply_timeout
        while (remaining := deadline - time.monotonic()) > 0:
            s.settimeout(remaining)
            try:
                reply, (ip, port) = s.recvfrom(4096)
            except TimeoutError:
                break
            except OSError as exc:      # e.g. ICMP port unreachable
                log.warning("No reply from %s:%d: %s", dest_ip, dest_port, exc)
                command_log.record("error", dest_ip, fec_port, note=f"no reply: {exc}")
                return None
            if port == dest_port and ip == dest_ip and len(reply) >= MIN_REPLY_SIZE:
                command_log.record("reply", dest_ip, fec_port, reply)
                return reply
            log.debug("Ignored %d-byte datagram from %s:%d", len(reply), ip, port)
        log.warning("Timeout waiting for reply from %s:%d", dest_ip, dest_port)
        command_log.record("timeout", dest_ip, fec_port, note=f"no reply in {settings.reply_timeout:g} s")
        return None


class FECSocket:
    """Async wrapper: runs the blocking exchange in a worker thread."""

    async def send_recv(self, data: bytes, dest_ip: str, dest_port: int) -> bytes | None:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, exchange, data, dest_ip, dest_port)


_fec_socket = FECSocket()


def get_fec_socket() -> FECSocket:
    return _fec_socket
