"""In-memory conversation history. It fills up to a limit, and is then cut to
half at once: dropping a message every turn made the model read the whole
conversation again before every reply. The app summarizes what is dropped."""

from __future__ import annotations


PLAYER_PREFIX = 'PLAYER (spoken): "'


class ConversationHistory:
    def __init__(self, limit: int = 40):
        self.limit = limit
        self._messages: list[dict[str, str]] = []

    def add_player(self, text: str) -> None:
        self._append("user", f'{PLAYER_PREFIX}{text}"')

    def add_ooc(self, text: str) -> None:
        self._append("user", f"GM NOTE (out-of-character): {text}")

    def add_npc(self, text: str) -> None:
        self._append("assistant", text)

    def _append(self, role: str, content: str) -> None:
        self._messages.append({"role": role, "content": content})

    @property
    def full(self) -> bool:
        return len(self) >= self.limit

    @property
    def overfull(self) -> bool:
        return len(self) >= self.limit * 1.5

    def trim(self) -> None:
        """Keep the newest half, starting with something said to the NPC."""
        del self._messages[: max(0, len(self) - self.limit // 2)]
        while self._messages and self._messages[0]["role"] == "assistant":
            del self._messages[0]

    def as_messages(self) -> list[dict[str, str]]:
        return list(self._messages)

    def __len__(self) -> int:
        return len(self._messages)
