"""Keep synthetic test roots inside the writable working copy."""

import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def tmp_path():
    # The sandbox can deny traversal of user-profile ancestors in the system temp path.
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
        yield Path(folder)


@pytest.fixture
def pool(tmp_path):
    from test_core import make_pool

    p = make_pool(tmp_path)
    yield p
    p.close()
