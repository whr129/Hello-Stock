"""Additional headline retrieval cues. A match only requests business relevance review."""

import re
import unicodedata

# A repeated service interruption can share one reading slot. A new status cannot.
OUTAGE = re.compile(
    r"\b(?:outages?|down (?:for|worldwide|across)|hors service|non funzionano|"
    r"erisim sorunu|au picat|dau erori|gangguan massal|gestort|ausfalle|storing|"
    r"vypadek|sufren caidas|не працюють)\b",
    re.I,
)
_STATUS_CHANGE = re.compile(
    r"\d|[?？…]|\b(?:no|not|den\w*|false|again|second|partial\w*|resolv\w*|recover\w*|"
    r"restor\w*|back|resume\w*|ends?|fixed|caused|blame\w*|confirms?|breach|attack|"
    r"statements?|acknowledg\w*|responds?|apologi\w*|investigat\w*|denies|says|"
    r"wieder|behoben|resolu\w*|retour|riprovat\w*|ripristin\w*|restablec\w*|"
    r"vuelven|normal\w*|berakhir|kembali|duzeld\w*|віднов\w*)\b"
)

# Match concepts independently of company names. Case/diacritic folding handles feed variants.
_WORDS = {
    "operations": (
        r"hack(?:ed|ers?|ing)?|data leak|(?:lose|loses|lost|deny|denies|cut off) access to|"
        r"stolen (?:source )?code|smuggl\w+|employees? (?:exit|leave|depart|resign)|"
        r"cyberattaque\w*|piratage|hackeo|ataque hacker|"
        r"кибератак\w*|взлом\w*|отключил\w*|κυβερνοεπιθεση|"
        r"cyberattacks?|ransomware|data theft|(?:source )?code (?:stolen|theft)|"
        r"source code.{0,35}(?:stolen|theft)|unauthorized (?:access|use)|"
        r"penggodam|curi kod|siber guvenlik|sau may tinh|"
        r"bruierea comunicatiilor|μη εξουσιοδοτημενη χρηση|"
        r"(?:steals?|stole|stolen).{0,35}(?:source code|software code)|"
        r"hackerangriff\w*|cyberangriff\w*|daten(?:diebstahl|leck)|"
        r"(?:gestohlen\w*|erbeut\w*).{0,35}(?:quellcode|softwarecode)|"
        r"(?:quellcode|softwarecode).{0,35}(?:gestohlen|erbeutet)|"
        r"ciberataqu\w*|(?:robo|roban|roba|robado).{0,35}codigo|filtracion de datos|"
        r"attacc\w* (?:informatic\w*|hacker)|furto di (?:dati|codice)|"
        r"(?:rubat\w*|sottratt\w*).{0,35}codice|"
        r"siber saldir\w*|veri sizinti\w*|kod\w*.{0,30}calin\w*|"
        r"atac\w* cibernetic\w*|furt\w* de date|cod\w*.{0,30}furat\w*|"
        r"cyberatak\w*|wyciek danych|kradziez kodu|kybernetick\w* utok\w*|unik dat|"
        r"cyberaanval\w*|datalek\w*|broncode.{0,30}gestolen|"
        r"tan cong mang|ro ri du lieu|danh cap ma nguon|"
        r"serangan siber|kebocoran data|(?:curi|dicuri|mencuri).{0,30}kode|"
        r"(?:ceo|chief executive).{0,30}(?:resigns?|steps down|succession|replaced)|"
        r"succession plan|vorstand\w*.{0,25}(?:rucktritt|tritt zuruck)|"
        r"(?:director ejecutivo|amministratore delegato).{0,25}(?:dimite|dimissioni)|"
        r"ceo.{0,25}(?:istifa|demisie|rezygnuje|rezignuje|vertrekt|tu chuc|mundur)"
    ),
    "regulation": (
        r"senate|congress(?:ional)?|testif(?:y|ies|ied)|oversight|"
        r"congresso|congres|senado|kontroll\w*|controle\w* (?:de |a la )?export\w*|"
        r"(?:judge|court) (?:rejects|blocks|orders|rules)|grants? (?:\w+ ){0,3}licen[sc]es?|"
        r"gericht\w*|klage|amende\w*|tribunal\w*|sanction\w*|mahkeme\w*|"
        r"(?:obtient|recibe|obtem) (?:une? |una |uma )?licen[cs]\w*|"
        r"investigacao|condenad[oa]\w*|multad[oa]\w*|расследовани\w*|"
        r"injunction\w*|export restrictions?|patent (?:ruling|loss)|faces scrutiny|"
        r"export(?:verbot|beschrankung|fessel|gesetz)\w*|kartell(?:verfahren|ermittlung)\w*|"
        r"cere aprobarea|подозревают в навязывании|kullanimini kisitla\w*|"
        r"(?:prohibicion|restricciones?) de exportacion|demanda (?:contra|por)|"
        r"divieto di esportazione|indagine antitrust|"
        r"ihracat (?:yasag\w*|kisitlama\w*)|rekabet sorusturma\w*|"
        r"interdict\w* de export|ancheta antitrust|"
        r"zakaz eksportu|postepowanie antymonopolowe|zakaz vyvozu|"
        r"exportverbod|mededingingsonderzoek|"
        r"cam xuat khau|han che xuat khau|dieu tra chong doc quyen|"
        r"larangan ekspor|pembatasan ekspor|penyelidikan antimonopoli"
    ),
    "financing": (
        r"(?:debt|bond|loan) defaults?|defaults? on (?:debt|bonds?|loans?)|"
        r"missed (?:debt|interest|bond) payment|rescue financing|insolven\w*|"
        r"bankrupt\w*|chapter 11|zahlungsunfah\w*|"
        r"(?:quiebra|impago de deuda|suspension de pagos)|"
        r"fallimento|insolvenz\w*|iflas|borc temerrudu|"
        r"faliment|neplata dator\w*|upadlosc|niewyplacalnosc|"
        r"platebni neschopnost|faillissement|wanbetaling|"
        r"pha san|vo no|kepailitan|gagal bayar"
    ),
    "financial results": (
        r"(?:quarterly|annual|record) (?:sales|profit)|chiffre d'affaires|"
        r"umsatz\w*|beneficio neto|lucro liquido|resultats? trimestriels?|выручк\w*|"
        r"profit warnings?|margin warning|abschreibung\w*|gewinnwarnung\w*|"
        r"umsatzprognose|gewinnprognose|prevision de (?:ingresos|beneficios)|"
        r"avertissement sur resultats|previsioni (?:di ricavi|sugli utili)|"
        r"kar uyarisi|gelir tahmini|avertisment de profit|prognoza zisku|"
        r"winstwaarschuwing|du bao loi nhuan|peringatan laba|"
        r"(?:raises?|cuts?|reduces?|increases?) (?:its )?prices|"
        r"senkt.{0,20}preise|erhoht.{0,20}preise|"
        r"(?:reduce|baja|sube|aumenta).{0,20}precios|"
        r"(?:aumenta|riduce).{0,20}prezzi|fiyat\w*.{0,20}(?:artir|dusur)\w*"
    ),
    "acquisition": r"rachat de|acquisition de|uebernahme\w*|ubernahme\w*|seeks to buy|sold to",
    "commercial agreement": (
        r"(?:signe|remporte) (?:un |le )?contrat|acordo com|соглашени\w*|"
        r"(?:ends?|suspends?|breaks off) talks with|grossauftrag\w*|liefervertrag\w*|"
        r"(?:firma|gana|adjudica).{0,25}contrato|"
        r"(?:firma|ottiene).{0,25}contratto|tedarik anlasma\w*|"
        r"(?:semneaza|castiga).{0,25}contract|"
        r"(?:podpisuje|zdobywa).{0,25}kontrakt|"
        r"podepisuje.{0,25}smlouvu|tekent.{0,25}contract|"
        r"ky (?:ket )?hop dong|menandatangani kontrak"
    ),
    "launch": (
        r"plans? to (?:extend|expand|build|introduce)|"
        r"lance (?:un|une|son|sa)|presenta (?:su|el|un)|"
        r"kuendigt.{1,40} an|kundigt.{1,40} an|запуска\w*|разрабатыва\w*|"
        r"(?:pivotal|phase [123]|clinical) trial (?:results?|success|failure)|"
        r"(?:erfolg|ergebnisse).{0,25}klinisch\w* studie|"
        r"resultados del ensayo clinico|risultati dello studio clinico|"
        r"klinik deney sonuclari|rezultatele studiului clinic|"
        r"wyniki badania klinicznego|vysledky klinicke studie|"
        r"resultaten klinische studie|ket qua thu nghiem lam sang|"
        r"hasil uji klinis"
    ),
    "production": (
        r"lieferengpass\w*|produktionsstopp|"
        r"interrupcion de (?:produccion|suministro)|"
        r"interruzione della produzione|uretim durdu|"
        r"oprirea productiei|wstrzymanie produkcji|"
        r"zastaveni vyroby|productiestop|"
        r"dung san xuat|penghentian produksi"
    ),
}
_CUES = [(topic, re.compile(rf"\b(?:{words})\b")) for topic, words in _WORDS.items()]
# Match unspaced phrases before diacritic folding, which decomposes Hangul syllables.
_UNSPACED = (
    (
        "operations",
        re.compile(r"裁员|裁員|无法使用|無法使用|サイバー攻撃|情報流出|해킹|서비스 중단"),
    ),
    ("regulation", re.compile(r"提起诉讼|提起訴訟|罚款|罰款|行政処分|提訴|과징금|反垄断|反壟斷")),
    ("acquisition", re.compile(r"宣布收购|宣布收購|買収|인수합병")),
    ("financial results", re.compile(r"公布[季度年]?财报|公布[季度年]?財報|増益|減益|영업이익")),
    ("capacity", re.compile(r"工場建設|新工厂|新工廠|공장 건설")),
    ("production", re.compile(r"生産停止|생산 중단|量产|量產")),
    ("launch", re.compile(r"发布新品|發布新品|を発表|新製品|신제품 출시")),
    (
        "operations",
        re.compile(r"网络攻击|網絡攻擊|数据泄露|資料外洩|源代码.{0,12}被盗|原始碼.{0,12}遭竊"),
    ),
    ("regulation", re.compile(r"出口禁令|出口限制|反垄断调查|反壟斷調查|法院禁令")),
    ("financing", re.compile(r"债务违约|債務違約|破产申请|破產申請")),
    ("financial results", re.compile(r"盈利预警|獲利預警|下调业绩预期|下調業績預期")),
    ("commercial agreement", re.compile(r"签署.{0,12}合同|簽署.{0,12}合約")),
    ("launch", re.compile(r"临床试验结果|臨床試驗結果")),
    ("production", re.compile(r"暂停生产|暫停生產|供应中断|供應中斷")),
)
_GUIDE = re.compile(
    r"\b(?:how to|what if|tips for|tutorial|life hacks?|was ware wenn|como evitar|come evitare|"
    r"nasil korun|cum sa|jak zapobiec|jak zabranit|hoe voorkom|cach phong|cara mencegah)\b"
)


def _fold(title: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", title.casefold()) if not unicodedata.combining(c)
    ).translate(str.maketrans({"ı": "i", "ł": "l", "đ": "d"}))


def additional_topic(title: str) -> str | None:
    """Return a review hint without establishing attribution, truth or urgency."""
    folded = _fold(title)
    if _GUIDE.search(folded):
        return None
    if OUTAGE.search(folded):
        return "operations"
    for topic, pattern in _UNSPACED:
        if pattern.search(title):
            return topic
    return next((topic for topic, pattern in _CUES if pattern.search(folded)), None)


def outage_notice(title: str) -> bool:
    text = _fold(title)
    return bool(OUTAGE.search(text) and not _STATUS_CHANGE.search(text))


_EXTRA = re.compile(
    r"\b(?:bankrupt\w*|chapter 11|defaulted|insolvency|delist\w*|ransomware|"
    r"resigns?|steps down|appoints?|ousted|clinical trial|fda|fraud|doj|ftc|"
    r"probes?|investigat\w+|sues?|sued|bans?|waivers?|tariffs?|licen[sc]es?|"
    r"fined|settles?|strikes? deal|spin[- ]?off|job cuts?|laying off|"
    r"cancels?|suspends?|recall\w*|halts?|guidance|margin warning|"
    r"capex|write[- ]?down|downgrad\w* debt|profit warnings?|raises? prices?)\b",
    re.I,
)
MEDIA = re.compile(
    r"\b(?:cancels?|launches|premieres)\b.{0,60}\b(?:shows?|seasons?|episodes?|series|drama|film)\b",
    re.I,
)
_READ_NOISE = re.compile(
    r"\b(?:horoscope|doodle|memes?|messages|stock forecast|best stocks?|stock to buy|"
    r"predictions?|for sale|unlocked|trailer|episodes?|seasons?|movies?|tv series|streaming now|"
    r"tipps|trucos|consejos|angebote|descuento|ofertas?|promocao|cours de bourse)\b",
    re.I,
)


def review_candidate(title: str, *, prominent: bool) -> bool:
    """Backstop for ambiguous developments. No topic or automatic selection is implied."""
    folded = _fold(title)
    if _GUIDE.search(folded) or _READ_NOISE.search(folded):
        return False
    if _EXTRA.search(title):
        return True
    # Count the claim without the station credit. Han and kana need no word spaces.
    text = title.partition(" | ")[0]
    return prominent and (
        len(text.split()) >= 5 or len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", text)) >= 8
    )
