import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE)]

# Examples of vmm-sdat, expected next to SNUSRS
EXAMPLES = Path(os.environ.get("VMMRECO_EXAMPLES", REPO.parent / "vmm-sdat" / "run"))


@pytest.fixture(scope="session")
def examples():
    if not (EXAMPLES / "example.pcapng").exists():
        pytest.skip(f"vmm-sdat examples not found in {EXAMPLES}")
    return EXAMPLES


@pytest.fixture(scope="session")
def samples(tmp_path_factory):
    """Captures with a known mapping: strips.pcapng and pads.pcapng."""
    import make_sample
    folder = tmp_path_factory.mktemp("samples")
    make_sample.write(folder / "strips.pcapng", make_sample.TRUE_STRIPS)
    make_sample.write(folder / "pads.pcapng", make_sample.TRUE_PADS)
    return folder
