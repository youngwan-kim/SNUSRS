#!/usr/bin/env python3
"""
plot_hitmap.py
Plot 2D cluster position hit maps from plot_vmmsdat.C _histos.root output.

Requires: pyROOT (source your ROOT env), numpy, matplotlib, mplhep
  pip install mplhep matplotlib numpy

Usage examples:
  python plot_hitmap.py run_histos.root
  python plot_hitmap.py run_histos.root --rebin 2 --log
  python plot_hitmap.py run_histos.root --rebin-x 4 --rebin-y 2
  python plot_hitmap.py run_histos.root --scale 10.24 --method centroid
  python plot_hitmap.py run_histos.root --scale-x 10.24 --scale-y 9.6
  python plot_hitmap.py run_histos.root --method all --log --output maps.pdf

Histogram locations in _histos.root (plane-cluster files only):
  clusters_detector/hxy_c   – centroid (preferred)
  clusters_detector/hxy     – centroid (fallback)
  clusters_detector/hxy_u2  – μTPC (preferred)
  clusters_detector/hxy_u   – μTPC (fallback)
  clusters_detector/hxy_c2  – charge²
  clusters_detector/hxy_a   – algo

Strip-cluster files have no 2D position map and will produce an error.
"""

import argparse
import os
import sys

# ── matplotlib must be set to non-interactive before pyplot import ────────────
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt       # noqa: E402
import matplotlib.colors as mcolors   # noqa: E402

try:
    import numpy as np
except ImportError:
    sys.exit("ERROR: numpy not found.  Run: pip install numpy")

try:
    import mplhep
except ImportError:
    sys.exit("ERROR: mplhep not found.  Run: pip install mplhep")

try:
    import ROOT
    ROOT.gROOT.SetBatch(True)
    ROOT.gErrorIgnoreLevel = ROOT.kWarning
except ImportError:
    sys.exit(
        "ERROR: PyROOT not available.\n"
        "  Source your ROOT environment first:\n"
        "    source /path/to/root/bin/thisroot.sh"
    )


# ── Histogram search order per position method ────────────────────────────────
METHOD_CANDIDATES = {
    "centroid": ["clusters_detector/hxy_c", "clusters_detector/hxy"],
    "utpc":     ["clusters_detector/hxy_u2", "clusters_detector/hxy_u"],
    "charge2":  ["clusters_detector/hxy_c2"],
    "algo":     ["clusters_detector/hxy_a"],
}
METHOD_LABELS = {
    "centroid": "Centroid",
    "utpc":     r"$\mu$TPC",
    "charge2":  "Charge²",
    "algo":     "Algo",
}
ALL_METHODS = ["centroid", "utpc", "charge2", "algo"]


# ── ROOT TH2 → numpy ──────────────────────────────────────────────────────────

def _th2_to_numpy(h, rebin_x: int, rebin_y: int):
    """Return (data[ny, nx], xedges[nx+1], yedges[ny+1]) in original channel units."""
    if rebin_x > 1 or rebin_y > 1:
        h = h.Clone(h.GetName() + "_rb")
        h.Rebin2D(rebin_x, rebin_y)

    nx = h.GetNbinsX()
    ny = h.GetNbinsY()

    # Fast path: ROOT flat array layout is [biny*(nx+2) + binx] (incl. over/underflow)
    try:
        total = (nx + 2) * (ny + 2)
        raw = np.frombuffer(h.GetArray(), dtype=np.float64, count=total)
        data = raw.reshape(ny + 2, nx + 2)[1:ny + 1, 1:nx + 1].copy()
    except Exception:
        # Slow fallback (safe for any TH2 subtype)
        data = np.array(
            [[h.GetBinContent(ix + 1, iy + 1) for ix in range(nx)]
             for iy in range(ny)],
            dtype=np.float64,
        )

    xax = h.GetXaxis()
    yax = h.GetYaxis()
    xedges = np.array([xax.GetBinLowEdge(i + 1) for i in range(nx)]
                      + [xax.GetBinUpEdge(nx)])
    yedges = np.array([yax.GetBinLowEdge(j + 1) for j in range(ny)]
                      + [yax.GetBinUpEdge(ny)])

    return data, xedges, yedges


# ── Single-panel plot ─────────────────────────────────────────────────────────

def _plot_one(h, method: str,
              scale_x: float, scale_y: float,
              rebin_x: int, rebin_y: int,
              log_scale: bool, cmap: str,
              cms_label: str, ax):
    """Draw one 2D hit map on *ax* with physical-unit axes."""
    data, xedges, yedges = _th2_to_numpy(h, rebin_x, rebin_y)

    # Channel → cm  (xedges[-1] is the original max channel, e.g. 256)
    xedges_cm = xedges * (scale_x / xedges[-1])
    yedges_cm = yedges * (scale_y / yedges[-1])

    # Colour normalisation
    if log_scale:
        vmin = max(data[data > 0].min(), 1) if (data > 0).any() else 1
        norm = mcolors.LogNorm(vmin=vmin, vmax=data.max() or 1)
        plot_data = np.ma.masked_where(data == 0, data)
    else:
        norm = None
        plot_data = data

    mesh = ax.pcolormesh(xedges_cm, yedges_cm, plot_data,
                         cmap=cmap, norm=norm, rasterized=True)

    cbar = plt.colorbar(mesh, ax=ax, pad=0.01, fraction=0.046)
    cbar.set_label("Clusters", fontsize=10)

    ax.set_xlabel("X position (cm)")
    ax.set_ylabel("Y position (cm)")
    ax.set_title(f"2D Hit Map — {METHOD_LABELS[method]}", pad=6)
    ax.set_xlim(xedges_cm[0], xedges_cm[-1])
    ax.set_ylim(yedges_cm[0], yedges_cm[-1])
    ax.set_aspect("equal", adjustable="box")

    # Rebin annotation
    if rebin_x > 1 or rebin_y > 1:
        rb_txt = (f"rebin {rebin_x}×{rebin_y}"
                  if rebin_x != rebin_y else f"rebin ×{rebin_x}")
        ax.text(0.97, 0.03, rb_txt,
                transform=ax.transAxes, va="bottom", ha="right",
                fontsize=8, color="white",
                bbox=dict(boxstyle="round,pad=0.2", fc="black", alpha=0.45, ec="none"))

    # Entry count
    n_entries = int(data.sum())
    ax.text(0.03, 0.97, f"N = {n_entries:,}",
            transform=ax.transAxes, va="top", ha="left", fontsize=9,
            bbox=dict(boxstyle="round,pad=0.25", fc="white", alpha=0.75, ec="none"))

    # mplhep CMS label
    if cms_label is not None:
        mplhep.cms.label(cms_label, data=False, ax=ax, fontsize=11)

    return mesh


# ── CLI ───────────────────────────────────────────────────────────────────────

def _build_parser():
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("rootfile",
                   help="Input _histos.root produced by plot_vmmsdat.C")

    grp_rebin = p.add_argument_group("rebinning")
    grp_rebin.add_argument("--rebin",   type=int, default=1, metavar="N",
                           help="Rebin both axes by N (default: 1)")
    grp_rebin.add_argument("--rebin-x", type=int, default=None, metavar="NX",
                           help="Rebin X axis by NX (overrides --rebin)")
    grp_rebin.add_argument("--rebin-y", type=int, default=None, metavar="NY",
                           help="Rebin Y axis by NY (overrides --rebin)")

    grp_scale = p.add_argument_group("physical scale")
    grp_scale.add_argument("--scale",   type=float, default=10.0, metavar="CM",
                           help="Active area in cm (square, default: 10.0)")
    grp_scale.add_argument("--scale-x", type=float, default=None, metavar="CM",
                           help="Active area X in cm (overrides --scale)")
    grp_scale.add_argument("--scale-y", type=float, default=None, metavar="CM",
                           help="Active area Y in cm (overrides --scale)")

    grp_plot = p.add_argument_group("plot options")
    grp_plot.add_argument("--method", default="all",
                          choices=ALL_METHODS + ["all"],
                          help="Position method to plot (default: all)")
    grp_plot.add_argument("--log",  action="store_true",
                          help="Logarithmic colour scale")
    grp_plot.add_argument("--cmap", default="viridis", metavar="CMAP",
                          help="Matplotlib colourmap (default: viridis)")
    grp_plot.add_argument("--cms-label", default="Preliminary", metavar="TEXT",
                          help="mplhep CMS sub-label text (default: Preliminary)")
    grp_plot.add_argument("--no-cms-label", action="store_true",
                          help="Suppress the mplhep CMS label entirely")

    grp_out = p.add_argument_group("output")
    grp_out.add_argument("--output", default=None, metavar="FILE",
                         help="Output file (default: <basename>_hitmap.pdf)")
    grp_out.add_argument("--dpi", type=int, default=150,
                         help="Output DPI (default: 150)")

    return p


def main():
    args = _build_parser().parse_args()

    # Resolve per-axis overrides
    rebin_x = args.rebin_x if args.rebin_x is not None else args.rebin
    rebin_y = args.rebin_y if args.rebin_y is not None else args.rebin
    scale_x = args.scale_x if args.scale_x is not None else args.scale
    scale_y = args.scale_y if args.scale_y is not None else args.scale
    cms_label = None if args.no_cms_label else args.cms_label

    # Validate rebin factors
    for name, val in [("--rebin-x", rebin_x), ("--rebin-y", rebin_y)]:
        if val < 1:
            sys.exit(f"ERROR: {name} must be >= 1, got {val}")

    # Open ROOT file
    f = ROOT.TFile.Open(args.rootfile)
    if not f or f.IsZombie():
        sys.exit(f"ERROR: cannot open '{args.rootfile}'")

    # Gather requested methods and locate histograms
    methods = ALL_METHODS if args.method == "all" else [args.method]
    found = []   # list of (TH2, method_str)

    for method in methods:
        for key in METHOD_CANDIDATES[method]:
            h = f.Get(key)
            if h and h.InheritsFrom("TH2") and h.GetEntries() > 0:
                h.SetDirectory(0)   # detach so it survives f.Close()
                found.append((h, method))
                print(f"  Found [{method}]: {key}  ({int(h.GetEntries()):,} entries)")
                break

    f.Close()

    if not found:
        tried = [k for m in methods for k in METHOD_CANDIDATES[m]]
        sys.exit(
            "ERROR: no 2D hit map found in the ROOT file.\n"
            "  Tried keys: " + ", ".join(tried) + "\n\n"
            "  Possible causes:\n"
            "    • The input is from a strip-cluster run (no 2D maps are produced).\n"
            "    • The specified --method does not exist in this file.\n"
            "    • The histogram is empty (0 entries).\n"
        )

    # ── Layout ────────────────────────────────────────────────────────────────
    mplhep.style.use("CMS")

    n = len(found)
    ncols = min(n, 2)
    nrows = (n + ncols - 1) // ncols

    fig, axes = plt.subplots(
        nrows, ncols,
        figsize=(7.2 * ncols, 6.8 * nrows),
        squeeze=False,
    )

    for idx, (h, method) in enumerate(found):
        row, col = divmod(idx, ncols)
        _plot_one(h, method,
                  scale_x, scale_y,
                  rebin_x, rebin_y,
                  args.log, args.cmap,
                  cms_label, axes[row][col])

    # Hide leftover empty axes
    for idx in range(len(found), nrows * ncols):
        row, col = divmod(idx, ncols)
        axes[row][col].set_visible(False)

    plt.tight_layout()

    # ── Output path ───────────────────────────────────────────────────────────
    if args.output:
        outpath = args.output
    else:
        base = os.path.splitext(os.path.abspath(args.rootfile))[0]
        if base.endswith("_histos"):
            base = base[:-7]
        outpath = base + "_hitmap.pdf"

    fig.savefig(outpath, dpi=args.dpi, bbox_inches="tight")
    print(f"Saved: {outpath}")


if __name__ == "__main__":
    main()
