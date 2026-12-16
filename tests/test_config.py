import pytest

import app.config as config


def test_valid_secret_passes(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "x" * 32)
    config.validate_config()


def test_short_secret_31_chars_fails(monkeypatch):
    monkeypatch.setattr(config, "JWT_SECRET", "x" * 31)
    with pytest.raises(RuntimeError):
        config.validate_config()


@pytest.mark.parametrize("placeholder", [
    "change_me_local_secret_0123456789",
    "change_me_generate_a_random_64_hex_string",
])
def test_example_placeholders_fail(monkeypatch, placeholder):
    monkeypatch.setattr(config, "JWT_SECRET", placeholder)
    with pytest.raises(RuntimeError):
        config.validate_config()
