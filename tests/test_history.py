from npc.session.history import ConversationHistory


def test_roles_and_prefixes():
    history = ConversationHistory()
    history.add_player("hello")
    history.add_ooc("be nice")
    history.add_npc("greetings")
    messages = history.as_messages()
    assert messages[0] == {"role": "user", "content": 'PLAYER (spoken): "hello"'}
    assert messages[1]["content"].startswith("GM NOTE (out-of-character): be nice")
    assert messages[2] == {"role": "assistant", "content": "greetings"}


def test_a_full_history_is_cut_to_the_newest_half_at_once():
    history = ConversationHistory(limit=8)
    for i in range(4):
        assert not history.full
        history.add_player(f"line {i}")
        history.add_npc(f"reply {i}")
    assert history.full and not history.overfull
    history.trim()
    assert [m["content"] for m in history.as_messages()] == [
        'PLAYER (spoken): "line 2"', "reply 2", 'PLAYER (spoken): "line 3"', "reply 3"]


def test_a_trimmed_history_never_starts_with_an_answer():
    history = ConversationHistory(limit=4)
    for i in range(3):
        history.add_player(f"line {i}")
        history.add_npc(f"reply {i}")
    history.add_player("last")
    assert history.overfull
    history.trim()
    assert [m["content"] for m in history.as_messages()] == ['PLAYER (spoken): "last"']


def test_trimming_a_short_history_changes_nothing():
    history = ConversationHistory(limit=40)
    history.add_player("hello")
    history.trim()
    assert len(history) == 1
