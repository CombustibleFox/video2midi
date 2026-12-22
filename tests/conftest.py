"""Keep the tests away from the projects of whoever runs them."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def own_home(tmp_path_factory, monkeypatch) -> None:
	monkeypatch.setenv('VIDEO2MIDI_HOME', str(tmp_path_factory.mktemp('home')))
