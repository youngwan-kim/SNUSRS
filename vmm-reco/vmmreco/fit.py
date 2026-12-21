"""
Fit of a peak in a histogram: a Gaussian on a straight line, by least squares with Poisson weights
(Levenberg–Marquardt, numpy only). Used for the energy spectrum: gain (peak position) and resolution (FWHM / peak).
"""
import numpy as np

FWHM = 2 * np.sqrt(2 * np.log(2))
MIN_ENTRIES = 50
WINDOW = 2.5                # fit range in sigma around the peak, if none is given


def _model(x, p):
    height, mean, sigma, base, slope = p
    return height * np.exp(-0.5 * ((x - mean) / sigma) ** 2) + base + slope * (x - mean)


def _jacobian(x, p):
    height, mean, sigma, _, _ = p
    z = (x - mean) / sigma
    g = np.exp(-0.5 * z ** 2)
    return np.stack([g, height * g * z / sigma - p[4], height * g * z ** 2 / sigma, np.ones_like(x), x - mean], axis=1)


def _least_squares(x, y, p, weight, steps=200):
    """Levenberg–Marquardt. Returns the parameters and their covariance, or None."""
    p, damping = np.asarray(p, float), 1e-3
    chi2 = float(np.sum(weight * (y - _model(x, p)) ** 2))
    for _ in range(steps):
        j = _jacobian(x, p)
        a = j.T @ (j * weight[:, None])
        g = j.T @ (weight * (y - _model(x, p)))
        try:
            step = np.linalg.solve(a + damping * np.diag(np.diag(a) + 1e-12), g)
        except np.linalg.LinAlgError:
            return None
        trial = p + step
        trial[2] = abs(trial[2])
        trial[3] = max(trial[3], 0.0)       # no negative background: in a narrow range it would eat the peak
        new = float(np.sum(weight * (y - _model(x, trial)) ** 2))
        if new < chi2:
            done = chi2 - new < 1e-9 * max(chi2, 1)
            p, chi2, damping = trial, new, max(damping / 10, 1e-12)
            if done:
                break
        else:
            damping *= 10
            if damping > 1e12:
                break
    try:
        covariance = np.linalg.inv(_jacobian(x, p).T @ (_jacobian(x, p) * weight[:, None]))
    except np.linalg.LinAlgError:
        return None
    return p, covariance, chi2


def _width(centres, counts, top) -> float:
    """Sigma from the full width at half maximum around bin top."""
    half = counts[top] / 2
    left, right = top, top
    while left > 0 and counts[left] > half:
        left -= 1
    while right < len(counts) - 1 and counts[right] > half:
        right += 1
    step = centres[1] - centres[0] if len(centres) > 1 else 1.0
    return max((centres[right] - centres[left]) / FWHM, step)


def fit_peak(centres, counts, low: float | None = None, high: float | None = None, guess: float | None = None) -> dict | None:
    """Fit the highest peak (or the one nearest to guess) between low and high; without them, within ±2.5 sigma of
    the peak found (±2 scatters twice as much with few entries). None if there are too few entries or the fit does not converge to a peak inside the range."""
    centres, counts = np.asarray(centres, float), np.asarray(counts, float)
    if len(centres) < 5 or counts.sum() < MIN_ENTRIES:
        return None
    smooth = np.convolve(counts, np.ones(3) / 3, mode="same")
    inside = np.ones(len(centres), bool)
    if low is not None:
        inside &= centres >= low
    if high is not None:
        inside &= centres <= high
    if guess is not None:
        inside &= np.abs(centres - guess) <= 0.25 * abs(guess) + (centres[1] - centres[0])
    if not inside.any():
        return None
    top = int(np.flatnonzero(inside)[np.argmax(smooth[inside])])
    sigma = _width(centres, smooth, top)
    if low is None:
        low = centres[top] - WINDOW * sigma
    if high is None:
        high = centres[top] + WINDOW * sigma
    use = (centres >= low) & (centres <= high)
    x, y = centres[use], counts[use]
    if len(x) < 5 or y.sum() < MIN_ENTRIES:
        return None
    start = [max(smooth[top] - y.min(), 1.0), centres[top], sigma, float(y.min()), 0.0]
    found = _least_squares(x, y, start, 1 / np.maximum(y, 1))
    if found is None:
        return None
    (height, mean, sigma, base, slope), covariance, chi2 = found
    if not (low <= mean <= high and 0 < sigma < (high - low) * 2 and height > 0):
        return None
    ndf = max(len(x) - 5, 1)
    errors = np.sqrt(np.clip(np.diag(covariance), 0, None) * max(chi2 / ndf, 1))
    curve_x = np.linspace(low, high, 80)
    return {"mean": float(mean), "mean_error": float(errors[1]), "sigma": float(sigma), "sigma_error": float(errors[2]),
            "fwhm": float(FWHM * sigma), "resolution": float(100 * FWHM * sigma / mean) if mean > 0 else None,
            "low": float(low), "high": float(high), "chi2_ndf": float(chi2 / ndf), "entries": int(y.sum()),
            "curve": {"x": curve_x.tolist(), "y": _model(curve_x, (height, mean, sigma, base, slope)).tolist()}}


def fe55(centres, counts, low=None, high=None) -> dict | None:
    """Main peak, and the argon escape peak at about half of it (2.9 of 5.9 keV)."""
    main = fit_peak(centres, counts, low, high)
    if main is None:
        return None
    escape = fit_peak(centres, counts, guess=main["mean"] * 2.9 / 5.9)
    if escape and not 0.35 < escape["mean"] / main["mean"] < 0.65:
        escape = None
    return {**main, "escape": escape, "ratio": escape["mean"] / main["mean"] if escape else None}
