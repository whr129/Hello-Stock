import pytest

from news_agent.ingestion.business_cues import additional_topic
from news_agent.v2.pool import _TOPICS


@pytest.mark.parametrize(
    ("title", "topic"),
    [
        ("Orion meldet Cyberangriff auf seine Server", "operations"),
        ("Hacker erbeuten Softwarecode von Orion", "operations"),
        ("Orion confirma robo del código de su producto", "operations"),
        ("Orion: sottratto il codice durante un attacco hacker", "operations"),
        ("Orion siber saldırı sonrası hizmetlerini durdurdu", "operations"),
        ("Orion raportează un atac cibernetic", "operations"),
        ("Orion potwierdza wyciek danych klientów", "operations"),
        ("Orion hlásí kybernetický útok", "operations"),
        ("Orion bevestigt dat broncode is gestolen", "operations"),
        ("Orion xác nhận tin tặc đánh cắp mã nguồn", "operations"),
        ("Orion mengonfirmasi serangan siber", "operations"),
        ("Orion公布源代码被盗事件", "operations"),
        ("Gericht erlässt Exportverbot gegen Orion", "regulation"),
        ("Orion enfrenta restricciones de exportación", "regulation"),
        ("Orion: ihracat yasağı yürürlüğe girdi", "regulation"),
        ("Orion hoạt động bị ảnh hưởng bởi hạn chế xuất khẩu", "regulation"),
        ("Orion terkena larangan ekspor", "regulation"),
        ("法院禁令阻止Orion销售核心设备", "regulation"),
        ("Orion chief executive resigns following audit", "operations"),
        ("Orion CEO istifa etti", "operations"),
        ("Orion announces a succession plan", "operations"),
        ("Orion defaults on bonds after missed interest payment", "financing"),
        ("Orion files for bankruptcy protection", "financing"),
        ("Orion składa wniosek o upadłość", "financing"),
        ("Orion rơi vào tình trạng vỡ nợ", "financing"),
        ("Orion mengumumkan gagal bayar obligasi", "financing"),
        ("Orion reduce precios tras una revisión de costes", "financial results"),
        ("Orion lowers its Umsatzprognose", "financial results"),
        ("Orion setzt Produktion wegen Lieferengpass aus", "production"),
        ("Orion duy trì việc dừng sản xuất", "production"),
        ("Orion firma un contrato de suministro", "commercial agreement"),
        ("Orion ký kết hợp đồng cung cấp thiết bị", "commercial agreement"),
        ("Orion menandatangani kontrak pemasokan", "commercial agreement"),
        ("Orion clinical trial results meet the primary endpoint", "launch"),
        ("Orion công bố kết quả thử nghiệm lâm sàng", "launch"),
        ("Orion公布临床试验结果", "launch"),
    ],
)
def test_business_concepts_request_review(title, topic):
    assert topic in _TOPICS
    assert additional_topic(title) == topic


@pytest.mark.parametrize(
    "title",
    [
        "Orion stock price rises as traders look ahead",
        "Save on Orion phones with this discount",
        "Orion cancels a popular television show after two seasons",
        "Die besten Orion Aktien für dein Depot",
        "Orion: neue Tipps für den Alltag",
        "Orion: trucos para conseguir un descuento",
        "How to prevent ransomware on your Orion laptop",
        "Cara mencegah serangan siber pada perangkat Orion",
        "Cách phòng tấn công mạng với Orion",
        "Come evitare un attacco hacker sul telefono Orion",
        "Orion software code editor has a new dark theme",
        "Orion prize winner announces a great deal",
        "Orion CEO enjoys annual holiday",
        "Orion publishes clinical trial tutorial",
        "Get life hacks for your Orion phone",
        "What if a ransomware attack shut down Orion next year?",
    ],
)
def test_consumer_content_and_ambiguous_single_words_do_not_match(title):
    assert additional_topic(title) is None


def test_diacritic_and_case_variants_preserve_cue():
    assert additional_topic("ORION CEO İSTİFA ETTİ") == "operations"
    assert additional_topic("Orion rơi vào tình trạng vỡ nợ") == "financing"
