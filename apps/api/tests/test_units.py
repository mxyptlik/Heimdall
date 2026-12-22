import json
from pathlib import Path

import pytest

from heimdall_api.config import ConfigError, load_settings
from heimdall_api.money import nanos_to_usd, token_cost_ceiling, usd_to_nanos
from heimdall_api.sse import Splitter, data_of


def test_money_is_exact_and_holds_round_up() -> None:
    assert usd_to_nanos("0.1") + usd_to_nanos("0.2") == usd_to_nanos("0.3")
    assert usd_to_nanos("0.0000000001", round_up=True) == 1
    assert token_cost_ceiling(1, 1) == 1
    assert token_cost_ceiling(1_000_000, usd_to_nanos("2.5")) == 2_500_000_000
    assert nanos_to_usd(1_000_000_001) == "1.000000001"


@pytest.mark.parametrize("bad", ["-1", "NaN", "Infinity", "1e30", "one"])
def test_bad_amounts_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        usd_to_nanos(bad)


def test_settings_fail_closed(tmp_path: Path) -> None:
    models = tmp_path / "m.json"
    item = {
        "id": "m",
        "input_usd_per_million": 0.05,
        "output_usd_per_million": 1,
        "context_tokens": 10,
        "max_output_tokens": 5,
    }
    models.write_text(json.dumps({"models": [item]}))
    good = {
        "HEIMDALL_DATABASE_URL": "postgresql://db",
        "HEIMDALL_API_KEY": "k" * 24,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
        "HEIMDALL_MODELS_FILE": str(models),
    }
    settings = load_settings(good)
    assert settings.models["m"].input_nanos_per_million == 50_000_000
    assert "provider-secret" not in repr(settings)
    for name in good:
        with pytest.raises(ConfigError):
            load_settings({k: v for k, v in good.items() if k != name})
    with pytest.raises(ConfigError):
        load_settings({**good, "HEIMDALL_CAP_USD": "-1"})


def test_events_survive_any_split() -> None:
    whole = b": hi\n\ndata: a\r\n\r\nevent: x\ndata: b\ndata: c\n\ndata: tail"
    for cut in range(len(whole) + 1):
        for size in (1, 2, 3, 100):
            splitter = Splitter()
            events = splitter.feed(whole[:cut])
            for at in range(cut, len(whole), size):
                events += splitter.feed(whole[at : at + size])
            assert [data_of(e) for e in events] == [None, b"a", b"b\nc"]
            assert b"".join(events) == whole[: -len(b"data: tail")]
