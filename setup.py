#!/usr/bin/env python3
"""Run `./setup.py` to install and configure Tuckbox in one go.

This file wears two hats.

Run it yourself and it is the installer: it hands over to install.sh, which
fetches the distribution packages, installs the app, creates the launcher,
turns on autostart and binds the global shortcut.

    ./setup.py                      everything, asking as it goes
    ./setup.py --shortcut '<Alt>space'
    ./setup.py --no-autostart
    ./setup.py --yes                accept every prompt, ask nothing
    ./setup.py --add-path           put ~/.local/bin on PATH without asking
    ./setup.py --no-add-path        never touch the shell config
    ./setup.py --uninstall

Run it by a build tool - pip, build, setuptools - and it is an ordinary
setuptools shim, so `pip install .` keeps working. A setup.py that does not
call setup() makes pip fail while generating metadata, which is why this
dispatches on the arguments rather than simply being a script.
"""

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Flags that mean "the human ran this", as opposed to a build backend
# invoking us with egg_info / bdist_wheel / dist_info / build / install.
INSTALLER_FLAGS = {
    "--no-deps", "--no-autostart", "--shortcut", "--uninstall",
    "--add-path", "--no-add-path", "--yes", "-y",
    "-h", "--help", "help",
}


def running_as_installer() -> bool:
    args = sys.argv[1:]
    if not args:
        return True
    return args[0] in INSTALLER_FLAGS


def run_installer() -> int:
    script = HERE / "install.sh"
    if not script.is_file():
        print("install.sh is missing from this checkout", file=sys.stderr)
        return 1
    if not os.access(script, os.X_OK):
        script.chmod(0o755)

    try:
        return subprocess.call(["bash", str(script), *sys.argv[1:]])
    except KeyboardInterrupt:
        print()
        return 130
    except OSError as exc:
        print(f"could not run install.sh: {exc}", file=sys.stderr)
        return 1


if running_as_installer():
    sys.exit(run_installer())

# Build-tool path: behave like any other setuptools project. All of the
# metadata lives in pyproject.toml.
from setuptools import setup  # noqa: E402

setup()
