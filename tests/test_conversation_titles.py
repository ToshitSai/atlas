from database.store import store


def test_conversation_title_uses_substantive_topic_after_greeting(isolate_store):
    owner = "usr-title-test"
    sid = f"{owner}:greeting-first"
    store.record_message(sid, "user", "hi")
    store.record_message(sid, "assistant", "Hello! What can I help with?")
    store.record_message(sid, "user", "train a fraud detection model")

    assert store.list_conversations() == []
    conversation = store.list_conversations(owner_id=owner)[0]

    assert conversation["title"] == "Fraud detection model design"
