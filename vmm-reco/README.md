# vmm-reco

Builds the detector geometry for `convertFile` of vmm-sdat from what the data show, with an interface or on the command line. You see the hits of a capture on a drawing of the detector and correct the mapping until it is right.

It then runs `convertFile` with exactly that geometry and shows the clusters. Captures come from [`vmm-web`](../vmm-web/README.md), tcpdump or dumpcap.

**Contents:** [Setup](#setup), [First steps](#first-steps), [Geometry](#geometry), [Conversion](#conversion), [Runs of vmm-web](#runs-of-vmm-web), [Results](#results), [Command line](#command-line), [Tests and samples](#tests-and-samples)

![Geometry page](../docs/images/reco_geometry.png)

*All pictures show simulated data. VMM 1.6 is reversed and VMM 1.1 has odd and even channels swapped; the suggestions on the right correct both.*

## Setup

```
cd SNUSRS/vmm-reco
python3 -m venv .venv
.venv/bin/pip install -e '.[desktop]'               # without [desktop]: no window of its own
.venv/bin/vmmreco gui --window                      # without --window: in the browser
```

ROOT and vmm-sdat are only needed for converting. In the browser, Ctrl+C in the terminal stops the program; the window ends it when closed, after conversions under way. The interface is only reachable from the same computer; from another one, use `ssh -L 8090:localhost:8090 <DAQ PC>` and open `http://localhost:8090`.

## First steps

With an example of vmm-sdat, if it is next to SNUSRS:

1. `.venv/bin/vmmreco gui --window ../../vmm-sdat/run/example.pcapng`
2. **Open geometry…**: `example_normal_geometry.json` in the same folder. Reverse a VMM on purpose to see the drawing change and a suggestion appear, then **Undo**.
3. *Conversion*: choose an output folder, then **Convert**.
4. **Results** in the line of the conversion.

With your own capture, give its path in step 1, or use **Open capture…**.

## Geometry

1. **Open capture…**: the VMMs with data appear on the left, with their hits per channel.
2. **Open geometry…** (a file of vmm-sdat), **From vmm-web** (the strip map of vmm-web's Live monitor) or **New detector…** (strips or pads).
3. Drag VMMs, from the list or in the drawing. Dropped on another VMM, the two change places. The arrow on a VMM points from channel 0 to channel 63.
4. The operations on the right change the selected VMMs; *Channels* changes single ones.
5. *Suggestions* appear if hits at the same time fit another mapping much better. *Problems* lists mistakes, and traps of `convertFile`.

Pads work the same way; the numbers are the channels:

![Pad detector with four VMMs](../docs/images/reco_pads.png)

The mapping check cannot see whether a whole plane is mirrored: compare with the position of a source or a collimator. Large files are shown from their first 2 million hits. MAXI-ROC files cannot be previewed; the times of files in triggered mode (TRG) are not right.

## Conversion

![Conversion page](../docs/images/reco_conversion.png)

Needs `convertFile` of vmm-sdat: on the PATH, in `~/vmm-sdat/build`, or given in `SNUSRS_CONVERT` (as for vmm-web).

The page *Conversion* has the captures, the parameters (changed ones in bold, explanations on pointing at them) and the command that follows from them. Each conversion gets a folder of its own, by default in `reco` next to the capture: ROOT file, geometry, project, command and log. Use that project to see how a file was made: the parameters that vmm-sdat stores in the ROOT file are wrong.

**Save project as…** keeps geometry and parameters in one file, `*.vmmreco.json`, for the interface and the command line. **Copy arguments for vmm-web** is for *DAQ → Processing* there.

If ROOT from Homebrew fails with `__configuration/abi.h not found`, the Command Line Tools of Apple are older than those it was built with: update them in System Settings.

## Runs of vmm-web

A run folder of vmm-web (`Run_0033` with `run.json` and `SubRun_*`) can be chosen like a capture: in **Open capture…** it is a row of its own (📁 shows its files). The Geometry page shows its first subrun. **Convert** converts every subrun, into one folder for the run: `Run_0033/reco/Run_0033_<time>/SubRun_000/…`. **Whole run** in the list of conversions, or that folder in **Open ROOT file…**, shows all subruns together; *Subrun* chooses one of them.

Captures of vmm-web's built-in recorder made before 21 December 2026 have a packet size limit (snaplen) of 0, and convertFile reads no packet of them on macOS. vmmreco notices this and converts a corrected copy, marked \* in the list of conversions. It deletes the copy afterwards and does not change the capture itself. `vmmreco repair old.pcapng fixed.pcapng` makes such a copy to keep.

## Results

![Results page](../docs/images/reco_results.png)

*Results* in the list of conversions, or **Open ROOT file…** for any file of `convertFile`: cluster map, sizes, charges, charge sharing, time between the planes, and single clusters (click the map). **Compare with…** shows a second file with the same binning, for example after changing a parameter.

![A single cluster: charge and time per strip](../docs/images/reco_cluster.png)

vmm-sdat writes every cluster of a pad detector twice, also in its own histograms. Here they are counted once; take care in your own analysis.

### Gain, resolution and uniformity

The pictures below are from runs of vmm-web's simulator: an Fe-55 source on two strip planes, and the same planes with noisy and dead channels. They are not detector data.

**Energy spectrum**: the charge of each cluster, x + y for strips. The main peak is fitted with a Gaussian on a straight line: peak position (gain), FWHM and resolution. **Fit** sets the range of the fit; left empty, it is ±2.5σ around the highest peak. With **Fe-55**, the argon escape peak is fitted too and given as a fraction of the main peak (expected: about 0.49).

![Energy spectrum with the fit of the main and the escape peak](../docs/images/reco_energy.png)

**Gain uniformity**: the median charge of the clusters in the main peak, in **Cells** × **Cells** parts of the area. Cells with fewer than 50 clusters stay empty. The spread (RMS / mean of the cells) is the number to compare between detectors.

![Gain map of a source spot](../docs/images/reco_gain.png)

**Matched with the other plane**: for each strip, the share of its clusters that have a partner in the other plane at the same time. Noisy strips, dead strips next to a cluster, or a wrong mapping show as dips. Here noisy channels on strips 10, 11 and 104 make clusters with no partner.

![Share of matched clusters per strip, with dips at noisy strips](../docs/images/reco_matching.png)

## Command line

```
vmmreco info run.pcapng
vmmreco geometry check geo.json run.pcapng
vmmreco geometry new --strips 256x256 --x 2.0,2.1,2.2,2.3 --y 2.4,2.5,2.6,2.7 -o geo.json
vmmreco geometry new --from-vmm-web -o geo.json            # or --vmm '[[0,0,2,0],…]' [--axis …] [--swap]
vmmreco preview run.pcapng --geo geo.json -o preview.html
vmmreco convert run1.pcapng run2.pcapng --project gem.vmmreco.json
vmmreco convert run.pcapng --geo geo.json --set bc=40 --set 1.dt=100 --dry-run
vmmreco convert ~/snusrs_data/source/Run_0033 --project gem.vmmreco.json     # every subrun
vmmreco results reco/run1_20261218-201500
vmmreco results reco/run1_20261218-201500 --fe55 --fit-range 700,1200 --cells 8
vmmreco repair old.pcapng fixed.pcapng
```

`vmmreco convert -h` lists the parameters.

VMMs are written FEC.VMM, with the FEC ID in the data (10.0.0.2 is 2).

## Tests and samples

```
.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest
.venv/bin/python tests/make_sample.py strips sample.pcapng     # or pads: a capture with a known mapping
```

Some tests use the examples in `vmm-sdat/run`, expected next to SNUSRS (or `VMMRECO_EXAMPLES`).
