import struct

import debug_packet
import pytest
from acquisition.decoder import GRAY_DECODE, NotSRSData, decode_frame
from acquisition.monitor import Histograms
from acquisition.pcapng import file_header, packet_block, udp_packet


def frame(counter, records=b"", fec=2):
    return struct.pack(">IIII", counter, 0x564D3300 | fec << 4, 0, 0) + records


def test_gray_decoding():
    assert all(GRAY_DECODE[n ^ (n >> 1)] == n for n in range(4096))


def test_hit_fields():
    gray = 1234 ^ (1234 >> 1)
    record = struct.pack(">IH", 5 << 22 | 777 << 12 | gray, 0x8000 | 1 << 14 | 42 << 8 | 99)
    f = decode_frame(frame(1, record))
    assert (f.fec_id, f.vmm[0], f.adc[0], f.bcid[0], f.channel[0], f.tdc[0], f.over_threshold[0]) \
        == (2, 5, 777, 1234, 42, 99, 1)


def test_foreign_data_is_refused():
    with pytest.raises(NotSRSData):
        decode_frame(bytes(64))
    assert decode_frame(bytes.fromhex("fafafafa")) is None


def test_sample_capture(frames):
    """Counts obtained independently with Scripts/debug_packet.py."""
    hist = Histograms()
    for data in frames:
        hist.add(decode_frame(data))
    snap = hist.snapshot()
    assert snap["total_frames"] == 199 and snap["lost_frames"] == 0
    assert {k: sum(v) for k, v in snap["adc_per_vmm"].items()} == {"2.0": 150982, "2.2": 141890}
    for name in ("channels_per_vmm", "bcid_per_vmm", "tdc_per_vmm"):
        assert {k: sum(v) for k, v in snap[name].items()} == {"2.0": 150982, "2.2": 141890}


def test_lost_frames_are_counted_per_fec():
    hist = Histograms()
    for counter, fec in [(10, 1), (500, 2), (11, 1), (501, 2), (14, 1), (0, 1), (1, 1)]:
        hist.add(decode_frame(frame(counter, fec=fec)))
    assert hist.summary()["lost_frames"] == 2      # 12 and 13; the step back to 0 is a restart
    hist.reset()
    hist.add(decode_frame(frame(0xFFFFFFFF)))
    hist.add(decode_frame(frame(0)))
    assert hist.summary()["lost_frames"] == 0      # counter wrap-around


def test_recorded_file_is_readable(tmp_path, frames):
    path = tmp_path / "out.pcapng"
    with open(path, "wb") as f:
        f.write(file_header())
        for n, data in enumerate(frames):
            f.write(packet_block(n, udp_packet(data, ("10.0.0.2", 6006), ("10.0.0.3", 6006))))
    read = [debug_packet.extract_udp(link, packet, 6006)
            for link, packet in debug_packet.open_capture(str(path))]
    assert read == frames
