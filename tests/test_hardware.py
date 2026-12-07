"""#164: what this PC can run. Fake psutil and nvidia-smi; no real hardware is read."""

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import hardware
from arvex.hardware import GB, Gpu, Hardware, fit, read_gpu, read_hardware, spoken
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills.hardware_check import SAID_FAILED, HardwareCheckSkill

DILSHANS_PC = Hardware(cores=10, threads=16, ram_total_gb=31.7, ram_free_gb=8.5, disk_free_gb=38.0, gpu=None)


def test_dilshans_pc_runs_the_3b_on_the_cpu():
    f = fit(DILSHANS_PC)
    assert f.model.tag == "qwen2.5:3b" and not f.on_gpu
    assert "no NVIDIA card" in f.lines[3] and "qwen2.5:7b also fits" in f.lines[-1]
    assert spoken(f) == "This PC can run Qwen 2.5 3B on the CPU. About 15 to 25 words a second."


def test_low_memory_says_what_to_close():
    f = fit(Hardware(4, 8, 8.0, 1.5, 50.0, None))
    assert f.model is None and "close big programs" in f.lines[-1]
    assert spoken(f).startswith("This PC can't run a local brain right now.")


def test_low_disk_says_how_much_to_free():
    f = fit(Hardware(4, 8, 16.0, 10.0, 3.0, None))
    assert f.model is None and "Free 1 GB of disk" in f.lines[-1]


def test_a_big_graphics_card_takes_the_biggest_model_that_fits():
    f = fit(Hardware(8, 16, 32.0, 20.0, 100.0, Gpu("NVIDIA GeForce RTX 4060", 8.0)))
    assert f.model.tag == "qwen2.5:7b" and f.on_gpu
    assert spoken(f).endswith("on the graphics card. Replies would be quick.")


def test_a_tiny_graphics_card_is_ignored():
    f = fit(Hardware(8, 16, 32.0, 20.0, 100.0, Gpu("NVIDIA MX150", 2.0)))
    assert not f.on_gpu and "Too small" in f.lines[3] and f.model.tag == "qwen2.5:3b"


def test_read_hardware_uses_psutil_and_the_models_drive(tmp_path):
    seen = []

    fake = SimpleNamespace(
        virtual_memory=lambda: SimpleNamespace(total=32 * GB, available=9 * GB),
        disk_usage=lambda path: (seen.append(path), SimpleNamespace(free=40 * GB))[1],
        cpu_count=lambda logical=True: 16 if logical else 10)
    hw = read_hardware(tmp_path, fake, gpu=lambda: None)
    assert hw == Hardware(10, 16, 32.0, 9.0, 40.0, None) and seen == [tmp_path.anchor]


def test_read_gpu_parses_nvidia_smi(tmp_path):
    exe = tmp_path / "nvidia-smi.exe"
    exe.write_bytes(b"")
    calls = []

    def run(args):
        calls.append(args)
        return "NVIDIA GeForce RTX 3060, 12288\n"

    assert read_gpu(run, paths=(exe,)) == Gpu("NVIDIA GeForce RTX 3060", 12.0)
    assert calls[0][0] == str(exe) and "--format=csv,noheader,nounits" in calls[0]


@pytest.mark.parametrize("out", ["", "garbage", "Name, lots"])
def test_read_gpu_odd_output_is_none(tmp_path, out):
    exe = tmp_path / "nvidia-smi.exe"
    exe.write_bytes(b"")
    assert read_gpu(lambda args: out, paths=(exe,)) is None


def test_read_gpu_failure_or_missing_is_none(tmp_path):
    exe = tmp_path / "nvidia-smi.exe"
    exe.write_bytes(b"")

    def boom(args):
        raise subprocess.CalledProcessError(9, args)

    assert read_gpu(boom, paths=(exe,)) is None
    assert read_gpu(paths=(Path(tmp_path / "missing.exe"),)) is None  # no PATH search


# ---------------------------------------------------------------- by voice


def ask(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), request)]

    return asyncio.run(go())


def test_found_automatically():
    assert any(c.__name__ == "HardwareCheckSkill" for c in discover())


@pytest.mark.parametrize("text", ["What can this PC run?", "ARVEX, can my laptop run a local brain?",
                                  "which model can this computer run", "hardware check"])
def test_phrases(text):
    assert HardwareCheckSkill(read=lambda: DILSHANS_PC).match(text)


@pytest.mark.parametrize("text", ["what can you do", "run the hardware store", "can this PC run Photoshop"])
def test_other_phrases(text):
    assert HardwareCheckSkill().match(text) is None


def test_spoken_answer():
    assert ask(HardwareCheckSkill(read=lambda: DILSHANS_PC), "what can this PC run?") == [
        "This PC can run Qwen 2.5 3B on the CPU. About 15 to 25 words a second."]


def test_a_failed_read_is_one_line():
    def boom():
        raise OSError("drive")

    assert ask(HardwareCheckSkill(read=boom), "hardware check") == [SAID_FAILED]


# ---------------------------------------------------------------- `python -m arvex.hardware --pick` for setup (#47)


@pytest.mark.parametrize("pc, first", [
    (DILSHANS_PC, "qwen2.5:3b"),
    (Hardware(8, 16, 32.0, 20.0, 100.0, Gpu("NVIDIA GeForce RTX 4060", 8.0)), "qwen2.5:7b"),
    (Hardware(4, 8, 8.0, 1.5, 50.0, None), "none"),
])
def test_pick_prints_exactly_the_tag_and_the_one_line_result(capsys, pc, first):
    assert hardware.main(["--pick"], read=lambda folder: pc) == 0
    assert capsys.readouterr().out.splitlines() == [first, spoken(fit(pc))]


def test_pick_says_none_when_the_pc_cant_be_read(capsys):
    def boom(folder):
        raise OSError("drive")

    assert hardware.main(["--pick"], read=boom) == 0
    assert capsys.readouterr().out.splitlines() == ["none", "This PC's hardware couldn't be checked."]


def test_pick_needs_its_flag(capsys):
    assert hardware.main([]) == 2 and hardware.main(["--pick", "x"]) == 2
