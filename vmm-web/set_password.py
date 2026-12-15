#!/usr/bin/env python3
"""Set the password that other computers need to control the DAQ. Run it on the DAQ PC."""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "backend"))
from core.auth import set_password  # noqa: E402
from core.settings import settings  # noqa: E402

password = getpass.getpass("New control password: ")
if len(password) < 8:
    sys.exit("Use at least 8 characters.")
if getpass.getpass("Repeat: ") != password:
    sys.exit("The passwords differ.")
set_password(password)
print(f"Saved (hashed) in {settings.password_file}")
