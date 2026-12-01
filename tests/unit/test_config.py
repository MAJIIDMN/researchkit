import pytest
from pydantic import ValidationError

from researchkit.config import deep_merge, load_config, parse_override


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text)
    return path


def test_extends_deep_merges_and_child_wins(tmp_path):
    _write(
        tmp_path, "base.yaml", "name: base\nbudget: {max_researchers: 4, max_critic_rounds: 2}\n"
    )
    child = _write(
        tmp_path, "child.yaml", "extends: base.yaml\nname: child\nbudget: {max_critic_rounds: 0}\n"
    )
    cfg = load_config(child)
    assert cfg.name == "child"
    assert cfg.budget.max_researchers == 4
    assert cfg.budget.max_critic_rounds == 0


def test_circular_extends_is_reported(tmp_path):
    _write(tmp_path, "a.yaml", "extends: b.yaml\n")
    _write(tmp_path, "b.yaml", "extends: a.yaml\n")
    with pytest.raises(ValueError, match="Circular"):
        load_config(tmp_path / "a.yaml")


def test_overrides_apply_after_file(tmp_path):
    path = _write(tmp_path, "c.yaml", "critic: {impl: rules}\n")
    cfg = load_config(path, ["critic.impl=none", "budget.max_cost_usd=0.5"])
    assert cfg.critic.impl == "none"
    assert cfg.budget.max_cost_usd == 0.5


def test_unknown_top_level_key_is_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load_config(_write(tmp_path, "bad.yaml", "planer: {impl: heuristic}\n"))


def test_bad_plugin_fails_fast(tmp_path):
    with pytest.raises(ValidationError, match="Cannot import plugin"):
        load_config(_write(tmp_path, "p.yaml", "plugins: [no_such_module_xyz]\n"))


def test_parse_override_rejects_missing_equals():
    with pytest.raises(ValueError):
        parse_override("budget.max_researchers")


def test_deep_merge_does_not_mutate_inputs():
    base = {"a": {"b": 1}}
    deep_merge(base, {"a": {"c": 2}})
    assert base == {"a": {"b": 1}}


def test_repo_base_config_loads():
    assert load_config("configs/base.yaml").orchestrator.impl == "pipeline"


def test_every_repo_config_loads():
    from pathlib import Path

    for path in sorted(Path("configs").rglob("*.yaml")):
        if path.name != "pricing.yaml":
            load_config(path)


def test_settings_never_show_api_keys(monkeypatch):
    from researchkit.config import Settings, secret

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-not-a-real-key")
    settings = Settings(_env_file=None)
    assert "tvly-test" not in repr(settings) and "tvly-test" not in str(settings.model_dump())
    assert secret(settings.tavily_api_key) == "tvly-test-not-a-real-key"
