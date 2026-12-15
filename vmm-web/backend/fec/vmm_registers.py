"""
VMM3a SPI register builders, ported from FECConfigModule::FillGlobalRegisters,
FillGlobalRegisters2 and FillChannelRegisters in vmmsc.

Each 32-bit word is described by a table of (first bit, width, register name).
Bit 0 is the MOST significant bit, as in the vmmsc source comments.
"""

# ── Global bank 1 (SPI indices 67, 68, 69) ───────────────────────────────────

_GLOBAL1_WORD0 = [
    (4, 1, "slvs"), (5, 1, "s32"), (6, 1, "stcr"), (7, 1, "ssart"),
    (8, 1, "srec"), (9, 1, "stlc"), (10, 1, "sbip"), (11, 1, "srat"),
    (12, 1, "sfrst"), (13, 1, "slvsbc"), (14, 1, "slvstp"), (15, 1, "slvstk"),
    (16, 1, "slvsdt"), (17, 1, "slvsart"), (18, 1, "slvstki"), (19, 1, "slvsena"),
    (20, 1, "slvs6b"), (21, 1, "sL0enaV"), (22, 1, "slh"), (23, 1, "slxh"),
    (24, 1, "stgc"), (30, 1, "reset1"), (31, 1, "reset2"),
]
_GLOBAL1_WORD1 = [
    (0, 6, "sdt_low6"), (6, 10, "sdp10"), (16, 2, "sc10b"), (18, 2, "sc8b"),
    (20, 3, "sc6b"), (23, 1, "s8b"), (24, 1, "s6b"), (25, 1, "s10b"),
    (26, 1, "sdcks"), (27, 1, "sdcka"), (28, 1, "sdck6b"), (29, 1, "sdrv"),
    (30, 1, "stpp"),
]
_GLOBAL1_WORD2 = [
    (0, 1, "sp"), (1, 1, "sdp"), (2, 1, "sbmx"), (3, 1, "sbft"), (4, 1, "sbfp"),
    (5, 1, "sbfm"), (6, 1, "slg"), (7, 6, "monitor_select"), (13, 1, "scmx"),
    (14, 1, "sfa"), (15, 1, "sfam"), (16, 2, "st"), (18, 1, "sfm"), (19, 3, "sg"),
    (22, 1, "sng"), (23, 1, "stot"), (24, 1, "sttt"), (25, 1, "ssh"),
    (26, 2, "stc"), (28, 4, "sdt_high4"),
]

# ── Global bank 2 (SPI indices 0, 1, 2) ──────────────────────────────────────

_GLOBAL2_WORD0 = [(31, 1, "nskipm_i")]
_GLOBAL2_WORD1 = [
    (0, 1, "sL0cktest"), (1, 1, "sL0dckinv"), (2, 1, "sL0ckinv"), (3, 1, "sL0ena"),
    (4, 6, "truncate_i"), (10, 7, "nskip_i"), (17, 3, "window_i"), (20, 12, "rollover_i"),
]
_GLOBAL2_WORD2 = [(0, 12, "L0offset_i"), (12, 12, "offset_i")]

# ── Channel word (SPI indices 3–66) ──────────────────────────────────────────

_CHANNEL_WORD = [
    (8, 1, "sc"), (9, 1, "sl"), (10, 1, "st"), (11, 1, "sth"), (12, 1, "sm"), (13, 1, "smx"),
    # the trims are sent least significant bit first
    (14, 5, "sd"), (19, 5, "sz10b"), (24, 4, "sz08b"), (28, 3, "sz06b"),
]
_REVERSED = {"sd", "sz10b", "sz08b", "sz06b"}


def monitor_mux(sm5_sm0: int) -> tuple[int, int]:
    """
    Translate the sm5_sm0 value stored in config files into (monitor_select, scmx).
      0–63  channel n of the chip                              → (n, 1)
      64–67 pulser DAC, threshold DAC, bandgap, temperature    → (1–4, 0)
    Same rule as VMM::SetRegister. scmx is always derived: vmmsc does not save it either.
    """
    if 0 <= sm5_sm0 <= 63:
        return sm5_sm0, 1
    if 64 <= sm5_sm0 <= 67:
        return sm5_sm0 - 63, 0
    raise ValueError(f"sm5_sm0 = {sm5_sm0} is outside 0–67")


def _pack(fields: list[tuple[int, int, str]], value_of) -> int:
    word = 0
    for first, width, name in fields:
        value = int(value_of(name))
        if not 0 <= value < (1 << width):
            raise ValueError(f"{name} = {value} does not fit in {width} bit(s)")
        if name in _REVERSED:
            value = int(format(value, f"0{width}b")[::-1], 2)
        word |= value << (32 - first - width)
    return word


def _global_lookup(vmm: dict, fec: dict):
    def get(name: str) -> int:
        return int(vmm.get(name, fec.get(name, 0)))
    return get


def fill_global_registers(vmm: dict, fec: dict) -> tuple[int, int, int]:
    """The three words of global bank 1."""
    get = _global_lookup(vmm, fec)
    sdt = get("sdt")
    if not 0 <= sdt < 1024:
        raise ValueError(f"sdt = {sdt} does not fit in 10 bits")
    select, scmx = monitor_mux(int(vmm.get("sm5_sm0", 67)))
    derived = {"sdt_low6": sdt & 0x3F, "sdt_high4": sdt >> 6,
               "monitor_select": select, "scmx": scmx}

    def value_of(name):
        return derived[name] if name in derived else get(name)

    return (_pack(_GLOBAL1_WORD0, value_of),
            _pack(_GLOBAL1_WORD1, value_of),
            _pack(_GLOBAL1_WORD2, value_of))


def fill_global_registers2(vmm: dict, fec: dict) -> tuple[int, int, int]:
    """
    The three words of global bank 2.
    Note: vmmsc sends several of these (sL0ena, truncate, window, …) from FEC-level values that
    its GUI never changes, i.e. always 0. Here the per-VMM values in the config are sent.
    """
    get = _global_lookup(vmm, fec)
    return _pack(_GLOBAL2_WORD0, get), _pack(_GLOBAL2_WORD1, get), _pack(_GLOBAL2_WORD2, get)


def fill_channel_registers(vmm: dict) -> list[int]:
    """64 words, one per channel."""
    words = []
    for i in range(64):
        channel = vmm.get(f"channel{i:02d}", {})
        try:
            words.append(_pack(_CHANNEL_WORD, lambda name: channel.get(name, 0)))
        except ValueError as exc:
            raise ValueError(f"channel {i}: {exc}") from None
    return words
