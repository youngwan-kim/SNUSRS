"""The preview against convertFile itself. Skipped where vmm-sdat is not built."""
import make_sample
import numpy as np
import pytest
import uproot

from vmmreco import geometry as geo
from vmmreco.capture import read_capture
from vmmreco.convert import Job, find_program
from vmmreco.preview import Lookup

pytestmark = pytest.mark.skipif(find_program() is None, reason="convertFile not found")


def compare(capture, geometry, output):
    """Every hit must have the same channel, position, ADC and time."""
    job = Job(capture, {"geometry": geometry, "parameters": {}}, output)
    job.run()
    assert job.state == "done", job.message
    with uproot.open(job.root) as f:
        a = {b.name: b.array(library="np") for b in f["hits"].branches[0].branches}
    pads = any(e["id1"] for e in geometry["vmms"])
    channel = a["fec"].astype(int) * 1024 + a["vmm"].astype(int) * 64 + a["ch"]
    look, c = Lookup(geometry), read_capture(capture, None)
    first = a["plane"] == 0 if pads else np.ones(len(channel), bool)        # a pad hit is written twice: x and y
    assert (a["pos"][first] == look.id0[channel[first]]).all()
    assert not pads or (a["pos"][~first] == look.id1[channel[~first]]).all()
    assert (a["det"] == look.detector[channel]).all()
    used = c.good & (look.detector[c.channel] >= 0)
    assert first.sum() == used.sum() > 1000

    def order(channel, adc, tdc, bcid, time):
        key = ((channel.astype(np.int64) * 1024 + adc) * 256 + tdc) * 4096 + bcid
        i = np.lexsort((time, key))
        return i, key[i]
    time = c.time_ns(44.444, 60)[used]
    i, ours = order(channel[first], *(a[n][first] for n in ("adc", "tdc", "bcid", "time")))
    j, theirs = order(*(x[used] for x in (c.channel, c.adc, c.tdc, c.bcid)), time)
    assert (ours == theirs).all()
    # before the first marker of a VMM there is no time; convertFile takes one left over in its buffer
    timed = c.marker[used][j] > 0
    assert timed.mean() > 0.8 and np.abs(a["time"][first][i] - time[j])[timed].max() < 1e-3
    return job


@pytest.mark.parametrize("capture, geometry", [
    ("example", "example_normal_geometry"), ("example", "example_flexible_geometry"), ("example_pad", "example_geometry_pad"),
    ("example_xyu", "example_geometry_xyu"), ("example_rpc", "example_rpc")])
def test_examples(examples, tmp_path, capture, geometry):
    compare(examples / f"{capture}.pcapng", geo.load(examples / f"{geometry}.json")[0], tmp_path)


@pytest.mark.parametrize("kind", ["strips", "pads"])
def test_samples(samples, tmp_path, kind):
    compare(samples / f"{kind}.pcapng", make_sample.TRUE_STRIPS if kind == "strips" else make_sample.TRUE_PADS, tmp_path)
