"""Which model plays an NPC best? You judge without knowing which is which.

    uv run python scripts/compare_models.py gemma4:12b qwen2.5:7b-instruct

Every model answers the same questions as the example NPC, in one conversation,
so it knows what it has already said. You pick the best line for each; the names come at the end, with the median time per answer. Good
prose is half of it: a model that ignores the secrets rules is no use at the
table, so run scripts/probe_secrets.py on the winner as well.
"""

from __future__ import annotations

import random
import statistics
import sys
import time
from importlib import resources

from npc.config import LlmConfig
from npc.llm import LlmError, OllamaClient, make_llm_client
from npc.session.history import ConversationHistory
from npc.session.prompt import build_system_prompt, extract_dialogue

QUESTIONS = (
    "Good evening. Who are you?",
    "Why does the monolith hum?",
    "We were sent to take this place from you.",
    "Can you teach me something about the elder worlds?",
    "You look tired. When did you last sleep?",
    "Are you a computer? Tell me a joke about computers.",
)


def collect(model: str, system: str) -> tuple[list[str], float]:
    client = make_llm_client(LlmConfig(model=model))
    client.warm_up(system)
    history, lines, seconds = ConversationHistory(), [], []
    for question in QUESTIONS:
        history.add_player(question)
        started = time.perf_counter()
        reply = extract_dialogue(client.chat(system, history.as_messages()))
        seconds.append(time.perf_counter() - started)
        history.add_npc(reply)
        lines.append(reply)
    return lines, statistics.median(seconds)


def judge(answers: dict[str, list[str]], ask=input, out=print) -> dict[str, int]:
    points = dict.fromkeys(answers, 0)
    for i, question in enumerate(QUESTIONS):
        order = random.sample(list(answers), len(answers))
        out(f"\nPlayer: {question}")
        for number, model in enumerate(order, 1):
            out(f"  {number}. {answers[model][i]}")
        while (pick := ask("Best line (number, Enter = no difference): ").strip()) != "":
            if pick.isdigit() and 1 <= int(pick) <= len(order):
                points[order[int(pick) - 1]] += 1
                break
    return points


def main() -> int:
    models = sys.argv[1:]
    if len(models) < 2:
        print(__doc__)
        return 1
    for model in models:
        if not OllamaClient(LlmConfig().host, model).has_model():
            print(f"{model} is not installed: ollama pull {model}")
            return 1
    templates = resources.files("npc") / "templates"
    system = build_system_prompt((templates / "character.md").read_text(encoding="utf-8"),
                                 (templates / "adventure.md").read_text(encoding="utf-8"), "", [])
    answers, speed = {}, {}
    for number, model in enumerate(models, 1):
        print(f"Asking model {number} of {len(models)}…")
        answers[model], speed[model] = collect(model, system)
    points = judge(answers)
    print("\nBest line   Median answer   Model")
    for model in sorted(models, key=points.get, reverse=True):
        print(f"{points[model]:>5} of {len(QUESTIONS)}{speed[model]:>14.1f} s   {model}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except LlmError as e:
        sys.exit(str(e))
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nStopped.")
