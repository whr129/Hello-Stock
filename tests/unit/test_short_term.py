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


def test_deserialize_state_supports_legacy_role_content_messages() -> None:
    restored = deserialize_state(
        {
            "messages": [
                {"role": "user", "content": "old hello", "at": "2026-05-02T05:39:19+00:00"},
                {"role": "assistant", "content": "old hi"},
            ]
        }
    )

    assert [item.type for item in restored["messages"]] == ["human", "ai"]
    assert [item.content for item in restored["messages"]] == ["old hello", "old hi"]
