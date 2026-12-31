from news_agent.memory.short_term import append_message, deserialize_state, serialize_state


def test_recent_window_survives_serialization() -> None:
    state = deserialize_state(None)

    for index in range(5):
        append_message(
            state, "assistant" if index % 2 else "user", f"message {index}", max_messages=3
        )

    restored = deserialize_state(serialize_state(state, max_messages=3))
    assert [item.type for item in restored["messages"]] == ["human", "ai", "human"]
    assert [item.content for item in restored["messages"]] == [
        "message 2",
        "message 3",
        "message 4",
    ]
