import json
from pathlib import Path
from typing import Any

import pytest

from heimdall_api.config import ConfigError, load_settings
from heimdall_api.money import nanos_to_usd, token_cost_ceiling, usd_to_nanos
from heimdall_api.pool import load_pool
from heimdall_api.sse import Splitter, data_of

from .conftest import POOL


def test_score_file_settings(tmp_path: Path) -> None:
    good = {
        "HEIMDALL_DATABASE_URL": "postgresql://localhost/x",
        "HEIMDALL_API_KEY": "k" * 24,
        "HEIMDALL_WORKSPACE_ID": "w",
        "HEIMDALL_CAP_USD": "1",
        "OPENROUTER_API_KEY": "p",
    }
    off = load_settings({**good, "HEIMDALL_SCORES_FILE": "relative"})
    assert (off.scores_url, off.scores_file) == (None, None)
    url = {**good, "HEIMDALL_SCORES_URL": "https://scores.example/s.json?token=hidden"}
    on = load_settings(url)
    assert on.scores_file is not None and on.scores_file.name == "scores.json"
    assert "hidden" not in repr(on)
    for change in (
        {"HEIMDALL_SCORES_URL": "http://scores.example/s.json"},
        {"HEIMDALL_SCORES_FILE": "relative"},
        {"HEIMDALL_SCORES_FILE": str(tmp_path)},
    ):
        with pytest.raises(ConfigError):
            load_settings({**url, **change})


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
    good = {
        "HEIMDALL_DATABASE_URL": "postgresql://db",
        "HEIMDALL_API_KEY": "k" * 24,
        "OPENROUTER_API_KEY": "provider-secret",
        "HEIMDALL_WORKSPACE_ID": "ws",
        "HEIMDALL_CAP_USD": "1",
    }
    settings = load_settings(good)
    assert "provider-secret" not in repr(settings)
    for name in good:
        with pytest.raises(ConfigError):
            load_settings({k: v for k, v in good.items() if k != name})
    with pytest.raises(ConfigError):
        load_settings({**good, "HEIMDALL_CAP_USD": "-1"})
    google = {
        "HEIMDALL_GOOGLE_CLIENT_ID": "id",
        "HEIMDALL_GOOGLE_CLIENT_SECRET": "google-secret",
        "HEIMDALL_PUBLIC_URL": "https://api.example",
    }
    assert settings.sign_in is None and settings.operator_key == ""
    assert "google-secret" not in repr(load_settings({**good, **google}))
    for change in [
        {"HEIMDALL_GOOGLE_CLIENT_SECRET": ""},
        {"HEIMDALL_PUBLIC_URL": "http://api.example"},
        {"HEIMDALL_PUBLIC_URL": "https://api.example/path"},
        {"HEIMDALL_OIDC_ISSUER": "http://issuer.example"},
        {"HEIMDALL_SMTP_HOST": "smtp.example"},
        {"HEIMDALL_SMTP_HOST": "smtp.example", "HEIMDALL_MAIL_FROM": "a@b.example"},
        {"HEIMDALL_OPERATOR_KEY": "short"},
        {"HEIMDALL_OPERATOR_KEY": good["HEIMDALL_API_KEY"]},
        {"HEIMDALL_REQUESTS_PER_MINUTE": "0"},
        {"HEIMDALL_CONCURRENT_REQUESTS": "many"},
    ]:
        with pytest.raises(ConfigError):
            load_settings({**good, **google, **change})
    broken: list[dict[str, Any]] = [
        {**POOL, "safe_default": {"model": "gone", "effort": None}},
        {**POOL, "safe_default": {"model": "test/model", "effort": "max"}},
        {**POOL, "high_risk": []},
        {**POOL, "tasks": {"classify": []}},
        {**POOL, "models": [*POOL["models"], POOL["models"][0]]},
        {k: v for k, v in POOL.items() if k != "safe_default"},
    ]
    file = tmp_path / "pool.json"
    for pool in broken:
        file.write_text(json.dumps(pool))
        with pytest.raises(ConfigError):
            load_settings({**good, "HEIMDALL_POOL_FILE": str(file)})


def test_long_prompts_are_held_at_the_long_prompt_price() -> None:
    haiku = load_pool().models["anthropic/claude-haiku-5.5"]
    short = haiku.worst_case(99_999, 1000, hour_cache=False)
    long = haiku.worst_case(100_000, 1000, hour_cache=False)
    assert short == 99_999 * 125 + 1000 * 500
    assert long == 100_000 * 625 + 1000 * 2500
    assert haiku.worst_case(99_999, 1000, hour_cache=True) == 99_999 * 200 + 1000 * 500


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
