"""German catalog fragment: TUI process list, columns, process details, help."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # column titles: never longer than the column (ui/tables.py)
    "USER": "NUTZER",
    "CPU#": "KERN",
    "TYPE": "ART",
    "READ": "LIEST",
    "WRITE": "SCHR.",
    "TIME": "ZEIT",
    "COMMAND": "BEFEHL",

    # long names of the columns: sort menu, column menu, title of the list
    "PID of the parent": "PID des Elternprozesses",
    "Start time": "Startzeit",
    "Priority": "Priorität",
    "Number of threads": "Zahl der Threads",
    "Virtual memory": "virtueller Speicher",
    "Shared memory": "geteilter Speicher",
    "State": "Zustand",
    "Last used CPU": "zuletzt benutzte CPU",
    "GPU use: C compute, G graphics": "GPU-Nutzung: C rechnen, G Grafik",
    "Watts (estimated)": "Watt (geschätzt)",
    "Disk read": "Laufwerk lesen",
    "Disk write": "Laufwerk schreiben",
    "CPU time": "Rechenzeit",

    # the list and its menus
    "Sort: {column}": "nach {column}",
    "Sort: {column}, reversed": "nach {column} umgekehrt",
    "only {user}": "nur {user}",
    "{n} marked": "{n} markiert",
    "with threads": "mit Threads",
    "no matches": "keine Treffer",
    "Sort by": "Sortieren nach",
    "automatic, by the width of the window": "automatisch, je nach Fensterbreite",
    "Processes of": "Prozesse von",
    "all users": "alle",
    "Run only on these CPUs": "Auf diese CPUs festlegen",
    "Please enter CPUs like this: 0-7 or 0,2,16-19": "CPUs bitte so angeben: 0-7 oder 0,2,16-19",
    "This machine has no CPU {list}, only {all}": "Dieser Rechner hat keine CPU {list}, nur {all}",
    "The graphics card does not tell which processes use it.":
        "Die Grafikkarte verrät nicht, welche Prozesse sie benutzen.",
    "Signal to {process}": "Signal an {process}",
    "Signal to {n} marked processes": "Signal an {n} markierte Prozesse",

    # signals
    "ask to end": "normal beenden",
    "kill at once, unsaved data is lost": "sofort abwürgen, ungesicherte Daten gehen verloren",
    "like {key}": "wie {key}",
    "terminal closed; services often reload": "Terminal zu, Dienste laden oft neu",
    "pause": "anhalten",
    "continue": "weiterlaufen lassen",

    # what became of it
    "{pid} is no longer running": "{pid} läuft nicht mehr",
    "no permission for {pid} ({user})": "keine Rechte für {pid} ({user})",
    "no permission for {pid} ({user}), start this instead: sudo {command}":
        "keine Rechte für {pid} ({user}), dafür so starten: sudo {command}",
    "{signal} sent": "{signal} gesendet",
    "now runs on CPU {list}": "läuft jetzt auf CPU {list}",

    # details of a process
    "Hidden": "Verdeckt",
    "passwords and keys are shown as {stars}": "Passwörter und Schlüssel stehen hier als {stars}",
    "To see them, set \"mask_secrets\" to false in this file:":
        "Zum Anzeigen \"mask_secrets\" auf false setzen, in der Datei:",
    "Program": "Programm",
    "Folder": "Ordner",
    "Process ID": "Nummer",
    "Started": "Gestartet",
    "Switches": "Wechsel",
    "{pid}, started by {parent}": "{pid}, gestartet von {parent}",
    "{pid}, started by the kernel": "{pid}, gestartet vom Kernel",
    "thread {tid} of process {pid}": "Thread {tid} von Prozess {pid}",
    "running": "läuft",
    "sleeping": "schläft",
    "waiting for a drive or device": "wartet auf Laufwerk oder Gerät",
    "stopped": "angehalten",
    "stopped by a debugger": "vom Debugger angehalten",
    "ended, not yet collected by its parent": "beendet, vom Elternprozess noch nicht abgeholt",
    "idle": "untätig",
    "ended": "beendet",
    "no permission": "keine Rechte",
    "no permission. To see everything: sudo {command}": "keine Rechte. Alles zeigt: sudo {command}",
    "may run on CPU {list}": "darf laufen auf CPU {list}",
    "{size} of it shared": "davon geteilt {size}",
    "highest {size}": "höchster Stand {size}",
    "swapped out {size}": "ausgelagert {size}",
    "reserved {size}": "reserviert {size}",
    "compute": "Rechnen",
    "graphics": "Grafik",
    "about {watt} W for CPU and GPU, estimated from the load":
        "etwa {watt} W für CPU und GPU, geschätzt nach Auslastung",
    "{read} read, {written} written": "{read} gelesen, {written} geschrieben",
    "{a} voluntary, {b} forced": "{a} freiwillig, {b} erzwungen",
    "Open files": "Offene Dateien",
    "Open files ({n})": "Offene Dateien ({n})",
    "Environment variables": "Umgebungsvariablen",

    # help: views
    "Views": "Ansichten",
    "open a box in full, with more values and curves. Or click the box":
        "einen Kasten groß öffnen, mit mehr Angaben und Kurven. Oder den Kasten anklicken",
    "next page, with Shift the previous one. Esc or 0 back to the overview":
        "nächste Seite, mit Umschalt die vorige. Esc oder 0 zurück zur Übersicht",
    "time span of the curves: one column stands for {spans}": "Zeitraum der Kurven: Eine Spalte steht für {spans}",
    "{list} or {last}": "{list} oder {last}",
    "like 1: every core. There {space} loads the core selected with ↑ ↓, or stops it":
        "wie 1: Kerne einzeln. Dort schaltet {space} die Last auf dem mit ↑ ↓ gewählten Kern an und aus",
    "like 5: coolers, pumps, fans and temperatures": "wie 5: Kühler, Pumpen, Lüfter und Temperaturen",
    "on the GPU page: select the graphics card": "auf der Seite GPU: Grafikkarte wählen",
    "scroll long pages like this one": "lange Seiten wie diese blättern",
    "details of the selected process: files, folder, environment. X ends it there too":
        "Einzelheiten zum gewählten Prozess: Dateien, Ordner, Umgebung. Auch dort beendet X ihn",
    "in the overview: clear selection, filter and marks":
        "in der Übersicht: Auswahl, Filter und Markierungen aufheben",
    "this help, and back": "diese Hilfe, und zurück",
    "quit": "Ende",

    # help: processes
    "select; the selection then follows the process. {home} back to the top":
        "auswählen, die Auswahl folgt dann dem Prozess. {home} zurück nach oben",
    "move long commands sideways; in the tree: collapse and expand":
        "lange Befehle verschieben; im Baum: zuklappen und aufklappen",
    "filter: only processes with this text or this PID": "Filter: nur Prozesse mit diesem Text oder dieser PID",
    "search: jump to a match, the list stays complete. N next match":
        "Suche: zum Treffer springen, Liste bleibt vollständig. N nächster Treffer",
    "choose the order. Directly: {keys}": "Sortierung wählen. Direkt: {keys}",
    "reverse the order": "Sortierung umkehren",
    "choose the columns": "Spalten auswählen",
    "tree: who started whom": "Baum: wer hat wen gestartet",
    "show every thread  /  show kernel processes": "Threads einzeln zeigen  /  Kernel-Prozesse zeigen",
    "show the folders of the programs": "Ordner der Programme zeigen",
    "only the processes of one user": "nur Prozesse eines Nutzers",
    "mark; X, nice and A then apply to all marked ones":
        "markieren; X, Nice und A gelten dann für alle markierten",
    "end the process or send another signal": "Prozess beenden oder ein anderes Signal senden",
    "higher / lower priority (nice)": "mehr / weniger Vorrang (Nice)",
    "Higher usually needs sudo": "Mehr Vorrang geht meist nur mit sudo",
    "run only on certain CPUs, for example 0-3": "auf bestimmte CPUs festlegen, z. B. 0-3",
    "processes of other users can only be changed with: sudo {command}":
        "Prozesse anderer Nutzer lassen sich nur so ändern: sudo {command}",
    "Mouse": "Maus",
    "everything can be clicked, column titles and the bottom line too. Double click: details":
        "alles anklickbar, auch Spaltentitel und die Zeile unten. Doppelklick: Einzelheiten",
    "The wheel scrolls. To select text as usual, hold down Shift":
        "Rad blättert. Text markieren wie gewohnt: Umschalt gedrückt halten",

    "like 5: temperatures": "wie 5: Temperaturen",

    # help: cooling page
    "Cooling page": "Seite Kühlung",
    "select a fan, a pump or a display": "Lüfter, Pumpe oder Display wählen",
    "change it: auto, quiet, normal, cool or a fixed percentage. The first time it asks what is connected":
        "ändern: auto, leise, normal, kühl oder feste Prozent. Beim ersten Mal wird gefragt, was angeschlossen ist",
    "back to automatic: the BIOS or the device decides again": "zurück auf Automatik: BIOS oder Gerät regeln wieder",
    "change the selected line": "die gewählte Zeile ändern",
    "leave it to the device again": "wieder dem Gerät überlassen",
    "source: the temperature that the fan follows": "Quelle: die Temperatur, nach der sich der Lüfter richtet",
    "say whether a pump or a fan is connected": "angeben, ob eine Pumpe oder ein Lüfter angeschlossen ist",
    "identify: full speed for a few seconds, to see which fan reacts":
        "erkennen: ein paar Sekunden volle Drehzahl, um zu sehen, welcher Lüfter reagiert",
    "give it a name": "einen Namen geben",
    "show unused connectors, or hide them": "unbenutzte Anschlüsse zeigen oder ausblenden",
    "On this machine cpuinfo only reads the speeds; the page says why":
        "Auf diesem Rechner liest cpuinfo die Drehzahlen nur; die Seite sagt, warum",

    # help: load and values
    "Load and values": "Last und Werte",
    "full load on all cores on/off. Ends when it gets too hot, and when the window hangs":
        "Volllast auf allen Kernen an/aus. Endet bei zu hoher Temperatur, und wenn das Fenster hängt",
    "full load on all cores on/off. Ends after a set time, because this CPU has no temperature sensor":
        "Volllast auf allen Kernen an/aus. Endet nach fester Zeit, weil diese CPU keinen Temperatursensor hat",
    "load on one more / one less core": "Last auf einem Kern mehr / weniger",
    "reset highest values and consumption": "Höchstwerte und Verbrauch zurücksetzen",
    "reset highest values": "Höchstwerte zurücksetzen",

    # help: what the screen shows
    "What the screen shows": "Anzeige",
    "Colors": "Farben",
    "blue CPU": "blau CPU",
    "green graphics card": "grün Grafikkarte",
    "violet LLM": "violett LLM",
    "turquoise cooling": "türkis Kühlung",
    "pink memory": "rosa Speicher",
    "On a light background: --theme light": "Auf hellem Hintergrund: --theme light",
    "Yellow, red": "Gelb, Rot",
    "something is wrong here: too hot or almost full": "hier stimmt etwas nicht: zu heiß oder fast voll",
    "Curves": "Kurven",
    "the right end is now. They are kept until the computer restarts":
        "ganz rechts ist jetzt. Sie bleiben bis zum nächsten Neustart des Rechners erhalten",
    "Gray base line: cpuinfo was not running. Temperatures: highest value, others: average":
        "Graue Grundlinie: Da lief cpuinfo nicht. Temperaturen: höchster Wert, sonst Durchschnitt",
    "CPU bar": "CPU-Balken",
    "programs, lighter with low priority (nice), darker the kernel":
        "Programme, heller mit wenig Vorrang (Nice), dunkler der Kernel",
    "RAM bar": "RAM-Balken",
    "light: in use, dark: cache, files kept in RAM that make room at once when needed":
        "hell belegt, dunkel Cache: Dateien im RAM, wird bei Bedarf sofort frei",
    "100 % is one fully used thread, several threads add up to more":
        "100 % ist ein voll ausgelasteter Thread, mehrere Threads ergeben mehr",
    "estimated: power of the CPU by CPU time, power of the GPU by its load":
        "geschätzt: Strom der CPU nach Rechenzeit, Strom der GPU nach Auslastung",
    "only what is measured. Power supply, motherboard, RAM and monitor do not measure themselves":
        "nur was gemessen wird. Netzteil, Mainboard, RAM und Monitor messen sich nicht selbst",
    "data to the graphics card (↓) and back from it (↑)":
        "Daten zur Grafikkarte hin (↓) und von ihr zurück (↑)",
    "appears as soon as llama-server runs. Slot bar: how full its context is":
        "erscheint, sobald llama-server läuft. Slot-Balken: wie voll sein Kontext ist",
    "J/token": "J/Token",
    "energy for one written token (joule = watt second), {what}":
        "Energie für ein geschriebenes Token (Joule = Wattsekunden), {what}",
    "part of the input that was still in the slot and did not have to be read again":
        "Teil der Eingabe, der noch im Slot stand und nicht neu gelesen werden musste",
    "share of the tokens guessed in advance that were right":
        "so viele der im Voraus geratenen Token waren richtig",
    "how long processes recently had to wait for CPU, RAM or drive":
        "so lange mussten Prozesse zuletzt auf CPU, RAM oder Laufwerk warten",
    "appears at the top when there is a problem: heat, a stopped pump, memory or drive full":
        "erscheint oben bei Problemen: Hitze, Pumpe steht, Speicher oder Laufwerk voll",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
    ("{cpu} %, CPU time {time}, {n} thread", "{cpu} %, CPU time {time}, {n} threads"):
        ("{cpu} %, Rechenzeit {time}, {n} Thread", "{cpu} %, Rechenzeit {time}, {n} Threads"),
}

# msgids that read the same in both languages
GLEICH = frozenset((
    "PPID", "START", "PRI", "NI", "THR", "VIRT", "SHR", "S", "CPU%", "RAM%", "GPU%", "WATT", "Nice",
    "Filter: {filter}", "RAM in %",
))
