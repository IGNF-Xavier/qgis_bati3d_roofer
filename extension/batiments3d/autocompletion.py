"""Champ adresse avec suggestions de la Geoplateforme, sans jamais bloquer QGIS.

La requete part dans un processus curl a part (QProcess) : l'interface reste libre
et le proxy de Windows est utilise, comme pour les autres telechargements.
"""
import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import getproxies

from qgis.PyQt.QtCore import (QProcess, QProcessEnvironment, QStringListModel, Qt,
                              QTimer)
from qgis.PyQt.QtWidgets import QCompleter, QLineEdit

URL = "https://data.geopf.fr/geocodage/completion/?"
SAISIE_MINI = 4  # caracteres avant la premiere suggestion
DELAI_MS = 300   # pause apres la derniere touche, avant d'interroger le service


def programme_curl():
    systeme = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    if systeme.exists():
        return str(systeme)
    racine = os.environ.get("OSGEO4W_ROOT")
    return str(Path(racine) / "bin" / "curl.exe") if racine else "curl"


class ChampAdresse(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("Tapez une adresse : des suggestions apparaissent")
        self.setClearButtonEnabled(True)
        self.modele = QStringListModel(self)
        self.completeur = QCompleter(self.modele, self)
        # le service fait deja le tri : on n'en filtre pas les suggestions
        self.completeur.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completeur.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completeur.setMaxVisibleItems(8)
        self.setCompleter(self.completeur)
        self.minuterie = QTimer(self)
        self.minuterie.setSingleShot(True)
        self.minuterie.setInterval(DELAI_MS)
        self.minuterie.timeout.connect(self.demander)
        self.textEdited.connect(self.apres_saisie)
        self.processus = None
        self.numero = 0

    def suggestions(self):
        return self.modele.stringList()

    def apres_saisie(self, texte):
        if len(texte.strip()) < SAISIE_MINI:
            self.minuterie.stop()
            self.modele.setStringList([])
        else:
            self.minuterie.start()

    def demander(self):
        texte = self.text().strip()
        if len(texte) < SAISIE_MINI:
            return
        self.annuler()
        self.numero += 1
        numero = self.numero
        processus = QProcess(self)
        environnement = QProcessEnvironment.systemEnvironment()
        proxys = getproxies()
        proxy = proxys.get("https") or proxys.get("http")
        if proxy and not environnement.contains("HTTPS_PROXY"):
            environnement.insert("HTTPS_PROXY", proxy.replace("https://", "http://"))
        processus.setProcessEnvironment(environnement)
        processus.finished.connect(lambda *_: self.recu(processus, numero))
        self.processus = processus
        requete = URL + urlencode({"text": texte, "type": "StreetAddress,PositionOfInterest",
                                   "maximumResponses": 8})
        processus.start(programme_curl(), ["--silent", "--max-time", "8", requete])

    def annuler(self):
        if self.processus is not None:
            self.processus.kill()
            self.processus = None

    def recu(self, processus, numero):
        contenu = bytes(processus.readAllStandardOutput())
        processus.deleteLater()
        if numero != self.numero:  # reponse d'une frappe depassee
            return
        self.processus = None
        try:
            resultats = json.loads(contenu).get("results", [])
        except ValueError:
            return
        liste = []
        for r in resultats:
            texte = r.get("fulltext")
            if texte and texte not in liste:
                liste.append(texte)
        self.modele.setStringList(liste)
        if liste and self.hasFocus():
            self.completeur.complete()

    def hideEvent(self, evenement):
        self.annuler()
        super().hideEvent(evenement)
