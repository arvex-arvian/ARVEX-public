"""The PC's own ARVEX_* variables never reach a test (#2061)."""

import os

import pytest


@pytest.fixture(scope="module", autouse=True)
def _pc_has_a_desk_variable():
    """Set before the per-test fixtures run, like a Windows user variable on the PC."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ARVEX_DESK_URL", "http://desk.invalid")
        yield


def test_a_pc_variable_is_hidden_from_tests():
    assert "ARVEX_DESK_URL" not in os.environ
