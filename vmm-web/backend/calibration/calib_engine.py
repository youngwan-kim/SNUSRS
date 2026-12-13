"""
VMM3a calibration routines that only need the on-hybrid ADC.

Pedestal, threshold, S-curve and latency are not available yet. The first port of these applied
channel settings to the whole chip (changing the peaking time) and looked up the wrong VMM; they
will be ported again from CalibrationModule in vmmsc.
"""
import asyncio
import copy

from core.events import events
from core.state import daq
from fec.config_module import FECController
from fec.i2c import read_adc_mv
from fec.socket import get_fec_socket

DAC_POINTS = list(range(0, 1001, 100))      # as in MeasurePulserOrThresholdDAC
SETTLE_S = 0.05

PULSER_DAC = ("pulser DAC", 64, "sdp10")        # name, sm5_sm0, register swept
THRESHOLD_DAC = ("threshold DAC", 65, "sdt")


async def sweep_dac(which: tuple[str, int, str]) -> dict:
    """
    Measure a DAC in mV at 11 settings for every VMM, then restore the active configuration.
    Returns {vmm label: {"dac": [...], "mv": [...]}}.
    """
    name, monitor, register = which
    loop = asyncio.get_running_loop()
    results = {}
    async with daq.operation(f"{name} measurement"):
        events.info(f"Measuring {name}")
        for fec in daq.config["fecs"]:
            for hybrid in fec.get("hybrids", []):
                for chip in (0, 1):
                    if f"vmm{chip}" not in hybrid:
                        continue
                    label = f"fec{fec['fec']}_hyb{hybrid['hybrid']}_vmm{chip}"
                    work = copy.deepcopy(fec)
                    vmm = next(h for h in work["hybrids"]
                               if h["hybrid"] == hybrid["hybrid"])[f"vmm{chip}"]
                    controller = FECController(work, get_fec_socket())
                    values = []
                    try:
                        for dac in DAC_POINTS:
                            vmm.update({"sm5_sm0": monitor, register: dac})
                            if not await controller.config_vmm(hybrid["hybrid"], chip):
                                values.append(None)     # never record a reading of the old setting
                                continue
                            await asyncio.sleep(SETTLE_S)
                            values.append(await loop.run_in_executor(
                                None, read_adc_mv, fec["ip_fec"], hybrid["hybrid"], chip))
                    finally:
                        original = FECController(fec, get_fec_socket())
                        if not await original.config_vmm(hybrid["hybrid"], chip):
                            daq.configured_revision = None
                            events.error(f"{label}: could not restore the configuration. "
                                         "Configure the FECs again.")
                    if None in values:
                        events.warning(f"{label}: {values.count(None)} {name} readings failed")
                    results[label] = {"dac": DAC_POINTS, "mv": values}
        events.info(f"Measurement of {name} finished")
    return results
