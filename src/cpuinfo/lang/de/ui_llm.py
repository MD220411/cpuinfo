"""German catalog fragment: llama.cpp servers and the TUI LLM page."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # state of a server (llm.py)
    "starting": "startet",
    "not reachable": "nicht erreichbar",
    "loading the model": "lädt das Modell",
    "protected by an API key": "mit Passwort geschützt",
    "slot data is switched off (--no-slots)": "Auskunft über Slots ist abgeschaltet (--no-slots)",
    "gives no information": "gibt keine Auskunft",
    "No llama-server is running at the moment. As soon as one starts, it appears here.":
        "Zurzeit läuft kein llama-server. Sobald einer startet, erscheint er hier.",

    # slots
    "context {used} / {size}": "Kontext {used} / {size}",
    "{n} J/token": "{n} J/Token",
    "{n} tokens/s": "{n} Token/s",
    "{n} tokens": "{n} Token",
    "tokens": "Token",
    "free": "frei",
    "free, last answer {n} tokens/s": "frei, zuletzt {n} Token/s",
    "writes": "schreibt",
    "writes {n}/s": "schreibt {n}/s",
    "reads {n} %": "liest {n} %",
    "prompt {n}": "Eingabe {n}",
    "{n} % from the cache": "{n} % aus dem Cache",
    "{time} left to read": "noch {time} lesen",
    "working for {time}": "seit {time}",
    "room for {n} more": "Platz für weitere {n}",

    # the server
    "Model": "Modell",
    "Context per slot": "Kontext je Slot",
    "Running for": "läuft seit",

    # curves, sums
    "Writing": "Schreiben",
    "Reading": "Lesen",
    "Total": "Summe",
    "Prompts": "Eingabe",
    "From the cache": "aus dem Cache",
    "Tokens read": "gelesen",
    "Tokens written": "geschrieben",
    "Total time": "Dauer gesamt",
    "of that reading": "davon lesen",
    "Per request": "je Anfrage",
    "MTP hits": "MTP-Treffer",

    # list of requests; the titles are at most as long as their columns
    "Requests": "Anfragen",
    "none yet": "noch keine",
    "{n} since {time}": "{n} seit {time}",
    "{n} observed since {time}": "{n} seit {time} beobachtet",
    "DONE": "FERTIG",
    "PROMPT": "EINGABE",
    "NEW": "GELESEN",
    "RATE": "TEMPO",
    "ANSWER": "ANTWORT",
    "TOOK": "DAUER",
    "reading": "lesen",
    "writing": "schreiben",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("{n} server", "{n} servers"): ("{n} Server", "{n} Server"),
    ("{n} request since {time}", "{n} requests since {time}"):
        ("{n} Anfrage seit {time}", "{n} Anfragen seit {time}"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
))
