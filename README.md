# SNUSRS

Data acquisition, slow control and analysis tools for VMM3a hybrids read out with the SRS.

![Run tab of the DAQ control program during a run](docs/images/run.png)

*The DAQ control program during a run. All screenshots show the simulated front-end, not detector data.*

| Path | Content |
|---|---|
| [`vmm-web/`](vmm-web/README.md) | DAQ control: configuration, calibration, runs, live monitoring and alarms |
| [`vmm-reco/`](vmm-reco/README.md) | Detector geometry, conversion with vmm-sdat and plots of the clusters, with an interface or on the command line |
| [`Scripts/debug_packet.py`](Scripts/debug_packet.py) | Prints the packets and hits per VMM of a pcapng file |
| [`Scripts/plot_vmmsdat.C`](Scripts/plot_vmmsdat.C) | ROOT macro: plots from the output of vmm-sdat |
| [`Scripts/plot_hitmap.py`](Scripts/plot_hitmap.py) | 2D hit maps from the histograms of `plot_vmmsdat.C` |
| [`PLAN.md`](PLAN.md) | Status and plan of the DAQ program |

## Workflow

First set up the hardware (gas flow, HV, SRS and hybrid connections) and check the network settings of the PC for the SRS.

### With vmm-web

1. Start the program and load a configuration ([Taking data](vmm-web/README.md#taking-data)).
2. Check the pedestals and S-curves, and set the thresholds ([Calibration](vmm-web/README.md#calibration)).
3. Start the run and watch the [Live monitor](vmm-web/README.md#live-monitor).
4. Convert and plot the files ([Analysis](#analysis)).

### With vmmsc

1. Start `vmmsc` (an alias on the DAQ PC). Check the pedestals and S-curves, and set the threshold of each channel.
2. If they are fine, switch on **ACQ** in vmmsc.
3. Save the packets as a pcapng file with tcpdump.
4. Convert and plot the files ([Analysis](#analysis)).

### Analysis

With [`vmm-reco`](#vmm-reco-geometry-and-conversion), see the hits on a drawing of the detector, correct the mapping, convert and look at the clusters.

Or convert a pcapng file directly with `convertFile` of vmm-sdat, in `vmm-sdat/build`:

```bash
./convertFile -f filename.pcapng -geo ../run/GEMTest.json -save [[1],[0,1],[1]] -bc 44.444
```

Plot the result with the ROOT macro. The path of `libvmm-sdat.so` is written in the macro; change it on other PCs.

```bash
root -l -b -q 'Scripts/plot_vmmsdat.C("file.root")'
```

## vmm-web: DAQ control

One interface for configuration, runs and monitoring. It opens as a desktop window on the DAQ PC and in a browser on other computers. The server owns the hardware, so closing a window does not stop a run.

```bash
cd vmm-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-desktop.txt    # optional: own window instead of Chrome
.venv/bin/python desktop.py
```

Close vmmsc first: both use UDP ports 6006 and 6007. Recording rights, remote control, the simulator for work without hardware and every tab are described in [`vmm-web/README.md`](vmm-web/README.md).

## vmm-reco: geometry and conversion

![Geometry page with two VMMs mapped wrongly and the suggestions to correct them](docs/images/reco_geometry.png)

*VMM 1.6 is reversed and VMM 1.1 has odd and even channels swapped: both are found from hits at the same time.*

```bash
cd vmm-reco
python3 -m venv .venv
.venv/bin/pip install -e '.[desktop]'
.venv/bin/vmmreco gui --window run.pcapng
```

The geometry is saved in the format of `convertFile -geo`. Conversions need vmm-sdat, found as under [convertFile after each subrun](vmm-web/README.md#convertfile-after-each-subrun); **Copy arguments for vmm-web** on the Conversion page gives the arguments to paste there. More in [`vmm-reco/README.md`](vmm-reco/README.md).
