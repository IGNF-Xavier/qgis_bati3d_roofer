"""Les traitements Processing."""
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingOutputFile, QgsProcessingParameterBoolean, QgsProcessingParameterDefinition,
    QgsProcessingParameterExtent, QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination, QgsProcessingParameterNumber,
    QgsProcessingParameterString)
from qgis.PyQt.QtCore import QStandardPaths

from . import chaine, visu, vue

COTE_MAXI = chaine.COTE_CALCUL_MAXI  # metres : garde-fou, pas une limite d'usage


class Base(QgsProcessingAlgorithm):
    NOM = TITRE = AIDE = ""

    def name(self):
        return self.NOM

    def displayName(self):
        return self.TITRE

    def shortHelpString(self):
        return self.AIDE

    def createInstance(self):
        return type(self)()


WGS84 = "EPSG:4326"


def emprise_locale(algorithme, parameters, context):
    """(emprise en mètres, code EPSG) du paramètre EMPRISE, dans la projection de son territoire."""
    geo = algorithme.parameterAsExtent(parameters, "EMPRISE", context,
                                       QgsCoordinateReferenceSystem(WGS84))
    if geo.isNull() or geo.isEmpty():
        return None, None
    t = chaine.territoire_de(geo.center().x(), geo.center().y())
    r = algorithme.parameterAsExtent(parameters, "EMPRISE", context,
                                     QgsCoordinateReferenceSystem(f"EPSG:{t.epsg}"))
    return r, t.epsg


class Installer(Base):
    NOM = "installer"
    TITRE = "1. Installer les outils"
    AIDE = ("À lancer une fois : cliquez sur Exécuter.\n\n"
            "Vérifie les outils fournis par QGIS (PDAL, GDAL) puis télécharge "
            "roofer (13 Mo, github.com) et contrôle son empreinte.")

    def initAlgorithm(self, config=None):
        pass

    def processAlgorithm(self, parameters, context, feedback):
        chaine.installer(feedback)
        feedback.pushInfo("Tout est prêt.")
        return {}


class Calculer(Base):
    NOM = "calculer"
    TITRE = "2. Calculer les bâtiments 3D d'une zone"
    AIDE = ("Choisissez la zone de l'UNE de ces deux façons :\n"
            "- tapez une adresse (un carré est pris autour) ;\n"
            "- ou laissez l'adresse vide et donnez une emprise (bouton « Dessiner "
            "sur la carte »).\n\n"
            "Comptez 2 à 3 minutes pour 500 m en ville ; au-delà de 1000 m, le calcul "
            "devient long (la vue 3D de QGIS se limite alors à un carré de 1 km, au choix). "
            f"Garde-fou : {COTE_MAXI} m de côté. Les données viennent de la "
            "Géoplateforme (BD TOPO, LiDAR HD). Outre-mer, la projection locale est "
            "choisie automatiquement.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            "ADRESSE", "Adresse ou lieu", optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            "COTE", "Côté du carré autour de l'adresse (m)",
            QgsProcessingParameterNumber.Integer, 500, False, 100, COTE_MAXI))
        self.addParameter(QgsProcessingParameterExtent(
            "EMPRISE", "... ou emprise (si l'adresse est vide)", optional=True))
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation)
        self.addParameter(QgsProcessingParameterFolderDestination(
            "DOSSIER", "Dossier des résultats",
            defaultValue=str(Path(documents) / "Batiments3D")))
        self.addParameter(QgsProcessingParameterBoolean(
            "ORTHO", "Orthophoto au sol", True))
        self.addParameter(QgsProcessingParameterBoolean(
            "ROUTES", "Routes : emprise au sol (BD TOPO)", False))
        self.addParameter(QgsProcessingParameterBoolean(
            "TUILES", "Écrire aussi des 3D Tiles (sans compression)", False))
        self.addParameter(QgsProcessingParameterBoolean(
            "VUE3D", "Ouvrir la vue 3D dans le navigateur à la fin", True))
        self.addParameter(QgsProcessingParameterBoolean(
            "VUE3D_QGIS", "Ouvrir aussi la vue 3D de QGIS (enregistrez votre projet avant)",
            True))
        options = QgsProcessingParameterString(
            "ROOFER_OPTIONS", "Options supplémentaires de roofer (ex. --lod11-fallback-planes 900)",
            optional=True)
        options.setFlags(options.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(options)
        config = QgsProcessingParameterFile(
            "ROOFER_CONFIG", "Fichier de configuration de roofer (.toml)", optional=True,
            extension="toml")
        config.setFlags(config.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(config)
        self.addOutput(QgsProcessingOutputFile("CITYJSON", "CityJSON (modèle 3D de la zone)"))
        self.addOutput(QgsProcessingOutputFile("GPKG", "GeoPackage 3D (pour QGIS)"))
        self.addOutput(QgsProcessingOutputFile("GEOJSON", "GeoJSON 3D"))

    def checkParameterValues(self, parameters, context):
        """Blocage avant tout calcul : zone absente, démesurée, ou options de roofer refusées."""
        try:
            chaine.options_supplementaires(
                self.parameterAsString(parameters, "ROOFER_OPTIONS", context),
                self.parameterAsString(parameters, "ROOFER_CONFIG", context))
        except QgsProcessingException as erreur:
            return False, str(erreur)
        if not self.parameterAsString(parameters, "ADRESSE", context).strip():
            try:
                r, _ = emprise_locale(self, parameters, context)
            except QgsProcessingException as erreur:
                return False, str(erreur)
            if r is None:
                return False, "Tapez une adresse ou dessinez une emprise."
            if max(r.width(), r.height()) > COTE_MAXI:
                return False, (f"Emprise trop grande ({r.width():.0f} x {r.height():.0f} m) : "
                               f"garde-fou à {COTE_MAXI} m de côté. Réduisez-la.")
        return super().checkParameterValues(parameters, context)

    def processAlgorithm(self, parameters, context, feedback):
        adresse = self.parameterAsString(parameters, "ADRESSE", context).strip()
        if adresse:
            libelle, lon, lat = chaine.geocoder(adresse)
            feedback.pushInfo(f"Adresse trouvée : {libelle}")
            epsg = chaine.territoire_de(lon, lat).epsg
            point = QgsCoordinateTransform(
                QgsCoordinateReferenceSystem(WGS84), QgsCoordinateReferenceSystem(f"EPSG:{epsg}"),
                context.transformContext()).transform(lon, lat)
            x, y = point.x(), point.y()
            demi = self.parameterAsInt(parameters, "COTE", context) / 2
            bbox = [round(x) - demi, round(y) - demi, round(x) + demi, round(y) + demi]
            nom = libelle
        else:
            r, epsg = emprise_locale(self, parameters, context)
            if r is None:
                raise QgsProcessingException(
                    "Tapez une adresse ou dessinez une emprise.")
            if max(r.width(), r.height()) > COTE_MAXI:
                raise QgsProcessingException(
                    f"Zone trop grande ({r.width():.0f} x {r.height():.0f} m) : "
                    f"garde-fou à {COTE_MAXI} m de côté.")
            bbox = [r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()]
            nom = "emprise"
        dossier = Path(self.parameterAsString(parameters, "DOSSIER", context))
        chaine.installer(feedback)
        gpkg, geojson = chaine.calculer(
            bbox, dossier, nom, feedback,
            self.parameterAsBool(parameters, "ORTHO", context),
            self.parameterAsBool(parameters, "ROUTES", context),
            avec_tuiles=self.parameterAsBool(parameters, "TUILES", context),
            options_roofer=self.parameterAsString(parameters, "ROOFER_OPTIONS", context),
            config_roofer=self.parameterAsString(parameters, "ROOFER_CONFIG", context) or None,
            epsg=epsg)
        self.page = visu.ecrire(gpkg.parent, chaine.environnement_qgis(), feedback)
        self.gpkg = str(gpkg)
        self.vue3d = self.parameterAsBool(parameters, "VUE3D", context)
        self.vue_qgis = self.parameterAsBool(parameters, "VUE3D_QGIS", context)
        feedback.pushInfo(f"CityJSON de la zone : {gpkg.parent / 'batiments.city.json'}")
        return {"CITYJSON": str(gpkg.parent / "batiments.city.json"),
                "GPKG": str(gpkg), "GEOJSON": str(geojson),
                "DOSSIER": str(gpkg.parent)}

    def postProcessAlgorithm(self, context, feedback):
        # execute dans le fil principal : on peut toucher au projet et a l'interface
        if getattr(self, "gpkg", None):
            vue.afficher(self.gpkg, context.project(), feedback)
            if self.vue3d and self.page:
                vue.ouvrir_navigateur(self.page)
            if self.vue_qgis:
                vue.ouvrir_vue_qgis(feedback)
        return {}


class Afficher(Base):
    NOM = "afficher"
    TITRE = "3. Voir des bâtiments en 3D"
    AIDE = ("Pour rouvrir un calcul précédent : choisissez son fichier "
            "batiments_3d.gpkg. L'orthophoto, le relief et les routes du "
            "même dossier sont chargés avec.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            "GPKG", "Fichier batiments_3d.gpkg", extension="gpkg"))
        self.addParameter(QgsProcessingParameterBoolean(
            "NAVIGATEUR", "Ouvrir aussi la vue 3D dans le navigateur", True))
        self.addParameter(QgsProcessingParameterBoolean(
            "VUE3D_QGIS", "Ouvrir aussi la vue 3D de QGIS (enregistrez votre projet avant)",
            True))

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    def processAlgorithm(self, parameters, context, feedback):
        gpkg = self.parameterAsString(parameters, "GPKG", context)
        if not Path(gpkg).is_file():
            raise QgsProcessingException("Fichier introuvable.")
        navigateur = self.parameterAsBool(parameters, "NAVIGATEUR", context)
        page = visu.ecrire(Path(gpkg).parent, chaine.environnement_qgis(), feedback) if navigateur else None
        vue.afficher(gpkg, context.project(), feedback)
        if page:
            vue.ouvrir_navigateur(page)
        if self.parameterAsBool(parameters, "VUE3D_QGIS", context):
            vue.ouvrir_vue_qgis(feedback)
        return {}


class OuvrirCityJSON(Base):
    NOM = "ouvrir_cityjson"
    TITRE = "4. Ouvrir un fichier CityJSON dans QGIS"
    AIDE = ("Ouvre n'importe quel fichier CityJSON dans QGIS (carte et vue 3D), "
            "par l'extension « CityJSON Loader », qui doit être installée.\n\n"
            "Les surfaces que la vue 3D de QGIS ne sait pas découper en triangles, "
            "et qui feraient fermer QGIS, sont retirées de la couche (pas du fichier).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            "CITYJSON", "Fichier CityJSON", extension="json"))
        self.addParameter(QgsProcessingParameterBoolean(
            "FOND", "Ajouter l'orthophoto et le relief en fond (téléchargés si besoin)", True))
        self.addParameter(QgsProcessingParameterBoolean(
            "VUE3D_QGIS", "Ouvrir aussi la vue 3D de QGIS (enregistrez votre projet avant)",
            True))

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    def processAlgorithm(self, parameters, context, feedback):
        import processing
        from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
        fichier = self.parameterAsString(parameters, "CITYJSON", context)
        if not Path(fichier).is_file():
            raise QgsProcessingException("Fichier introuvable.")
        if QgsApplication.processingRegistry().algorithmById(
                "cityjsonloader:loadcityjson") is None:
            raise QgsProcessingException(
                "Installez d'abord l'extension « CityJSON Loader » : Extensions > "
                "Installer/Gérer les extensions, puis chercher « CityJSON ».")
        from . import zone3d
        zone3d.retirer()  # nouvelles donnees : l'ancienne zone 3D n'a plus de sens
        projet = QgsProject.instance()
        avant = set(projet.mapLayers())
        processing.run("cityjsonloader:loadcityjson", {
            "INPUT": fichier, "KEEP_PARENT_ATTRIBUTES": True,
            "DIVIDE_BY_OBJECT_TYPE": False, "LOD_AS": 0,
            "LOAD_SEMANTIC_SURFACES": True, "STYLE_BY_SEMANTIC_SURFACES": True,
            "SRID": QgsCoordinateReferenceSystem()}, context=context, feedback=feedback)
        nouvelles = [c for i, c in projet.mapLayers().items()
                     if i not in avant and isinstance(c, QgsVectorLayer)]
        if not nouvelles:
            raise QgsProcessingException("Le CityJSON n'a donné aucune couche.")
        for couche in nouvelles:
            feedback.pushInfo(f"Couche « {couche.name()} » : {couche.featureCount()} surfaces.")
            vue.ecarter_de_couche(couche, feedback)
            if couche.fields().indexOf("surface.type") >= 0:
                vue.styler_surfaces(couche, "surface.type")
        if self.parameterAsBool(parameters, "FOND", context):
            vue.ajouter_fond(Path(fichier).parent, projet, feedback, nouvelles[0])
        if self.parameterAsBool(parameters, "VUE3D_QGIS", context):
            vue.ouvrir_vue_qgis(feedback)
        return {}


class Tuiles3D(Base):
    NOM = "tuiles3d"
    TITRE = "5. 3D Tiles : créer à partir d'un CityJSON et ouvrir"
    AIDE = ("Convertit un CityJSON (LoD 2.2, Lambert-93 ou UTM outre-mer) en 3D Tiles 1.1 sans compression : un dossier "
            "avec tileset.json et des tuiles glTF, identifiant cleabs par bâtiment. "
            "Peut ensuite le charger dans QGIS avec son rendu 3D.\n\n"
            "Décalage vertical : 0 garde les altitudes du fichier (IGN69 en métropole) telles quelles.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("CITYJSON", "Fichier CityJSON", extension="json"))
        self.addParameter(QgsProcessingParameterFolderDestination(
            "SORTIE", "Dossier des 3D Tiles (vide : dossier tuiles3d à côté du CityJSON)",
            optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterNumber(
            "DECALAGE_Z", "Décalage vertical en mètres", QgsProcessingParameterNumber.Double, 0.0))
        self.addParameter(QgsProcessingParameterBoolean("CHARGER", "Charger dans QGIS", True))
        self.addParameter(QgsProcessingParameterBoolean(
            "VUE3D_QGIS", "Ouvrir aussi la vue 3D de QGIS (enregistrez votre projet avant)", False))
        self.addOutput(QgsProcessingOutputFile("TILESET", "tileset.json"))

    def processAlgorithm(self, parameters, context, feedback):
        from . import tuiles3d
        fichier = Path(self.parameterAsString(parameters, "CITYJSON", context))
        if not fichier.is_file():
            raise QgsProcessingException("Fichier introuvable.")
        sortie = self.parameterAsString(parameters, "SORTIE", context)
        if not sortie or sortie == "TEMPORARY_OUTPUT":
            sortie = fichier.parent / "tuiles3d"
        try:
            n = tuiles3d.convertir(fichier, sortie, decalage_z=self.parameterAsDouble(
                parameters, "DECALAGE_Z", context))
        except (ValueError, KeyError) as erreur:
            raise QgsProcessingException(f"CityJSON non convertible : {erreur}")
        self.tileset = Path(sortie) / "tileset.json"
        self.charger = self.parameterAsBool(parameters, "CHARGER", context)
        self.vue_qgis = self.parameterAsBool(parameters, "VUE3D_QGIS", context)
        feedback.pushInfo(f"{n} tuiles détaillées : {self.tileset}")
        return {"TILESET": str(self.tileset)}

    def postProcessAlgorithm(self, context, feedback):
        # fil principal
        if getattr(self, "charger", False):
            vue.charger_tuiles(self.tileset, context.project(), feedback)
            if self.vue_qgis:
                vue.ouvrir_vue_qgis(feedback)
        return {}


class VueNavigateur(Base):
    NOM = "vue_navigateur"
    TITRE = "6. Vue 3D dans le navigateur"
    AIDE = ("Ouvre la vue 3D d'un calcul dans le navigateur : choisissez son fichier "
            "batiments.city.json. La page vue3d.html du même dossier est créée si elle manque "
            "(zones jusqu'à 2500 m de côté).")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile("CITYJSON", "Fichier CityJSON", extension="json"))
        self.addParameter(QgsProcessingParameterBoolean("OUVRIR", "Ouvrir la page dans le navigateur", True))
        self.addOutput(QgsProcessingOutputFile("PAGE", "Page de la vue 3D"))

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    def processAlgorithm(self, parameters, context, feedback):
        dossier = Path(self.parameterAsString(parameters, "CITYJSON", context)).parent
        page = dossier / "vue3d.html"
        if not page.is_file():
            if not (dossier / "batiments.city.json").is_file():
                raise QgsProcessingException("Pas de batiments.city.json dans ce dossier.")
            feedback.pushInfo("Création de la vue navigateur à partir du CityJSON…")
            page = visu.ecrire(dossier, chaine.environnement_qgis(), feedback)
            if page is None:
                raise QgsProcessingException("Vue navigateur non créée (zone trop vaste ou sans 3D).")
        if self.parameterAsBool(parameters, "OUVRIR", context):
            vue.ouvrir_navigateur(page)
        return {"PAGE": str(page)}
