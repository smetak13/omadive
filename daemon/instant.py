import re
import shlex
import unicodedata
from difflib import SequenceMatcher, get_close_matches

from daemon.desktop import app_name

WORKSPACE_LIMIT = 10
SIMILARITY = 0.8
MIN_CORRECTED_LENGTH = 4
PROMPT_LIMIT = 600
UNSPACED_LANGUAGES = {"ja", "ko", "zh"}
KINDS = ("move_window", "workspace", "close_window", "close", "open")
ANY_SHORT_WORKSPACE_REQUEST = r"(?:\w+ ){0,2}{ws} {n}"

GRAMMAR = {
    "en": {
        "polite": ["please", "can you", "could you", "would you", "will you", "hey omadive", "omadive", "hey", "okay", "ok", "now", "for me"],
        "articles": ["the"],
        "workspace_words": ["workspace", "desktop"],
        "numbers": ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
        "open": ["(?:open|launch|start|run) {app}"],
        "close": ["(?:close|quit|exit) {app}"],
        "close_window": ["close (?:this |the |current |active )?window", "close (?:it|this|that)"],
        "workspace": ["(?:go|switch|jump|move) to {ws} {n}", "(?:show |open )?{ws} {n}"],
        "move_window": ["(?:move|send|put) (?:this |the |current |active )?window to {ws} {n}", "(?:move|send|put) (?:it|this|that) to {ws} {n}"],
    },    "cs": {
        "polite": ["prosím", "můžeš", "mohl bys", "mohla bys", "hele", "omadive", "teď", "okej", "ok"],
        "workspace_words": ["plochu", "plocha", "ploše", "pracovní plochu", "pracovní plocha"],
        "numbers": ["jedna|jednu|jedničku", "dva|dvě|dvojku", "tři|trojku", "čtyři|čtyřku", "pět|pětku", "šest|šestku", "sedm|sedmičku", "osm|osmičku", "devět|devítku", "deset|desítku"],
        "open": ["(?:otevři|otevřete|otevřít|spusť|spusťte|spustit|zapni|zapnout|pusť) {app}"],
        "close": ["(?:zavři|zavřete|zavřít|ukonči|ukončete|ukončit|vypni|vypnout) {app}"],
        "close_window": ["(?:zavři|zavřete|zavřít|ukonči|ukončete|ukončit|vypni|vypnout) (?:tohle |toto |to |aktuální )?okno", "(?:zavři|zavřete|zavřít) (?:to|tohle)"],
        "workspace": ["(?:přepni|přepnout|přepnu|přejdi|přejít|jdi|běž|skoč)(?: se)? na {ws} {n}", "(?:ukaž )?{ws} {n}"],
        "move_window": ["(?:přesuň|přesunout|dej|hoď|pošli)(?: tohle| toto| to| aktuální)?(?: okno)? na {ws} {n}"],
    },
    "de": {
        "polite": ["bitte", "kannst du", "könntest du", "hey omadive", "omadive", "hey", "jetzt", "mal", "okay", "ok"],
        "articles": ["den", "die", "das"],
        "workspace_words": ["arbeitsbereich", "arbeitsfläche", "desktop"],
        "numbers": ["eins|ein", "zwei|zwo", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn"],
        "open": ["(?:öffne|starte) {app}", "mach {app} auf", "{app} (?:öffnen|starten)"],
        "close": ["(?:schließe|schließ|schliesse|beende) {app}", "mach {app} zu", "{app} (?:schließen|beenden)"],
        "close_window": ["(?:schließe|schließ|schliesse) (?:dieses |das |das aktuelle )?fenster", "mach (?:dieses |das )?fenster zu", "(?:das )?fenster schließen"],
        "workspace": ["(?:gehe|geh|wechsle|wechsel|spring) (?:zu|zum|auf|in) (?:den |dem )?{ws} {n}", "(?:zeige |zeig )?{ws} {n}"],
        "move_window": ["(?:verschiebe|verschieb|schiebe|schieb) (?:dieses |das )?fenster (?:auf|zu|zum|in|nach) (?:den |dem )?{ws} {n}", "(?:verschiebe|verschieb|schiebe|schieb) es (?:auf|zu|zum|in|nach) (?:den |dem )?{ws} {n}"],
    },
    "es": {
        "polite": ["por favor", "puedes", "podrías", "oye", "omadive", "ahora", "vale"],
        "articles": ["el", "la", "los", "las"],
        "workspace_words": ["escritorio", "espacio de trabajo", "área de trabajo"],
        "numbers": ["uno|un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"],
        "open": ["(?:abre|abra|abrir|inicia|lanza|ejecuta|arranca) {app}"],
        "close": ["(?:cierra|cierre|cerrar|sal de) {app}"],
        "close_window": ["(?:cierra|cierre) (?:esta |la )?ventana(?: actual)?", "ciérrala", "cierra esto"],
        "workspace": ["(?:ve|ir|cambia|pasa|salta) (?:al|a la|a) {ws} {n}", "(?:muestra |muéstrame )?(?:el )?{ws} {n}"],
        "move_window": ["(?:mueve|manda|envía|pasa) (?:esta |la )?ventana (?:al|a la|a) {ws} {n}", "muévela (?:al|a la|a) {ws} {n}"],
    },
    "fr": {
        "polite": ["s il te plaît", "s il vous plaît", "stp", "svp", "peux tu", "pourrais tu", "omadive", "maintenant", "ok"],
        "articles": ["le", "la", "les", "l"],
        "workspace_words": ["bureau", "espace de travail"],
        "numbers": ["un|une", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix"],
        "open": ["(?:ouvre|ouvrez|lance|lancez|démarre) {app}"],
        "close": ["(?:ferme|fermez|quitte|quittez) {app}"],
        "close_window": ["(?:ferme|fermez) (?:cette |la )?fenêtre(?: actuelle)?", "(?:ferme|fermez) (?:la|ça)"],
        "workspace": ["(?:va|allez|aller|passe|passez|bascule) (?:sur|au|à|vers) (?:le |l )?{ws} {n}", "(?:affiche |montre )?(?:le |l )?{ws} {n}"],
        "move_window": ["(?:déplace|déplacez|envoie|mets) (?:cette |la )?fenêtre (?:sur|au|vers|dans) (?:le |l )?{ws} {n}", "(?:déplace|déplacez) la (?:sur|au|vers|dans) (?:le |l )?{ws} {n}"],
    },
    "it": {
        "polite": ["per favore", "per piacere", "puoi", "potresti", "ehi", "omadive", "adesso", "ora", "okay", "ok"],
        "articles": ["il", "lo", "la", "l"],
        "workspace_words": ["desktop", "area di lavoro", "spazio di lavoro", "scrivania"],
        "numbers": ["uno|un|una", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove", "dieci"],
        "open": ["(?:apri|apra|avvia|lancia|esegui) {app}"],
        "close": ["(?:chiudi|chiuda|esci da|termina) {app}"],
        "close_window": ["(?:chiudi|chiuda) (?:questa |la )?finestra(?: corrente| attuale)?", "chiudila", "chiudi questo"],
        "workspace": ["(?:vai|passa|spostati|salta) (?:al|alla|sul|sulla|a|all) {ws} {n}", "(?:mostra |mostrami )?(?:il |la |l )?{ws} {n}"],
        "move_window": ["(?:sposta|manda|metti) (?:questa |la )?finestra (?:al|alla|sul|sulla|nel|nella|a|su|all) {ws} {n}", "spostala (?:al|alla|sul|sulla|nel|nella|a|su|all) {ws} {n}"],
    },
    "nl": {
        "polite": ["alsjeblieft", "alstublieft", "graag", "kun je", "kan je", "kunt u", "omadive", "hé", "hey", "nu", "oké", "ok"],
        "articles": ["de", "het", "een"],
        "workspace_words": ["werkruimte", "bureaublad", "desktop"],
        "numbers": ["een|één", "twee", "drie", "vier", "vijf", "zes", "zeven", "acht", "negen", "tien"],
        "open": ["(?:open|start) {app}", "{app} (?:openen|starten)"],
        "close": ["(?:sluit|beëindig) {app}(?: af)?", "{app} (?:sluiten|afsluiten)"],
        "close_window": ["sluit (?:dit |het |het huidige )?venster", "sluit (?:het|dit)"],
        "workspace": ["(?:ga|wissel|spring) naar {ws} {n}", "(?:toon |laat )?{ws} {n}(?: zien)?"],
        "move_window": ["(?:verplaats|zet|stuur) (?:dit |het )?venster naar {ws} {n}", "(?:verplaats|zet|stuur) (?:het|dit) naar {ws} {n}"],
    },
    "pl": {
        "polite": ["proszę", "czy możesz", "możesz", "hej", "omadive", "teraz", "okej", "ok"],
        "workspace_words": ["pulpit", "pulpitu", "obszar roboczy", "obszaru roboczego", "przestrzeń roboczą", "przestrzeni roboczej"],
        "numbers": ["jeden|jedynkę|jedynka", "dwa|dwójkę|dwójka", "trzy|trójkę|trójka", "cztery|czwórkę", "pięć|piątkę", "sześć|szóstkę", "siedem|siódemkę", "osiem|ósemkę", "dziewięć|dziewiątkę", "dziesięć|dziesiątkę"],
        "open": ["(?:otwórz|otwórzcie|uruchom|włącz|odpal) {app}"],
        "close": ["(?:zamknij|zamknijcie|wyłącz|zakończ) {app}"],
        "close_window": ["zamknij (?:to |te |bieżące |aktualne )?okno", "zamknij (?:to|je)"],
        "workspace": ["(?:przejdź|idź|przełącz się|przełącz|skocz) (?:na|do) {ws} {n}", "(?:pokaż )?{ws} {n}"],
        "move_window": ["(?:przenieś|przesuń|wyślij) (?:to |te |bieżące )?okno (?:na|do) {ws} {n}", "(?:przenieś|przesuń) (?:je|to) (?:na|do) {ws} {n}"],
    },
    "pt": {
        "polite": ["por favor", "você pode", "pode", "podes", "ei", "omadive", "agora", "ok"],
        "articles": ["o", "a", "os", "as"],
        "workspace_words": ["área de trabalho", "espaço de trabalho", "desktop"],
        "numbers": ["um|uma", "dois|duas", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez"],
        "open": ["(?:abre|abra|abrir|inicia|inicie|executa|execute) {app}"],
        "close": ["(?:fecha|feche|fechar|encerra|encerre) {app}"],
        "close_window": ["(?:fecha|feche) (?:esta |essa |a )?janela(?: atual)?", "(?:fecha|feche) (?:isso|isto)"],
        "workspace": ["(?:vai|vá|muda|mude|troca|troque|passa) (?:para|pra|pro) (?:a |o )?{ws} {n}", "(?:mostra |mostre )?(?:a |o )?{ws} {n}"],
        "move_window": ["(?:move|mova|manda|envia|passa) (?:esta |essa |a )?janela (?:para|pra|pro) (?:a |o )?{ws} {n}"],
    },
    "sv": {
        "polite": ["snälla", "tack", "kan du", "hej", "omadive", "nu", "okej", "ok"],
        "workspace_words": ["arbetsyta", "arbetsytan", "skrivbord", "skrivbordet"],
        "numbers": ["ett|en", "två", "tre", "fyra", "fem", "sex", "sju", "åtta", "nio", "tio"],
        "open": ["(?:öppna|starta|kör) {app}"],
        "close": ["(?:stäng|avsluta) {app}", "stäng av {app}"],
        "close_window": ["stäng (?:det här |detta )?fönstr(?:et)?", "stäng fönster", "stäng (?:det|detta)"],
        "workspace": ["(?:gå|byt|hoppa|växla) till {ws} {n}", "(?:visa )?{ws} {n}"],
        "move_window": ["(?:flytta|skicka) (?:det här |detta )?fönstret till {ws} {n}", "(?:flytta|skicka) (?:det|detta) till {ws} {n}"],
    },
    "tr": {
        "polite": ["lütfen", "omadive", "hey", "şimdi", "tamam"],
        "workspace_words": ["çalışma alanı", "masaüstü"],
        "numbers": ["bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz", "on"],
        "open": ["{app}(?: [yn]?[ıiuü])? (?:aç|açar mısın|açın|başlat|başlatır mısın|çalıştır)"],
        "close": ["{app}(?: [yn]?[ıiuü])? (?:kapat|kapatır mısın|kapatın)"],
        "close_window": ["(?:bu )?pencere(?:yi)? kapat(?:ır mısın|ın)?"],
        "workspace": [r"{ws} {n}(?:\s*[yn]?[ea])?(?: (?:geç|git|geçer misin|gider misin))?"],
        "move_window": [r"(?:bu )?pencere(?:yi)? {ws} {n}(?:\s*[yn]?[ea])? (?:taşı|gönder|at)"],
    },
    "uk": {
        "polite": ["будь ласка", "можеш", "omadive", "зараз", "окей", "ок"],
        "workspace_words": ["робочий стіл", "робочого столу", "робочому столу", "робочий простір", "робочого простору"],
        "numbers": ["один|одну", "два|дві", "три", "чотири", "п ять|пять|пʼять", "шість", "сім", "вісім", "дев ять|девять|девʼять", "десять"],
        "open": ["(?:відкрий|відкрийте|запусти|запустіть|увімкни) {app}"],
        "close": ["(?:закрий|закрийте|вимкни|заверши) {app}"],
        "close_window": ["закрий (?:це |поточне )?вікно", "закрий (?:це|його)"],
        "workspace": ["(?:перейди|перейдіть|переключись|перемкнись|іди) (?:на|до) {ws} {n}", "(?:покажи )?{ws} {n}"],
        "move_window": ["(?:перемісти|перенеси|пересунь) (?:це |поточне )?вікно (?:на|до) {ws} {n}", "(?:перемісти|перенеси|пересунь) його (?:на|до) {ws} {n}"],
    },
    "ru": {
        "polite": ["пожалуйста", "можешь", "эй", "omadive", "сейчас", "окей", "ок"],
        "workspace_words": ["рабочий стол", "рабочего стола", "рабочему столу", "рабочее пространство", "рабочего пространства", "рабочему пространству"],
        "numbers": ["один|одну", "два|две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять"],
        "open": ["(?:открой|откройте|запусти|запустите|включи) {app}"],
        "close": ["(?:закрой|закройте|выключи|заверши) {app}"],
        "close_window": ["закрой (?:это |текущее )?окно", "закрой (?:это|его)"],
        "workspace": ["(?:перейди|перейдите|переключись|переключитесь|иди) (?:на|к) {ws} {n}", "(?:покажи )?{ws} {n}"],
        "move_window": ["(?:перемести|перенеси|передвинь) (?:это |текущее )?окно (?:на|в) {ws} {n}", "(?:перемести|перенеси|передвинь) его (?:на|в) {ws} {n}"],
    },
    "ja": {
        "polite": ["ください", "下さい", "お願いします", "お願い", "omadive"],
        "workspace_words": ["ワークスペース", "デスクトップ", "作業スペース"],
        "numbers": ["一|いち", "二", "三|さん", "四|よん", "五", "六|ろく", "七|なな", "八|はち", "九|きゅう", "十|じゅう"],
        "open": ["{app}(?:を)?(?:開いて|開く|開け|起動して|起動|立ち上げて|つけて)"],
        "close": ["{app}(?:を)?(?:閉じて|閉じる|終了して|終了|消して)"],
        "close_window": ["(?:この|今の)?ウィンドウ(?:を)?(?:閉じて|閉じる)"],
        "workspace": ["{ws}{n}(?:に|へ)?(?:移動して|移動|切り替えて|行って)?"],
        "move_window": ["(?:この|今の)?ウィンドウ(?:を)?{ws}{n}(?:に|へ)(?:移動して|移して|動かして|送って)"],
    },
    "ko": {
        "polite": ["제발", "omadive"],
        "workspace_words": ["워크스페이스", "작업 공간", "작업공간", "데스크톱", "바탕화면"],
        "numbers": ["일|하나", "이|둘", "삼|셋", "사|넷", "오|다섯", "육|여섯", "칠|일곱", "팔|여덟", "구|아홉", "십|열"],
        "open": ["{app}(?:을|를)?(?: 좀)? (?:열어|실행해|켜)(?: (?:줘|주세요|줄래))?"],
        "close": ["{app}(?:을|를)?(?: 좀)? (?:닫아|꺼|종료해)(?: (?:줘|주세요|줄래))?"],
        "close_window": ["(?:이 |현재 )?창(?:을)?(?: 좀)? (?:닫아|꺼)(?: (?:줘|주세요|줄래))?"],
        "workspace": ["{ws} {n}(?:번)?(?:으로|로)?(?: (?:가|이동해|전환해|이동|전환))?(?: (?:줘|주세요))?"],
        "move_window": ["(?:이 |현재 )?창(?:을)? {ws} {n}(?:번)?(?:으로|로) (?:옮겨|이동해|보내)(?: (?:줘|주세요))?"],
    },
    "zh": {
        "polite": ["请", "請", "帮我", "幫我", "麻烦", "麻煩", "吧", "一下", "谢谢", "謝謝", "omadive"],
        "workspace_words": ["工作区", "工作區", "桌面"],
        "numbers": ["一", "二|两|兩", "三", "四", "五", "六", "七", "八", "九", "十"],
        "open": ["(?:打开|打開|启动|啟動|开启|開啟|运行|運行){app}"],
        "close": ["(?:关闭|關閉|关掉|關掉|退出){app}"],
        "close_window": ["(?:关闭|關閉|关掉|關掉)(?:这个|這個|当前|當前)?窗口"],
        "workspace": ["(?:切换到|切換到|转到|轉到|跳到|打开|打開|去|到)?{ws}{n}(?:号|號)?"],
        "move_window": ["(?:把|将|將)?(?:这个|這個|当前|當前)?窗口(?:移到|移动到|移動到|放到|发送到|發送到){ws}{n}(?:号|號)?"],
    },
}

HINTS = {
    "en": "open, close, quit, window, workspace, desktop, go to workspace, move window",
    "cs": "otevři, zavři, okno, plocha, plochu, přepni na plochu, přesuň okno na plochu",
    "de": "öffne, schließe, Fenster, Arbeitsbereich, wechsle zu, verschiebe das Fenster",
    "es": "abre, cierra, ventana, escritorio, ve al escritorio, mueve la ventana",
    "fr": "ouvre, ferme, fenêtre, bureau, va sur le bureau, déplace la fenêtre",
    "it": "apri, chiudi, finestra, desktop, vai al desktop, sposta la finestra",
    "nl": "open, sluit, venster, werkruimte, ga naar werkruimte, verplaats het venster",
    "pl": "otwórz, zamknij, okno, pulpit, przejdź na pulpit, przenieś okno",
    "pt": "abre, fecha, janela, área de trabalho, vai para a área de trabalho, move a janela",
    "sv": "öppna, stäng, fönstret, arbetsyta, gå till arbetsyta, flytta fönstret",
    "tr": "aç, kapat, pencere, çalışma alanı, geç, taşı",
    "uk": "відкрий, закрий, вікно, робочий стіл, перейди на робочий стіл, перемісти вікно",
    "ru": "открой, закрой, окно, рабочий стол, перейди на рабочий стол, перемести окно",
    "ja": "開いて、閉じて、ウィンドウ、ワークスペース、移動して",
    "ko": "열어줘, 닫아줘, 창, 워크스페이스, 이동해줘",
    "zh": "打开，关闭，窗口，工作区，切换到工作区",
}


def whisper_prompt(language, app_names):
    prompt = HINTS[language]
    for name in sorted(app_names, key=lambda name: len(name.split())):
        if len(prompt) + len(name) + 3 > PROMPT_LIMIT:
            break
        prompt += f", {name}"
    return prompt + "."


def folded(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def normalized(text):
    return " ".join(re.sub(r"[^\w\s]", " ", folded(text)).split())


def _alternatives(words):
    return "|".join(sorted((normalized(word) for word in words), key=len, reverse=True))


def _number_pattern(numbers):
    return r"(?P<n>\d+|" + _alternatives(word for entry in numbers for word in entry.split("|")) + ")"


def _number_value(spoken, numbers):
    if spoken.isdigit():
        return int(spoken)
    return next(index for index, entry in enumerate(numbers, start=1) if spoken in (normalized(word) for word in entry.split("|")))


def _compile(language):
    grammar = GRAMMAR[language]
    space = r"\s*" if language in UNSPACED_LANGUAGES else r"\s+"
    polite = _alternatives(grammar["polite"])
    articles = _alternatives(grammar.get("articles", []))
    pieces = {
        "{app}": (rf"(?:(?:{articles}) )?" if articles else "") + r"(?P<app>.+?)",
        "{ws}": f"(?:{_alternatives(grammar['workspace_words'] + ['workspace'])})",
        "{n}": _number_pattern(grammar["numbers"]),
    }
    compiled = []
    for kind in KINDS:
        templates = grammar[kind]
        if kind == "workspace" and language not in UNSPACED_LANGUAGES:
            templates = templates + [ANY_SHORT_WORKSPACE_REQUEST]
        for template in templates:
            pattern = folded(template)
            for placeholder, piece in pieces.items():
                pattern = pattern.replace(placeholder, piece)
            pattern = pattern.replace(" ", space)
            wrapped = rf"(?:(?:{polite})\s*)*{pattern}(?:\s*(?:{polite}))*"
            compiled.append((kind, re.compile(wrapped)))
    filler = None if language in UNSPACED_LANGUAGES else re.compile(rf"\b(?:{polite})\b")
    return filler, compiled


PATTERNS = {language: _compile(language) for language in GRAMMAR}


def _vocabulary(language):
    grammar = GRAMMAR[language]
    phrases = [template for kind in KINDS for template in grammar[kind]]
    phrases += grammar["polite"] + grammar.get("articles", []) + grammar["workspace_words"] + ["|".join(grammar["numbers"])]
    words = {word for phrase in phrases for word in re.findall(r"\w+", folded(phrase))}
    return sorted(word for word in words - {"app", "ws"} if len(word) >= 3 and not word.isdigit())


VOCABULARY = {language: _vocabulary(language) for language in GRAMMAR if language not in UNSPACED_LANGUAGES}


def _corrected(words, vocabulary):
    def correct(word):
        if len(word) < MIN_CORRECTED_LENGTH or word in vocabulary:
            return word
        return next(iter(get_close_matches(word, vocabulary, 1, SIMILARITY)), word)
    return " ".join(correct(word) for word in words.split())


def parse(text, language):
    words = normalized(text)
    for candidate in dict.fromkeys([language, "en"]):
        filler, patterns = PATTERNS[candidate]
        spoken = words
        if candidate in VOCABULARY:
            spoken = " ".join(filler.sub(" ", _corrected(words, VOCABULARY[candidate])).split())
        for kind, pattern in patterns:
            match = pattern.fullmatch(spoken)
            if not match:
                continue
            if kind in ("open", "close"):
                return kind, match.group("app")
            if kind == "close_window":
                return kind, None
            number = _number_value(match.group("n"), GRAMMAR[candidate]["numbers"])
            return (kind, number) if 1 <= number <= WORKSPACE_LIMIT else None
    return None


def _compact(name):
    return normalized(name).replace(" ", "")


def _closest(spoken, names):
    target = _compact(spoken)
    exact = [name for name in names if _compact(name) == target]
    if exact:
        return exact[0]
    close = [name for name in names if SequenceMatcher(None, target, _compact(name)).ratio() >= SIMILARITY]
    return close[0] if len(close) == 1 else None


def _focused_address(desktop):
    return next((window["address"] for window in desktop.list_windows()["windows"] if window["focused"]), None)


def run(command, desktop, apps):
    kind, value = command
    if kind == "open":
        name = _closest(value, apps)
        if name is None:
            return False
        desktop.launch(f"gtk-launch {shlex.quote(apps[name])}")
    elif kind == "close":
        windows_by_name = {}
        for window in desktop.list_windows()["windows"]:
            for name in {_compact(app_name(window["class"])), _compact(window["class"])}:
                windows_by_name.setdefault(name, []).append(window["address"])
        name = _closest(value, windows_by_name)
        if name is None:
            return False
        for address in windows_by_name[name]:
            desktop.close_window(address)
    elif kind == "workspace":
        desktop.show_workspace(value)
    else:
        address = _focused_address(desktop)
        if address is None:
            return False
        if kind == "close_window":
            desktop.close_window(address)
        else:
            desktop.move_window(address, value)
    return True
