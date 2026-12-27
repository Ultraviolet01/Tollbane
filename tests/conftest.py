import sys
from html import unescape
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from tollbane.config import Config
from tollbane.demo import SAMPLE, Clock, Player, Screen


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc))


@pytest.fixture
def me(tmp_path, clock):
    p = Player(Config(data_dir=tmp_path / "d", mode="practice", owner_id=7), Screen(quiet=True), clock)
    p.store, p.worker, p.clock = p.app.store, p.app.worker, clock
    p.said = lambda: "\n".join(m["text"] for m in p.screen.sent)
    p.last = lambda: unescape(p.screen.sent[-1]["text"])
    def later(**by):
        clock.forward(**by)
        p.app.tick()
    p.later = later
    return p


@pytest.fixture
def ready(me):
    """Statement read and account details saved."""
    me.upload("s.csv", SAMPLE.read_bytes())
    me.type("/account")
    me.type("Ada Obi, ada@example.com")
    return me
