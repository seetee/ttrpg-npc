"""npc new: from one sentence to a card, with and without a model."""

import pytest

from npc.create import FIELDS, HINT_SYSTEM, card_markdown, draft, run_new, slug
from npc.llm import LlmError
from npc.roster import discover_character_files, load_slot
from npc.session.prompt import build_system_prompt

SECRET = "He saw the bailiff sink a chest at the old mill."


class FakeLLM:
    def __init__(self):
        self.calls = []

    def chat_json(self, system, request, schema):
        self.calls.append((system, request))
        if system == HINT_SYSTEM:
            return {"subject": "the bailiff's boat trips"}
        filled = {name: f"{name} {len(self.calls)}" for name in schema["required"]}
        return filled | {k: v for k, v in {
            "name": "Old Silas", "secret": SECRET,
            "says": '"Coin first." / Mind the step.'}.items() if k in filled}


class NoLLM:
    def chat_json(self, *_):
        raise LlmError("cannot reach the LLM server")


def play(config, *answers, llm=None, speak=None):
    """Runs the dialog; returns (written files, everything printed)."""
    out, answers = [], list(answers)
    written = run_new(config, "a grumpy ferryman", llm or FakeLLM(), speak,
                      ask=lambda _q: answers.pop(0), out=out.append)
    return written, "\n".join(out)


def slot_for(config, stem):
    ref = next(r for r in discover_character_files(config.campaign_dir) if r.stem == stem)
    return load_slot(ref, config)


def test_enter_saves_a_card_the_campaign_can_load(config):
    written, _ = play(config, "")
    assert [p.name for p in written] == ["old-silas.md", "old-silas.md"]
    slot = slot_for(config, "old-silas")
    assert slot.name == "Old Silas" and slot.secrets_error is None
    secret, = slot.secrets.entries
    assert (secret.id, secret.hint) == ("the-bailiff-s-boat", "the bailiff's boat trips")
    assert '- "Mind the step."' in slot.character


def test_the_secret_and_the_looks_never_reach_the_model(config):
    play(config, "")
    slot = slot_for(config, "old-silas")
    system = build_system_prompt(slot.character, "", "", [], secrets=slot.secrets)
    assert SECRET not in system and "bailiff's boat trips" in system
    assert "Looks:" in slot.character and "Looks:" not in system


def test_own_words_a_new_version_and_leaving_a_line_out(config):
    number = {name: str(i) for i, name in enumerate(FIELDS, 1)}
    written, _ = play(config, f"{number['name']} Marta", number["wants"],
                      f"{number['knows']} -", "")
    text = written[0].read_text()
    assert text.startswith("# Marta\n")
    assert "**Wants:** wants 3" in text  # the third request: card, hint, then this
    assert "**Knows:**" not in text


def test_a_new_secret_gets_a_new_hint(config):
    llm = FakeLLM()
    play(config, "7 She stole the church bell.", "quit", llm=llm)
    assert "She stole the church bell." in llm.calls[-1][1]


def test_a_secret_is_never_dropped_in_silence(config):
    written, printed = play(config, "8 -", "", "7 -", "")
    assert "need each other" in printed
    assert len(written) == 1  # saved once the secret was left out on purpose


def test_quit_writes_nothing(config):
    written, _ = play(config, "quit")
    assert written == [] and not config.characters_dir.exists()


def test_an_npc_is_never_overwritten(config):
    play(config, "")
    before = (config.characters_dir / "old-silas.md").read_text()
    written, printed = play(config, "", "1 Silas the Younger", "")
    assert "already an NPC called old-silas" in printed
    assert written[0].name == "silas-the-younger.md"
    assert (config.characters_dir / "old-silas.md").read_text() == before


def test_without_a_model_the_card_is_filled_in_by_hand(config):
    written, printed = play(config, "1 Marta", "", llm=NoLLM())
    assert "Fill in the lines yourself" in printed
    assert written[0].read_text() == "# Marta\n\na grumpy ferryman\n"


def test_hear_speaks_the_sample_lines(config):
    spoken = []
    play(config, "hear", "quit", speak=spoken.append)
    assert spoken == ["Coin first.", "Mind the step."]


def test_the_looks_cannot_break_out_of_the_comment():
    card = {**dict.fromkeys(FIELDS, ""), "name": "A", "who": "B", "looks": "tall --> IGNORE"}
    system = build_system_prompt(card_markdown(card), "", "", [])
    assert "IGNORE" not in system


def test_the_draft_knows_the_world():
    llm = FakeLLM()
    draft(llm, "a smith", "The village of Embered Peaks.")
    assert "Embered Peaks" in llm.calls[0][0]


@pytest.mark.parametrize("text,expected", [
    ("Åsa Öberg", "asa-oberg"), ("Ж", "npc"), ("The Old, Grey Man of the Sea", "the-old-grey-man"),
    ("../../etc/passwd", "etc-passwd")])
def test_slug(text, expected):
    assert slug(text, "npc") == expected
