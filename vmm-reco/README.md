# vmm-reco

Builds the detector geometry for `convertFile` of vmm-sdat from what the data show, with an interface or on the command line. You see the hits of a capture on a drawing of the detector and correct the mapping until it is right.

Conversion and reconstruction from the same interface are planned next. Until then, give the saved file to `convertFile` with `-geo`.

## Setup

```
cd SNUSRS/vmm-reco
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/vmmreco gui run.pcapng
```

ROOT and vmm-sdat are not needed for this. The interface is only reachable from the same computer; from another one, use `ssh -L 8090:localhost:8090 <DAQ PC>` and open `http://localhost:8090`.

## Interface

1. **Open capture…**: the VMMs with data appear on the left, with their hits per channel.
2. **Open geometry…** (a file of vmm-sdat) or **New detector…** (strips or pads).
3. Drag VMMs, from the list or in the drawing. Dropped on another VMM, the two change places. The arrow on a VMM points from channel 0 to channel 63.
4. The operations on the right change the selected VMMs; *Channels* changes single ones.
5. *Suggestions* appear if hits at the same time fit another mapping much better. *Problems* lists mistakes, and traps of `convertFile`.

The mapping check cannot see whether a whole plane is mirrored: compare with the position of a source or a collimator. Large files are shown from their first 2 million hits. MAXI-ROC files cannot be previewed; the times of files in triggered mode (TRG) are not right.

## Command line

```
vmmreco info run.pcapng
vmmreco geometry check geo.json run.pcapng
vmmreco geometry new --strips 256x256 --x 2.0,2.1,2.2,2.3 --y 2.4,2.5,2.6,2.7 -o geo.json
vmmreco preview run.pcapng --geo geo.json -o preview.html
```

VMMs are written FEC.VMM, with the FEC ID in the data (10.0.0.2 is 2).

## Tests and samples

```
.venv/bin/pip install -e '.[dev]' && .venv/bin/pytest
.venv/bin/python tests/make_sample.py strips sample.pcapng     # or pads: a capture with a known mapping
```

Some tests use the examples in `vmm-sdat/run`, expected next to SNUSRS (or `VMMRECO_EXAMPLES`).
