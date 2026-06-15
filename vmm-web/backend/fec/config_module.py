"""
High-level FEC configuration commands.
Replacement for FECConfigModule (SRS slow_control==2 path only).
"""
import asyncio
import itertools
import logging
from fec.socket import FECSocket
from fec import protocol as proto
from fec.vmm_registers import fill_global_registers, fill_global_registers2, fill_channel_registers

log = logging.getLogger(__name__)

_counter = itertools.count(1)


def _next_counter() -> int:
    return next(_counter) & 0x7FFFFFFF


class FECController:
    def __init__(self, fec_cfg: dict, sock: FECSocket):
        self._cfg = fec_cfg
        self._sock = sock

    @property
    def ip(self) -> str:
        return self._cfg["ip_fec"]

    def _ch_map(self) -> int:
        return proto.compute_ch_map(self._cfg.get("hybrids", []))

    # ── Ping ───────────────────────────────────────────────────────────────────
    async def ping(self) -> bool:
        proc = await asyncio.create_subprocess_exec(
            "ping", "-c", "1", "-W", "1", self.ip,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        code = await proc.wait()
        return code == 0

    # ── Link status ────────────────────────────────────────────────────────────
    async def check_link_status(self) -> dict:
        pkt = proto.build_link_status(_next_counter(), self._ch_map())
        reply = await self._sock.send_recv(pkt, self.ip, proto.PORT_VMMAPP)
        if reply is None:
            return {"ok": False, "error": "timeout"}
        if len(reply) < 24:
            return {"ok": False, "error": f"short reply {len(reply)}B"}
        import struct
        status_word = struct.unpack_from(">I", reply, 20)[0]
        hybrids = {f"hybrid_{n}": bool(status_word & (1 << n)) for n in range(8)}
        return {"ok": True, "raw": hex(status_word), **hybrids}

    # ── ConfigFEC ──────────────────────────────────────────────────────────────
    async def config_fec(self) -> bool:
        pkt = proto.build_config_fec(_next_counter(), self._ch_map(), self._cfg)
        reply = await self._sock.send_recv(pkt, self.ip, proto.PORT_VMMAPP)
        return reply is not None

    # ── ConfigHybrid ───────────────────────────────────────────────────────────
    async def config_hybrid(self, hybrid_index: int, clock_source: int = 2) -> bool:
        hybrids = self._cfg.get("hybrids", [])
        tp = next((h for h in hybrids if h["hybrid"] == hybrid_index), {})
        pkt = proto.build_config_hybrid(_next_counter(), hybrid_index, tp, clock_source)
        reply = await self._sock.send_recv(pkt, self.ip, proto.PORT_S6)
        return reply is not None

    # ── ConfigVMM ──────────────────────────────────────────────────────────────
    async def config_vmm(self, hybrid_index: int, vmm_index: int) -> bool:
        hybrids = self._cfg.get("hybrids", [])
        hyb = next((h for h in hybrids if h["hybrid"] == hybrid_index), None)
        if hyb is None:
            log.error("Hybrid %d not found in config", hybrid_index)
            return False

        vkey = f"vmm{vmm_index}"
        vmm = hyb.get(vkey, {})

        g1, g2, g3   = fill_global_registers(vmm, self._cfg)
        g2a, g2b, g2c = fill_global_registers2(vmm, self._cfg)
        channels      = fill_channel_registers(vmm)

        pkt = proto.build_config_vmm(
            _next_counter(), hybrid_index, vmm_index,
            g1, g2, g3, channels,
            g2a, g2b, g2c,
        )
        reply = await self._sock.send_recv(pkt, self.ip, proto.PORT_VMMASIC)
        return reply is not None

    # ── Full configure sequence ─────────────────────────────────────────────────
    async def configure_all(self, clock_source: int = 2) -> dict:
        """Run ConfigFEC → ConfigHybrid → ConfigVMM for all hybrids/VMMs."""
        log.info("Configuring FEC %d at %s", self._cfg.get("fec", 0), self.ip)
        results = {}

        ok = await self.config_fec()
        results["config_fec"] = ok
        if not ok:
            return results

        for hyb in self._cfg.get("hybrids", []):
            hi = hyb["hybrid"]
            ok = await self.config_hybrid(hi, clock_source)
            results[f"config_hybrid_{hi}"] = ok
            if not ok:
                continue
            for vi in range(2):
                vkey = f"vmm{vi}"
                if vkey not in hyb:
                    continue
                ok = await self.config_vmm(hi, vi)
                results[f"config_vmm_{hi}_{vi}"] = ok

        return results

    # ── ACQ on/off ──────────────────────────────────────────────────────────────
    async def acq_on(self, broadcast: bool = False) -> bool:
        ip = self.ip
        if broadcast:
            parts = ip.split(".")
            ip = ".".join(parts[:3]) + ".255"
        pkt = proto.build_acq_on(_next_counter(), self._ch_map())
        reply = await self._sock.send_recv(pkt, ip, proto.PORT_VMMAPP)
        return reply is not None

    async def acq_off(self, broadcast: bool = False) -> bool:
        ip = self.ip
        if broadcast:
            parts = ip.split(".")
            ip = ".".join(parts[:3]) + ".255"
        pkt = proto.build_acq_off(_next_counter(), self._ch_map())
        reply = await self._sock.send_recv(pkt, ip, proto.PORT_VMMAPP)
        return reply is not None

    # ── Reset ──────────────────────────────────────────────────────────────────
    async def reset_fec(self) -> bool:
        pkt = proto.build_reset_fec(_next_counter(), self._ch_map())
        reply = await self._sock.send_recv(pkt, self.ip, proto.PORT_FEC)
        return reply is not None
