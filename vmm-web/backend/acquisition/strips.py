"""
Hits per detector strip, from a detector map written like the -vmm and -axis options of vmm-sdat
convertFile, so that the same text can be used for both:

    vmm:  [[detector, plane, fec, vmm], ...]   fec: the FEC ID in the data (10.0.0.2 is 2)
    axis: [[[detector, plane], flip], ...]     flip 1: strips counted from the other end

The VMMs of a plane follow each other in the order given: the first one has strips 0–63, the next
64–127, and so on. Channel 0 of a VMM is its first strip.
"""
import json

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from core.events import events
from core.settings import settings

N_CH = 64


def _parse(text: str, name: str):
    text = text.strip()
    if not text:
        return []
    try:
        return json.loads(text)
    except ValueError:
        raise ValueError(f"{name}: not a list like in convertFile, e.g. "
                         + ("[[0,0,2,0],[0,0,2,1]]" if name == "-vmm" else "[[[0,0],0],[[0,1],1]]")) from None


class StripMap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vmm: str = ""
    axis: str = ""
    swap: bool = False          # odd and even channels exchanged (convertFile -map gem_swapped)

    @field_validator("vmm")
    @classmethod
    def _check_vmm(cls, value: str) -> str:
        entries = _parse(value, "-vmm")
        if not isinstance(entries, list) or not all(
                isinstance(e, list) and len(e) == 4 and all(isinstance(x, int) for x in e) for e in entries):
            raise ValueError("-vmm: give [detector, plane, fec, vmm] for every VMM")
        seen = set()
        for det, plane, fec, vmm in entries:
            if not (0 <= det <= 255 and plane in (0, 1) and 0 <= fec <= 15 and 0 <= vmm <= 15):
                raise ValueError(f"-vmm: [{det},{plane},{fec},{vmm}]: detector 0–255, plane 0 or 1, "
                                 "fec 0–15, vmm 0–15")
            if (fec, vmm) in seen:
                raise ValueError(f"-vmm: FEC {fec} VMM {vmm} appears twice")
            seen.add((fec, vmm))
        return value

    @field_validator("axis")
    @classmethod
    def _check_axis(cls, value: str) -> str:
        entries = _parse(value, "-axis")
        if not isinstance(entries, list) or not all(
                isinstance(e, list) and len(e) == 2 and isinstance(e[0], list) and len(e[0]) == 2
                and e[1] in (0, 1) for e in entries):
            raise ValueError("-axis: give [[detector, plane], flip] with flip 0 or 1")
        return value

    @model_validator(mode="after")
    def _axes_known(self):
        planes = {(d, p) for d, p, _, _ in _parse(self.vmm, "-vmm")}
        for (det, plane), _ in _parse(self.axis, "-axis"):
            if (det, plane) not in planes:
                raise ValueError(f"-axis: detector {det} plane {plane} has no VMM in -vmm")
        return self

    def planes(self) -> list[dict]:
        """[{"detector", "plane", "flip", "vmms": ["fec.vmm", ...]}] in order of detector and plane."""
        flips = {(d, p): f for (d, p), f in _parse(self.axis, "-axis")}
        planes: dict[tuple, list[str]] = {}
        for det, plane, fec, vmm in _parse(self.vmm, "-vmm"):
            planes.setdefault((det, plane), []).append(f"{fec}.{vmm}")
        return [{"detector": d, "plane": p, "flip": bool(flips.get((d, p), 0)), "vmms": keys}
                for (d, p), keys in sorted(planes.items())]

    def profiles(self, channels_per_vmm: dict[str, list[int]]) -> list[dict]:
        """Hits per strip of every plane, from the hits per channel of the live monitor."""
        result = []
        for plane in self.planes():
            n = N_CH * len(plane["vmms"])
            hits = [0] * n
            for index, key in enumerate(plane["vmms"]):
                for ch, count in enumerate(channels_per_vmm.get(key, ())):
                    strip = index * N_CH + (ch ^ 1 if self.swap else ch)
                    hits[n - 1 - strip if plane["flip"] else strip] += count
            result.append({"detector": plane["detector"], "plane": plane["plane"], "hits": hits})
        return result


class Strips:
    def __init__(self):
        self.map = StripMap()

    @property
    def _file(self):
        return settings.data_dir / "strip_map.json"

    def load(self):
        try:
            self.map = StripMap(**json.loads(self._file.read_text()))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            events.warning(f"Strip map not read: {exc}")

    def set(self, new: StripMap):
        self.map = new
        self._file.parent.mkdir(parents=True, exist_ok=True)
        self._file.write_text(json.dumps(new.model_dump(), indent=2))
        events.info(f"Strip map changed: {len(new.planes())} plane(s)")

    def profiles(self, channels_per_vmm: dict) -> list[dict]:
        return self.map.profiles(channels_per_vmm) if self.map.vmm.strip() else []


strips = Strips()
