"""The simulation cases of sim/scenarios.py."""
import numpy as np

from sim import scenarios


def _strips(hits, plane):
    """Strip numbers and amplitudes of one plane from the hits by VMM."""
    parts = [(ch + half * 64, amp) for half in (0, 1)
             for ch, amp, _, _ in [hits.get(2 * plane + half, ([], [], [], []))] if len(ch)]
    return (np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])) if parts else ([], [])


def test_source_makes_clusters_in_both_planes_at_the_same_time():
    rng = np.random.default_rng(3)
    hits = scenarios.fe55(rate_hz=5000).hits(1.0, rng)
    for plane in (0, 1):
        strips, amplitude = _strips(hits, plane)
        assert len(strips) > 5000           # several strips per particle
        # the spot is in the middle; the charge of a plane is about half of 1000 counts in total
        weighted = np.average(strips, weights=np.clip(amplitude, 0, None))
        assert abs(weighted - 64) < 2
    # the two planes see the same particles: the same times
    time_x = set(np.concatenate([hits[0][2], hits[1][2]]).tolist())
    time_y = set(np.concatenate([hits[2][2], hits[3][2]]).tolist())
    assert len(time_x & time_y) > 0.9 * min(len(time_x), len(time_y))
    assert 0 <= min(time_x) and max(time_x) < 1.0


def test_clusters_are_where_the_particles_are():
    # every particle at x = 30, y = 90 (strips of VMM 0 and VMM 3)
    planes = scenarios.StripPlanes(1000.0, lambda n, r: (np.full(n, 30.0), np.full(n, 90.0)),
                                   lambda n, r: np.full(n, 1000.0), lambda n, r: np.full(n, 0.8))
    hits = planes.hits(0.1, np.random.default_rng(5))
    assert set(hits) == {0, 1, 2, 3} and not len(hits[1][0]) and not len(hits[2][0])
    for plane, centre in ((0, 30), (1, 90)):
        strips, amplitude = _strips(hits, plane)
        assert 3 <= len(set(strips.tolist())) <= 9         # a few strips around the centre
        assert abs(np.average(strips, weights=np.clip(amplitude, 0, None)) - centre) < 0.2
        # about half of the 1000 counts in each plane, per particle
        assert 400 < amplitude.sum() / (len(strips) / len(set(strips.tolist()))) < 600


def test_cosmics_cover_the_planes():
    hits = scenarios.muons(rate_hz=5000).hits(1.0, np.random.default_rng(7))
    strips, _ = _strips(hits, 1)
    assert strips.min() < 5 and strips.max() > 122


def test_faulty_case_sets_noisy_and_dead_channels():
    from sim.chips import Detector

    class Sim:
        links = 0x5
        detector = Detector()
    sim = Sim()
    scenarios.apply(sim, "faulty")
    assert sim.links == 0x55
    assert sim.detector.chip(0).noise[10] == scenarios.NOISY_MV
    assert sim.detector.chip(2).dead[20] and not sim.detector.chip(2).dead[19]


def _decode_times(frames):
    """(vmm, channel, clock cycle) of every hit, using the last time marker of the same VMM, like vmm-sdat."""
    import struct
    from acquisition.decoder import GRAY_DECODE
    marker, out = {}, []
    for frame in frames:
        assert struct.unpack_from(">H", frame, 4)[0] >> 15 == 0        # every frame starts with a marker
        for d1, d2 in struct.iter_unpack(">IH", frame):
            if d2 >> 15:
                vmm, offset = d1 >> 22 & 0x1F, d1 >> 27
                assert offset <= 15
                out.append((vmm, d2 >> 8 & 0x3F, marker[vmm] + offset * 4096 + int(GRAY_DECODE[d1 & 0xFFF])))
            else:
                marker[d2 >> 10 & 0x1F] = d1 << 10 | d2 & 0x3FF
    return out


def test_frames_have_time_markers_and_particle_times():
    from sim.chips import Detector
    detector = Detector(pulse_rate=0)
    planes = scenarios.StripPlanes(2000.0, lambda n, r: (np.full(n, 30.0), np.full(n, 90.0)),
                                   lambda n, r: np.full(n, 1000.0), lambda n, r: np.full(n, 0.8))
    detector.source = planes
    for number in range(4):
        chip = detector.chip(number)
        chip.words = {1: 1}
        chip.hits = lambda pulses, seconds, rng: (np.zeros(64, int), np.zeros(64, int))     # no noise
    hits = []
    for _ in range(5):
        hits += _decode_times(detector.records(0.01, {}))
    assert detector.clock == 5 * round(0.01 * detector.bc_mhz * 1e6)
    cycles = np.array([h[2] for h in hits])
    assert len(hits) > 500 and cycles.min() >= 0 and cycles.max() < detector.clock
    # x (VMM 0) and y (VMM 3) of each particle at the same clock cycle
    x = {c for v, _, c in hits if v == 0}
    y = {c for v, _, c in hits if v == 3}
    assert x == y and len(x) > 50


def test_test_pulses_keep_their_bcid():
    from sim.chips import Detector
    detector = Detector(pulse_rate=1000)
    chip = detector.chip(0)
    chip.words = {1: 1}
    chip.hits = lambda pulses, seconds, rng: (np.full(64, pulses), np.zeros(64, int))
    registers = {9: 100, 11: 20}
    hits = _decode_times(detector.records(0.05, registers))
    assert len(hits) == 64 * 50
    assert {c % 4096 for _, _, c in hits} == {100 + 68 - 20}
