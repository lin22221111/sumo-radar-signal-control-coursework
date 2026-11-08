"""Locate the installed Linux SUMO binaries and TraCI tools."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import sys
from pathlib import Path


def sumo_home() -> Path | None:
    configured = os.environ.get("SUMO_HOME")
    if configured:
        home = Path(configured).expanduser()
        if not home.is_dir():
            raise FileNotFoundError(f"SUMO_HOME does not exist: {home}")
        return home
    spec = importlib.util.find_spec("sumo")
    if spec and spec.submodule_search_locations:
        return Path(next(iter(spec.submodule_search_locations)))
    return None


def environment() -> dict[str, str]:
    env = os.environ.copy()
    home = sumo_home()
    if home and "SUMO_HOME" not in env:
        env["SUMO_HOME"] = str(home)
    return env


def binary(name: str, explicit: str | Path | None = None) -> str:
    executable = name
    if explicit is not None:
        candidate = Path(explicit).expanduser()
        if not candidate.is_file():
            raise FileNotFoundError(f"{name} executable not found: {candidate}")
        return str(candidate.resolve())
    home = sumo_home()
    if home:
        candidate = home / "bin" / executable
        if candidate.is_file():
            return str(candidate.resolve())
    found = shutil.which(name) or shutil.which(executable)
    if found:
        return found
    raise FileNotFoundError(
        f"{name} not found. Install eclipse-sumo==1.28.0 or set SUMO_HOME."
    )


def load_traci():
    try:
        return importlib.import_module("traci")
    except ModuleNotFoundError as error:
        if error.name != "traci":
            raise
    home = sumo_home()
    if not home or not (home / "tools" / "traci").is_dir():
        raise ModuleNotFoundError("TraCI not found under SUMO_HOME/tools")
    tools_path = str(home / "tools")
    if tools_path not in sys.path:
        sys.path.insert(0, tools_path)
    return importlib.import_module("traci")
