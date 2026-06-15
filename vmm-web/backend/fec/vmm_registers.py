"""
VMM3a SPI register builders.
Ported from FECConfigModule::FillGlobalRegisters / FillChannelRegisters / FillGlobalRegisters2.
All functions return Python ints (the 32-bit word ready for the packet).
"""


def _bits(value: int, n_bits: int) -> str:
    return format(value, f"0{n_bits}b")


def _reversed_bits(value: int, n_bits: int) -> str:
    return _bits(value, n_bits)[::-1]


# ── FillGlobalRegisters (SPI bank 1: indices 67,68,69) ───────────────────────

def fill_global_registers(vmm: dict, fec: dict) -> tuple[int, int, int]:
    """Returns (spi0, spi1, spi2) as ints (the global bank 1 words)."""

    def g(key: str, default: int = 0) -> int:
        return int(vmm.get(key, fec.get(key, default)))

    # ── SPI word 0 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    b[4]  = str(g("slvs"))
    b[5]  = str(g("s32"))
    b[6]  = str(g("stcr"))
    b[7]  = str(g("ssart"))
    b[8]  = str(g("srec"))
    b[9]  = str(g("stlc"))
    b[10] = str(g("sbip"))
    b[11] = str(g("srat"))
    b[12] = str(g("sfrst"))
    b[13] = str(g("slvsbc"))
    b[14] = str(g("slvstp"))
    b[15] = str(g("slvstk"))
    b[16] = str(g("slvsdt"))
    b[17] = str(g("slvsart"))
    b[18] = str(g("slvstki"))
    b[19] = str(g("slvsena"))
    b[20] = str(g("slvs6b"))
    b[21] = str(g("sL0enaV"))
    b[22] = str(g("slh"))
    b[23] = str(g("slxh"))
    b[24] = str(g("stgc"))
    # [25-29] not used
    b[30] = str(g("reset1"))
    b[31] = str(g("reset2"))
    spi0 = int("".join(b), 2)

    # ── SPI word 1 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    # threshold DAC lowest 6 bits [0-5]
    sdt_bits = _bits(g("sdt"), 10)
    for i, bit in enumerate(sdt_bits[4:10]):  # bits [4..9] of 10-bit value
        b[i] = bit
    # pulse DAC 10-bit [6-15]
    sdp10 = _bits(g("sdp10"), 10)
    for i, bit in enumerate(sdp10):
        b[6 + i] = bit
    # ADC control [16-25]
    sc10b = _bits(g("sc10b"), 2)
    b[16], b[17] = sc10b[0], sc10b[1]
    sc8b = _bits(g("sc8b"), 2)
    b[18], b[19] = sc8b[0], sc8b[1]
    sc6b = _bits(g("sc6b"), 3)
    b[20], b[21], b[22] = sc6b[0], sc6b[1], sc6b[2]
    b[23] = str(g("s8b"))
    b[24] = str(g("s6b"))
    b[25] = str(g("s10b"))
    b[26] = str(g("sdcks"))
    b[27] = str(g("sdcka"))
    b[28] = str(g("sdck6b"))
    b[29] = str(g("sdrv"))
    b[30] = str(g("stpp"))
    spi1 = int("".join(b), 2)

    # ── SPI word 2 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    b[0]  = str(g("sp"))
    b[1]  = str(g("sdp"))
    b[2]  = str(g("sbmx"))
    b[3]  = str(g("sbft"))
    b[4]  = str(g("sbfp"))
    b[5]  = str(g("sbfm"))
    b[6]  = str(g("slg"))
    # channel to monitor [7-12]
    # sm5_sm0: 0–63 = channel (scmx=1), 64–67 = internal (scmx=0, stored as val-63: 1=Pulser DAC, 2=Threshold DAC, 3=Bandgap, 4=Temperature)
    sm5_sm0_raw = g("sm5_sm0")
    if sm5_sm0_raw >= 64:
        sm_val   = sm5_sm0_raw - 63   # 64→1, 65→2, 66→3, 67→4
        scmx_bit = 0
    else:
        sm_val   = sm5_sm0_raw
        scmx_bit = g("scmx", g("sbmx"))
    sm = _bits(sm_val, 6)
    for i, bit in enumerate(sm):
        b[7 + i] = bit
    b[13] = str(scmx_bit)
    b[14] = str(g("sfa"))
    b[15] = str(g("sfam"))
    # peak time [16-17]
    st_bits = _bits(g("st"), 2)
    b[16], b[17] = st_bits[0], st_bits[1]
    b[18] = str(g("sfm"))
    # gain [19-21]
    sg = _bits(g("sg"), 3)
    b[19], b[20], b[21] = sg[0], sg[1], sg[2]
    b[22] = str(g("sng"))
    b[23] = str(g("stot"))
    b[24] = str(g("sttt"))
    b[25] = str(g("ssh"))
    # TAC slope [26-27]
    stc = _bits(g("stc"), 2)
    b[26], b[27] = stc[0], stc[1]
    # threshold DAC highest 4 bits [28-31]
    sdt_bits = _bits(g("sdt"), 10)
    b[28], b[29], b[30], b[31] = sdt_bits[0], sdt_bits[1], sdt_bits[2], sdt_bits[3]
    spi2 = int("".join(b), 2)

    return spi0, spi1, spi2


# ── FillGlobalRegisters2 (SPI bank 2: indices 0,1,2) ─────────────────────────

def fill_global_registers2(vmm: dict, fec: dict) -> tuple[int, int, int]:
    """Returns (spi0, spi1, spi2) for global bank 2."""

    def g(key: str, default: int = 0) -> int:
        return int(vmm.get(key, fec.get(key, default)))

    # ── SPI word 0 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    b[31] = str(g("nskipm_i"))
    spi0 = int("".join(b), 2)

    # ── SPI word 1 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    b[0]  = str(g("sL0cktest"))
    b[1]  = str(g("sL0dckinv"))
    b[2]  = str(g("sL0ckinv"))
    b[3]  = str(g("sL0ena"))
    # truncate [4-9]
    trunc = _bits(g("truncate_i"), 6)
    for i, bit in enumerate(trunc):
        b[4 + i] = bit
    # nskip [10-16]
    nskip = _bits(g("nskip_i"), 7)
    for i, bit in enumerate(nskip):
        b[10 + i] = bit
    # window [17-19]
    window = _bits(g("window_i"), 3)
    for i, bit in enumerate(window):
        b[17 + i] = bit
    # rollover [20-31]
    rollover = _bits(g("rollover_i"), 12)
    for i, bit in enumerate(rollover):
        b[20 + i] = bit
    spi1 = int("".join(b), 2)

    # ── SPI word 2 ────────────────────────────────────────────────────────────
    b = ['0'] * 32
    # L0 BC offset [0-11]
    l0offset = _bits(g("L0offset_i"), 12)
    for i, bit in enumerate(l0offset):
        b[i] = bit
    # channel tagging BC offset [12-23]
    offset = _bits(g("offset_i"), 12)
    for i, bit in enumerate(offset):
        b[12 + i] = bit
    spi2 = int("".join(b), 2)

    return spi0, spi1, spi2


# ── FillChannelRegisters ──────────────────────────────────────────────────────

def fill_channel_registers(vmm: dict) -> list[int]:
    """Returns list of 64 ints, one per channel."""
    words = []
    for i in range(64):
        key = f"channel{i:02d}"
        ch = vmm.get(key, {})

        def c(field: str, default: int = 0) -> int:
            return int(ch.get(field, default))

        b = ['0'] * 32
        # bits 0-7 reserved
        b[8]  = str(c("sc"))
        b[9]  = str(c("sl"))
        b[10] = str(c("st"))
        b[11] = str(c("sth"))
        b[12] = str(c("sm"))
        b[13] = str(c("smx"))
        # trim (sd) [14-18] — reversed per ATLAS convention
        sd_bits = _reversed_bits(c("sd"), 5)
        for j, bit in enumerate(sd_bits):
            b[14 + j] = bit
        # 10-bit ADC LSB [19-23] — reversed
        sz10_bits = _reversed_bits(c("sz10b"), 5)
        for j, bit in enumerate(sz10_bits):
            b[19 + j] = bit
        # 8-bit ADC LSB [24-27] — reversed
        sz08_bits = _reversed_bits(c("sz08b"), 4)
        for j, bit in enumerate(sz08_bits):
            b[24 + j] = bit
        # 6-bit ADC LSB [28-30] — reversed
        sz06_bits = _reversed_bits(c("sz06b"), 3)
        for j, bit in enumerate(sz06_bits):
            b[28 + j] = bit
        # [31] not used

        words.append(int("".join(b), 2))
    return words
