"""Settings per computer: under the campaign's own, and changed one line at a time."""

import tomllib

import pytest

from npc.config import ConfigError, load_config, save_computer_setting


def test_the_campaign_wins_over_the_computer(campaign, computer_config):
    save_computer_setting("llm", "model", "small-one")
    save_computer_setting("stt", "model", "base")
    assert load_config(campaign).llm.model == "small-one"
    (campaign / "config.toml").write_text('[llm]\nmodel = "mine"\n')
    config = load_config(campaign)
    assert (config.llm.model, config.stt.model) == ("mine", "base")


def test_a_campaign_section_keeps_the_computers_other_keys(campaign, computer_config):
    save_computer_setting("llm", "model", "small-one")
    (campaign / "config.toml").write_text("[llm]\nnum_ctx = 8192\n")
    llm = load_config(campaign).llm
    assert (llm.model, llm.num_ctx) == ("small-one", 8192)


@pytest.mark.parametrize("before", [
    '# mine\n[llm]\nmodel = "old"  # note\nnum_ctx = 8192\n\n[audio]\ncues = false\n',
    "# mine\n[llm]\nnum_ctx = 8192\n[audio]\ncues = false\n",
    "# mine\n[audio]\ncues = false\n[llm]\nnum_ctx = 8192",
    "# mine\n[audio]\ncues = false\n",
    '# mine\n[audio]\ncues = false\n[llm]\n# model = "old"\n'])
def test_saving_keeps_everything_else(computer_config, before):
    computer_config.parent.mkdir()
    computer_config.write_text(before)
    save_computer_setting("llm", "model", "hf.co/a/b:Q4")
    text = computer_config.read_text()
    data, old = tomllib.loads(text), tomllib.loads(before)
    assert data["llm"].pop("model") == "hf.co/a/b:Q4"
    old.setdefault("llm", {}).pop("model", None)
    assert data == old and text.startswith("# mine\n")


def test_a_file_it_cannot_edit_is_left_alone(computer_config):
    computer_config.parent.mkdir()
    computer_config.write_text('llm = {model = "old"}\n')
    with pytest.raises(ConfigError, match="yourself"):
        save_computer_setting("llm", "model", "new")
    assert computer_config.read_text() == 'llm = {model = "old"}\n'


def test_a_broken_computer_file_is_named(campaign, computer_config):
    computer_config.parent.mkdir()
    computer_config.write_text("[llm\n")
    with pytest.raises(ConfigError, match="computer"):
        load_config(campaign)
