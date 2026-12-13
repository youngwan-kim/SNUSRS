draft readme 

1. setup hardware (check gas inflow,HV / SRS and hybrid connection)
2. check SRS ethernet settings
3. start vmmsc (aliased in DAQ pc) - check pedestals, s-curves (set thresholds for each channels)
4. if 3 is ok, start ACQ (ACQ on button in vmmsc)
5. use tcpdump to save packet as pcapng files
6. use vmm-sdat/build/convertFile ( ./converFile -f filename.pcapng -geo ../run/GEMTest.json -save [[1],[0,1],[1]] -bc 44.444 )
7. use RecoTest/plot_vmmsdat.C macro ( root -l -b -q 'plot_vmmsdat.C("file.root")' )

for live monitoring you could use vmm-web monitoring utlity to check if the stream is valid

# Web slow control (`vmm-web`)

Setup, once:

```bash
cd vmm-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Run `./start.sh` and open `http://<DAQ PC>:8080`. Close vmmsc first: both programs use UDP ports 6006 and 6007.
**There is no password yet: anyone who can reach port 8080 can control the detector.** Start with `SNUSRS_HOST=127.0.0.1 ./start.sh` to allow only the DAQ PC.

| Variable | Default | Meaning |
|---|---|---|
| `SNUSRS_CONFIG_DIR` | `vmmsc/configs` inside or next to this repository, else `vmm-web/configs` | Configuration files |
| `SNUSRS_HOST`, `SNUSRS_PORT` | `0.0.0.0`, `8080` | Web server address |
| `SNUSRS_REPLY_TIMEOUT` | `3.0` | Seconds to wait for a FEC reply |
| `SNUSRS_CLOCK_SOURCE` | `2` | `2`: ESS firmware (44.4 MHz), `3`: RD51 firmware (40 MHz) |

Pedestal, threshold, S-curve and latency calibrations are disabled until they are ported again; use vmmsc.

### Without hardware

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
.venv/bin/python sim/fec_simulator.py <capture.pcapng>      # terminal 1
SNUSRS_REPLY_PORT=16007 ./start.sh                          # terminal 2
```

In the configuration, set both IP addresses to `127.0.0.1`.
