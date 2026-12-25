"""Panneau unique « Bâtiments 3D » : adresse, options, calcul, zone 3D."""
import re
from pathlib import Path

from qgis.core import (QgsApplication, QgsCoordinateTransform,
                       QgsCsException, QgsProcessingAlgRunnerTask, QgsProcessingContext,
                       QgsProcessingException, QgsProcessingFeedback, QgsProject,
                       QgsReferencedRectangle, QgsSettings)
from qgis.PyQt.QtCore import QStandardPaths, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDockWidget, QFileDialog,
                                 QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressBar, QPushButton,
                                 QRadioButton, QScrollArea, QSpinBox, QToolButton, QVBoxLayout,
                                 QWidget)

from . import chaine, vue, zone3d
from .autocompletion import ChampAdresse

COTE_MAXI = chaine.COTE_CALCUL_MAXI
COTE_CONFORT = chaine.COTE_CONFORT
COTE_3D = chaine.COTE_3D
REGLAGE_DOSSIER = "batiments3d/dossier"
REGLAGE_RECENTS = "batiments3d/recents"


class Retour(QgsProcessingFeedback):
    """Retour d'un traitement lance en arriere-plan : les lignes passent au panneau."""
    ligne = pyqtSignal(str)

    def pushInfo(self, info):
        self.ligne.emit(info)

    def reportError(self, error, fatalError=False):
        self.ligne.emit("⚠ " + error)


class Panneau(QDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("Bâtiments 3D", parent or iface.mainWindow())
        self.iface = iface
        self.setObjectName("Batiments3DPanneau")
        self.tache = None
        self.outil = None
        self.retour = Retour()
        self.retour.ligne.connect(self.journaliser)
        self.retour.progressChanged.connect(lambda v: self.barre.setValue(int(v)))
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        self.dossier = Path(QgsSettings().value(
            REGLAGE_DOSSIER, str(Path(documents) / "Batiments3D")))
        self.construire()
        iface.mapCanvas().extentsChanged.connect(self.maj_etat)
        self.maj_etat()
        self.maj_zone3d()

    # --- interface ------------------------------------------------------------

    def construire(self):
        corps = QWidget()
        page = QVBoxLayout(corps)

        zone = QGroupBox("1. Zone à calculer")
        v = QVBoxLayout(zone)
        self.champ = ChampAdresse()
        v.addWidget(self.champ)
        ligne = QHBoxLayout()
        self.rb_adresse = QRadioButton("Carré autour de l'adresse, côté")
        self.rb_adresse.setChecked(True)
        self.cote = QSpinBox()
        self.cote.setRange(100, COTE_MAXI)
        self.cote.setValue(500)
        self.cote.setSuffix(" m")
        ligne.addWidget(self.rb_adresse)
        ligne.addWidget(self.cote)
        ligne.addStretch()
        v.addLayout(ligne)
        self.rb_carte = QRadioButton("Emprise visible dans la carte")
        v.addWidget(self.rb_carte)
        self.etat = QLabel()
        self.etat.setWordWrap(True)
        v.addWidget(self.etat)
        page.addWidget(zone)

        contenu = QGroupBox("2. Contenu et affichage")
        v = QVBoxLayout(contenu)
        self.cb_ortho = QCheckBox("Orthophoto au sol")
        self.cb_ortho.setChecked(True)
        self.cb_routes = QCheckBox("Routes (emprise au sol)")
        self.cb_tuiles = QCheckBox("Écrire aussi des 3D Tiles (pour d'autres logiciels)")
        self.cb_nav = QCheckBox("Ouvrir la vue 3D dans le navigateur")
        self.cb_nav.setChecked(True)
        self.cb_qgis = QCheckBox("Ouvrir la vue 3D de QGIS (enregistrez votre projet avant)")
        self.cb_qgis.setChecked(True)
        for c in (self.cb_ortho, self.cb_routes, self.cb_tuiles, self.cb_nav, self.cb_qgis):
            v.addWidget(c)
        page.addWidget(contenu)

        self.avance = QGroupBox("Paramètres avancés de roofer")
        self.avance.setCheckable(True)
        self.avance.setChecked(False)  # decoche : champs grises, reglage du depot IGNfab
        v = QVBoxLayout(self.avance)
        note = QLabel("Ajoutés à ceux du dépôt IGNfab ; les vôtres priment. "
                      "La commande utilisée est notée dans parametres_roofer.txt.")
        note.setWordWrap(True)
        v.addWidget(note)
        self.options = QLineEdit()
        self.options.setPlaceholderText("Options, ex. : --lod11-fallback-planes 900")
        v.addWidget(self.options)
        ligne = QHBoxLayout()
        self.config = QLineEdit()
        self.config.setPlaceholderText("Fichier de configuration .toml (facultatif)")
        parcourir_config = QPushButton("…")
        parcourir_config.setMaximumWidth(34)
        ligne.addWidget(self.config, 1)
        ligne.addWidget(parcourir_config)
        v.addLayout(ligne)
        voir = QPushButton("Voir les options de roofer")
        v.addWidget(voir)
        page.addWidget(self.avance)
        parcourir_config.clicked.connect(self.choisir_config)
        voir.clicked.connect(self.voir_options)

        self.bouton = QPushButton("Calculer")
        self.bouton.setMinimumHeight(34)
        self.bouton.setStyleSheet("font-weight: bold;")
        self.annuler_bouton = QPushButton("Annuler")
        self.annuler_bouton.setEnabled(False)
        ligne = QHBoxLayout()
        ligne.addWidget(self.bouton, 3)
        ligne.addWidget(self.annuler_bouton, 1)
        page.addLayout(ligne)
        self.barre = QProgressBar()
        self.barre.setRange(0, 100)
        page.addWidget(self.barre)
        self.journal = QPlainTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setMaximumHeight(110)
        page.addWidget(self.journal)
        self.lieu = QLabel()
        self.lieu.setWordWrap(True)
        changer = QPushButton("Changer le dossier…")
        ligne = QHBoxLayout()
        ligne.addWidget(self.lieu, 1)
        ligne.addWidget(changer)
        page.addLayout(ligne)

        vue3d = QGroupBox("Vue 3D de QGIS : limiter à un carré")
        v = QVBoxLayout(vue3d)
        ligne = QHBoxLayout()
        ligne.addWidget(QLabel("Côté"))
        self.cote3d = QSpinBox()
        self.cote3d.setRange(100, COTE_3D)
        self.cote3d.setValue(COTE_3D)
        self.cote3d.setSuffix(" m")
        ligne.addWidget(self.cote3d)
        ligne.addStretch()
        v.addLayout(ligne)
        self.choisir = QPushButton("Choisir la zone 3D d'un clic sur la carte")
        self.retirer = QPushButton("Retirer la limite")
        v.addWidget(self.choisir)
        v.addWidget(self.retirer)
        self.etat3d = QLabel()
        self.etat3d.setWordWrap(True)
        v.addWidget(self.etat3d)
        page.addWidget(vue3d)

        rouvrir = QGroupBox("Rouvrir un résultat déjà calculé")
        v = QVBoxLayout(rouvrir)
        ligne = QHBoxLayout()
        self.resultats = QComboBox()
        self.resultats.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.resultats.setMinimumContentsLength(18)
        parcourir = QPushButton("Parcourir…")
        ligne.addWidget(self.resultats, 1)
        ligne.addWidget(parcourir)
        v.addLayout(ligne)
        self.b_gpkg = QPushButton("Couches QGIS (GeoPackage)")
        self.b_page = QPushButton("Vue 3D dans le navigateur")
        self.b_cityjson = QPushButton("CityJSON dans QGIS")
        self.b_tuiles = QPushButton("3D Tiles dans QGIS")
        for b in (self.b_gpkg, self.b_page, self.b_cityjson, self.b_tuiles):
            v.addWidget(b)
        avis = QLabel("Dans la vue 3D de QGIS, ne chargez qu'un seul des trois (GeoPackage, "
                      "CityJSON ou 3D Tiles) : sinon les bâtiments sont en double.")
        avis.setWordWrap(True)
        v.addWidget(avis)
        page.addWidget(rouvrir)
        parcourir.clicked.connect(self.parcourir_resultat)
        self.b_gpkg.clicked.connect(self.ouvrir_gpkg)
        self.b_page.clicked.connect(self.ouvrir_page)
        self.b_cityjson.clicked.connect(self.ouvrir_cityjson)
        self.b_tuiles.clicked.connect(self.ouvrir_tuiles)

        plus = QToolButton()
        plus.setText("Plus…")
        plus.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(plus)
        menu.addAction("Installer / vérifier les outils", lambda: self.dialogue("installer"))
        menu.addAction("Aide (notice)", self.aide)
        plus.setMenu(menu)
        page.addWidget(plus)
        page.addStretch()
        # sans ascenseur, la hauteur du panneau s'impose a la fenetre de QGIS
        defilement = QScrollArea()
        defilement.setWidgetResizable(True)
        defilement.setFrameShape(QScrollArea.Shape.NoFrame)
        defilement.setWidget(corps)
        # largeur inchangee : assez pour le contenu et la barre, sans defilement horizontal
        defilement.setMinimumWidth(corps.minimumSizeHint().width()
                                   + defilement.verticalScrollBar().sizeHint().width())
        self.setWidget(defilement)

        self.bouton.clicked.connect(self.lancer)
        self.annuler_bouton.clicked.connect(self.annuler)
        changer.clicked.connect(self.changer_dossier)
        self.rb_adresse.toggled.connect(self.maj_etat)
        self.cote.valueChanged.connect(self.maj_etat)
        self.rb_carte.toggled.connect(self.maj_etat)
        self.choisir.clicked.connect(self.choisir_zone3d)
        self.retirer.clicked.connect(self.retirer_limite)
        self.maj_dossier()

    def journaliser(self, texte):
        if not texte.startswith("Résultats: {"):  # ligne technique de processing.run
            self.journal.appendPlainText(texte)

    def maj_dossier(self):
        self.lieu.setText(f"Résultats : {self.dossier}")
        self.actualiser_resultats()

    # --- rouvrir un resultat --------------------------------------------------

    @staticmethod
    def est_resultat(dossier):
        d = Path(dossier)
        return (d / "batiments_3d.gpkg").is_file() or (d / "batiments.city.json").is_file()

    def actualiser_resultats(self, selection=None):
        """Dossiers de resultats du dossier courant et ceux choisis avec Parcourir."""
        connus = list(QgsSettings().value(REGLAGE_RECENTS, [], type=list) or [])
        candidats = [str(d) for d in self.dossier.iterdir() if d.is_dir()] \
            if self.dossier.is_dir() else []
        liste = {d for d in candidats + connus if self.est_resultat(d)}
        tries = sorted(liste, key=lambda d: Path(d).stat().st_mtime, reverse=True)
        precedent = selection or self.resultats.currentData()
        self.resultats.clear()
        if not tries:
            self.resultats.addItem("Aucun résultat : calculez ou parcourez…", None)
        for d in tries:
            self.resultats.addItem(Path(d).name, d)
            self.resultats.setItemData(self.resultats.count() - 1, d, Qt.ItemDataRole.ToolTipRole)
        index = self.resultats.findData(precedent) if precedent else 0
        self.resultats.setCurrentIndex(max(index, 0))
        for b in (self.b_gpkg, self.b_page, self.b_cityjson, self.b_tuiles):
            b.setEnabled(bool(tries))

    def parcourir_resultat(self):
        choix = QFileDialog.getExistingDirectory(
            self, "Dossier d'un résultat (contenant batiments_3d.gpkg ou batiments.city.json)",
            str(self.dossier))
        if not choix:
            return
        if not self.est_resultat(choix):
            self.journaliser("⚠ Ce dossier ne contient ni batiments_3d.gpkg ni batiments.city.json.")
            return
        reglages = QgsSettings()
        connus = list(reglages.value(REGLAGE_RECENTS, [], type=list) or [])
        if choix not in connus:
            reglages.setValue(REGLAGE_RECENTS, (connus + [choix])[-20:])
        self.actualiser_resultats(selection=choix)

    def dossier_resultat(self):
        d = self.resultats.currentData()
        if not d:
            self.journaliser("⚠ Aucun résultat à rouvrir : calculez d'abord une zone.")
            return None
        return Path(d)

    def traiter(self, nom, parametres):
        """Exécute un traitement de l'extension ; ses messages vont dans le journal."""
        import processing
        try:
            processing.run(f"batiments3d:{nom}", parametres, feedback=self.retour)
        except QgsProcessingException as erreur:
            self.journaliser(f"⚠ {erreur}")
            return False
        return True

    def ouvrir_gpkg(self):
        d = self.dossier_resultat()
        if d is None:
            return
        gpkg = d / "batiments_3d.gpkg"
        if not gpkg.is_file():
            self.journaliser("⚠ Pas de batiments_3d.gpkg dans ce dossier.")
            return
        if self.traiter("afficher", {"GPKG": str(gpkg), "NAVIGATEUR": False,
                                     "VUE3D_QGIS": self.cb_qgis.isChecked()}):
            self.journaliser(f"GeoPackage chargé : {d.name}")

    def ouvrir_page(self):
        d = self.dossier_resultat()
        if d is None:
            return
        fichier = d / "batiments.city.json"
        if not fichier.is_file():
            self.journaliser("⚠ Pas de batiments.city.json dans ce dossier.")
            return
        self.traiter("vue_navigateur", {"CITYJSON": str(fichier), "OUVRIR": True})

    def ouvrir_tuiles(self):
        d = self.dossier_resultat()
        if d is None:
            return
        fichier = d / "batiments.city.json"
        if not fichier.is_file():
            self.journaliser("⚠ Pas de batiments.city.json dans ce dossier.")
            return
        import processing
        processing.execAlgorithmDialog("batiments3d:tuiles3d", {
            "CITYJSON": str(fichier), "VUE3D_QGIS": self.cb_qgis.isChecked()})

    def ouvrir_cityjson(self):
        d = self.dossier_resultat()
        if d is None:
            return
        fichier = d / "batiments.city.json"
        if not fichier.is_file():
            self.journaliser("⚠ Pas de batiments.city.json dans ce dossier.")
            return
        import processing
        processing.execAlgorithmDialog("batiments3d:ouvrir_cityjson", {"CITYJSON": str(fichier)})

    def showEvent(self, evenement):
        super().showEvent(evenement)
        if hasattr(self, "resultats"):
            self.actualiser_resultats()

    def changer_dossier(self):
        choix = QFileDialog.getExistingDirectory(self, "Dossier des résultats", str(self.dossier))
        if choix:
            self.dossier = Path(choix)
            QgsSettings().setValue(REGLAGE_DOSSIER, str(self.dossier))
            self.maj_dossier()

    def choisir_config(self):
        choix, _ = QFileDialog.getOpenFileName(self, "Configuration de roofer", "",
                                               "Configuration roofer (*.toml)")
        if choix:
            self.config.setText(choix)

    def voir_options(self):
        """Affiche `roofer --help-all` : toutes les options et leurs valeurs par defaut."""
        exe = chaine.dossier_outils() / "roofer" / "bin" / "roofer.exe"
        if not exe.is_file():
            self.journaliser("⚠ roofer n'est pas encore installé : il se télécharge au premier "
                             "calcul (ou menu Plus… > Installer / vérifier les outils).")
            return
        try:
            env = chaine.environnement_roofer() | {"PATH": chaine.environnement_qgis()["PATH"]}
            texte = chaine.lancer([exe, "--help-all"], env, QgsProcessingFeedback())
        except Exception as erreur:
            self.journaliser(f"⚠ Options de roofer illisibles : {erreur}")
            return
        texte = re.sub(r"\x1b\[[0-9;]*m", "", texte)  # codes de couleur du terminal
        fenetre = QDialog(self)
        fenetre.setWindowTitle("Options de roofer")
        disposition = QVBoxLayout(fenetre)
        lien = QLabel('Documentation : <a href="https://innovation.3dbag.nl/roofer/'
                      'cli_application.html">innovation.3dbag.nl/roofer</a>')
        lien.setOpenExternalLinks(True)
        disposition.addWidget(lien)
        zone = QPlainTextEdit(texte)
        zone.setReadOnly(True)
        zone.setStyleSheet("font-family: Consolas, monospace;")
        disposition.addWidget(zone)
        fenetre.resize(900, 600)
        fenetre.show()
        self.fenetre_options = fenetre  # garde une reference

    def dialogue(self, nom):
        import processing
        processing.execAlgorithmDialog(f"batiments3d:{nom}", {})

    def aide(self):
        notice = Path(__file__).with_name("LISEZ-MOI.txt")
        if notice.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(notice)))

    # --- zone a calculer ------------------------------------------------------

    def emprise_carte(self):
        """Emprise visible de la carte, en mètres dans la projection du territoire (None si impossible)."""
        carte = self.iface.mapCanvas()
        try:
            source = carte.mapSettings().destinationCrs()
            local = zone3d.systeme_local(carte.extent().center(), source)
            t = QgsCoordinateTransform(source, local, QgsProject.instance())
            return QgsReferencedRectangle(t.transformBoundingBox(carte.extent()), local)
        except QgsCsException:
            return None

    def maj_etat(self, *_):
        carte = self.rb_carte.isChecked()
        self.champ.setEnabled(not carte)
        self.cote.setEnabled(not carte)
        if carte:
            r = self.emprise_carte()
            if r is None:
                self.etat.setText("Emprise de la carte impossible à convertir.")
                self.bouton.setEnabled(False)
                return
            largeur, hauteur = r.width(), r.height()
            intro = f"Emprise visible : {largeur:.0f} × {hauteur:.0f} m. "
        else:
            largeur = hauteur = self.cote.value()
            intro = ""
        cote = max(largeur, hauteur)
        trop = cote > COTE_MAXI
        if trop:
            texte = (f"{intro}<b style='color:#b00020'>Démesurée : garde-fou à {COTE_MAXI} m "
                     "de côté, zoomez davantage.</b>")
        elif cote > COTE_CONFORT:
            texte = (f"{intro}<span style='color:#b26a00'>{chaine.estimer(largeur, hauteur)} "
                     f"La vue 3D de QGIS sera limitée à un carré de {COTE_3D} m.</span>")
        else:
            texte = f"{intro}<span style='color:#2e7d32'>OK</span>" if carte else ""
        self.etat.setText(texte)
        self.bouton.setEnabled(not trop and self.tache is None)

    # --- calcul ---------------------------------------------------------------

    def parametres(self):
        if self.rb_carte.isChecked():
            r = self.emprise_carte()
            if r is None or max(r.width(), r.height()) > COTE_MAXI:
                self.journaliser(f"⚠ Emprise démesurée : garde-fou à {COTE_MAXI} m de côté.")
                return None
            zone = {"ADRESSE": "", "EMPRISE": f"{r.xMinimum()},{r.xMaximum()},"
                                              f"{r.yMinimum()},{r.yMaximum()} [{r.crs().authid()}]"}
        else:
            adresse = self.champ.text().strip()
            if len(adresse) < 3:
                self.journaliser("⚠ Tapez une adresse.")
                return None
            zone = {"ADRESSE": adresse, "COTE": self.cote.value()}
        zone.update({"DOSSIER": str(self.dossier), "ORTHO": self.cb_ortho.isChecked(),
                     "ROUTES": self.cb_routes.isChecked(), "TUILES": self.cb_tuiles.isChecked(), "VUE3D": self.cb_nav.isChecked(),
                     "VUE3D_QGIS": self.cb_qgis.isChecked()})
        if self.avance.isChecked():
            zone["ROOFER_OPTIONS"] = self.options.text().strip()
            if self.config.text().strip():
                zone["ROOFER_CONFIG"] = self.config.text().strip()
        return zone

    def lancer(self):
        parametres = self.parametres()
        if parametres is None:
            return
        algorithme = QgsApplication.processingRegistry().createAlgorithmById(
            "batiments3d:calculer")
        self.contexte = QgsProcessingContext()
        self.contexte.setProject(QgsProject.instance())
        valide, message = algorithme.checkParameterValues(parametres, self.contexte)
        if not valide:
            self.journaliser("⚠ " + message)
            return
        self.journal.clear()
        self.barre.setValue(0)
        self.retour = Retour()
        self.retour.ligne.connect(self.journaliser)
        self.retour.progressChanged.connect(lambda v: self.barre.setValue(int(v)))
        self.algorithme = algorithme
        self.tache = QgsProcessingAlgRunnerTask(algorithme, parametres, self.contexte,
                                                self.retour)
        self.tache.executed.connect(self.fini)
        self.bouton.setEnabled(False)
        self.annuler_bouton.setEnabled(True)
        QgsApplication.taskManager().addTask(self.tache)

    def annuler(self):
        self.retour.cancel()
        if self.tache is not None:
            self.tache.cancel()

    def fini(self, ok, resultats):
        self.tache = None
        self.annuler_bouton.setEnabled(False)
        self.maj_etat()
        gpkg = (resultats or {}).get("GPKG")
        if not ok or not gpkg:
            self.journaliser("⚠ Le calcul n'a pas abouti (voir le message ci-dessus).")
            return
        self.barre.setValue(100)
        self.actualiser_resultats(selection=str(Path(gpkg).parent))
        # le chargement des couches et l'ouverture des vues sont faits par
        # postProcessAlgorithm du traitement, dans le fil principal
        self.journaliser("Terminé.")

    # --- zone 3D --------------------------------------------------------------

    def maj_zone3d(self):
        z = zone3d.actuelle()
        self.etat3d.setText(
            "Pas de limite : la vue 3D prend toutes les couches (peut être lourde)."
            if z is None else
            f"Zone 3D : {z.width():.0f} × {z.height():.0f} m, centre "
            f"{z.center().x():.0f} ; {z.center().y():.0f} ({z.crs().authid()}).")

    def choisir_zone3d(self):
        carte = self.iface.mapCanvas()
        self.outil = zone3d.OutilZone3D(carte, self.cote3d.value, self.zone3d_choisie)
        carte.setMapTool(self.outil)
        self.journaliser("Cliquez sur la carte pour choisir le centre de la zone 3D.")

    def zone3d_choisie(self, rect):
        zone3d.definir(rect, self.iface.mapCanvas())
        self.iface.actionPan().trigger()
        self.maj_zone3d()
        self.journaliser("Zone 3D choisie. Ouverture de la vue 3D de QGIS…")
        vue.ouvrir_vue_qgis(self.retour)

    def retirer_limite(self):
        zone3d.retirer()
        self.maj_zone3d()
