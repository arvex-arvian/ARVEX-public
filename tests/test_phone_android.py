"""The phone web app on Android Chrome (#2147): the manifest's 192/512 and maskable icons, and wording that fits
any phone. No browser, no phone."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PHONE = ROOT / "web" / "phone"
MANIFEST = json.loads((PHONE / "manifest.webmanifest").read_text(encoding="utf-8"))


def icons(purpose):
    return {i["sizes"]: i["src"] for i in MANIFEST["icons"] if i.get("purpose", "any") == purpose}


def test_the_manifest_has_192_and_512_icons_for_both_purposes():
    Image = pytest.importorskip("PIL.Image")  # Pillow is a runtime requirement; skip where it isn't installed
    assert {"192x192", "512x512"} <= set(icons("any")) and set(icons("maskable")) == {"192x192", "512x512"}
    for purpose in ("any", "maskable"):
        for sizes, src in icons(purpose).items():
            file = PHONE / src.removeprefix("/static/")
            assert file.is_file(), src
            assert Image.open(file).size == tuple(int(n) for n in sizes.split("x")), src


@pytest.mark.parametrize("name", ["icon-maskable-192.png", "icon-maskable-512.png"])
def test_the_maskable_icon_keeps_the_logo_inside_the_safe_zone(name):
    """Android may cut it to a circle of 80% of the width: outside that circle there is only the background."""
    Image = pytest.importorskip("PIL.Image")
    image = Image.open(PHONE / name).convert("RGB")
    n = image.width
    edge = image.getpixel((0, 0))
    logo = []
    for i, pixel in enumerate(image.getdata()):
        x, y = i % n + 0.5 - n / 2, i // n + 0.5 - n / 2
        if max(abs(a - b) for a, b in zip(pixel, edge, strict=True)) > 16:
            logo.append((x * x + y * y) ** 0.5)
    assert logo, f"{name} is all background"
    assert max(logo) <= 0.4 * n, f"{name}: the logo reaches {max(logo):.0f} px from the centre"


def test_the_manifest_installs_full_screen_from_its_own_id():
    assert MANIFEST["id"] == "/" and MANIFEST["start_url"] == "/" and MANIFEST["display"] == "fullscreen"
    assert "iPhone" not in MANIFEST["description"]


def test_the_offline_copy_keeps_the_new_icons():
    shell = (PHONE / "sw.js").read_text(encoding="utf-8")
    for src in [i["src"] for i in MANIFEST["icons"]]:
        assert f'"{src}"' in shell


def test_the_page_says_phone_and_names_an_android_when_pairing():
    page = (PHONE / "index.html").read_text(encoding="utf-8")
    assert "Pair this phone" in page and "Pair this iPhone" not in page
    pair = (PHONE / "phone-pair.js").read_text(encoding="utf-8")
    assert '/Android/.test(navigator.userAgent) ? "Android phone" : "iPhone"' in pair


def test_the_real_device_checklist_covers_every_step():
    text = (ROOT / "docs" / "android-checklist.md").read_text(encoding="utf-8").lower()
    for step in ("install", "talk", "hands-free", "passkey", "alerts (push)", "stop everything"):
        assert step in text, step
