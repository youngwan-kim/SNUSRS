"""
What a geometry makes of a capture, without convertFile: hits per strip and pad, the mapping check
and a quick x–y map. These are previews; the clusters of record come from convertFile.

Mapping check: a particle fires neighbouring strips at the same time. So pairs of hits close in time
must lie next to each other on the detector. Where they do not, the mapping is wrong.
"""
import html
import json
import math
from pathlib import Path

import numpy as np

from vmmreco import geometry as geo
from vmmreco.capture import N_CHANNELS, N_CH, N_VMM, Capture

WINDOW_NS = 100.0
MAX_NEIGHBOURS = 12         # hits after each hit, in time, that are compared with it
MAX_BINS = 256              # of the strip against strip plot
MAX_SPAN = 16               # strips; wider groups are more than one particle
END = 4                     # strips at the end of a VMM that can share a cluster with the next VMM
MAX_ORDER = 10              # VMMs per plane whose order is compared


class Lookup:
    """Detector, plane and position of every channel, as arrays with N_CHANNELS entries."""

    def __init__(self, geometry: dict):
        self.detector, self.plane, self.id0, self.id1 = (np.full(N_CHANNELS, -1, np.int64) for _ in range(4))
        for e in geometry["vmms"]:
            if not (0 <= e["fec"] <= 15 and 0 <= e["vmm"] <= 15):
                continue
            first = (e["fec"] * N_VMM + e["vmm"]) * N_CH
            part = slice(first, first + N_CH)
            self.detector[part], self.plane[part], self.id0[part] = e["detector"], e["plane"], e["id0"]
            if e["id1"] is not None:
                self.id1[part] = e["id1"]
        self.detector[self.id0 < 0] = -1            # not connected


def hit_maps(capture: Capture, geometry: dict) -> list[dict]:
    """[{"detector", "plane", "hits": [per strip]}] for strips, "hits": [x][y] for pads."""
    counts, look, result = capture.counts(), Lookup(geometry), []
    for d in geometry["detectors"]:
        here = look.detector == d["id"]
        if d["kind"] == "pads":
            here &= look.id1 >= 0
            grid = np.zeros(d["size"], np.int64)
            np.add.at(grid, (look.id0[here], look.id1[here]), counts[here])
            result.append({"detector": d["id"], "plane": None, "hits": grid.tolist()})
            continue
        for plane, n in enumerate(d["size"]):
            on = here & (look.plane == plane)
            result.append({"detector": d["id"], "plane": plane,
                           "hits": np.bincount(look.id0[on], counts[on], n).astype(int).tolist()})
    return result


def _timed(capture: Capture, bc: float, tac: float):
    """Channel, time and charge of the good hits with a valid time, in order of time."""
    keep = capture.good & (capture.marker > 0)
    time = capture.time_ns(bc, tac)[keep]
    order = np.argsort(time, kind="stable")
    return capture.channel[keep][order], time[order], capture.adc[keep][order]


def _pairs(channel, time, window) -> tuple[np.ndarray, np.ndarray]:
    """Channels of all pairs of hits within the window, different channels only."""
    a, b = [], []
    for step in range(1, MAX_NEIGHBOURS + 1):
        near = np.flatnonzero(time[step:] - time[:-step] <= window)
        if not len(near):
            break
        a.append(channel[near])
        b.append(channel[near + step])
    if not a:
        return np.empty(0, np.int64), np.empty(0, np.int64)
    a, b = np.concatenate(a), np.concatenate(b)
    return a[a != b], b[a != b]


def check_mapping(capture: Capture, geometry: dict, detector: int, window_ns=WINDOW_NS,
                  bc: float = 44.4444, tac: float = 60.0) -> dict:
    """
    {"planes": [{"plane", "pairs", "neighbours", "bins", "size", "matrix"}], "suggestions": [...],
     "xy": {...} or None}

    neighbours: share of the pairs that are next to each other (distance 1 or 2).
    A suggestion is {"text", "operations"}, the operations being those of geometry.edit().
    """
    d = geo.find_detector(geometry, detector)
    if not (math.isfinite(window_ns) and 0 < window_ns <= 1e6):
        raise geo.GeometryError("The time window must be above 0 and at most 1 ms")
    channel, time, adc = _timed(capture, bc, tac)
    look = Lookup(geometry)
    counts = capture.counts()
    planes, suggestions = [], []
    for plane in [None] if d["kind"] == "pads" else range(len(d["size"])):
        on = look.detector == detector
        if plane is not None:
            on = on & (look.plane == plane)
        keep = on[channel]
        a, b = _pairs(channel[keep], time[keep], window_ns)
        entries = [e for e in geometry["vmms"]
                   if e["detector"][0] == detector and not geo.is_split(e)
                   and (plane is None or e["plane"][0] == plane)]
        distance = _distance(look, a, b)
        info = {"plane": plane, "pairs": len(a),
                "neighbours": round(float(np.mean(distance <= 2)), 4) if len(a) else None}
        suggestions += _suggest_swaps(look, a, b, entries)
        if plane is not None:
            n = d["size"][plane]
            step = max(1, math.ceil(n / MAX_BINS))
            bins = max(1, math.ceil(n / step))
            flat = (look.id0[a] // step) * bins + look.id0[b] // step
            matrix = np.bincount(flat, minlength=bins * bins).reshape(bins, bins)
            info |= {"bins": bins, "step": step, "matrix": (matrix + matrix.T).tolist()}
            suggestions += _suggest_order(look, a, b, entries, counts, plane)
        planes.append(info)
    return {"planes": planes, "suggestions": suggestions,
            "xy": _xy(d, look, channel, time, adc, window_ns) if d["kind"] == "strips" else None}


def _distance(look: Lookup, a, b):
    """Strips, or pads along the sides, between two channels."""
    distance = np.abs(look.id0[a] - look.id0[b])
    return distance + np.abs(look.id1[a] - look.id1[b])      # id1 is -1 for all strips


def _clear(new: float, old: float, ratio: float) -> bool:
    """Many more pairs than before, beyond statistical fluctuation."""
    return new - old > max(10, 5 * math.sqrt(new + old)) and new > ratio * old


def _suggest_swaps(look: Lookup, a, b, entries) -> list[dict]:
    result = []
    for e in entries:
        vmm = e["fec"] * N_VMM + e["vmm"]
        inside = (a // N_CH == vmm) & (b // N_CH == vmm)
        pa, pb = a[inside], b[inside]
        now = np.count_nonzero(_distance(look, pa, pb) == 1)
        swapped = np.count_nonzero(_distance(look, pa ^ 1, pb ^ 1) == 1)
        if _clear(swapped, now, 1.1):        # wide clusters change little
            name = geo.key(e)
            result.append({"text": f"VMM {name}: exchange odd and even channels "
                                   f"({now} → {swapped} pairs on neighbouring positions)",
                           "vmms": [name], "operations": [{"op": "swap_odd_even", "vmms": [name]}]})
    return result


def _suggest_order(look: Lookup, a, b, entries, counts, plane: int) -> list[dict]:
    """
    Order and direction of the VMMs along the plane. A cluster across the border of two VMMs fires the
    end of one and the start of the next, so the ends that fire together belong together. The plane as
    a whole can be mirrored without any change; the result closest to the present mapping is taken.
    """
    blocks = []
    for e in entries:
        strips = [s for s in e["id0"] if s >= 0]
        if strips:
            blocks.append((min(strips), max(strips), e))
    blocks.sort(key=lambda block: block[0])
    n = len(blocks)
    spans = {hi - lo for lo, hi, _ in blocks}
    if not 2 <= n <= MAX_ORDER or len(spans) != 1 \
            or any(blocks[i][1] >= blocks[i + 1][0] for i in range(n - 1)):
        return []

    # end_of[channel] = 2 * block + (0: low end, 1: high end), -1 elsewhere
    end_of = np.full(N_CHANNELS, -1)
    share = np.zeros(2 * n)             # part of the hits of the VMM in this end
    block_of = np.full(N_CHANNELS, -1)
    for i, (lo, hi, e) in enumerate(blocks):
        first = (e["fec"] * N_VMM + e["vmm"]) * N_CH
        channels = first + np.flatnonzero(np.array(e["id0"]) >= 0)
        block_of[channels] = i
        total = counts[channels].sum()
        for side, strips in ((0, look.id0[channels] < lo + END), (1, look.id0[channels] > hi - END)):
            end_of[channels[strips]] = 2 * i + side
            share[2 * i + side] = counts[channels[strips]].sum() / total if total else 0
    both = (end_of[a] >= 0) & (end_of[b] >= 0)
    ends = np.bincount(end_of[a[both]] * 2 * n + end_of[b[both]], minlength=4 * n * n).reshape(2 * n, 2 * n)
    ends = (ends + ends.T).astype(float)
    total = np.bincount(block_of[a] * n + block_of[b], minlength=n * n).reshape(n, n)
    total = total + total.T
    # what chance coincidences would give
    chance = np.repeat(np.repeat(total, 2, 0), 2, 1) * np.outer(share, share)
    excess = ends - np.minimum(chance, ends)

    # best chain of blocks: state = (blocks used, end at which the chain goes on)
    def link(tail, head):
        present = 0.01 if tail % 2 and head == tail + 1 else 0      # in doubt, as it is now
        return excess[tail, head] + present

    best = {(1 << (tail // 2), tail): (0.0, None) for tail in range(2 * n)}
    layer = list(best)
    for _ in range(n - 1):
        following = {}
        for used, tail in layer:
            value = best[used, tail][0]
            for head in range(2 * n):
                if used >> (head // 2) & 1:
                    continue
                state = (used | 1 << (head // 2), head ^ 1)
                score = value + link(tail, head)
                if state not in following or score > following[state][0]:
                    following[state] = (score, (used, tail))
        best.update(following)
        layer = list(following)
    state = max(layer, key=lambda s: best[s][0])
    tails = []
    while state is not None:
        tails.append(state[1])
        state = best[state][1]
    chain = [(tail // 2, tail % 2 == 0) for tail in reversed(tails)]            # (block, reversed)
    mirrored = [(block, not backwards) for block, backwards in reversed(chain)]
    chain = max(chain, mirrored, key=lambda c: sum(item == (i, False) for i, item in enumerate(c)))

    def pairs(c):
        return sum(excess[2 * x + (not rx), 2 * y + ry] for (x, rx), (y, ry) in zip(c, c[1:]))
    now, new = pairs([(i, False) for i in range(n)]), pairs(chain)
    if not _clear(new, now, 1.3):
        return []
    operations, words, names = [], [], []
    for slot, (block, backwards) in enumerate(chain):
        name, by = geo.key(blocks[block][2]), blocks[slot][0] - blocks[block][0]
        if backwards:
            operations.append({"op": "reverse", "vmms": [name]})
            words.append(f"reverse {name}")
        if by:
            operations.append({"op": "shift", "vmms": [name], "by": by})
            words.append(f"move {name} to strip {blocks[slot][0]}")
        if backwards or by:
            names.append(name)
    return [{"text": f"Plane {plane}: {', '.join(words)} ({now:.0f} → {new:.0f} pairs across the "
                     "borders between VMMs)", "vmms": names, "operations": operations}]


def _xy(detector: dict, look: Lookup, channel, time, adc, window) -> dict | None:
    """Charge-weighted mean strips of hits close in time, plane 0 against plane 1."""
    if len(detector["size"]) < 2 or not detector["size"][0] or not detector["size"][1]:
        return None
    keep = (look.detector[channel] == detector["id"]) & (look.plane[channel] <= 1)
    channel, time = channel[keep], time[keep]
    if not len(channel):
        return None
    weight = np.maximum(adc[keep], 1).astype(float)
    group = np.concatenate([[0], np.cumsum(np.diff(time) > window)])
    n = group[-1] + 1
    strip, plane = look.id0[channel], look.plane[channel]
    good, centre = np.ones(n, bool), []
    for p in (0, 1):
        on = plane == p
        low, high = np.full(n, 10 ** 9), np.full(n, -1)
        np.minimum.at(low, group[on], strip[on])
        np.maximum.at(high, group[on], strip[on])
        good &= (high >= 0) & (high - low < MAX_SPAN)
        charge = np.bincount(group[on], weight[on], n)
        centre.append(np.bincount(group[on], weight[on] * strip[on], n) / np.maximum(charge, 1))
    size = detector["size"][:2]
    bins = [min(s, 128) for s in size]
    counts, _, _ = np.histogram2d(centre[0][good], centre[1][good], bins,
                                  [[-0.5, size[0] - 0.5], [-0.5, size[1] - 0.5]])
    return {"events": int(good.sum()), "bins": bins, "size": size, "counts": counts.astype(int).tolist()}


# ── report of the command line ───────────────────────────────────────────────

PLOTLY = Path(__file__).resolve().parents[2] / "vmm-web" / "frontend" / "vendor" / "plotly-2.35.2.min.js"


def report(capture: Capture, geometry: dict, window_ns=WINDOW_NS, bc=44.4444, tac=60.0) -> str:
    """One HTML page with the plots of every detector; needs no other file."""
    plots, body = [], []

    def plot(data, x, y, square=False):
        body.append(f'<div id="p{len(plots)}" class="{"square" if square else "wide"}"></div>')
        plots.append([[data], {"margin": {"l": 50, "r": 10, "t": 10, "b": 40}, "xaxis": {"title": x},
                               "yaxis": {"title": y}}])

    def heat(z):
        return {"type": "heatmap", "z": z, "colorscale": "Viridis"}

    maps = hit_maps(capture, geometry)
    for c in geo.checks(geometry, capture.vmms()):
        body.append(f'<p class="{c["level"]}">{html.escape(c["text"])}</p>')
    for d in geometry["detectors"]:
        body.append(f"<h2>Detector {d['id']}</h2>")
        for m in (m for m in maps if m["detector"] == d["id"]):
            if d["kind"] == "pads":
                plot(heat(np.array(m["hits"]).T.tolist()), "pad x", "pad y", True)
            else:
                plot({"type": "bar", "y": m["hits"]}, f"strip, plane {m['plane']}", "hits")
        check = check_mapping(capture, geometry, d["id"], window_ns, bc, tac)
        for p in check["planes"]:
            if p["pairs"]:
                body.append(f"<p>{'Pads' if p['plane'] is None else 'Plane %d' % p['plane']}: {p['pairs']} pairs "
                            f"of hits within {window_ns:g} ns, {p['neighbours']:.0%} on neighbouring positions</p>")
                if p["plane"] is not None:
                    plot({**heat(p["matrix"]), "dx": p["step"], "dy": p["step"]}, f"strip, plane {p['plane']}",
                         "strip of a hit at the same time", True)
        for s in check["suggestions"]:
            body.append(f'<p class="warning">Suggestion: {html.escape(s["text"])}</p>')
        if check["xy"] and check["xy"]["events"]:
            xy = check["xy"]
            body.append(f"<p>Quick x–y map (preview, {xy['events']} coincidences)</p>")
            plot({**heat(np.array(xy["counts"]).T.tolist()), "dx": xy["size"][0] / xy["bins"][0],
                  "dy": xy["size"][1] / xy["bins"][1]}, "strip, plane 0", "strip, plane 1", True)
    title = html.escape(f"Preview of {capture.path.name}")
    sample = " (first part of the file)" if capture.truncated else ""
    data = json.dumps(plots).replace("<", "\\u003c")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>{title}</title><style>
body {{ font: 14px sans-serif; margin: 1.5rem }} .square {{ display: inline-block; width: 480px; height: 440px }}
.wide {{ height: 240px }} .error {{ color: #c00 }} .warning {{ color: #a05a00 }}</style></head><body>
<h1>{title}</h1><p>{capture.n_hits} hits{sample}</p>{''.join(body)}
<script>{PLOTLY.read_text()}</script>
<script>{data}.forEach((p, i) => Plotly.newPlot('p' + i, p[0], p[1], {{responsive: true}}));</script>
</body></html>"""
