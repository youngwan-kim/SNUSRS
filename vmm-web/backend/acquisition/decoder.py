"""
SRS / VMM3a data frame decoder.
Format reference: CalibrationModule::Receive_VMM3_SRS / Parse_VMM3_SRS and vmm3a_srs.lua in vmmsc.

Frame: frame_counter(4) data_id(3) fec_id<<4(1) udp_timestamp(4) offset_overflow(4), then 6-byte records.
Record: data1(4) data2(2). Bit 15 of data2 is 1 for a hit, 0 for a timestamp marker or trigger word.
"""
import struct
from dataclasses import dataclass

import numpy as np

HEADER_SIZE = 16
RECORD_SIZE = 6
ID_DATA = 0x564D33       # "VM3"
ID_NO_DATA = 0x564133    # "VA3"
END_OF_FRAME = 0xFAFAFAFA

_RECORD = np.dtype([("d1", ">u4"), ("d2", ">u2")])

# GRAY_DECODE[gray code] = binary value, for the 12-bit BCID
GRAY_DECODE = np.arange(4096, dtype=np.uint16)
for _shift in (8, 4, 2, 1):
    GRAY_DECODE ^= GRAY_DECODE >> _shift


class NotSRSData(ValueError):
    """The datagram is not a VMM3a data frame."""


@dataclass
class Frame:
    counter: int
    fec_id: int
    n_records: int
    vmm: np.ndarray
    channel: np.ndarray
    adc: np.ndarray
    bcid: np.ndarray
    tdc: np.ndarray
    over_threshold: np.ndarray

    @property
    def n_hits(self) -> int:
        return len(self.vmm)


def decode_frame(data: bytes) -> Frame | None:
    """Decode one datagram. Returns None for an end-of-frame word, raises NotSRSData otherwise."""
    if len(data) >= 4 and struct.unpack_from(">I", data)[0] == END_OF_FRAME:
        return None
    if len(data) < HEADER_SIZE:
        raise NotSRSData(f"{len(data)} bytes is too short")
    counter, word = struct.unpack_from(">II", data)
    if word >> 8 not in (ID_DATA, ID_NO_DATA):
        raise NotSRSData(f"unknown data id 0x{word:08x}")

    n = (len(data) - HEADER_SIZE) // RECORD_SIZE if word >> 8 == ID_DATA else 0
    records = np.frombuffer(data, dtype=_RECORD, count=n, offset=HEADER_SIZE)
    d1 = records["d1"].astype(np.uint32)
    d2 = records["d2"].astype(np.uint32)
    is_hit = d2 >> 15 == 1
    d1, d2 = d1[is_hit], d2[is_hit]
    return Frame(
        counter=counter,
        fec_id=(word & 0xFF) >> 4,
        n_records=n,
        vmm=(d1 >> 22) & 0x1F,
        channel=(d2 >> 8) & 0x3F,
        adc=(d1 >> 12) & 0x3FF,
        bcid=GRAY_DECODE[d1 & 0xFFF],
        tdc=d2 & 0xFF,
        over_threshold=(d2 >> 14) & 1,
    )
