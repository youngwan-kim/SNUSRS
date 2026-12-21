"""
Minimal pcapng writer. SRS payloads are wrapped in Ethernet/IPv4/UDP headers (link type 1), so the
files look like a tcpdump capture and can be read by Wireshark, Scripts/debug_packet.py and
vmm-sdat. MAC addresses are dummies; IP addresses, ports and payload are the real ones.
"""
import ipaddress
import struct

LINKTYPE_ETHERNET = 1
SNAPLEN = 262144      # largest packet kept; 0 ("no limit") makes libpcap on macOS refuse every packet
_ETHERNET = bytes.fromhex("020000000001" "020000000002" "0800")


def file_header() -> bytes:
    """Section header block and interface description block."""
    section = struct.pack("<IIIHHqI", 0x0A0D0D0A, 28, 0x1A2B3C4D, 1, 0, -1, 28)
    interface = struct.pack("<IIHHII", 0x00000001, 20, LINKTYPE_ETHERNET, 0, SNAPLEN, 20)
    return section + interface


def _checksum(header: bytes) -> int:
    total = sum(struct.unpack(f">{len(header) // 2}H", header))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def udp_packet(payload: bytes, src: tuple[str, int], dst: tuple[str, int]) -> bytes:
    """Ethernet + IPv4 + UDP around a payload. The UDP checksum is 0 (not used)."""
    udp = struct.pack(">HHHH", src[1], dst[1], 8 + len(payload), 0)
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 28 + len(payload), 0, 0x4000, 64, 17, 0,
                     ipaddress.IPv4Address(src[0]).packed, ipaddress.IPv4Address(dst[0]).packed)
    ip = ip[:10] + struct.pack(">H", _checksum(ip)) + ip[12:]
    return _ETHERNET + ip + udp + payload


def packet_block(time_us: int, packet: bytes) -> bytes:
    """Enhanced packet block."""
    padded = packet + b"\0" * (-len(packet) % 4)
    length = 32 + len(padded)
    return (struct.pack("<IIIIIII", 0x00000006, length, 0, time_us >> 32, time_us & 0xFFFFFFFF,
                        len(packet), len(packet))
            + padded + struct.pack("<I", length))
