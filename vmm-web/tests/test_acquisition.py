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


def test_recorded_file_keeps_whole_packets():
    """The interface block allows packets up to 262144 bytes; with 0, libpcap (macOS) skips every packet."""
    import struct
    from acquisition.pcapng import SNAPLEN
    header = file_header()
    link, _, snaplen = struct.unpack_from("<HHI", header, 28 + 8)
    assert (link, snaplen) == (1, SNAPLEN) and SNAPLEN >= 65535 + 42     # largest UDP datagram + headers


def test_channel_spectra(frames, monkeypatch):
    """Per-channel spectra agree with a direct count, whatever the batch size."""
    import acquisition.monitor
    import numpy as np
    decoded = [decode_frame(data) for data in frames]
    vmm = np.concatenate([f.vmm for f in decoded])
    channel = np.concatenate([f.channel for f in decoded])
    adc = np.concatenate([f.adc for f in decoded])
    tdc = np.concatenate([f.tdc for f in decoded])
    bcid = np.concatenate([f.bcid for f in decoded])
    busiest = np.bincount(channel[vmm == 2], minlength=64).argmax()
    mine = (vmm == 2) & (channel == busiest)
    for batch in (1, 5000, 10**9):          # counted per frame, in batches, only when read
        monkeypatch.setattr(acquisition.monitor, "BATCH_HITS", batch)
        hist = Histograms()
        for f in decoded:
            hist.add(f)
        ch = hist.channel(2, 2, int(busiest))
        assert ch["hits"] == mine.sum() > 1000
        assert ch["adc"] == np.bincount(adc[mine], minlength=1024).tolist()
        assert ch["tdc"] == np.bincount(tdc[mine], minlength=256).tolist()
        assert ch["bcid"] == np.bincount(bcid[mine] >> 5, minlength=128).tolist()
        assert ch["adc_mean"] == round(float(adc[mine].mean()), 1)
        assert ch["adc_rms"] == round(float(adc[mine].std()), 1)
        snap = hist.snapshot()
        assert snap["channels_per_vmm"]["2.2"] == np.bincount(channel[vmm == 2], minlength=64).tolist()
        assert sum(map(sum, snap["ch_adc_2d"]["2.0"])) == 150982
    assert hist.channel(5, 0, 0)["hits"] == 0 and hist.channel(5, 0, 0)["adc_mean"] is None


def test_channel_endpoint(client, config, sim):
    from conftest import activate, wait_until
    activate(client, config)
    client.post("/api/fec/configure")
    assert client.post("/api/acq/start").json()["ok"]
    wait_until(lambda: client.get("/api/state").json()["stats"]["total_hits"] == 292872)
    client.post("/api/acq/stop")
    occupancy = client.get("/api/acq/status").json()["channels_per_vmm"]["2.0"]
    for n in (0, 31, 63):
        ch = client.get("/api/acq/channel", params={"fec": 2, "vmm": 0, "channel": n}).json()
        assert ch["hits"] == occupancy[n] == sum(ch["adc"]) == sum(ch["tdc"]) == sum(ch["bcid"])
    assert client.get("/api/acq/channel", params={"fec": 2, "vmm": 0, "channel": 64}).status_code == 422


def test_rate_per_vmm(frames, monkeypatch):
    import acquisition.monitor
    hist = Histograms()
    clock = [1000.2]
    monkeypatch.setattr(acquisition.monitor.time, "time", lambda: clock[0])
    decoded = [decode_frame(data) for data in frames]
    for f in decoded[:100]:
        hist.add(f)
    clock[0] = 1002.5                       # nothing in second 1001
    for f in decoded[100:]:
        hist.add(f)
    clock[0] = 1003.1
    rates = hist.rate_per_vmm()
    assert rates["t"] == [1000, 1001, 1002]
    first = {k: sum(int(sum(f.vmm == int(k.split(".")[1]))) for f in decoded[:100]) for k in ("2.0", "2.2")}
    assert {k: v[0] for k, v in rates["hz"].items()} == first
    assert {k: v[1] for k, v in rates["hz"].items()} == {"2.0": 0, "2.2": 0}
    assert sum(rates["hz"]["2.0"]) == 150982 and sum(rates["hz"]["2.2"]) == 141890
    hist.freeze()
    clock[0] = 1010.0
    assert hist.rate_per_vmm()["t"] == [1000, 1001, 1002, 1003]     # ends when data taking ended
