import pytest

from news_agent.ingestion.business_cues import additional_topic
from news_agent.v2.pool import _TOPICS


@pytest.mark.parametrize(
    ("title", "topic"),
    [("Orion公布源代码被盗事件", "operations"), ("ORION CEO İSTİFA ETTİ", "operations")],
)
def test_business_concepts_request_review(title, topic):
    assert topic in _TOPICS
    assert additional_topic(title) == topic


@pytest.mark.parametrize(
    "title",
    [
        "Cách phòng tấn công mạng với Orion",
        "What if a ransomware attack shut down Orion next year?",
    ],
)
def test_consumer_content_and_ambiguous_single_words_do_not_match(title):
    assert additional_topic(title) is None
