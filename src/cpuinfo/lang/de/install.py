"""German catalog fragment: installer, setup, dependencies, doctor, self-update, CLI messages."""

from __future__ import annotations

# msgid (the English source text) -> German text. Shared terms live in core.py and are not repeated here.
TEXTE = {
    # shared by several commands (install/gemein.py)
    "Run this as your normal user, without sudo; you will be asked for the password when it is needed.":
        "Bitte als normaler Nutzer starten, ohne sudo. Nach dem Passwort wird gefragt, wenn es gebraucht wird.",
    "Cancelled.": "Abgebrochen.",
    "Cancelled. Nothing was changed.": "Abgebrochen. Es wurde nichts geändert.",
    "There is no space left on the disk. Free some space and try again.":
        "Auf dem Datenträger ist kein Platz mehr. Bitte Platz schaffen und noch einmal versuchen.",
    "No write access to {file}. Check who owns it (ls -ld) and try again.":
        "Keine Schreibrechte für {file}. Bitte prüfen, wem das gehört (ls -ld), und noch einmal versuchen.",
    "Stopped by an error: {error}": "Durch einen Fehler beendet: {error}",
    "You are inside a container. Hardware access has to be set up on the host: leave the container, or run: "
    "distrobox-host-exec {command} --setup":
        "Das hier ist ein Container. Der Zugriff auf die Hardware muss auf dem Hauptsystem eingerichtet werden: den "
        "Container verlassen oder dies ausführen: distrobox-host-exec {command} --setup",
    "Note: {hint}": "Hinweis: {hint}",
    "Continue?": "Fortfahren?",
    "Run this script as root?": "Dieses Skript als root ausführen?",
    "Run this as root: {line}": "Als root ausführen: {line}",

    # install/installer.py
    "This file is damaged: {file}. Download it again.":
        "Diese Datei ist beschädigt: {file}. Bitte noch einmal herunterladen.",
    "This is not a cpuinfo release: the version number is missing.":
        "Das ist keine Version von cpuinfo: Die Versionsnummer fehlt.",
    "Note: this Python belongs to a virtual environment. cpuinfo will run with {python}; if that is ever removed, "
    "the python3 of the system is used.":
        "Hinweis: Dieses Python gehört zu einer virtuellen Umgebung. cpuinfo läuft mit {python}; wird das einmal "
        "entfernt, wird das python3 des Systems benutzt.",
    "System Monitor": "Systemmonitor",
    "CPU, GPU, fan and AIO monitor for the terminal": "Anzeige von CPU, GPU, Lüftern und Wasserkühlung im Terminal",
    "{file} belongs to another program (for example the Python package py-cpuinfo) and is not touched.":
        "{file} gehört zu einem anderen Programm (zum Beispiel dem Python-Paket py-cpuinfo) und wird nicht "
        "angetastet.",
    "{file} belongs to another program and is not touched.":
        "{file} gehört zu einem anderen Programm und wird nicht angetastet.",
    "{file} is in the way as well. Rename or remove it and try again.":
        "Auch {file} ist im Weg. Bitte umbenennen oder entfernen und noch einmal versuchen.",
    "Install the command as {name} instead?": "Den Befehl stattdessen als {name} installieren?",
    "Another installation of cpuinfo is running. Wait until it has finished.":
        "Gerade läuft schon eine Installation von cpuinfo. Bitte warten, bis sie fertig ist.",
    "The directory {dir} is not in your PATH. Add a line to {file}, so that new terminals find the command?":
        "Der Ordner {dir} steht nicht im PATH. Eine Zeile in {file} eintragen, damit neue Terminals den Befehl "
        "finden?",
    "Add this line to the start-up file of your shell, so that new terminals find the command:":
        "Diese Zeile in die Startdatei der Shell eintragen, damit neue Terminals den Befehl finden:",
    "fish remembers the directory. To make it forget, run in fish: {line}":
        "fish merkt sich den Ordner. Damit fish ihn vergisst, dort ausführen: {line}",
    "Installing for the root account.": "Installation für das root-Konto.",
    "Installing {version}": "{version} wird installiert",
    "Already installed: {version}. This file is not newer; reinstalling the same version.":
        "Schon installiert: {version}. Diese Datei ist nicht neuer; dieselbe Version wird noch einmal installiert.",
    "Version {old} is installed, this file is the older version {new}. Use --force to install it anyway.":
        "Installiert ist Version {old}, diese Datei ist die ältere Version {new}. Mit --force wird sie trotzdem "
        "installiert.",
    "Upgrading {old} → {new}": "Aktualisierung {old} → {new}",
    "This would be done (nothing is changed now):": "Das würde getan (jetzt wird nichts geändert):",
    "write {file}": "{file} schreiben",
    "move the old script {file} to {dir}": "das alte Skript {file} nach {dir} verschieben",
    "add to {file}: {line}": "in {file} eintragen: {line}",
    "The settings file was damaged and has been set aside as {file}.":
        "Die Einstellungsdatei war beschädigt und wurde als {file} beiseitegelegt.",
    "Start the service later with: {command} --service-ctl start":
        "Den Dienst später starten mit: {command} --service-ctl start",
    "cpuinfo {version} is installed: {file}": "cpuinfo {version} ist installiert: {file}",
    "The Python module curses is missing, the live view needs it. Install it as root with: {line}":
        "Das Python-Modul curses fehlt, die Live-Ansicht braucht es. Als root installieren mit: {line}",
    "The Python module curses is missing, the live view needs it. Install the curses package for Python of your "
    "distribution.":
        "Das Python-Modul curses fehlt, die Live-Ansicht braucht es. Bitte das curses-Paket für Python aus der "
        "Distribution installieren.",
    "Optional: {command} --setup unlocks on this machine:":
        "Auf Wunsch schaltet {command} --setup auf diesem PC frei:",
    "Get later versions with: {command} --update": "Spätere Versionen holen mit: {command} --update",
    "Previous version kept; undo with: {command} --rollback":
        "Die vorige Version ist noch da; zurück geht es mit: {command} --rollback",
    "The downloaded file is no longer needed. Delete {file}?":
        "Die heruntergeladene Datei wird nicht mehr gebraucht. {file} löschen?",
    "Open a new terminal, or run it now with: {launcher}":
        "Ein neues Terminal öffnen oder jetzt gleich starten mit: {launcher}",
    "Install inside this container anyway?": "Trotzdem in diesem Container installieren?",
    "The old script was moved to {file}.": "Das alte Skript liegt jetzt hier: {file}",
    "Typing {name} starts another program: {other}. Start this one with its full path: {launcher}":
        "Der Befehl {name} startet ein anderes Programm: {other}. Dieses hier startet mit dem vollen Pfad: "
        "{launcher}",
    "These fans could not be returned to automatic control: {list}. Restart the computer, that resets them, and try "
    "again (--force ignores this).":
        "Diese Lüfter ließen sich nicht auf Automatik zurückstellen: {list}. Bitte den PC neu starten, das stellt "
        "sie zurück, und noch einmal versuchen (--force übergeht das).",
    "The service of the old version did not start: {detail}":
        "Der Dienst der alten Version ist nicht gestartet: {detail}",
    "There is no earlier version to go back to.": "Es gibt keine frühere Version, zu der es zurückgehen könnte.",
    "the old script": "das alte Skript",
    "Going back: {old} → {new}": "Zurück: {old} → {new}",
    "The service did not start. See: {command} --doctor":
        "Der Dienst ist nicht gestartet. Näheres zeigt: {command} --doctor",
    "Now installed: {version}": "Jetzt installiert: {version}",
    "--setup has changed files below /etc. This script removes them again and has to run as root:":
        "--setup hat Dateien unter /etc angelegt. Dieses Skript entfernt sie wieder und muss als root laufen:",
    "The cleanup stopped with an error, see the messages above.":
        "Das Aufräumen wurde durch einen Fehler beendet, siehe die Meldungen oben.",
    "The access rights and sensor modules of --setup remain. To remove them, run this as root: {line}":
        "Die Zugriffsrechte und Sensormodule von --setup bleiben. Um sie zu entfernen, als root ausführen: {line}",
    "cpuinfo is not installed.": "cpuinfo ist nicht installiert.",
    "This removes cpuinfo:": "Damit wird cpuinfo entfernt:",
    "Nothing was changed: nobody can answer here. Use --yes to confirm.":
        "Es wurde nichts geändert: Hier kann niemand antworten. Mit --yes bestätigen.",
    "Remove cpuinfo?": "cpuinfo entfernen?",
    "Put the old script back to {file}? Otherwise it is deleted.":
        "Das alte Skript wieder nach {file} legen? Sonst wird es gelöscht.",
    "Removed:": "Entfernt:",
    "Your settings were kept: {files}": "Die Einstellungen sind noch da: {files}",
    "These packages were installed for cpuinfo and remain: {packages}. To remove them, run as root: {line}":
        "Diese Pakete wurden für cpuinfo installiert und bleiben: {packages}. Um sie zu entfernen, als root "
        "ausführen: {line}",
    "cpuinfo has been removed.": "cpuinfo wurde entfernt.",

    # install/rechte.py
    "Asking for administrator rights with {tool}.": "Administratorrechte werden mit {tool} angefordert.",
    "Asking for administrator rights with su: enter the password of the root account.":
        "Administratorrechte werden mit su angefordert: bitte das Passwort des root-Kontos eingeben.",
    "{failed} did not work. Try it with {tool}?": "Mit {failed} ging es nicht. Mit {tool} versuchen?",

    # install/setup.py
    "control of {device}": "Steuerung: {device}",
    "control of the fans on {device}": "Steuerung der Lüfter: {device}",
    "the display of {device}": "das Display: {device}",
    "the power consumption of the CPU": "der Stromverbrauch der CPU",
    "the fan sensors of the motherboard": "die Lüftersensoren der Hauptplatine",
    "more headers of {chip}…": "weitere Anschlüsse: {chip}…",
    "CPU power consumption (its counters become readable for you and the group {group})":
        "Stromverbrauch der CPU (die Zähler werden für dich und die Gruppe {group} lesbar)",
    "drive temperatures": "Temperaturen der Laufwerke",
    "motherboard fans": "Lüfter der Hauptplatine",
    "sensor modules: {list}": "Sensormodule: {list}",
    "This can be unlocked:": "Das lässt sich freischalten:",
    "Numbers switch an entry on or off, Enter continues, Q cancels:":
        "Nummern schalten einen Eintrag um, Enter geht weiter, Q bricht ab:",
    "{user} has set up cpuinfo on this machine already. You will be added to the group {group}, which has the same "
    "access.":
        "{user} hat cpuinfo auf diesem PC schon eingerichtet. Du kommst in die Gruppe {group}, die denselben "
        "Zugriff hat.",
    "create the system group {group} and add you to it": "die Systemgruppe {group} anlegen und dich darin aufnehmen",
    "write {file}, which gives you and this group access to:":
        "{file} schreiben; damit bekommst du und diese Gruppe Zugriff auf:",
    "USB connection": "USB-Verbindung",
    "CPU power counters (read only)": "Stromzähler der CPU (nur lesen)",
    "remove the rules of the old version ({files})": "die Regeln der alten Version entfernen ({files})",
    "load these kernel modules now and at every start: {modules}":
        "diese Kernelmodule jetzt und bei jedem Start laden: {modules}",
    "look for the fan sensors of the motherboard: try the modules {modules} one after the other and keep the first "
    "that finds fans, now and at every start":
        "die Lüftersensoren der Hauptplatine suchen: die Module {modules} nacheinander versuchen und das erste "
        "behalten, das Lüfter findet, jetzt und bei jedem Start",
    "make udev read its rules again": "udev seine Regeln neu lesen lassen",
    "temperatures of spinning hard disks are only read on request, so that disks can stay asleep":
        "die Temperatur von Festplatten wird nur auf Wunsch gelesen, damit sie im Ruhezustand bleiben können",
    "{programs} is running and controls fans. cpuinfo does not take over a fan while it runs.":
        "{programs} läuft und steuert Lüfter. Solange übernimmt cpuinfo keinen Lüfter.",
    "the module nct6683 only reads the fans of most boards. While it is loaded at every start, the separate driver "
    "nct6687d, which can control them, does not get the chip.":
        "das Modul nct6683 kann die Lüfter der meisten Hauptplatinen nur auslesen. Solange es bei jedem Start "
        "geladen wird, bekommt der separate Treiber nct6687d, der sie steuern kann, den Chip nicht.",
    "the fans of this motherboard can be read but not controlled with the driver of the kernel (nct6683). The "
    "separate driver nct6687d can control them; cpuinfo does not install it.":
        "die Lüfter dieser Hauptplatine lassen sich mit dem Treiber des Kernels (nct6683) auslesen, aber nicht "
        "steuern. Der separate Treiber nct6687d kann das; cpuinfo installiert ihn nicht.",
    "left out because of an unusual name: {name}": "ausgelassen wegen eines ungewöhnlichen Namens: {name}",
    "{device} is left alone: {program} is running and controls fans.":
        "{device} bleibt unverändert: {program} läuft und steuert Lüfter.",
    "Apply the recommended curves to {device}?": "Die empfohlenen Kurven für {device} übernehmen?",
    "Control of {device} has not been tested. Apply the recommended curves anyway?":
        "Die Steuerung von {device} wurde noch nicht getestet. Die empfohlenen Kurven trotzdem übernehmen?",
    "Nothing is controlled yet. Choose fans on the cooling page of {command}.":
        "Bisher wird nichts gesteuert. Lüfter lassen sich auf der Kühlungsseite von {command} auswählen.",
    "The service has not reported yet. Look again with: {command} --service-ctl status":
        "Der Dienst hat sich noch nicht gemeldet. Noch einmal nachsehen mit: {command} --service-ctl status",
    "This will be done with administrator rights:": "Das geschieht mit Administratorrechten:",
    "Nothing else is changed, no packages are installed, no network is used.":
        "Sonst wird nichts geändert, es werden keine Pakete installiert, und das Netz wird nicht benutzt.",
    "The complete script:": "Das vollständige Skript:",
    "Run this as root, then start cpuinfo --setup again to check the result: {line}":
        "Dies als root ausführen und danach cpuinfo --setup noch einmal starten, um das Ergebnis zu prüfen: {line}",
    "The setup script stopped with an error, see the messages above. It can be run again at any time.":
        "Das Einrichtungsskript wurde durch einen Fehler beendet, siehe die Meldungen oben. Es kann jederzeit noch "
        "einmal laufen.",
    "Log out and back in (or reboot) once to activate the new group.":
        "Einmal ab- und wieder anmelden (oder neu starten), damit die neue Gruppe gilt.",
    "Setup is complete.": "Die Einrichtung ist fertig.",
    "done": "fertig",
    "FAILED": "GESCHEITERT",
    "Not everything works yet. Restart the computer and look again with: {command} --doctor":
        "Noch geht nicht alles. Bitte den PC neu starten und noch einmal nachsehen mit: {command} --doctor",
    "There is nothing to set up: this machine shows no cooling device, power counter or sensor that needs special "
    "rights.":
        "Es gibt nichts einzurichten: Dieser PC zeigt weder Kühlgeräte noch Stromzähler oder Sensoren, die "
        "besondere Rechte brauchen.",
    "This system does not use udev, which hands out the access rights. cpuinfo can monitor here, but not control "
    "fans.":
        "Dieses System benutzt kein udev, das die Zugriffsrechte vergibt. cpuinfo kann hier überwachen, aber keine "
        "Lüfter steuern.",
    "On NixOS the system configuration decides. Add this to configuration.nix and rebuild:":
        "Unter NixOS entscheidet die Systemkonfiguration. Das hier in configuration.nix eintragen und das System "
        "neu bauen:",
    "New: the fans on {device} are visible now. To control them as well, start {command} --setup once more and "
    "choose them.":
        "Neu: Die Lüfter an {device} sind jetzt sichtbar. Um auch sie zu steuern, {command} --setup noch einmal "
        "starten und sie auswählen.",
    "Nothing is selected.": "Es ist nichts ausgewählt.",

    # install/deps.py
    "Your distribution offers {found}, needed is liquidctl {needed} or newer.":
        "Die Distribution bietet {found}, gebraucht wird liquidctl {needed} oder neuer.",
    "no liquidctl package": "kein Paket liquidctl",
    "Install these packages of your distribution: {packages}?":
        "Diese Pakete der Distribution installieren: {packages}?",
    "Install liquidctl and Pillow only for cpuinfo, into {dir}? They are downloaded from pypi.org.":
        "liquidctl und Pillow nur für cpuinfo installieren, nach {dir}? Sie werden von pypi.org heruntergeladen.",
    "Python's venv module is missing. Install it as root with: {line} Then run: {command} --install-deps":
        "Das Python-Modul venv fehlt. Als root installieren mit: {line} Danach ausführen: {command} --install-deps",
    "Python's venv module is missing. Install it with your package manager, then run: {command} --install-deps":
        "Das Python-Modul venv fehlt. Bitte mit der Paketverwaltung installieren und danach ausführen: {command} "
        "--install-deps",
    "This step failed, see the messages above. Without it only the cooler's display does not work. Try again with: "
    "{command} --install-deps":
        "Dieser Schritt ist gescheitert, siehe die Meldungen oben. Ohne ihn geht nur das Display des Kühlers nicht. "
        "Noch einmal versuchen mit: {command} --install-deps",
    "No device here needs additional packages.": "Kein Gerät an diesem PC braucht zusätzliche Pakete.",
    "liquidctl {version} and Pillow are installed.": "liquidctl {version} und Pillow sind installiert.",
    "The cooler needs the additional Python packages liquidctl ({needed} or newer) and Pillow.":
        "Der Kühler braucht die zusätzlichen Python-Pakete liquidctl ({needed} oder neuer) und Pillow.",
    "They would be installed as packages of the distribution or into {dir}.":
        "Sie würden als Pakete der Distribution oder nach {dir} installiert.",
    "Skipped. You can do this later with: {command} --install-deps":
        "Übersprungen. Das geht auch später mit: {command} --install-deps",
    "The packages were installed but do not work. {command} --doctor shows the reason.":
        "Die Pakete sind installiert, funktionieren aber nicht. Den Grund zeigt {command} --doctor.",
    "The additional packages are ready.": "Die zusätzlichen Pakete sind bereit.",

    # install/update.py
    "No release has been published yet.": "Es ist noch keine Version veröffentlicht.",
    "The checksum list of the release is damaged or incomplete.":
        "Die Prüfsummenliste der Veröffentlichung ist beschädigt oder unvollständig.",
    "The download is larger than expected and was stopped.":
        "Der Download ist größer als erwartet und wurde abgebrochen.",
    "The server redirected to an address without HTTPS. Nothing was downloaded from there.":
        "Der Server hat auf eine Adresse ohne HTTPS verwiesen. Von dort wurde nichts geladen.",
    "The downloaded file does not match its checksum and was deleted. {detail}":
        "Die heruntergeladene Datei passt nicht zu ihrer Prüfsumme und wurde gelöscht. {detail}",
    "The downloaded file is not the expected cpuinfo release and was deleted.":
        "Die heruntergeladene Datei ist nicht die erwartete Version von cpuinfo und wurde gelöscht.",
    "The release page cannot be reached: {detail}":
        "Die Seite mit den Veröffentlichungen ist nicht erreichbar: {detail}",
    "this Python has no HTTPS support": "dieses Python kann kein HTTPS",
    "cpuinfo {version} is up to date.": "cpuinfo {version} ist aktuell.",
    "Installed version {old} is newer than the latest release {new}.":
        "Die installierte Version {old} ist neuer als die letzte Veröffentlichung {new}.",
    "Update available: {old} → {new}. Install it with: {command} --update":
        "Aktualisierung verfügbar: {old} → {new}. Installieren mit: {command} --update",
    "Update available: {old} → {new}. Install it with:": "Aktualisierung verfügbar: {old} → {new}. Installieren mit:",
    "cpuinfo is not installed. Install the latest release with:":
        "cpuinfo ist nicht installiert. Die neueste Version installieren mit:",
    "The installed version was not changed. You can also install the latest release by hand:":
        "Die installierte Version wurde nicht verändert. Die neueste Version lässt sich auch von Hand installieren:",
    "Update: {old} → {new}": "Aktualisierung: {old} → {new}",
    "Nothing was changed: nobody can answer here. Use --yes to install without a question.":
        "Es wurde nichts geändert: Hier kann niemand antworten. Mit --yes wird ohne Rückfrage installiert.",
    "Download and install it now?": "Jetzt herunterladen und installieren?",
}

# (singular msgid, plural msgid) -> (German singular, German plural)
MEHRZAHL = {
}

# msgids that read the same in both languages
GLEICH = frozenset((
))
