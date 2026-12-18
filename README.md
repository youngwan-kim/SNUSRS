# SNUSRS

Data acquisition, slow control and analysis tools for VMM3a hybrids read out with the SRS.

![Run tab of the DAQ control program during a run](docs/images/run.png)

*The DAQ control program during a run. All screenshots show the [simulated front-end](#without-hardware), not detector data.*

| Path | Content |
|---|---|
| [`vmm-web/`](vmm-web) | DAQ control: configuration, calibration, runs, live monitoring and alarms |
| [`vmm-reco/`](vmm-reco) | Detector geometry, conversion with vmm-sdat and plots of the clusters, with an interface or on the command line |
| [`Scripts/debug_packet.py`](Scripts/debug_packet.py) | Prints the packets and hits per VMM of a pcapng file |
| [`Scripts/plot_vmmsdat.C`](Scripts/plot_vmmsdat.C) | ROOT macro: plots from the output of vmm-sdat |
| [`Scripts/plot_hitmap.py`](Scripts/plot_hitmap.py) | 2D hit maps from the histograms of `plot_vmmsdat.C` |
| [`PLAN.md`](PLAN.md) | Status and plan of the DAQ program |

**Contents**

- [Workflow](#workflow): [with vmm-web](#with-vmm-web), [with vmmsc](#with-vmmsc), [analysis](#analysis)
- [Geometry and conversion (`vmm-reco`)](#geometry-and-conversion-vmm-reco)
- [DAQ control (`vmm-web`)](#daq-control-vmm-web)
  - Start: [Setup on the DAQ PC](#setup-on-the-daq-pc), [Taking data](#taking-data), [Who can control](#who-can-control), [Without hardware](#without-hardware)
  - Prepare: [Configuration](#configuration), [Calibration](#calibration), [Health check](#health-check)
  - Monitor: [Live monitor](#live-monitor), [Housekeeping and alarms](#housekeeping-and-alarms), [Notifications](#notifications), [Past runs and the reference](#past-runs-and-the-reference)
  - Reference: [convertFile after each subrun](#convertfile-after-each-subrun), [Status feeds](#status-feeds), [Command log](#command-log), [Sleep](#sleep), [Settings](#settings)

## Workflow

First set up the hardware (gas flow, HV, SRS and hybrid connections) and check the network settings of the PC for the SRS.

### With vmm-web

1. Start the program and load a configuration ([Taking data](#taking-data)).
2. Check the pedestals and S-curves, and set the thresholds ([Calibration](#calibration)).
3. Start the run and watch the [Live monitor](#live-monitor).
4. Convert and plot the files ([Analysis](#analysis)).

### With vmmsc

1. Start `vmmsc` (an alias on the DAQ PC). Check the pedestals and S-curves, and set the threshold of each channel.
2. If they are fine, switch on **ACQ** in vmmsc.
3. Save the packets as a pcapng file with tcpdump.
4. Convert and plot the files ([Analysis](#analysis)).

### Analysis

With [`vmm-reco`](#geometry-and-conversion-vmm-reco), see the hits on a drawing of the detector, correct the mapping, convert and look at the clusters.

Or convert a pcapng file directly with `convertFile` of vmm-sdat, in `vmm-sdat/build`:

```bash
./convertFile -f filename.pcapng -geo ../run/GEMTest.json -save [[1],[0,1],[1]] -bc 44.444
```

Plot the result with the ROOT macro. The path of `libvmm-sdat.so` is written in the macro; change it on other PCs.

```bash
root -l -b -q 'Scripts/plot_vmmsdat.C("file.root")'
```

## Geometry and conversion (`vmm-reco`)

![Geometry page with two VMMs mapped wrongly and the suggestions to correct them](docs/images/reco_geometry.png)

*VMM 1.6 is reversed and VMM 1.1 has odd and even channels swapped: both are found from hits at the same time.*

```bash
cd vmm-reco
python3 -m venv .venv
.venv/bin/pip install -e '.[desktop]'
.venv/bin/vmmreco gui --window run.pcapng
```

The geometry is saved in the format of `convertFile -geo`. Conversions need vmm-sdat, found as under [convertFile after each subrun](#convertfile-after-each-subrun); **Copy arguments for vmm-web** on the Conversion page gives the arguments to paste there. More in [`vmm-reco/README.md`](vmm-reco/README.md).

## DAQ control (`vmm-web`)

A short tour with more pictures is in [`vmm-web/README.md`](vmm-web/README.md).

One interface for configuration, runs and monitoring. It opens as a desktop window on the DAQ PC and in a browser on other computers. The server owns the hardware, so closing a window does not stop a run.

### Setup on the DAQ PC

```bash
cd vmm-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-desktop.txt    # optional: own window instead of Chrome
.venv/bin/python set_password.py                     # only for control from other computers
```

To record with dumpcap (recommended, comes with Wireshark) without root, on Debian/Ubuntu:

```bash
sudo apt install wireshark-common
sudo dpkg-reconfigure wireshark-common               # answer Yes
sudo usermod -aG wireshark $USER                     # then log in again
```

Otherwise tcpdump is tried, then the built-in recorder. The built-in one needs no rights, but loses data if Python cannot keep up; this shows as lost frames.

### Taking data

Close vmmsc first: both programs use UDP ports 6006 and 6007.

1. `.venv/bin/python desktop.py` opens the window and starts the server if needed. Or run `./start.sh` and open `http://<DAQ PC>:8080`.
2. **Configuration**: load a file. **Check links**: this also reads the FEC and hybrid firmware versions and the hybrid IDs, shown on the **Live monitor** tab.
3. **Run**: fill in the settings, **Start Run**. Each subrun goes to its own file.
4. After an error, read the message and press **Message Acknowledged**.

Stop the server with *File → Stop DAQ server*, or Ctrl+C in the terminal. A run in progress is ended properly.

Files of a run:

```
~/snusrs_data/<run type>/Run_0033/run.json, config.json, run.log, housekeeping.csv
                                  SubRun_000/Run_0033_SubRun_000_<time>.pcapng, histograms.npz
```

`run.json` also holds the firmware versions and hybrid IDs known at the start, and `housekeeping.csv` the VMM temperatures read during the run. `histograms.npz` holds the Live monitor histograms at the end of the subrun (sums since the start of the run; NumPy format).

The Counters box shows the free disk space and, during a run, the time until the disk is full at the present write rate. The log warns once per run when that is less than an hour; at 1 GB free the run stops.

Continue with `convertFile` as under [Analysis](#analysis), or let the server do it ([convertFile after each subrun](#convertfile-after-each-subrun)).

### Who can control

Everybody who reaches port 8080 can watch. Commands need control, which one window has at a time. The DAQ PC needs no password and can always take over. Other computers need the password; without one set they can only watch. The connection is not encrypted, so use it inside the lab network or through `ssh -L 8080:localhost:8080 <DAQ PC>`. Such a tunnel counts as the DAQ PC.

### Without hardware

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/python sim/fec_simulator.py                       # terminal 1
SNUSRS_REPLY_PORT=16007 ./start.sh                          # terminal 2
```

In the configuration, set both IP addresses to `127.0.0.1`. The simulator imitates chips with pedestals, noise and test pulses, so the calibrations work too. Give it a capture file to replay recorded data instead.

`--case` chooses what the simulated chips see (`sim/scenarios.py`). Start the server with `SNUSRS_CONFIG_DIR=sim/configs` to get the configurations for them, then load the one in the table, Configure and start.

| Case | What it simulates | Configuration |
|---|---|---|
| `pulser` (default) | One hybrid, test pulses on every channel | `pulser.json` |
| `source` | Two strip planes (x on hybrid 0, y on hybrid 1) under an Fe-55 source: a spot in the middle, a few strips per cluster in both planes at the same time, escape peak at half the charge | `two_planes.json` |
| `cosmics` | The same planes, crossed by cosmic muons all over the area: Landau-like charge, wider clusters, about 100 per second | `two_planes.json` |
| `faulty` | Fe-55 over the whole area, with noisy channels (hybrid 0: VMM 0 channels 10 and 11, VMM 1 channel 40) and dead ones (hybrid 1: VMM 0 channels 20–23, VMM 1 channel 5). The noisy and dead channel check should find exactly these | `two_planes.json` |

For the two-plane cases, enter this under *Strip map…* on the Live monitor:

```
-vmm  [[0,0,1,0],[0,0,1,1],[0,1,1,2],[0,1,1,3]]
```

### Configuration

![Configuration tab with the FEC, hybrid and VMM registers](docs/images/config.png)

**Folder…** on the Configuration tab chooses the folder of the configuration files on the DAQ PC: one click on a known one (vmmsc, the simulator's, or one used before), or browse to another and press *Use this folder*. The choice is kept for the next start. `SNUSRS_CONFIG_DIR`, if set when the server starts, takes its place.

The **Configuration** tab holds the registers of every FEC, hybrid and VMM. Rest the mouse on a register name to see what it does. **Configure** sends the configuration to the FECs, **Save** writes it to a file.

#### Configuration history

Every configuration sent to the FECs is kept in `~/snusrs_data/config_history/` (a new file only when it changed). *Configuration → History and compare…* lists register differences between any two: sent ones, the configuration of a run, files, and the active one. Channels with the same change are shown together, e.g. `sd` on channels 0–31. **Make A active** restores an older one; press Configure to send it.

### Calibration

![Calibration tab with the S-curves of one VMM](docs/images/calibration.png)

On the **Calibration** tab, choose a type and press **Start**. The chips get their configuration back afterwards, also after Stop or an error. New settings only go into the configuration with **Apply to configuration**; then **Configure** sends them and **Save** keeps them.

| Type | Result | Apply changes |
|---|---|---|
| Pedestal, Threshold: measure | mV per channel | nothing |
| Threshold: calibrate in mV | Same height above pedestal for every channel | `sdt`, `sd` |
| Threshold: trim noisy channels | Noisy channels get a higher threshold, or a mask | `sd`, `sm` |
| S-curve | 50 % point and noise per channel | nothing |
| Reset latency, Test pulse latency | Best latency per FEC | `latency_reset`, `tp_latency` |
| Pulser DAC, Threshold DAC | mV per DAC step | nothing |

Results are saved in `~/snusrs_data/calibration`. They differ from vmmsc in these points:

- Channels masked by the user stay masked. vmmsc removes all masks when a threshold calibration is applied.
- The S-curve fit takes the plateau from the data. vmmsc needs a pulse rate of 10 kHz.
- A latency is only offered if the BCIDs agree within 1. vmmsc takes the best of the scan, however bad.

Not available here, use vmmsc: *Calibrate with data* for thresholds, S-curves from noise, ADC and TDC trims, and the offline ADC, time and timewalk calibrations.

### Health check

*DAQ → Health check* (or *Health check* on the Calibration tab) sends test pulses to every channel for a second, with the threshold half-way up the pulse, so every working channel sees every pulse. It reports channels without hits (dead), with fewer than half the median (weak), and with a mean charge more than 10 % away from the last health check made with the same settings. The configuration is sent again afterwards and nothing in it is changed. The results are saved in `~/snusrs_data/calibration/<time>_health.json`; the first check is the reference for the next one, so make one when the setup is known to be good.

### Live monitor

![Live monitor tab with the front-end table, alarms and histograms](docs/images/monitor.png)

The histograms add up over the whole run. Channel occupancy above shows one noisy and three masked channels on VMM 1.

#### One channel

The **Channel** panel on the Live monitor tab shows the charge (ADC), fine time (TDC) and coarse time (BCID) spectra of one channel, with its hits, means and its mask, trim and test pulse in the active configuration. Choose the VMM and channel there, step with ◀ ▶, or click a channel in *Channel occupancy*, in a *Channel × ADC* heatmap or in *Hits per channel*. The spectra add up like the other histograms and are cleared with them.

The plots follow the plot window of the BabyMIND front-end program:

- **Show** *4 channels*: the chosen channel and the next three, in one quantity; ◀ ▶ then step by four.
- **Plot**: ADC, TDC and BCID together (one channel only), or one of them.
- **Rebin** adds up 2 to 16 bins into one, **Log** makes the hits axis logarithmic, and **Full range** shows the whole range instead of the part with hits.
- **Plot to file** saves the shown spectra as one PNG picture, **Data to file** as a CSV table with the chosen binning. The reference is in the picture only.
- **Clear all histograms** is the same as *Reset histograms*: it clears every channel, not only the shown ones.

#### Detector strips

*Detector strips* on the Live monitor tab shows the hits per strip of every detector plane. The map is written like the options of convertFile, so the text of your convertFile command can be pasted under *Strip map…*:

- `-vmm`: `[[detector, plane, fec, vmm], …]`, with fec the FEC ID in the data (10.0.0.2 is 2). The VMMs of a plane follow each other in the order given, 64 strips each; channel 0 of a VMM is its first strip.
- `-axis`: `[[[detector, plane], 1], …]` counts the strips of that plane from the other end.
- *Odd and even channels swapped* corresponds to `-map gem_swapped`.

The dialog also shows the matching convertFile options. These are the options of older versions of vmm-sdat. Newer ones take a geometry file instead (`-geo`), which is not read here: make it with [`vmm-reco`](#geometry-and-conversion-vmm-reco). Micromegas mappings (`-map mm1`) are not supported either. The map is saved in `~/snusrs_data/strip_map.json`.

#### Noisy and dead channels

*Noisy and dead channels* on the Live monitor tab compares every channel with the median of the unmasked channels of its VMM, using the hits since the last reset: above 5 × the median is noisy, below 0.1 × is low, none is dead (both limits can be changed). It needs hits spread over the chips, such as noise, a source or cosmics; with a narrow beam the channels outside it look dead. Noisy channels are ticked; **Mask ticked channels** masks them in the active configuration (stop the run first), then press Configure to send and Save to keep them. Click a row to see the channel in the Channel panel.

The *Hit rate per VMM* plot shows each VMM's rate over the last 10 minutes, so a VMM or hybrid that stops sending stands out.

### Housekeeping and alarms

The **Live monitor** tab shows each FEC and hybrid: link, firmware, ID, VMM temperatures, frames and lost frames. During runs the server checks the links and reads the temperatures every 30 s, and watches the data of each FEC every second. A problem raises an alarm:

| Alarm | Level |
|---|---|
| FEC does not answer, hybrid link lost | error |
| VMM temperature above the error limit (70 °C) | error |
| VMM temperature above the warning limit (60 °C) | warning |
| No frames from a FEC for 30 s while acquisition is on | error |
| Lost frames in one interval | warning |
| No reply from a VMM's ADC | warning |

Alarms stay, also when their cause is gone, until somebody presses **Acknowledge**. No run starts while an error alarm is not acknowledged. With *An error alarm stops the run* set, an error also ends the run and locks the controls like any run error. The limits, and whether the hardware is read during runs, always or only with **Read now**, are under *DAQ → Alarm settings*, saved in `~/snusrs_data/housekeeping.json`.

A temperature is only read for a VMM whose `sm5_sm0` is 67; for other values the table shows what the monitoring output carries. Not yet checked on hardware: whether a FEC sends frames while no hits arrive. If it does not, a quiet run (e.g. cosmics with few hits) needs *No data* set longer or to 0.

### Notifications

*DAQ → Notifications…* sends errors (run errors, error alarms, anything logged as an error), and if wanted warnings and the end of each run, to a chat webhook (Slack, Mattermost, Rocket.Chat or Discord), a Telegram bot, or by email over SMTP. Messages within a few seconds are sent together, at most one every 30 s. **Save and send a test** checks the settings; the Alarms box shows where notifications go and turns red when sending failed. The settings, with addresses, tokens and passwords, are in `~/.config/snusrs/notify.json` (readable only by the user), next to the control password. Only the window that has control can open them, and it sees set secrets only as `********`.

### Past runs and the reference

**Show** at the top of the Live monitor, or **Show in monitor** on the Run history tab, displays the histograms saved with a past run, for the whole run or one subrun, instead of the live ones. The toolbar turns yellow while a saved run is shown; **Back to live data** returns. The channel panel and the noisy/dead channel check then work on the saved run (the check with that run's configuration).

The **Reference** box keeps one set of histograms to compare with: **Use the shown run as reference** (or the live histograms, when no saved run is shown). The reference is a copy in `~/snusrs_data/reference/`, so it stays when the run is deleted. With **Overlay** ticked, the spectra show the reference as dotted lines scaled to the same number of hits, and the table lists per VMM the hit rate, the mean ADC and how different the ADC distribution is (largest difference of the cumulative distributions). Rates that differ by more than ×1.5 and shapes that differ by more than 10 % are marked.

### convertFile after each subrun

Under *DAQ → Processing (convertFile)*, switch on *Run convertFile on each subrun file* and give the arguments, for example

```
-f {file} -geo /home/daq/geos/GEMTest.json -save [[1],[0,1],[1]] -bc 44.4444
```

`{file}` is the subrun file; `{name}`, `{folder}`, `{run}` and `{subrun}` are also filled in. The files are converted one at a time, at low priority, in the folder of the file, so give `-geo` and `-cal` with full paths. The output of each conversion goes to `<file>.convert.log` next to it; a failure appears as a warning in the log but does not stop the run. **Convert run** on the Run history tab converts a finished run again with the present arguments.

The program itself is set on the DAQ PC only: `SNUSRS_CONVERT`, else `convertFile` on the PATH or in `~/vmm-sdat/build`.

### Status feeds

For terminals, Grafana or slow control; readable by everybody, like the interface (*Help → Status feeds*):

| Address | Content |
|---|---|
| `/api/feed` | JSON: state, run and subrun, hit rate, hits, lost frames, file size, write rate, free disk, alarms, temperatures, frames per FEC |
| `/api/feed.txt` | The same in one line: `watch -n 2 curl -s http://<DAQ PC>:8080/api/feed.txt` |
| `/api/metrics` | Prometheus format (`snusrs_hit_rate_hz`, `snusrs_run_number`, …), for a Prometheus scrape and Grafana |

### Command log

Every command sent to a FEC and every reply is logged in hex, with the time in milliseconds, in `~/snusrs_data/commands/commands_<date>.log`, one file per day. *View → Command log* shows the newest 1000. Timeouts and send errors are marked `!!`.

### Sleep

While a run, a calibration or acquisition is on, the server keeps the PC from going to sleep (`caffeinate` on macOS, `systemd-inhibit` on Linux, the system call on Windows). The status line says *PC kept awake*. If that is not possible, a warning says so; switch off sleep in the system settings then. Screen locking is not affected.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `SNUSRS_DATA_DIR` | `~/snusrs_data` | Run files |
| `SNUSRS_CONFIG_DIR` | `vmmsc/configs` inside or next to this repository, else `vmm-web/configs` | Configuration files |
| `SNUSRS_RECORDER` | `auto` | `dumpcap`, `tcpdump` or `builtin` to use only that one |
| `SNUSRS_INTERFACE` | the one that leads to the FECs | Network interface to record from |
| `SNUSRS_HOST`, `SNUSRS_PORT` | `0.0.0.0`, `8080` | Web server address. `127.0.0.1`: DAQ PC only |
| `SNUSRS_REPLY_TIMEOUT` | `3.0` | Seconds to wait for a FEC reply |
| `SNUSRS_CLOCK_SOURCE` | `2` | `2`: ESS firmware (44.4 MHz), `3`: RD51 firmware (40 MHz) |
| `SNUSRS_CONVERT` | `convertFile` on the PATH, else `~/vmm-sdat/build/convertFile` | Program for the conversion after each subrun |
| `SNUSRS_COMMAND_LOG` | `1` | `0`: no command log |
| `SNUSRS_KEEP_AWAKE` | `1` | `0`: let the PC sleep during runs |
