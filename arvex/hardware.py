"""What this PC can run (#164): the cores, memory, graphics card and disk, and which local brain fits.

Read-only and local: psutil for the CPU, memory and disk, and NVIDIA's own `nvidia-smi` from its fixed install
folders (never a PATH search, which on Windows also looks in the current folder) for a graphics card. No network.
`python -m arvex --hardware` prints the report; "what can this PC run?" says the short version.

The sizes are for 4-bit models through Ollama (see docs/LOCAL_BRAIN.md and docs/design/hybrid-brain.md); speeds
are rough CPU estimates until the benchmarks (#181) measure them on this PC.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

GB = 1024 ** 3
SMI_TIMEOUT = 5.0
NVIDIA_SMI = (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
              Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" /
              "nvidia-smi.exe")


@dataclass(frozen=True)
class Model:
    tag: str  # the Ollama name
    ram_gb: float  # free memory it needs, 4-bit, with room for a short conversation
    disk_gb: float
    cpu_words_per_second: str  # a rough estimate on a recent laptop CPU


# Smallest first: Qwen2.5, the hybrid-brain plan's pick.
MODELS = (
    Model("qwen2.5:3b", 2.5, 2.0, "15 to 25"),
    Model("qwen2.5:7b", 5.5, 4.7, "6 to 10"),
    Model("qwen2.5:14b", 10.0, 9.0, "2 to 4"),
)
DISK_SPARE_GB = 2.0  # never fill the disk to the brim


@dataclass(frozen=True)
class Gpu:
    name: str
    vram_gb: float


@dataclass(frozen=True)
class Hardware:
    cores: int
    threads: int
    ram_total_gb: float
    ram_free_gb: float
    disk_free_gb: float
    gpu: Gpu | None


@dataclass(frozen=True)
class Fit:
    model: Model | None  # the biggest that fits now, or None
    on_gpu: bool
    lines: list[str]  # the report, plain words


def read_gpu(run: Callable[[list[str]], str] | None = None, paths=NVIDIA_SMI) -> Gpu | None:
    """The first NVIDIA card and its memory, or None (no NVIDIA card, no driver, or not Windows)."""
    exe = next((p for p in paths if p.is_file()), None)
    if exe is None and run is None:
        return None
    args = [str(exe or "nvidia-smi"), "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    try:
        out = run(args) if run is not None else subprocess.run(
            args, capture_output=True, text=True, timeout=SMI_TIMEOUT, check=True).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    first = out.strip().splitlines()[0] if out.strip() else ""
    try:
        name, mib = (x.strip() for x in first.rsplit(",", 1))
        return Gpu(name, round(float(mib) / 1024, 1))
    except ValueError:
        return None


def read_hardware(folder: Path, psutil_module=None, gpu: Callable[[], Gpu | None] = read_gpu) -> Hardware:
    """This PC's numbers. `folder` is where models would be stored (its drive's free space counts)."""
    if psutil_module is None:
        import psutil as psutil_module
    mem = psutil_module.virtual_memory()
    disk = psutil_module.disk_usage(str(folder.anchor or folder))
    return Hardware(
        cores=psutil_module.cpu_count(logical=False) or 0,
        threads=psutil_module.cpu_count(logical=True) or 0,
        ram_total_gb=round(mem.total / GB, 1),
        ram_free_gb=round(mem.available / GB, 1),
        disk_free_gb=round(disk.free / GB, 1),
        gpu=gpu(),  # None off Windows: nvidia-smi's folders don't exist there
    )


def fit(hw: Hardware) -> Fit:
    """Which local model fits, and the report lines."""
    lines = [f"CPU: {hw.cores} cores, {hw.threads} threads.",
             f"Memory: {hw.ram_total_gb:g} GB, {hw.ram_free_gb:g} GB free right now.",
             f"Disk: {hw.disk_free_gb:g} GB free."]
    gpu_ok = hw.gpu is not None and hw.gpu.vram_gb >= 4
    if hw.gpu is None:
        lines.append("Graphics: no NVIDIA card found, so a local model runs on the CPU.")
    else:
        lines.append(f"Graphics: {hw.gpu.name} with {hw.gpu.vram_gb:g} GB."
                     + ("" if gpu_ok else " Too small for a model, so the CPU does the work."))
    room = (hw.gpu.vram_gb if gpu_ok else hw.ram_free_gb)
    fits = [m for m in MODELS if m.ram_gb <= room and m.disk_gb + DISK_SPARE_GB <= hw.disk_free_gb]
    # ARVEX must never be slow: on the CPU the smallest model is the pick, a bigger one only on a graphics card.
    best = (fits[-1] if gpu_ok else fits[0]) if fits else None
    if best is None:
        smallest = MODELS[0]
        if smallest.disk_gb + DISK_SPARE_GB > hw.disk_free_gb:
            lines.append(f"Local brain: not now. Free {smallest.disk_gb + DISK_SPARE_GB - hw.disk_free_gb:.0f} GB "
                         "of disk first.")
        else:
            lines.append(f"Local brain: not now. {smallest.tag} needs about {smallest.ram_gb:g} GB of free memory; "
                         "close big programs (Docker, WSL, many browser tabs) and check again.")
        return Fit(None, False, lines)
    speed = "fast, on the graphics card" if gpu_ok else f"about {best.cpu_words_per_second} words a second"
    lines.append(f"Local brain: {best.tag} ({speed}).")
    bigger = [m for m in fits if m.ram_gb > best.ram_gb]
    if bigger and not gpu_ok:
        lines.append(f"{bigger[0].tag} also fits, but at {bigger[0].cpu_words_per_second} words a second it is "
                     "slower; try it only if the small one's answers aren't good enough.")
    return Fit(best, gpu_ok, lines)


def spoken(f: Fit) -> str:
    if f.model is None:
        return f.lines[-1].replace("Local brain: not now.", "This PC can't run a local brain right now.")
    where = "on the graphics card" if f.on_gpu else "on the CPU"
    family, size = f.model.tag.split(":")
    name = f"{family.replace('qwen', 'Qwen ')} {size.upper()}"
    return f"This PC can run {name} {where}. " + (
        "Replies would be quick." if f.on_gpu else f"About {f.model.cpu_words_per_second} words a second.")


def pick_lines(f: Fit) -> list[str]:
    """For setup.ps1 (#47): the model tag to install (or "none"), then the one-line result to show."""
    return [f.model.tag if f.model is not None else "none", spoken(f)]


def main(argv: list[str] | None = None, read: Callable[[Path], Hardware] = read_hardware) -> int:
    """`python -m arvex.hardware --pick` prints exactly two lines: the tag (or "none") and the spoken result."""
    args = sys.argv[1:] if argv is None else argv
    if args != ["--pick"]:
        print("Use: python -m arvex.hardware --pick")
        return 2
    from .config import PROJECT_ROOT

    try:
        lines = pick_lines(fit(read(PROJECT_ROOT)))
    except (OSError, ImportError) as exc:  # no psutil, or an unreadable drive: setup asks with Claude as default
        log.warning("Couldn't read this PC's hardware (%s)", type(exc).__name__)
        lines = ["none", "This PC's hardware couldn't be checked."]
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
