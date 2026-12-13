"""Expected words are written out by hand from the bit comments in vmmsc fec_config_module.cpp."""
import struct

import pytest
from fec import protocol
from fec.vmm_registers import (fill_channel_registers, fill_global_registers,
                               fill_global_registers2, monitor_mux)


def bit(n):
    """Bit n counted from the most significant one, as in vmmsc."""
    return 1 << (31 - n)


def test_monitor_mux_follows_vmmsc():
    assert monitor_mux(0) == (0, 1)
    assert monitor_mux(63) == (63, 1)
    assert [monitor_mux(n) for n in (64, 65, 66, 67)] == [(1, 0), (2, 0), (3, 0), (4, 0)]
    with pytest.raises(ValueError):
        monitor_mux(68)


def test_channel_monitoring_sets_scmx_whatever_the_file_says():
    _, _, word = fill_global_registers({"sm5_sm0": 5, "scmx": 0, "sbmx": 0}, {})
    assert word == (5 << (31 - 12)) | bit(13)
    _, _, word = fill_global_registers({"sm5_sm0": 67, "scmx": 1, "sbmx": 1}, {})
    assert word == (4 << (31 - 12)) | bit(2)


def test_global_registers():
    w0, w1, w2 = fill_global_registers(
        {"sbip": 1, "sdt": 300, "sdp10": 300, "sc10b": 3, "sc8b": 3, "s8b": 1, "s10b": 1,
         "sm5_sm0": 67, "sg": 2, "sbfm": 1, "st": 3}, {})
    assert w0 == bit(10)
    # sdt = 300 = 0b0100_101100: low six bits here, high four in the last word
    assert w1 == (0b101100 << 26) | (300 << 16) | (3 << 14) | (3 << 12) | bit(23) | bit(25)
    assert w2 == bit(5) | (4 << 19) | (3 << 14) | (2 << 10) | 0b0100


def test_global_registers_bank_2():
    words = fill_global_registers2({"nskipm_i": 1, "sL0ena": 1, "truncate_i": 1, "nskip_i": 1,
                                    "window_i": 1, "rollover_i": 1, "L0offset_i": 1, "offset_i": 1}, {})
    assert words == (bit(31), bit(3) | bit(9) | bit(16) | bit(19) | bit(31), bit(11) | bit(23))


def test_channel_trims_are_sent_lsb_first():
    words = fill_channel_registers({"channel00": {"sm": 1, "sd": 1},
                                    "channel63": {"sz10b": 1, "sz08b": 1, "sz06b": 1}})
    assert len(words) == 64
    assert words[0] == bit(12) | bit(14)
    assert words[63] == bit(19) | bit(24) | bit(28)
    assert not any(words[1:63])


def test_values_that_do_not_fit_are_refused():
    with pytest.raises(ValueError, match="sg"):
        fill_global_registers({"sg": 8}, {})
    with pytest.raises(ValueError, match="channel 3.*sd"):
        fill_channel_registers({"channel03": {"sd": 32}})


def test_link_status_has_one_digit_per_hybrid():
    reply = bytes(20) + struct.pack(">I", 0x50000043)
    assert protocol.parse_link_status(reply) == [3, 4, 0, 0, 0, 0, 0, 5]


@pytest.mark.parametrize("settings, expected", [
    ({}, (0, 0, 0)),
    ({"trgin_invert": 1}, (1, 0, 0)),
    ({"trgin_invert": 2}, (1, 1, 0)),
    ({"trgout_invert": 1, "trgout_time": 11}, (2, 4, 10)),
    ({"trgin_invert": 2, "trgout_invert": 2}, (3, 7, 0)),
])
def test_trigger_words(settings, expected):
    assert protocol.trigger_words(settings) == expected


def test_config_fec_packet():
    packet = protocol.build_config_fec(7, 0x0003, {"tp_offset_first": 100})
    assert packet[:16].hex() == "80000007" "0000" "0003" "aaaaffff" "00000000"
    pairs = dict(struct.iter_unpack(">II", packet[16:]))
    assert (pairs[8], pairs[9], pairs[5], pairs[13]) == (3, 100, 0, 0)
