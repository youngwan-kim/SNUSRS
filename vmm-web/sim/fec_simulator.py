"""
Simulated SRS FEC for tests and demonstrations without hardware.

Answers the slow-control commands on localhost. While ACQ is on it sends hits of simulated chips
(see chips.py), as needed to try the calibrations, or replays the data frames of a capture file.
Run it next to a server started with SNUSRS_REPLY_PORT=16007, because the simulated FEC itself
needs port 6007:

    python sim/fec_simulator.py [capture.pcapng]
    python sim/fec_simulator.py --case source       # cases: see scenarios.py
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
sys.path[:0] = [str(REPO / "Scripts"), str(REPO / "vmm-web")]
from debug_packet import extract_udp, open_capture  # noqa: E402
from sim import scenarios  # noqa: E402
from sim.chips import TEMPERATURE_MV as ADC_MV, Detector  # noqa: E402

PORT_VMMAPP, PORT_S6, PORT_VMMASIC, PORT_I2C, PORT_FEC = 6600, 6602, 6603, 6604, 6007
REG_ACQ, REG_LINK = 15, 16
FIRMWARE, MAC = 0x00010203, (0x00504F, 0x112233)     # FEC system registers
HYBRID_FIRMWARE = 0x48594201
HYBRID_OF_I2C_LINE = [3, 2, 1, 0, 7, 6, 5, 4]
TICK_S = 0.01


def load_frames(path: str) -> list[bytes]:
    payloads = (extract_udp(link, packet, 6006) for link, packet in open_capture(path))
    return [p for p in payloads if p is not None]


class FecSimulator:
    def __init__(self, frames=(), ip="127.0.0.1", data_port=6006, rate_hz=200.0, loop=True,
                 port_offset=0):
        self.frames, self.loop = list(frames), loop
        self.data_address = (ip, data_port)
        self.fec_id = int(ip.rsplit(".", 1)[1]) & 0xF
        self.period = 1 / rate_hz
        self.links = 0x00000005         # hybrid 0 linked
        self.detector = Detector()
        self.registers: dict[int, int] = {}     # last value written to each VMMAPP register
        self.received: list[tuple[int, bytes]] = []     # every command: (port, datagram)
        self.mute: set[int] = set()     # ports that do not answer
        self.sent_frames = 0
        self.counter = 0
        self._acq, self._closed = threading.Event(), threading.Event()
        self._switched = 0.0            # time of the last ACQ on or off
        self._sockets = {}
        for port in (PORT_VMMAPP, PORT_S6, PORT_VMMASIC, PORT_I2C, PORT_FEC):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind((ip, port + port_offset))
            self._sockets[s] = port
        self._threads = [threading.Thread(target=f, daemon=True) for f in (self._serve, self._replay if self.frames else self._simulate)]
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
                    reply = value if isinstance(value, bytes) else data[:16] + struct.pack(">II", 0, value)
                    s.sendto(reply, address)

    def _execute(self, port: int, data: bytes) -> int | bytes:
        if port == PORT_I2C:
            line, address = data[6].bit_length() - 1, data[7] >> 1
            hybrid, reading = HYBRID_OF_I2C_LINE[line], data[7] & 1
            if address in (72, 73):     # ADC of VMM 0, 1
                return round(self.detector.chip(2 * hybrid + address - 72).monitor_mv()) << 4
            if not reading:
                return 0
            if address == 65:
                return HYBRID_FIRMWARE
            if address == 66:
                return hybrid            # geographical position
            if address == 88:           # ID chip, 4 bytes at a time
                return 0x10000000 * (hybrid + 1) + struct.unpack_from(">I", data, 16)[0]
            return 0
        if port == PORT_FEC and data[8] == 0xBB:     # system registers
            addresses = struct.unpack_from(f">{(len(data) - 16) // 4}I", data, 16)
            values = {0: FIRMWARE, 1: MAC[0], 2: MAC[1], 3: 0x7F000001, 10: 0x7F000001}
            return data[:16] + b"".join(struct.pack(">II", a, values.get(a, 0)) for a in addresses)
        if port == PORT_VMMASIC:
            self.detector.configure(data)
        if port == PORT_VMMAPP:
            if data[8] == 0xBB:
                return self.links if struct.unpack_from(">I", data, 16)[0] == REG_LINK else 0
            for offset in range(16, len(data) - 7, 8):
                register, value = struct.unpack_from(">II", data, offset)
                self.registers[register] = value
                if register == REG_ACQ:
                    self._switched = time.monotonic()
                    (self._acq.set if value else self._acq.clear)()
        return 0

    def _send(self, s: socket.socket, frame: bytes):
        """frame: without the frame counter."""
        s.sendto(struct.pack(">I", self.counter) + frame, self.data_address)
        self.counter += 1
        self.sent_frames += 1

    def _simulate(self):
        header = struct.pack(">III", 0x564D3300 | self.fec_id << 4, 0, 0)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
            while not self._closed.is_set():
                self._acq.wait()
                last = self._switched
                on = True
                while on and not self._closed.is_set():
                    time.sleep(TICK_S)
                    on = self.acq_on
                    now = time.monotonic() if on else max(last, self._switched)     # nothing after ACQ off
                    for records in self.detector.records(now - last, self.registers):
                        self._send(s, header + records)
                    last = now

    def _replay(self):
        index = 0
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
            while not self._closed.is_set():
                self._acq.wait()
                if self._closed.is_set() or index >= len(self.frames):
                    time.sleep(0.05)
                    continue
                self._send(s, self.frames[index][4:])
                index += 1
                if self.loop:
                    index %= len(self.frames)
                time.sleep(self.period)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("capture", nargs="?", help="pcapng file to replay instead of simulated chips")
    parser.add_argument("--rate", type=float, default=200, help="frames per second (default 200)")
    parser.add_argument("--case", default="pulser", choices=["pulser", "source", "cosmics", "faulty"],
                        help="what the simulated chips see (default pulser); see sim/scenarios.py")
    args = parser.parse_args()
    simulator = FecSimulator(load_frames(args.capture) if args.capture else [], rate_hz=args.rate)
    source = f"{len(simulator.frames)} recorded frames" if simulator.frames \
        else "simulated chips: " + scenarios.apply(simulator, args.case)
    print(f"Simulated FEC on 127.0.0.1 with {source}. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        simulator.close()
