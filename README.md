draft readme 

1. setup hardware (check gas inflow,HV / SRS and hybrid connection)
2. check SRS ethernet settings
3. start vmmsc (aliased in DAQ pc) - check pedestals, s-curves (set thresholds for each channels)
4. if 3 is ok, start ACQ (ACQ on button in vmmsc)
5. use tcpdump to save packet as pcapng files
6. use vmm-sdat/build/convertFile ( ./converFile -f filename.pcapng -geo ../run/GEMTest.json -save [[1],[0,1],[1]] -bc 44.444 )
7. use RecoTest/plot_vmmsdat.C macro ( root -l -b -q 'plot_vmmsdat.C("file.root")' )

for live monitoring you could use vmm-web monitoring utlity to check if the stream is valid

# DAQ control (`vmm-web`)

One interface for configuration, runs and monitoring. It opens as a desktop window on the DAQ PC and in a browser on other computers. The server owns the hardware, so closing a window does not stop a run.

## Setup on the DAQ PC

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

## Taking data

Close vmmsc first: both programs use UDP ports 6006 and 6007.

1. `.venv/bin/python desktop.py` opens the window and starts the server if needed. Or run `./start.sh` and open `http://<DAQ PC>:8080`.
2. **Configuration**: load a file. **Check links**: this also reads the FEC and hybrid firmware versions and the hybrid IDs, shown on the **Live monitor** tab.
3. **Run**: fill in the settings, **Start Run**. Each subrun goes to its own file.
4. After an error, read the message and press **Message Acknowledged**.

Stop the server with *File → Stop DAQ server*, or Ctrl+C in the terminal. A run in progress is ended properly.

Files of a run:

```
~/snusrs_data/<run type>/Run_0033/run.json, config.json, run.log, housekeeping.csv
                                  SubRun_000/Run_0033_SubRun_000_<time>.pcapng
```

`run.json` also holds the firmware versions and hybrid IDs known at the start, and `housekeeping.csv` the VMM temperatures read during the run.

Continue with `convertFile` as in step 6 above.

## Housekeeping and alarms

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

## Who can control

Everybody who reaches port 8080 can watch. Commands need control, which one window has at a time. The DAQ PC needs no password and can always take over. Other computers need the password; without one set they can only watch. The connection is not encrypted, so use it inside the lab network or through `ssh -L 8080:localhost:8080 <DAQ PC>`. Such a tunnel counts as the DAQ PC.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `SNUSRS_DATA_DIR` | `~/snusrs_data` | Run files |
| `SNUSRS_CONFIG_DIR` | `vmmsc/configs` inside or next to this repository, else `vmm-web/configs` | Configuration files |
| `SNUSRS_RECORDER` | `auto` | `dumpcap`, `tcpdump` or `builtin` to use only that one |
| `SNUSRS_INTERFACE` | the one that leads to the FECs | Network interface to record from |
| `SNUSRS_HOST`, `SNUSRS_PORT` | `0.0.0.0`, `8080` | Web server address. `127.0.0.1`: DAQ PC only |
| `SNUSRS_REPLY_TIMEOUT` | `3.0` | Seconds to wait for a FEC reply |
| `SNUSRS_CLOCK_SOURCE` | `2` | `2`: ESS firmware (44.4 MHz), `3`: RD51 firmware (40 MHz) |

## Calibration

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

## Without hardware

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/python sim/fec_simulator.py                       # terminal 1
SNUSRS_REPLY_PORT=16007 ./start.sh                          # terminal 2
```

In the configuration, set both IP addresses to `127.0.0.1`. The simulator imitates chips with pedestals, noise and test pulses, so the calibrations work too. Give it a capture file to replay recorded data instead.
