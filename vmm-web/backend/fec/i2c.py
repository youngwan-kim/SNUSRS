"""
I2C ADC read — ported from FECConfigModule::ReadADC (SRS path).
The on-hybrid ADS1115 has 4 channels. The VMM routes its internal monitoring
signals (temperature diode, threshold DAC, pulser DAC, bandgap, per-channel)
to the MO output, which is wired to ADS1115 AIN2 (adc_chan=2).
All readings therefore use adc_chan=2.

Temperature conversion formula from daq_window.cpp:
  temperature_C = (725 - raw_mv) / 1.85

ADS1115 addresses: 0x48 (72) for vmm0 (even), 0x49 (73) for vmm1 (odd).
"""
import struct
import logging
import time
from fec.socket import command_lock, exchange

# ADS1115 at 128 SPS needs 7.8 ms per single-shot conversion.
# Without this delay, cmd3 (read) arrives before conversion completes
# and returns the previous (stale) result — making all sweep points identical.
_ADS1115_CONV_WAIT_S = 0.012

log = logging.getLogger(__name__)

PORT_I2C  = 6604

# ADS1115 input channel connected to VMM MO output
ADC_MO_CHAN = 2

# For SRS FEC with clock_source=2, the I2C mux channel for each hybrid slot
# is remapped. This matches vmmsc's g_hybrid_i2c array (clock_source=2 path).
# hybrid_map = 1 << _HYBRID_I2C_MAP[hybrid_index]
_HYBRID_I2C_MAP = [3, 2, 1, 0, 7, 6, 5, 4]


def _build_i2c_packet(counter: int, hybrid_index: int, i2c_addr: int,
                      read: bool, sc_data: int, sc_address: int = 0) -> bytes:
    hybrid_map = 1 << _HYBRID_I2C_MAP[hybrid_index]
    rw = 1 if read else 0
    return (
        struct.pack(">I", counter | 0x80000000)    # [0-3]  counter
        + struct.pack(">H", 0)                      # [4-5]
        + struct.pack(">B", hybrid_map)             # [6]    MUX subaddress
        + struct.pack(">B", (i2c_addr << 1) | rw)  # [7]    I2C addr + R/W
        + struct.pack(">B", 0xAA)                   # [8]    cmd
        + struct.pack(">B", 0xAA)                   # [9]    cmdType
        + struct.pack(">H", 0xFFFF)                 # [10-11] cmdLength
        + struct.pack(">I", 0)                      # [12-15] leading zero
        + struct.pack(">I", sc_address)             # [16-19] sc_address
        + struct.pack(">I", sc_data)                # [20-23] sc_data
    )


def read_adc_mv(fec_ip: str, hybrid_index: int, vmm_index: int,
                counter_base: int = 1) -> int | None:
    """Read the VMM MO output in mV, or None on error. Holds the command lock throughout."""
    with command_lock:
        return _read_adc_mv(fec_ip, hybrid_index, vmm_index, counter_base)


def _read_adc_mv(fec_ip: str, hybrid_index: int, vmm_index: int,
                 counter_base: int) -> int | None:
    """
    Read the VMM MO channel (AIN2) from the on-hybrid ADS1115.
    Returns raw ADC value in mV (0–2047), or None on error.

    The VMM must have been configured with sm5_sm0 selecting the desired
    monitoring signal (sm5_sm0=67 = temperature, sm5_sm0=64 = pulser DAC, etc.)
    before calling this function.
    """
    i2c_addr = 72 if (vmm_index % 2 == 0) else 73
    adc_chan = ADC_MO_CHAN  # always AIN2

    # Cmd 1: write ADS1115 config register — start single conversion on AIN2
    sc_data1 = (1 * 65536) + (1 * 32768 + (adc_chan + 4) * 4096 + 2 * 512 + 1 * 256) + 131
    pkt = _build_i2c_packet(counter_base, hybrid_index, i2c_addr, False, sc_data1)
    if exchange(pkt, fec_ip, PORT_I2C) is None:
        log.warning("I2C cmd1 timeout fec=%s hyb=%d vmm=%d", fec_ip, hybrid_index, vmm_index)
        return None

    # Wait for ADS1115 single-shot conversion to complete (128 SPS = 7.8 ms).
    # Without this, cmd3 reads the previous stale result.
    time.sleep(_ADS1115_CONV_WAIT_S)

    # Cmd 2: write pointer register → select conversion result register
    pkt = _build_i2c_packet(counter_base + 1, hybrid_index, i2c_addr, False, 0)
    if exchange(pkt, fec_ip, PORT_I2C) is None:
        log.warning("I2C cmd2 timeout fec=%s hyb=%d vmm=%d", fec_ip, hybrid_index, vmm_index)
        return None

    # Cmd 3: read conversion result
    pkt = _build_i2c_packet(counter_base + 2, hybrid_index, i2c_addr, True, 11141120)
    reply = exchange(pkt, fec_ip, PORT_I2C)
    if reply is None or len(reply) < 24:
        log.warning("I2C cmd3 timeout/short fec=%s hyb=%d vmm=%d", fec_ip, hybrid_index, vmm_index)
        return None

    raw = struct.unpack_from(">H", reply, 22)[0]
    mv = raw >> 4   # ADS1115 PGA=2 (±2.048V), 16-bit → 12-bit mV (0–2047)
    return mv


def mv_to_temperature(raw_mv: int) -> float:
    """Convert raw MO ADC reading (mV) to temperature in °C.
    Formula from daq_window.cpp: temperature = (725 - raw_mv) / 1.85
    Valid when VMM sm5_sm0 = 67 (temperature monitoring mode).
    """
    return (725 - raw_mv) / 1.85


# ── Hybrid information (FECConfigModule::ReadI2C) ───────────────────────────────

I2C_FIRMWARE, I2C_GEO, I2C_ID = 65, 66, 88


def _hybrid_i2c(fec_ip: str, hybrid: int, address: int, read: bool, value: int,
                n_bytes: int) -> bytes | None:
    """CommunicateWithHybridI2C: sc_address holds the byte count, sc_data the register."""
    pkt = _build_i2c_packet(1, hybrid, address, read, value, n_bytes)
    reply = exchange(pkt, fec_ip, PORT_I2C)
    return reply if reply is not None and len(reply) >= 24 else None


def read_hybrid_info(fec_ip: str, hybrid: int) -> dict | None:
    """Firmware version, geographical position and the 128-bit ID of a hybrid, or None."""
    with command_lock:
        if _hybrid_i2c(fec_ip, hybrid, I2C_FIRMWARE, False, 6, 1) is None:
            return None
        firmware = _hybrid_i2c(fec_ip, hybrid, I2C_FIRMWARE, True, 0, 4)
        if _hybrid_i2c(fec_ip, hybrid, I2C_GEO, False, 2, 1) is None:
            return None
        geo = _hybrid_i2c(fec_ip, hybrid, I2C_GEO, True, 0, 1)
        parts = []
        for n in range(1, 5):       # four times 4 bytes, register 0x80 of the ID chip
            if _hybrid_i2c(fec_ip, hybrid, I2C_ID, False, 0x80, 0) is None:
                return None
            part = _hybrid_i2c(fec_ip, hybrid, I2C_ID, True, 0, 4 * n)
            if part is None:
                return None
            parts.append(part[20:24].hex())
        if firmware is None or geo is None:
            return None
        return {"firmware": firmware[20:24].hex(), "geo": geo[23], "id": "".join(parts)}
