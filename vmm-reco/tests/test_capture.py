import sys
from collections import Counter

import make_sample
import numpy as np
import pytest
from conftest import REPO

from vmmreco.capture import CaptureError, bc_time_ns, read_capture


def test_true_hits_come_back(samples):
    capture = read_capture(samples / "strips.pcapng")
    expected = make_sample.hits(make_sample.TRUE_STRIPS)
    assert capture.n_hits == len(expected) and capture.good.all() and not capture.truncated
    cycle, vmm, channel, adc = map(np.array, zip(*expected))
    assert (capture.channel == 1024 + vmm * 64 + channel).all() and (capture.adc == adc).all()
    # time = cycle * 22.5 ns + 1.5 * 22.5 ns - TDC 100
    assert np.allclose(capture.time_ns(), (cycle + 1.5) * 22.5 - 100 * 60 / 255, atol=0.01)


@pytest.mark.parametrize("name", ["example", "example_pad", "example_xyu", "example_rpc", "example_triggered_mode"])
def test_same_hits_as_vmm_web(examples, name):
    """All fields, against the decoder of the DAQ program."""
    for folder in ("vmm-web/backend", "Scripts"):
        sys.path.append(str(REPO / folder))
    try:
        from acquisition.decoder import NotSRSData, decode_frame
        from debug_packet import extract_udp, open_capture
    finally:
        del sys.path[-2:]
    rows = []
    for link, packet in open_capture(str(examples / f"{name}.pcapng")):
        payload = extract_udp(link, packet, 6006)
        try:
            frame = decode_frame(payload) if payload else None
        except NotSRSData:
            continue
        if frame:
            rows += zip([frame.fec_id] * frame.n_hits, *(x.tolist() for x in (
                frame.vmm, frame.channel, frame.adc, frame.bcid, frame.tdc, frame.over_threshold)))
    c = read_capture(examples / f"{name}.pcapng", None)
    ours = zip((c.channel // 1024).tolist(), (c.channel // 64 % 16).tolist(), (c.channel % 64).tolist(),
               c.adc.tolist(), c.bcid.tolist(), c.tdc.tolist(), c.over_threshold.tolist())
    assert rows and Counter(rows) == Counter(ours)


def test_example_total(examples):
    capture = read_capture(examples / "example.pcapng")
    assert capture.n_hits == 149180
    assert [(v["fec"], v["vmm"]) for v in capture.vmms()] == [(1, 0), (1, 1), (2, 0), (2, 1)]


def test_sample_of_a_large_file(samples):
    capture = read_capture(samples / "strips.pcapng", 5000)
    assert capture.truncated and 4000 < capture.n_hits < 7000


def test_cut_off_file(samples, tmp_path):
    data = (samples / "strips.pcapng").read_bytes()
    (tmp_path / "cut.pcapng").write_bytes(data[:len(data) // 2])
    whole = read_capture(samples / "strips.pcapng").n_hits
    assert 0.4 * whole < read_capture(tmp_path / "cut.pcapng").n_hits < 0.6 * whole


def test_classic_pcap(samples, tmp_path):
    """What tcpdump writes, also under the name .pcapng."""
    import mmap
    import struct
    from vmmreco.capture import _packets
    with open(samples / "pads.pcapng", "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        packets = [data[a:b] for _, a, b in _packets(data)]
    for order in "<>":
        path = tmp_path / "old.pcapng"
        path.write_bytes(struct.pack(order + "IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
                         + b"".join(struct.pack(order + "IIII", 0, 0, len(p), len(p)) + p for p in packets))
        assert (read_capture(path).channel == read_capture(samples / "pads.pcapng").channel).all()


def test_wrong_files(examples, tmp_path):
    with pytest.raises(CaptureError, match="MAXI-ROC"):
        read_capture(examples / "example_maxiroc.pcapng")
    (tmp_path / "text.pcapng").write_text("this is not a capture at all, only text")
    with pytest.raises(CaptureError, match="not a pcapng"):
        read_capture(tmp_path / "text.pcapng")
    with pytest.raises(CaptureError, match="Cannot read"):
        read_capture(tmp_path / "missing.pcapng")


def test_clock():
    assert bc_time_ns(44.444) == (22.5, 92160)
    assert bc_time_ns(40) == (25, 102400)
