"""S-curve fit: a falling error function, as erfc_function in vmmsc."""
import math

import numpy as np

_erfc = np.vectorize(math.erfc, otypes=[float])
EDGE = 0.95             # the scan must reach 95 % and 5 % of the plateau, as in FitSCurve


def scurve(x, scale, mean, sigma, offset):
    return scale * 0.5 * _erfc((x - mean) / (math.sqrt(2) * sigma)) + offset


def _jacobian(x, scale, mean, sigma, offset):
    t = (x - mean) / sigma
    gauss = scale * np.exp(-t * t / 2) / (math.sqrt(2 * math.pi) * sigma)
    return np.stack([0.5 * _erfc(t / math.sqrt(2)), gauss, gauss * t, np.ones_like(x)], axis=1)


def _least_squares(x, y, p):
    """Levenberg-Marquardt. Returns (parameters, errors) or None."""
    damping = 1e-3
    cost = np.sum((y - scurve(x, *p)) ** 2)
    for _ in range(200):
        j = _jacobian(x, *p)
        normal, gradient = j.T @ j, j.T @ (y - scurve(x, *p))
        try:
            step = np.linalg.solve(normal + damping * np.diag(np.diag(normal) + 1e-12), gradient)
        except np.linalg.LinAlgError:
            return None
        new = p + step
        new_cost = np.sum((y - scurve(x, *new)) ** 2) if new[2] > 0 else np.inf
        if new_cost <= cost:
            done = np.all(np.abs(step) <= 1e-6 * (np.abs(new) + 1e-6))
            p, cost, damping = new, new_cost, damping / 5
            if done:
                break
        else:
            damping *= 5
            if damping > 1e12:          # no further improvement possible
                break
    # Nearly all scatter is on the edge, so the usual formula, which assumes the same error for every
    # point, gives errors that are far too small. This one uses the scatter where it occurs.
    j, residuals = _jacobian(x, *p), y - scurve(x, *p)
    try:
        inverse = np.linalg.inv(j.T @ j)
    except np.linalg.LinAlgError:
        return None
    covariance = inverse @ (j.T @ (j * residuals[:, None] ** 2)) @ inverse
    return p, np.sqrt(np.diag(covariance) * len(x) / (len(x) - 4))


def fit_scurve(x, rate, rising: bool) -> dict | None:
    """
    Fit the rate of one channel. rising: the rate grows with x (pulser scan).
    vmmsc assumes a plateau of 10 kHz; here it is taken from the data, so any pulse rate works.
    Returns None if the scan does not contain the complete edge.
    """
    x, rate = np.asarray(x, float), np.asarray(rate, float)
    if rising:
        x = -x
    order = np.argsort(x)
    x, rate = x[order], rate[order]
    if len(x) < 10 or x[0] == x[-1]:
        return None
    plateau, tail = np.median(rate[:5]), np.median(rate[-5:])
    height = plateau - tail
    if height <= 0 or tail > 0.2 * plateau:
        return None

    def last_above(fraction):
        return x[np.flatnonzero(rate > tail + fraction * height)[-1]]

    sigma = max((last_above(0.1) - last_above(0.9)) / 2.56, (x[-1] - x[0]) / len(x) / 2)
    fitted = _least_squares(x, rate, np.array([height, last_above(0.5), sigma, tail]))
    if fitted is None:
        return None
    (scale, mean, sigma, offset), errors = fitted
    fraction = 0.5 * _erfc((x[[0, -1]] - mean) / (math.sqrt(2) * sigma))
    if scale <= 0 or fraction[0] < EDGE or fraction[1] > 1 - EDGE or not np.all(np.isfinite(errors)):
        return None
    return {"mean": float(-mean if rising else mean), "sigma": float(sigma), "scale": float(scale),
            "offset": float(offset), "mean_error": float(errors[1]), "sigma_error": float(errors[2])}
