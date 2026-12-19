from contextlib import nullcontext
from types import SimpleNamespace

import pytest

import render_card_art


@pytest.fixture
def inline_workers(monkeypatch):
    # Run synthetic renders in order, with the real staging and retry logic.
    def submit(fn, *args):
        result = fn(*args)
        return SimpleNamespace(result=lambda: result)

    pool = SimpleNamespace(map=map, submit=submit)
    monkeypatch.setattr(
        render_card_art, "ProcessPoolExecutor", lambda **kwargs: nullcontext(pool)
    )
