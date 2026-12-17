"""Site settings. Every value can be overridden with an environment variable."""
import os
from dataclasses import dataclass, field
from pathlib import Path

_WEB_DIR = Path(__file__).resolve().parents[2]      # …/SNUSRS/vmm-web


def vmmsc_config_dir() -> Path | None:
    """The configs folder of a vmmsc checkout inside or next to SNUSRS."""
    repo = _WEB_DIR.parent
    candidates = [repo / "vmmsc" / "configs", repo.parent / "vmmsc" / "configs"]
    return next((c for c in candidates if c.is_dir()), None)


def _find_config_dir() -> Path:
    """SNUSRS_CONFIG_DIR, else the vmmsc configs folder. The folder chosen in the interface replaces
    the second at the start (config/folder.py)."""
    env = os.environ.get("SNUSRS_CONFIG_DIR")
    if env:
        return Path(env).expanduser()
    return vmmsc_config_dir() or _WEB_DIR / "configs"


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


def _flag(name: str, default: bool) -> bool:
    return os.environ.get(name, "1" if default else "0").lower() not in ("0", "no", "off", "false", "")


@dataclass
class Settings:
    config_dir: Path = field(default_factory=_find_config_dir)
    data_dir: Path = field(default_factory=lambda: Path(
        os.environ.get("SNUSRS_DATA_DIR", "~/snusrs_data")).expanduser())
    # auto: dumpcap, else tcpdump, else the built-in writer
    recorder: str = field(default_factory=lambda: os.environ.get("SNUSRS_RECORDER", "auto"))
    # Network interface for dumpcap/tcpdump. Empty: the one that leads to the FECs.
    interface: str = field(default_factory=lambda: os.environ.get("SNUSRS_INTERFACE", ""))
    password_file: Path = field(default_factory=lambda: Path(
        os.environ.get("SNUSRS_PASSWORD_FILE", "~/.config/snusrs/password.json")).expanduser())
    # Added to all FEC command ports, for a simulated FEC next to a real setup
    port_offset: int = field(default_factory=lambda: _int("SNUSRS_PORT_OFFSET", 0))
    # Local port that FEC replies come back to. FECs expect 6007; only the simulator uses another.
    reply_port: int = field(default_factory=lambda: _int("SNUSRS_REPLY_PORT", 6007))
    data_port: int = field(default_factory=lambda: _int("SNUSRS_DATA_PORT", 6006))
    reply_timeout: float = field(
        default_factory=lambda: float(os.environ.get("SNUSRS_REPLY_TIMEOUT", "3.0")))
    # 2 = SRS with ESS firmware (44.4 MHz), 3 = SRS with RD51 firmware (40 MHz)
    # Raw log of FEC commands and replies in <data folder>/commands
    command_log: bool = field(default_factory=lambda: _flag("SNUSRS_COMMAND_LOG", True))
    # Keep the PC from sleeping while a run, a calibration or acquisition is on
    keep_awake: bool = field(default_factory=lambda: _flag("SNUSRS_KEEP_AWAKE", True))
    # vmm-sdat convertFile, run on each subrun file when enabled under Run → Processing.
    # Set by the DAQ PC only, never through the interface.
    convert_program: str = field(default_factory=lambda: os.environ.get("SNUSRS_CONVERT", ""))
    clock_source: int = field(default_factory=lambda: _int("SNUSRS_CLOCK_SOURCE", 2))


settings = Settings()
