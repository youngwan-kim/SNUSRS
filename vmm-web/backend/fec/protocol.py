"""
SRS UDP command packet builders.
All packets use big-endian byte order (QDataStream default).
"""
import struct

# Destination ports (FEC-side)
PORT_VMMAPP  = 6600   # ConfigFEC, ACQon/off, link status
PORT_S6      = 6602   # ConfigHybrid
PORT_VMMASIC = 6603   # ConfigVMM (SPI)
PORT_FEC     = 6007   # ResetFEC
PORT_I2C     = 6604   # I2C / ADC reads

_CMD_WRITE = (0xAA, 0xAA, 0xFFFF)   # cmd=0xAA, cmdType=0xAA, length=0xFFFF
_CMD_READ  = (0xBB, 0xAA, 0xFFFF)   # cmd=0xBB


def _pack_u32(v: int) -> bytes:
    return struct.pack(">I", v & 0xFFFFFFFF)


def _pack_u16(v: int) -> bytes:
    return struct.pack(">H", v & 0xFFFF)


def _vmmapp_header(counter: int, ch_map: int) -> bytes:
    """12-byte header for VMMAPP / FEC commands."""
    cmd, cmd_type, cmd_len = _CMD_WRITE
    return (
        _pack_u32(counter | 0x80000000)   # [0-3]
        + _pack_u16(0)                     # [4-5]
        + _pack_u16(ch_map)                # [6-7]
        + struct.pack(">BBH", cmd, cmd_type, cmd_len)  # [8-11]
    )


def _vmmapp_read_header(counter: int, ch_map: int) -> bytes:
    """12-byte read header for VMMAPP (link status)."""
    cmd, cmd_type, cmd_len = _CMD_READ
    return (
        _pack_u32(counter | 0x80000000)
        + _pack_u16(0)
        + _pack_u16(ch_map)
        + struct.pack(">BBH", cmd, cmd_type, cmd_len)
    )


def _s6_header(counter: int, hybrid_map: int) -> bytes:
    """12-byte header for S6 (ConfigHybrid)."""
    return (
        _pack_u32(counter | 0x80000000)   # [0-3]
        + _pack_u32(hybrid_map)            # [4-7] quint32 with only low 8 bits used
        + _pack_u32(0xAAAAFFFF)            # [8-11]
    )


def _vmmasic_header(counter: int, vmm_ch_map: int) -> bytes:
    """12-byte header for VMMASIC (ConfigVMM SPI)."""
    return (
        _pack_u32(counter | 0x80000000)   # [0-3]
        + _pack_u32(vmm_ch_map)            # [4-7] quint32 bit mask for this VMM
        + _pack_u32(0xAAAAFFFF)            # [8-11]
    )


def _pairs_body(pairs: list[tuple[int, int]]) -> bytes:
    """Encode (index, value) pairs prefixed by the mandatory leading zero dword."""
    return _pack_u32(0) + b"".join(_pack_u32(i) + _pack_u32(v) for i, v in pairs)


def build_acq_on(counter: int, ch_map: int) -> bytes:
    """ACQ enable command → VMMAPP port."""
    return _vmmapp_header(counter, ch_map) + _pairs_body([(15, 1)])


def build_acq_off(counter: int, ch_map: int) -> bytes:
    """ACQ disable command → VMMAPP port."""
    return _vmmapp_header(counter, ch_map) + _pairs_body([(15, 0)])


def trigger_words(params: dict) -> tuple[int, int, int]:
    """
    (trg_on_off, trg_invert, trgout_time) as in FECConfigModule::ConfigFEC.
    trgin_invert / trgout_invert: 0 = off, 1 = positive, 2 = negative polarity.
    trgout_time: 0 = follow trigger input, n = generate trigger at n-1.
    """
    trgin  = int(params.get("trgin_invert", 0))
    trgout = int(params.get("trgout_invert", 0))
    time   = int(params.get("trgout_time", 0))
    in_on, out_on = int(trgin > 0), int(trgout > 0)
    invert = max(trgin - 1, 0) + 2 * max(trgout - 1, 0) + 4 * out_on
    return in_on + 2 * out_on, invert, max(time - 1, 0)


def parse_link_status(reply: bytes) -> list[int]:
    """
    Link state of the 8 hybrids. The status word holds one hex digit per hybrid, hybrid 0 lowest.
    vmmsc treats 3, 4 and 5 as linked and 0–2 as not linked.
    """
    word = struct.unpack_from(">I", reply, 20)[0]
    return [(word >> (4 * n)) & 0xF for n in range(8)]


def build_config_fec(counter: int, ch_map: int, params: dict) -> bytes:
    """ConfigFEC → VMMAPP port.  params keys match JSON config FEC fields."""
    trg_on_off, trg_invert, trgout_time = trigger_words(params)
    pairs = [
        (1,  params.get("debug_data_format", 0)),
        (2,  params.get("latency_reset", 47)),
        (3,  params.get("latency_data_max", 4087)),
        (4,  params.get("latency_data_error", 8)),
        (5,  trg_on_off),
        (7,  0),
        (8,  ch_map),
        (9,  params.get("tp_offset_first", 100)),
        (10, params.get("tp_offset", 1000)),
        (11, params.get("tp_latency", 65)),
        (12, params.get("tp_number", 1)),
        (13, trg_invert),
        (14, trgout_time),
    ]
    return _vmmapp_header(counter, ch_map) + _pairs_body(pairs)


def build_config_hybrid(counter: int, hybrid_index: int, tp: dict,
                        clock_source: int = 2) -> bytes:
    """ConfigHybrid → S6 port.
    tp: dict with TP_skew, TP_width, TP_pol, TP_disable.
    clock_source: 3 = 40 MHz RD51, otherwise SRS 44.4 MHz.
    """
    hybrid_map = 1 << hybrid_index
    tpskew     = tp.get("TP_skew", 0)
    tpwidth    = tp.get("TP_width", 0)
    tppolarity = tp.get("TP_pol", 0)
    tpdisable  = tp.get("TP_disable", 0)
    hdr = _s6_header(counter, hybrid_map)

    if clock_source == 3:
        ckdt, ckbc, ckbc_skew = 3, 2, 0
        pairs = [
            (2, tpskew + tpwidth * 16 + tppolarity * 128),
            (7, ckbc + ckbc_skew * 16),
            (5, ckdt * 2),
        ]
    else:
        pairs = [
            (2, tpskew),
            (3, tpwidth),
            (4, tppolarity),
            (5, tpdisable),
        ]
    return hdr + _pairs_body(pairs)


def build_config_vmm(counter: int, hybrid_index: int, vmm_index: int,
                     global_spi1: int, global_spi2: int, global_spi3: int,
                     channel_words: list[int],
                     global2_spi1: int, global2_spi2: int, global2_spi3: int) -> bytes:
    """ConfigVMM → VMMASIC port.
    global_spi1/2/3 = FillGlobalRegisters words (sent as indices 67,68,69).
    channel_words   = 64 ints from FillChannelRegisters (indices 3-66).
    global2_spi1/2/3 = FillGlobalRegisters2 words (sent as indices 0,1,2).
    """
    vmm_ch_map = 1 << (hybrid_index * 2 + 1 - vmm_index)
    hdr = _vmmasic_header(counter, vmm_ch_map)

    pairs: list[tuple[int, int]] = []
    for i, val in enumerate([global2_spi1, global2_spi2, global2_spi3]):
        pairs.append((i, val))
    for i, val in enumerate(channel_words):
        pairs.append((3 + i, val))
    for i, val in enumerate([global_spi1, global_spi2, global_spi3]):
        pairs.append((67 + i, val))
    pairs.append((128, 1))   # end marker

    return hdr + _pairs_body(pairs)


def build_reset_fec(counter: int, ch_map: int) -> bytes:
    """ResetFEC (warm init) → FEC port."""
    return (
        _vmmapp_header(counter, ch_map)
        + _pack_u32(0)
        + _pack_u32(0xFFFFFFFF)  # address
        + _pack_u32(0xFFFF0001)  # value
    )


def build_link_status(counter: int, ch_map: int) -> bytes:
    """Read link status → VMMAPP port."""
    return (
        _vmmapp_read_header(counter, ch_map)
        + _pack_u32(0)
        + _pack_u32(16)
    )


SYSTEM_REGISTERS = (0, 1, 2, 3, 10)  # firmware, MAC vendor, MAC device, FEC IP, DAQ IP


def build_read_system(counter: int, ch_map: int) -> bytes:
    """Read the FEC system registers → FEC port (FECConfigModule::ReadSystemRegisters)."""
    return (
        _vmmapp_read_header(counter, ch_map)
        + _pack_u32(0)
        + b"".join(_pack_u32(r) for r in SYSTEM_REGISTERS)
    )


def _ip(value: int) -> str:
    return ".".join(str(value >> s & 0xFF) for s in (24, 16, 8, 0))


def parse_system(reply: bytes) -> dict:
    """The reply holds (address, value) pairs after 16 bytes, in the order of the request."""
    values = [struct.unpack_from(">I", reply, 20 + 8 * i)[0] for i in range(len(SYSTEM_REGISTERS))]
    return {"firmware": f"{values[0]:08x}",
            "mac": f"{values[1] & 0xFFFFFF:06x}{values[2] & 0xFFFFFF:06x}",
            "ip": _ip(values[3]), "daq_ip": _ip(values[4])}


def compute_ch_map(hybrids: list) -> int:
    """Compute 16-bit channel map from a list of active hybrid dicts."""
    ch_map = 0
    for hyb in hybrids:
        k = hyb.get("hybrid", 0)
        for m in range(2):  # vmm0, vmm1
            ch_map |= (1 << (k * 2 + m))
    return ch_map
