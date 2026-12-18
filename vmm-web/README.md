# vmm-web

DAQ and slow control for VMM3a hybrids read out with the SRS: configuration, calibration, runs, live monitoring and alarms, in a desktop window on the DAQ PC or in a browser.

![Run tab during a run](../docs/images/run.png)

This page is a tour with the first steps. Every function is described in the [main README](../README.md#daq-control-vmm-web). All pictures show the [simulated front-end](#without-hardware), not detector data.

## Start

```bash
cd SNUSRS/vmm-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-desktop.txt    # optional: own window instead of Chrome
.venv/bin/python desktop.py
```

Close vmmsc first: both use UDP ports 6006 and 6007. Without the window: `./start.sh`, then open `http://<DAQ PC>:8080`. Closing the window does not stop a run; *File → Stop DAQ server* stops the server.

Recording needs dumpcap with rights for your user, see [Setup on the DAQ PC](../README.md#setup-on-the-daq-pc). Control from other computers needs a password, see [Who can control](../README.md#who-can-control).

## Taking data

1. **Configuration**: load a file, then **Check links** and **Configure**.
2. **Calibration**: check pedestals and S-curves, set the thresholds.
3. **Run**: fill in the settings, **Start Run**.
4. **Live monitor**: watch rates, spectra and alarms.
5. **Run history**: the files of each run. Continue with [`vmm-reco`](../vmm-reco/README.md) for the geometry, conversion and clusters.

## Configuration

![Configuration tab](../docs/images/config.png)

All registers of every FEC, hybrid and VMM; rest the mouse on a name for its meaning. **Configure** sends them to the FECs, **Save** writes the file. **History and compare…** shows what changed between any two configurations.

**Channel mask** shows the masked channels of all VMMs; click a channel to change it:

![Channel mask tab with three masked channels](../docs/images/daq_mask.png)

## Calibration

![S-curves on the Calibration tab](../docs/images/calibration.png)

Pedestals, thresholds, S-curves, latencies and DACs. Nothing goes into the configuration before **Apply to configuration**.

The **health check** sends test pulses to every channel and reports dead, weak and changed ones:

![Health check](../docs/images/daq_health.png)

## Live monitor

![Live monitor](../docs/images/monitor.png)

Links, firmware and temperatures of the front-end, alarms, rates and spectra, also of past runs and compared with a reference. Further down on the same page:

**Detector strips**: hits per strip of each detector plane, here under a simulated Fe-55 source.

![Hits per strip in two planes](../docs/images/daq_strips.png)

**Channel**: the spectra of a single channel. Click a channel in any channel plot to choose it.

![Spectra of one channel](../docs/images/daq_channel.png)

**Noisy and dead channels**: compares each channel with the others of its VMM; the ticked ones can be masked in one step.

![List of noisy and dead channels](../docs/images/daq_noisy.png)

## Run history

![Run history tab](../docs/images/daq_runs.png)

The runs with their files. **Show in monitor** displays the histograms of a past run; **Convert run** runs `convertFile` on its files, if that is set up under *DAQ → Processing (convertFile)*.

## Without hardware

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python sim/fec_simulator.py --case source                              # terminal 1
SNUSRS_CONFIG_DIR=sim/configs SNUSRS_REPLY_PORT=16007 ./start.sh                  # terminal 2
```

Load `two_planes.json`, **Configure**, then start a run. The other cases are listed under [Without hardware](../README.md#without-hardware).

The simulator sends no time markers. Its files can be opened in `vmm-reco`, but `convertFile` finds no clusters in them; use `vmm-reco/tests/make_sample.py` to try that part.

Tests: `.venv/bin/pytest`
