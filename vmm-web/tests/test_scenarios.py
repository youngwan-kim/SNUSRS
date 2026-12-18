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
    # the two planes see the same particles: the same BCIDs
    bcid_x = set(np.concatenate([hits[0][2], hits[1][2]]).tolist())
    bcid_y = set(np.concatenate([hits[2][2], hits[3][2]]).tolist())
    assert len(bcid_x & bcid_y) > 0.9 * min(len(bcid_x), len(bcid_y))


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
