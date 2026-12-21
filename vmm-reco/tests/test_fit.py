"""Peak fit of the energy spectrum, gain map and plane matching."""
import numpy as np
import pytest

from vmmreco import fit
from vmmreco import results as res


def spectrum(rng, peaks, background=0, high=1400.0, bins=120):
    """Histogram of Gaussian peaks [(mean, sigma, entries)] on a flat background."""
    values = np.concatenate([rng.normal(m, s, n) for m, s, n in peaks] + [rng.uniform(0, high, background)])
    counts, edges = np.histogram(values, bins=bins, range=(0, high))
    return (edges[1:] + edges[:-1]) / 2, counts


@pytest.mark.parametrize("mean, sigma, entries, background", [
    (500, 42, 20000, 0), (954, 104, 20000, 0), (500, 42, 5000, 3000), (300, 15, 3000, 0), (1100, 120, 50000, 20000)])
def test_peak_is_found_within_2_percent(mean, sigma, entries, background):
    for seed in range(5):
        x, counts = spectrum(np.random.default_rng(seed), [(mean, sigma, entries)], background)
        f = fit.fit_peak(x, counts)
        assert abs(f["mean"] / mean - 1) < 0.02 and abs(f["sigma"] / sigma - 1) < 0.1, (seed, f["mean"], f["sigma"])
        assert f["resolution"] == pytest.approx(100 * fit.FWHM * f["sigma"] / f["mean"])
        assert f["low"] < f["mean"] < f["high"] and 0.3 < f["chi2_ndf"] < 3
        assert abs(f["mean"] - mean) < 4 * f["mean_error"] + 1e-9 + x[1] - x[0]


def test_fe55_main_and_escape_peak():
    rng = np.random.default_rng(1)
    x, counts = spectrum(rng, [(1000, 85, 17000), (500, 60, 3000)])
    f = fit.fe55(x, counts)
    assert abs(f["mean"] / 1000 - 1) < 0.02 and abs(f["escape"]["mean"] / 500 - 1) < 0.02
    assert f["ratio"] == pytest.approx(f["escape"]["mean"] / f["mean"]) and 0.48 < f["ratio"] < 0.52
    # without an escape peak there is none
    x, counts = spectrum(rng, [(1000, 85, 17000)])
    assert fit.fe55(x, counts)["escape"] is None


def test_fit_range_chooses_the_peak():
    x, counts = spectrum(np.random.default_rng(2), [(1000, 85, 17000), (500, 60, 3000)])
    f = fit.fit_peak(x, counts, 350, 650)
    assert abs(f["mean"] / 500 - 1) < 0.02 and (f["low"], f["high"]) == (350, 650)


def test_no_fit_without_a_peak():
    x = np.arange(100) * 10.0
    assert fit.fit_peak(x, np.zeros(100)) is None                       # empty
    assert fit.fit_peak(x, np.full(100, 0.2)) is None                   # too few entries
    _, counts = spectrum(np.random.default_rng(3), [(500, 40, 5000)], high=1000, bins=100)
    assert fit.fit_peak(x, counts, 900, 990) is None                    # no peak in the range
    assert fit.fit_peak(x[:3], counts[:3]) is None


def test_gain_map_flat_and_with_a_weak_part():
    rng = np.random.default_rng(4)
    n = 200_000
    x, y = rng.uniform(0, 128, n), rng.uniform(0, 128, n)
    charge = rng.normal(1000, 85, n)
    found = {"mean": 1000.0, "sigma": 85.0}
    flat = res._uniformity([x], [y], [charge], [found], [128, 128], 8, "strip")
    assert flat["spread"][0] < 0.01 and all(v is not None for row in flat["values"][0] for v in row)
    assert sum(map(sum, flat["counts"][0])) > 0.9 * n
    # the left half has 20 % less gain: the cells show it, and the spread grows
    weak = np.where(x < 64, 0.8, 1.0) * charge
    peak = fit.fit_peak(*spectrum_of(weak))
    found = res._uniformity([x], [y], [weak], [None], [128, 128], 8, "strip")
    values = np.array(found["values"][0], float)
    assert np.allclose(values[:, :4], 800, rtol=0.02) and np.allclose(values[:, 4:], 1000, rtol=0.02)
    assert 0.09 < found["spread"][0] < 0.13 and peak is not None
    # too few clusters: no value
    few = res._uniformity([x[:300]], [y[:300]], [charge[:300]], [None], [128, 128], 8, "strip")
    assert all(v is None for row in few["values"][0] for v in row) and few["spread"][0] is None


def spectrum_of(values, bins=120):
    counts, edges = np.histogram(values, bins=bins, range=(0, 1.3 * values.max()))
    return (edges[1:] + edges[:-1]) / 2, counts


def test_matching_per_strip():
    rng = np.random.default_rng(5)
    n = 50_000
    plane = rng.integers(0, 2, n)
    place = rng.uniform(0, 128, n)
    matched = ~((plane == 0) & (place > 9.5) & (place < 11.5)) & (rng.random(n) > 0.01)
    plots = res._matching([[plane], [place], [matched]], ("x", "y"), "strip")
    assert [p["name"] for p in plots] == ["matching0", "matching1"]
    x = np.array([v if v is not None else np.nan for v in plots[0]["counts"][0]])
    assert np.nanmax(x[10:12]) < 5 and np.nanmin(np.delete(x, [10, 11])) > 90       # strips 10 and 11 have no partner
    assert plots[1]["mean"][0] == pytest.approx(100 * matched[plane == 1].mean())
    # strips with too few clusters have no share
    few = res._matching([[plane[:50]], [place[:50]], [matched[:50]]], ("x", "y"), "strip")
    assert all(v is None for v in few[0]["counts"][0])
