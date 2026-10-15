"""launchd LaunchAgents (SPEC §9.4): the server stays up; sync, verify and backup run on a schedule.
launchd runs a calendar job missed while the Mac slept as soon as it wakes."""
import os
import plistlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import Config

AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
PREFIX = "com.internship-autopilot"
WEEKDAYS = {"sunday": 0, "monday": 1, "tuesday": 2, "wednesday": 3, "thursday": 4, "friday": 5, "saturday": 6}


def _hm(value: str) -> dict[str, int]:
    h, m = value.split(":")
    return {"Hour": int(h), "Minute": int(m)}


def plists(cfg: Config, uv: str | None = None) -> dict[str, dict[str, Any]]:
    uv = uv or shutil.which("uv") or "/opt/homebrew/bin/uv"
    root = str(cfg.root)
    logs = cfg.path("logs_dir")
    path = os.pathsep.join(dict.fromkeys([str(Path(uv).parent), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin",
                                          "/bin", "/usr/sbin", "/sbin"]))

    def job(name: str, args: list[str], **extra: Any) -> dict[str, Any]:
        return {
            "Label": f"{PREFIX}.{name}",
            "ProgramArguments": [uv, "run", "--project", root, "intern", *args],
            "WorkingDirectory": root,
            "EnvironmentVariables": {"PATH": path},
            "StandardOutPath": str(logs / f"{name}.log"),
            "StandardErrorPath": str(logs / f"{name}.log"),
            "ProcessType": "Background",
            **extra,
        }

    sched = cfg.raw.get("schedule", {})
    verify = sched.get("verify_easy", {"weekday": "sunday", "time": "09:00"})
    return {
        "server": job("server", ["serve"], RunAtLoad=True, KeepAlive=True, ProcessType="Interactive"),
        "sync": job("sync", ["sync"], StartCalendarInterval=[_hm(t) for t in sched.get("sync", ["08:00", "18:00"])]),
        "verify": job("verify", ["verify-easy"],
                      StartCalendarInterval=[{"Weekday": WEEKDAYS[verify["weekday"].lower()], **_hm(verify["time"])}]),
        "backup": job("backup", ["backup"], StartCalendarInterval=[_hm(sched.get("backup", "03:00"))]),
    }


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install(cfg: Config) -> list[str]:
    AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    cfg.path("logs_dir").mkdir(parents=True, exist_ok=True)
    done = []
    for name, data in plists(cfg).items():
        label = data["Label"]
        target = AGENTS_DIR / f"{label}.plist"
        _launchctl("bootout", f"{_domain()}/{label}")  # replace an older version if loaded
        target.write_bytes(plistlib.dumps(data))
        r = _launchctl("bootstrap", _domain(), str(target))
        if r.returncode != 0:
            raise RuntimeError(f"launchctl bootstrap {label} failed: {r.stderr.strip() or r.stdout.strip()}")
        done.append(label)
    return done


def uninstall(cfg: Config) -> list[str]:
    done = []
    for data in plists(cfg).values():
        label = data["Label"]
        _launchctl("bootout", f"{_domain()}/{label}")
        target = AGENTS_DIR / f"{label}.plist"
        if target.exists():
            target.unlink()
            done.append(label)
    return done


def status(cfg: Config) -> list[dict[str, str]]:
    out = []
    for data in plists(cfg).values():
        label = data["Label"]
        r = _launchctl("print", f"{_domain()}/{label}")
        info = {"label": label, "loaded": "yes" if r.returncode == 0 else "no", "state": "", "last exit": "", "pid": ""}
        for line in r.stdout.splitlines():
            line = line.strip()
            for key, field in (("state = ", "state"), ("last exit code = ", "last exit"), ("pid = ", "pid")):
                if line.startswith(key) and not info[field]:
                    info[field] = line[len(key):]
        out.append(info)
    return out
