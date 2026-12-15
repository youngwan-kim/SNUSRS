# SNUSRS DAQ: status and plan

As of 2026-12-14.

## Summary

SNUSRS now has a BabyMIND-style DAQ program for VMM3a/SRS: run control with subruns, server-side recording, live monitoring, access control and the vmmsc calibrations. Phases 1–3 are done and tested against a simulated FEC (126 automated tests as of 2026-12-14). None of it has run on real hardware yet, so the next step is a check on the DAQ PC, then a choice among the extra features below.

Housekeeping and alarms (features 1 and 2) followed on 2026-12-13, then the rate feed, keep awake, command log and automatic convertFile (3, 4, 8, 12), per-channel views (9), and from a second list: noisy and dead channel finder (14), rate per VMM (16), health check (22), strip hit map (17), notifications (18). On 2026-12-14: histograms saved with each subrun (13), reference histograms (10), configuration history and diff (21), time until the disk is full (24). All work is in local commits on the `daq-gui` branch of SNUSRS. Nothing has been pushed.

## Work done

| Commit | Phase | What it added |
| --- | --- | --- |
| (this commit) | 4 | Histograms saved with each subrun and shown again in the Live monitor (whole run or one subrun); reference histograms with overlay and a comparison per VMM; history of every configuration sent, with a register diff of any two and restore; disk free and time until full, with a warning |
| 404e7ba | 4 | Notifications of errors (and optionally warnings, run ends) by chat webhook, Telegram or email |
| 624ea72 | 4 | Hits per detector strip and plane on the Live monitor, with the map written like convertFile's -vmm/-axis |
| 04d10e4 | 4 | Noisy and dead channel finder with one-click masking, hit rate per VMM over time, health check with test pulses compared with the last one (DAQ → Health check) |
| fc890ca | 4 | Channel panel on the Live monitor: charge, TDC and BCID spectra of one channel, chosen by clicking a heatmap. Histograms are now kept per channel and counted in batches (22 M hits/s on the Mac, was 15) |
| c5dfc8c | 4 | Status feeds (`/api/feed`, `/api/feed.txt`, Prometheus `/api/metrics`), PC kept awake while taking data, raw command log (file per day, View → Command log), convertFile after each subrun and Convert run in the history |
| fec52a8 | 4 | Housekeeping and alarms on the Live monitor tab: FEC and hybrid firmware, hybrid IDs, temperatures with history, frames and lost frames per FEC; latching alarms that block Start Run and can stop a run; `housekeeping.csv` and hardware info per run. The FEC status and Temperature tabs were removed |
| 4c8c702 | 3 | Calibration page says so when the running server is older than the page |
| dbdfb6e | 3 | Calibrations: pedestal, threshold (measure, calibrate in mV, trim noisy channels), S-curve, reset and TP latency, pulser and threshold DAC. Work on a copy of the configuration, Apply to keep the result, results saved as JSON. Simulator models chips with known true values |
| 295e4e6 | 2 | Run tab (run/subrun sequence, Start Run, Stop Run, Message Acknowledged), recording with dumpcap, tcpdump or a built-in writer, run history, one controller at a time with a password for other computers, expert switch, desktop window (`desktop.py`) |
| e97235a | 1 | Classic desktop look after BabyMIND: menu bar, framed groups, notebook tabs, white plots, log panel |
| 7cc646d | 1 | DAQ state on the server, commands corrected against vmmsc (channel monitor, link status, trigger settings, FEC IDs, I2C lock), readable capture files, simulator, tests |

Deliberate differences from vmmsc:

- Channel masks set by the user stay masked after a threshold calibration. vmmsc removes them, and its option to mask noisy channels never takes effect.
- A latency is only offered if the BCIDs agree within 1. vmmsc takes the best scanned value, however far off.
- The S-curve fit takes the plateau from the data (vmmsc needs 10 kHz test pulses) and reports realistic errors (vmmsc's are about 2.4 times too small).

Not ported, still in vmmsc: threshold "calibrate with data", S-curves from noise, ADC and TDC trims, offline ADC, time and timewalk calibrations.

## How to run it

Without hardware, on the Mac. The simulator imitates chips with pedestals, noise, test pulses and latencies; give it a capture file to replay recorded data instead.

```
cd SRS/SNUSRS/vmm-web
.venv/bin/python sim/fec_simulator.py                                      # terminal 1
SNUSRS_HOST=127.0.0.1 SNUSRS_REPLY_PORT=16007 .venv/bin/python desktop.py  # terminal 2
```

In the configuration, set both IP addresses to `127.0.0.1`. Stop the server with File → Stop DAQ server; closing the window leaves it running. After changing code, restart the server: the page is read from disk, the server code is not.

On the DAQ PC (close vmmsc first, both use UDP ports 6006 and 6007):

```
cd SRS/SNUSRS/vmm-web
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-desktop.txt
.venv/bin/python set_password.py     # only for control from other computers
.venv/bin/python desktop.py
```

For recording with dumpcap without root: install `wireshark-common`, answer Yes in `dpkg-reconfigure wireshark-common`, add the user to the `wireshark` group, log in again. Tests: `.venv/bin/pytest` (about 2 minutes).

## Hardware check on the DAQ PC

Everything so far was tested against the simulator only. On one hybrid, compare with vmmsc:

- [ ] Link status: same hybrids linked as in vmmsc
- [ ] Temperature: same reading as vmmsc
- [ ] Configure: the chips behave as with the same file loaded in vmmsc
- [ ] Short run: files are written; the recorder used is dumpcap or tcpdump, not built-in
- [ ] `convertFile` reads a subrun file, also when started by the server after a subrun (DAQ → Processing)
- [ ] Strip map: the convertFile -vmm/-axis of the setup give the strip profiles expected (and which vmm-sdat version uses `-geo`)
- [ ] Notifications reach the lab's chat or mail from the DAQ PC (Save and send a test)
- [ ] Keep awake works on the DAQ PC (status line says *PC kept awake* during a run, no warning)
- [ ] Pedestal on one VMM: values near 170 mV, like vmmsc
- [ ] S-curve on one VMM: edges fitted, 50 % points close to vmmsc's
- [ ] Latency calibrations find the values the setup already uses
- [ ] Firmware versions and hybrid IDs match what vmmsc prints at its link check
- [ ] A FEC sends frames while no hits arrive (decides whether the No data alarm suits quiet runs)
- [ ] Temperature reads during a run do not disturb the data
- [ ] Saving histograms after a subrun takes well under a second with all FECs (about 11 MB per FEC before compression)
- [ ] After the first good run: make it the reference (Live monitor → Reference)

If something differs, note the vmmsc value and ours; the register packing and the simulator's chip model are the first suspects.

## Candidate features

The run control of BabyMIND is already covered. These are the remaining BabyMIND and UNIGE FrontEnd features, mapped to SRS. Effort and value are estimates.

| # | Feature | From | What it would do in SNUSRS | Effort | Value |
| --- | --- | --- | --- | --- | --- |
| 1 | Housekeeping and alarms (done) | ClientGUI monitoring panel | Read VMM temperatures automatically during runs, keep a history, raise the error lock on limits (temperature, lost frames rising, no data for 30 s), optionally stop the run | Medium | High |
| 2 | FEC status panel (done, in the Live monitor tab) | ClientGUI error counters, AllFirmware | Per FEC and hybrid: link state, firmware version, lost frames, overflow flags, updated during runs; firmware version written to `run.json` | Medium | High |
| 3 | Rate feed for other programs (done) | RateMonitor.exe, Tera Term | A plain feed (JSON or one text line per second) of run, rate, file size, for SSH, Grafana or slow control | Small | Medium |
| 4 | Keep the DAQ PC awake (done) | DAQ_KeepAwake | Block sleep while a run is active (`systemd-inhibit` on Linux, `caffeinate` on macOS) | Small | Medium |
| 5 | One-click start | Start_BabyMIND_DAQ.cmd | Desktop shortcut on the DAQ PC, optional systemd service so the server starts at boot | Small | Medium |
| 6 | Trigger and spill handling | MCB, SYNC, Start/Stop Trigger | Count triggers per subrun, start a subrun on the first trigger, record spill numbers. Only with an external trigger or spill signal | Medium | Depends on setup |
| 7 | Run information inside the files | SetRunProperties | Run number, type and comment as a comment in each pcapng file | Small | Low |
| 8 | Command log (done) | DAQ server logger | Raw log of every command and FEC reply with timestamps, for debugging hardware faults | Small | Medium |
| 9 | Per-channel views (done) | UNIGE FrontEnd board tabs | Click a channel to see its charge and time spectra | Medium | Medium |
| 10 | Reference histograms (done) | UNIGE FrontEnd | Save a good histogram set and overlay it on the live one | Medium | Medium |
| 11 | Online clustering | Phase 4 plan | Clusters per event in the live monitor (the vmmsc menu entry does nothing today) | Large | Depends on use |
| 12 | Automatic convertFile (done) | Phase 4 plan | Run `convertFile` on each subrun file after it closes | Small | Medium |

Second list (2026-12-13), not from BabyMIND; 14, 16, 17, 18 and 22 were chosen:

| # | Feature | What it would do | Effort | Value |
| --- | --- | --- | --- | --- |
| 13 | Histograms saved with each subrun (done) | Save the monitor histograms in the subrun folder; open a past run in the Live monitor; makes 10 nearly free | Small–medium | High |
| 14 | Noisy and dead channel finder (done) | Channels far from the median of their VMM, one-click mask | Small–medium | High |
| 15 | Replay a recorded file | Open a pcapng of a past run in the Live monitor | Medium | Medium–high |
| 16 | Rate per VMM over time (done) | Hit rate per VMM, so a VMM or hybrid that drops out shows | Small | Medium |
| 17 | Strip hit map (done) | Hits per detector strip and plane, from the `convertFile` detector mapping | Medium | Medium |
| 18 | Alarm notifications (done) | Alarms and run errors by email, Slack/Mattermost or Telegram | Small | High for long runs |
| 19 | Shift logbook | Notes on a timeline tagged with the run, editable comments, shift summary | Small | Medium |
| 20 | Run queue | Several runs with different configurations one after another | Medium | Medium |
| 21 | Configuration history and diff (done) | Every activated configuration kept; register differences between two | Small–medium | Medium–high |
| 22 | Health check (done) | Test pulses on every channel, compared with the last check | Medium | Medium |
| 23 | Copy to storage | rsync each subrun to a storage server and verify | Small–medium | High if the disk is small |
| 24 | Time-left estimate (done) | "Disk full in X h" from the write rate | Small | Medium |
| 25 | HV, gas and environment readout | Read HV supply, gas flow, sensors; record and alarm | Medium–large | High if readable |
| 26 | Phone view | Compact read-only page | Small | Low–medium |

## Recommended order

1. Hardware check on the DAQ PC. It may change what needs fixing before anything new.
2. ~~Housekeeping and alarms (1) and the FEC status panel (2)~~: done.
3. ~~Small additions: keep awake (4), rate feed (3), command log (8), automatic convertFile (12)~~: done. One-click start (5) is left; it needs the DAQ PC's operating system.
4. Trigger and spill handling (6), if the setup has a trigger or spill signal.
5. ~~Per-channel views (9)~~: done. ~~Reference histograms (10)~~: done; set one after the first good real run.
6. Online clustering (11), if wanted.

Each step ends with tests, a check in the browser, a local commit and a stop for review.

## Open questions

- [ ] Which candidate features to build, and in what order?
- [ ] Does the setup have an external trigger or a beam spill signal (feature 6)?
- [ ] Which operating system runs on the DAQ PC (affects keep-awake, autostart and recorder permissions)?
- [ ] Alarm limits: defaults are 60 °C warning, 70 °C error, 30 s without data. Right for this setup?
- [ ] Should an error alarm stop the run? Default: no, it only warns and blocks the next Start Run.
- [ ] When should the `daq-gui` branch be pushed, and merged into the main branch?

## Reference

| Item | Where |
| --- | --- |
| Code | `SRS/SNUSRS/vmm-web`, branch `daq-gui`, local commits only |
| Server | `backend/`: `core/` state, access, events; `fec/` commands; `acquisition/` decoding and histograms; `run/` run sequence and recording; `calibration/` calibrations |
| Interface | `frontend/index.html`, `frontend/js/`, `frontend/css/style.css` |
| Simulator | `sim/fec_simulator.py`, chip model in `sim/chips.py` |
| Tests | `tests/` (85 tests) |
| Setup and use | `SRS/SNUSRS/README.md` |
| Run data | `~/snusrs_data/<run type>/Run_NNNN/` (`run.json`, `config.json`, `run.log`, `SubRun_NNN/*.pcapng`) |
| Calibration results | `~/snusrs_data/calibration/*.json` |
| Password for remote control | `~/.config/snusrs/password.json` (hashed) |
| Original programs, not changed | `SRS/vmmsc`, `BabyMindDAQ_ClientGUI`, `BabyMindDAQ_Server_LANL2020`, `BabyMindFrontEnd_UNIGE_v1.0.1.826` |
