"""
Simulated SRS FEC for tests and demonstrations without hardware.

Answers the slow-control commands on localhost and, while ACQ is on, replays the data frames of a
capture file. Run it next to a server started with SNUSRS_REPLY_PORT=16007, because the simulated
FEC itself needs port 6007:

    python sim/fec_simulator.py capture.pcapng

It only acknowledges commands; it does not model the chips. Link states and ADC values are fixed.
"""
import argparse
import select
import socket
import struct
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "Scripts"))
from debug_packet import extract_udp, open_capture  # noqa: E402

PORT_VMMAPP, PORT_S6, PORT_VMMASIC, PORT_I2C, PORT_FEC = 6600, 6602, 6603, 6604, 6007
REG_ACQ, REG_LINK = 15, 16
ADC_MV = 660            # about 35 °C


def load_frames(path: str) -> list[bytes]:
    payloads = (extract_udp(link, packet, 6006) for link, packet in open_capture(path))
    return [p for p in payloads if p is not None]


class FecSimulator:
    def __init__(self, frames=(), ip="127.0.0.1", data_port=6006, rate_hz=200.0, loop=True,
                 port_offset=0):
        self.frames, self.loop = list(frames), loop
        self.data_address = (ip, data_port)
        self.period = 1 / rate_hz
        self.links = 0x00000005         # hybrid 0 linked
        self.registers: dict[int, int] = {}     # last value written to each VMMAPP register
        self.received: list[tuple[int, bytes]] = []     # every command: (port, datagram)
        self.mute: set[int] = set()     # ports that do not answer
        self.sent_frames = 0
        self.counter = 0
        self._acq, self._closed = threading.Event(), threading.Event()
        self._sockets = {}
        for port in (PORT_VMMAPP, PORT_S6, PORT_VMMASIC, PORT_I2C, PORT_FEC):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind((ip, port + port_offset))
            self._sockets[s] = port
        self._threads = [threading.Thread(target=f, daemon=True) for f in (self._serve, self._replay)]
        for t in self._threads:
            t.start()

    @property
    def acq_on(self) -> bool:
        return self._acq.is_set()

    def close(self):
        self._closed.set()
        self._acq.set()
        for t in self._threads:
            t.join(2)
        for s in self._sockets:
            s.close()

    def _serve(self):
        while not self._closed.is_set():
            for s in select.select(list(self._sockets), [], [], 0.1)[0]:
                data, address = s.recvfrom(4096)
                port = self._sockets[s]
                self.received.append((port, data))
                value = self._execute(port, data)
                if port not in self.mute:
                    # echo of the header, then status and value words
                    s.sendto(data[:16] + struct.pack(">II", 0, value), address)

    def _execute(self, port: int, data: bytes) -> int:
        if port == PORT_I2C:
            return ADC_MV << 4
        if port == PORT_VMMAPP:
            if data[8] == 0xBB:
                return self.links if struct.unpack_from(">I", data, 16)[0] == REG_LINK else 0
            for offset in range(16, len(data) - 7, 8):
                register, value = struct.unpack_from(">II", data, offset)
                self.registers[register] = value
                if register == REG_ACQ:
                    (self._acq.set if value else self._acq.clear)()
        return 0

    def _replay(self):
        index = 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
            while not self._closed.is_set():
                self._acq.wait()
                if self._closed.is_set() or index >= len(self.frames):
                    time.sleep(0.05)
                    continue
                s.sendto(struct.pack(">I", self.counter) + self.frames[index][4:], self.data_address)
                self.counter += 1
                self.sent_frames += 1
                index += 1
                if self.loop:
                    index %= len(self.frames)
                time.sleep(self.period)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("capture", nargs="?", help="pcapng file to replay while ACQ is on")
    parser.add_argument("--rate", type=float, default=200, help="frames per second (default 200)")
    args = parser.parse_args()
    simulator = FecSimulator(load_frames(args.capture) if args.capture else [], rate_hz=args.rate)
    print(f"Simulated FEC on 127.0.0.1 with {len(simulator.frames)} frames. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        simulator.close()
