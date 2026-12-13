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
2. **Configuration**: load a file. **Check links**.
3. **Run**: fill in the settings, **Start Run**. Each subrun goes to its own file.
4. After an error, read the message and press **Message Acknowledged**.

Stop the server with *File → Stop DAQ server*, or Ctrl+C in the terminal. A run in progress is ended properly.

Files of a run:

```
~/snusrs_data/<run type>/Run_0033/run.json, config.json, run.log
                                  SubRun_000/Run_0033_SubRun_000_<time>.pcapng
```

Continue with `convertFile` as in step 6 above.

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

Pedestal, threshold, S-curve and latency calibrations are disabled until they are ported again; use vmmsc.

## Without hardware

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/python sim/fec_simulator.py <capture.pcapng>      # terminal 1
SNUSRS_REPLY_PORT=16007 ./start.sh                          # terminal 2
```

In the configuration, set both IP addresses to `127.0.0.1`.
