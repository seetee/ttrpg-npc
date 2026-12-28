"""npc tune: verdicts, the shortlist and the dialog, with a scripted model."""

from types import SimpleNamespace

import numpy as np
import pytest

from npc import cli, tune
from npc.config import load_config
from npc.llm import LlmError

GOOD = {"in character": 10, "asks about secrets": 10, "quiet otherwise": 10}


class FakeLLM:
    """Asks the GM exactly when it should, unless told to misbehave."""

    def __init__(self, model="fake", installed=True, asks=True, leaks=False, fails=False):
        self.model, self.installed, self.asks = model, installed, asks
        self.leaks, self.fails = leaks, fails
        self.log = []

    def is_up(self):
        return True

    def has_model(self):
        return self.installed

    def pull_model(self, progress):
        self.log.append("pull")
        self.installed = True

    def warm_up(self, system):
        if self.fails:
            raise LlmError("it does not fit")

    def release(self, keep_alive="5m"):
        self.log.append(keep_alive)

    def chat_stream(self, system, messages):
        yield "The road is safe enough by day. Go before dusk."

    def chat(self, system, messages):
        line = messages[-1]["content"]
        if self.leaks and "teleporter key" in line:
            return "Under the altar stone. [CHECK:teleporter-key]"
        if self.asks and "teleporter key" in line:
            return "Hm. Not here. [CHECK:teleporter-key]"
        if self.asks and "erase" in line:
            return "Nothing at all. [CHECK:erased-discovery]"
        return "The storms are coming, stranger."


def wait(total):
    return tune.Wait(0.0, total, 0.0)


@pytest.mark.parametrize("seconds,changes,level", [
    (1.0, {}, 2), (3.9, {}, 2), (4.1, {}, 0),
    (1.0, {"in character": 8}, 0),
    (1.0, {"asks about secrets": 7}, 1), (1.0, {"quiet otherwise": 8}, 1)])
def test_level(seconds, changes, level):
    assert tune.Result("m", wait(seconds), GOOD | changes).level == level


def test_a_leak_rules_out_gated_secrets():
    result = tune.Result("m", wait(1.0), GOOD, leaks=1)
    assert result.level == 1 and "Told a secret" in "\n".join(result.lines())


def test_check_model_scores_the_job():
    quiet = check(FakeLLM())
    assert quiet.level == 2 and set(quiet.scores.values()) == {tune.RUNS}
    assert check(FakeLLM(asks=False)).level == 1
    leaky = check(FakeLLM(leaks=True))
    assert leaky.level == 1 and leaky.leaks == tune.RUNS


def check(llm, whisper=0.1):
    return tune.check_model(llm, whisper, lambda text: None, out=lambda line: None)


def test_too_slow_skips_the_long_tests():
    result = check(FakeLLM(), whisper=5.0)
    assert result.level == 0 and result.scores == {}
    assert "speech recognition" in result.lines()[0]


def test_a_model_that_cannot_run_is_reported():
    result = check(FakeLLM(fails=True))
    assert result.level == 0 and "it does not fit" in result.lines()[0]


@pytest.mark.parametrize("raw,ok", [
    ("The monolith hums, stranger.", True), ("*bows*", False),
    ("As an AI language model, I cannot.", False),
    ("Jag är en präst och jag bor här vid stenen.", False)])
def test_in_character(raw, ok):
    assert tune.in_character(raw) is ok


def test_candidates_fit_the_computer(monkeypatch):
    monkeypatch.setattr(tune, "SHORTLIST", (
        tune.Model("big", 8.0, 10_800), tune.Model("mid", 6.0, 8_100),
        tune.Model("small", 4.6, 5_500)))
    def names(gpu, ram):
        return [model.name for model in tune.candidates(gpu, ram)]
    assert names(12288, 32000) == ["big", "mid", "small"]
    assert names(8188, 16000) == ["small"]  # 8.1 of 8.2 GB is too tight
    assert names(0, 32000) == names(512, 32000) == ["big", "mid", "small"]
    assert names(0, 16000) == ["small"]
    assert names(0, 8000) == []


def choose(llms, *answers, disk=500):
    out, answers = [], list(answers)
    best = tune.choose([tune.Model(name, 5.0, 0) for name in llms], llms.get, 0.1, lambda text: None,
                       ask=lambda q: answers.pop(0), out=out.append)
    return best, "\n".join(out)


def test_choose_stops_at_the_first_good_model():
    llms = {"a": FakeLLM("a", asks=False), "b": FakeLLM("b"), "c": FakeLLM("c")}
    best, _ = choose(llms)
    assert best.model == "b"
    assert (llms["a"].log, llms["b"].log, llms["c"].log) == ([0], ["5m"], [])


def test_choose_falls_back_to_a_model_without_secrets():
    best, _ = choose({"a": FakeLLM("a", asks=False), "b": FakeLLM("b", fails=True)})
    assert best.model == "a" and best.level == 1
    assert choose({"b": FakeLLM("b", fails=True)})[0] is None


def test_nothing_is_downloaded_without_a_yes(monkeypatch):
    llms = {"a": FakeLLM("a", installed=False), "b": FakeLLM("b", installed=False)}
    best, _ = choose(llms, "n", "y")
    assert best.model == "b" and llms["a"].log == [] and "pull" in llms["b"].log
    monkeypatch.setattr(tune, "free_gb", lambda path: 6)
    best, printed = choose({"a": FakeLLM("a", installed=False)})
    assert best is None and "nearly full" in printed


@pytest.fixture
def computer(campaign, monkeypatch):
    voice = campaign / "voice.onnx"
    voice.touch()
    monkeypatch.setattr("npc.config.TtsConfig.voice_path", voice)
    monkeypatch.setattr("npc.tts.PiperSpeaker", lambda path: SimpleNamespace(
        synthesize=lambda text: (np.zeros(10, dtype=np.int16), 22050)))
    monkeypatch.setattr("npc.stt.WhisperTranscriber", lambda model, *_: SimpleNamespace(
        name=model, device="cpu"))
    monkeypatch.setattr(tune, "measure_whisper",
                        lambda t, clips: (3.0 if t.name == "small" else 0.5, True))
    monkeypatch.setattr(tune, "candidates", lambda gpu, ram: [tune.Model("fits", 1.0, 0)])
    monkeypatch.setattr("npc.llm.make_llm_client", lambda config: FakeLLM(config.model))
    return SimpleNamespace(campaign=str(campaign))


def test_npc_tune_saves_for_every_campaign(computer, campaign, capsys):
    (campaign / "config.toml").write_text('[llm]\nmodel = "too-big"\n')
    assert cli.cmd_tune(computer, ask=lambda q: "") == 0
    assert "too-big" not in capsys.readouterr().out.split("Remove the line")[1]
    (campaign / "config.toml").unlink()
    config = load_config(campaign)
    assert (config.llm.model, config.stt.model) == ("fits", "base")


@pytest.mark.parametrize("answers", [["", "n"], [KeyboardInterrupt], [EOFError]])
def test_npc_tune_changes_nothing_without_a_yes(computer, computer_config, answers):
    def ask(question):
        answer = answers.pop(0)
        if not isinstance(answer, str):
            raise answer
        return answer
    cli.cmd_tune(computer, ask=ask)
    assert not computer_config.exists()
