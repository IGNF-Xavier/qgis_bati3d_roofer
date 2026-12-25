"""Chargement du resultat dans QGIS et ouverture de la vue 3D (navigateur)."""
import tempfile
from pathlib import Path

from qgis.core import (Qgis, QgsCoordinateTransform, QgsProcessingException,
                       QgsVectorFileWriter, QgsFillSymbol, QgsProject,
                       QgsRasterDemTerrainProvider, QgsRasterLayer,
                       QgsSingleSymbolRenderer, QgsVectorLayer)
from qgis.PyQt.QtCore import QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QAction
from qgis.utils import iface

STYLE = Path(__file__).with_name("batiments_3d.qml")


def ecarter_de_couche(couche, feedback):
    """Retire d'une couche de polygones les surfaces qui feraient fermer QGIS en 3D.

    Utilise le meme controle que pour le GeoPackage : la couche est exportee dans
    un fichier temporaire, essayee surface par surface dans un processus a part.
    """
    from . import chaine
    if couche.geometryType() != Qgis.GeometryType.Polygon:
        return 0
    ids = sorted(f.id() for f in couche.getFeatures())
    with tempfile.TemporaryDirectory() as dossier:
        gpkg = Path(dossier) / "controle.gpkg"
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        options.layerName = "surfaces"
        resultat = QgsVectorFileWriter.writeAsVectorFormatV3(
            couche, str(gpkg), QgsProject.instance().transformContext(), options)
        if resultat[0] != QgsVectorFileWriter.WriterError.NoError:
            raise RuntimeError(f"Export de contrôle impossible : {resultat[1]}")
        controle = QgsVectorLayer(str(gpkg), "controle", "ogr")
        if controle.featureCount() != len(ids):
            raise RuntimeError("Export de contrôle incomplet.")
        del controle
        fautives = chaine.surfaces_fautives(gpkg, chaine.environnement_qgis(), feedback)
    if fautives:
        couche.dataProvider().deleteFeatures([ids[k - 1] for k in fautives])
        couche.updateExtents()
        couche.triggerRepaint()
        feedback.pushInfo(f"{len(fautives)} surface(s) retirée(s) de « {couche.name()} » : "
                          "elles auraient fait fermer QGIS en vue 3D.")
    return len(fautives)


COULEURS = (("RoofSurface", "Toits", "#c8553d"), ("WallSurface", "Murs", "#e4dfd2"),
            ("GroundSurface", "Sols", "#8a8a8a"))


def styler_surfaces(couche, champ):
    """Style carte et 3D (toits, murs, sols) pour une couche de surfaces semantiques.

    Remplace le style du CityJSON Loader (toits rouge vif, sols noirs, murs presque
    blancs) par celui des GeoPackage de l'extension : couleurs douces et eclairage.
    """
    from qgis._3d import (Qgs3DTypes, QgsPhongMaterialSettings, QgsPolygon3DSymbol,
                          QgsRuleBased3DRenderer)
    from qgis.core import QgsCategorizedSymbolRenderer, QgsRendererCategory
    from qgis.PyQt.QtGui import QColor
    categories = []
    for valeur, libelle, couleur in COULEURS:
        remplir = valeur == "RoofSurface"  # murs et sols : verticaux ou caches vus du dessus
        symbole = QgsFillSymbol.createSimple(
            {"color": couleur, "outline_style": "no", "style": "solid" if remplir else "no"})
        categories.append(QgsRendererCategory(valeur, symbole, libelle))
    couche.setRenderer(QgsCategorizedSymbolRenderer(champ, categories))
    racine = QgsRuleBased3DRenderer.Rule(None)
    for valeur, libelle, couleur in COULEURS:
        symbole = QgsPolygon3DSymbol()
        symbole.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)
        symbole.setCullingMode(Qgs3DTypes.CullingMode.NoCulling)
        matiere = QgsPhongMaterialSettings()
        matiere.setDiffuse(QColor(couleur))
        matiere.setAmbient(QColor(couleur).darker(170))
        matiere.setSpecular(QColor("#101010"))
        symbole.setMaterialSettings(matiere)
        filtre = "\"%s\" = '%s'" % (champ, valeur)
        racine.appendChild(QgsRuleBased3DRenderer.Rule(symbole, filtre, libelle))
    couche.setRenderer3D(QgsRuleBased3DRenderer(racine))
    couche.triggerRepaint()


def ajouter_fond(dossier, projet, feedback, reference=None):
    """Ajoute l'orthophoto, le relief et les routes sous les couches existantes.

    Utilise ortho.tif, mnt.tif et routes.gpkg du dossier s'ils existent. Sinon, pour
    une couche en Lambert-93, telecharge l'orthophoto et le relief sur la Geoplateforme
    (dossier "fond" a cote du fichier).
    """
    from . import chaine, fond, territoires
    dossier = Path(dossier)
    if not (dossier / "ortho.tif").is_file() and reference is not None:
        epsg = next((t.epsg for t in territoires.TERRITOIRES
                     if reference.crs().authid() == f"EPSG:{t.epsg}"), None)
        if epsg is None:
            feedback.pushInfo("Orthophoto non ajoutée : projection des données non prise en charge.")
            return
        e = reference.extent()
        zone = [e.xMinimum() - 10, e.yMinimum() - 10, e.xMaximum() + 10, e.yMaximum() + 10]
        env = chaine.environnement_qgis()
        dossier = dossier / "fond"
        dossier.mkdir(exist_ok=True)
        for titre, nom, fonction in (("relief", "mnt.tif", fond.mnt),
                                     ("orthophoto", "ortho.tif", fond.ortho)):
            if (dossier / nom).is_file():
                continue
            feedback.pushInfo(f"Téléchargement : {titre}...")
            try:
                fonction(zone, dossier, env, feedback, epsg)
            except QgsProcessingException as erreur:
                feedback.reportError(f"{titre} non disponible : {erreur}")
    racine = projet.layerTreeRoot()

    def ajouter(couche, visible=True):
        projet.addMapLayer(couche, False)
        racine.addLayer(couche).setItemVisibilityChecked(visible)

    if (dossier / "routes.gpkg").is_file():
        routes = QgsVectorLayer(str(dossier / "routes.gpkg"), "Routes (emprise)", "ogr")
        routes.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {"color": "255,205,60,140", "outline_style": "no"})))
        ajouter(routes)
    if (dossier / "ortho.tif").is_file():
        ajouter(QgsRasterLayer(str(dossier / "ortho.tif"), "Orthophoto"))
    if (dossier / "mnt.tif").is_file():
        mnt = QgsRasterLayer(str(dossier / "mnt.tif"), "Relief (MNT)")
        ajouter(mnt, False)
        relief = QgsRasterDemTerrainProvider()
        relief.setLayer(mnt)
        projet.elevationProperties().setTerrainProvider(relief)
        feedback.pushInfo("Orthophoto et relief ajoutés en fond.")


def ouvrir_vue_qgis(feedback):
    """Ouvre la vue 3D de QGIS comme le menu Vue > Vue 3D > Nouvelle vue cartographique 3D."""
    if iface is None:
        return
    action = iface.mainWindow().findChild(QAction, "mActionNew3DMapCanvas")
    if action is None or not action.isEnabled():
        feedback.pushInfo("Ouvrez la vue 3D par le menu Vue > Vue 3D.")
        return
    from . import zone3d
    zone3d.limiter_si_trop_grand(iface.mapCanvas(), feedback)  # jamais plus de 1 km en 3D
    QTimer.singleShot(1500, action.trigger)  # apres la fin du traitement


def charger(batiments, dossier, projet, feedback):
    """Un groupe : batiments, routes, ortho, puis le relief (masque)."""
    groupe = projet.layerTreeRoot().insertGroup(0, batiments.name())

    def ajouter(couche, visible=True):
        projet.addMapLayer(couche, False)
        groupe.addLayer(couche).setItemVisibilityChecked(visible)

    ajouter(batiments)
    if (dossier / "routes.gpkg").is_file():
        routes = QgsVectorLayer(str(dossier / "routes.gpkg"), "Routes (emprise)", "ogr")
        routes.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {"color": "255,205,60,140", "outline_style": "no"})))
        ajouter(routes)
    if (dossier / "ortho.tif").is_file():
        ajouter(QgsRasterLayer(str(dossier / "ortho.tif"), "Orthophoto"))
    if (dossier / "mnt.tif").is_file():
        mnt = QgsRasterLayer(str(dossier / "mnt.tif"), "Relief (MNT)")
        ajouter(mnt, False)
        relief = QgsRasterDemTerrainProvider()
        relief.setLayer(mnt)
        projet.elevationProperties().setTerrainProvider(relief)
        feedback.pushInfo("Le relief du projet est celui de cette zone.")


def passer_en_metres(projet, systeme, feedback):
    """Met le projet dans la projection des données (la vue 3D a besoin de mètres).

    En métropole, un projet déjà en mètres est laissé tel quel ; outre-mer, il est toujours
    changé : le Lambert-93 ou le Web Mercator y déforment trop.
    """
    outre_mer = systeme.authid() != "EPSG:2154" and projet.crs() != systeme
    if not projet.mapLayers() or projet.crs().isGeographic() or outre_mer:
        projet.setCrs(systeme)
        nom = "Lambert-93" if systeme.authid() == "EPSG:2154" else systeme.authid()
        feedback.pushInfo(f"Projet passé en {nom}.")


def afficher(gpkg, projet, feedback):
    """Charge le resultat dans la carte QGIS (2D)."""
    from . import zone3d
    zone3d.retirer()  # nouvelles donnees : l'ancienne zone 3D n'a plus de sens
    projet = projet or QgsProject.instance()
    couche = QgsVectorLayer(gpkg, f"Bâtiments 3D - {Path(gpkg).parent.name}", "ogr")
    if not couche.isValid():
        feedback.reportError(f"Impossible de lire {gpkg}")
        return
    couche.loadNamedStyle(str(STYLE))
    passer_en_metres(projet, couche.crs(), feedback)
    charger(couche, Path(gpkg).parent, projet, feedback)
    if iface is None:
        return
    emprise = QgsCoordinateTransform(
        couche.crs(), projet.crs(), projet).transformBoundingBox(couche.extent())
    iface.mapCanvas().setExtent(emprise)
    iface.mapCanvas().refresh()


def charger_tuiles(tileset, projet, feedback):
    """Charge un tileset 3D Tiles avec un rendu 3D (sans lui, la vue 3D ne montre que le dessin 2D)."""
    from qgis._3d import QgsTiledSceneLayer3DRenderer
    from qgis.core import QgsCoordinateReferenceSystem, QgsTiledSceneLayer
    from . import territoires, zone3d
    zone3d.retirer()
    projet = projet or QgsProject.instance()
    tileset = Path(tileset)
    couche = QgsTiledSceneLayer(str(tileset), f"3D Tiles - {tileset.parent.parent.name}", "cesiumtiles")
    if not couche.isValid():
        feedback.reportError(f"QGIS ne lit pas {tileset}")
        return
    rendu = QgsTiledSceneLayer3DRenderer()
    rendu.setLayer(couche)
    couche.setRenderer3D(rendu)
    geo = QgsCoordinateTransform(couche.crs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                 projet).transformBoundingBox(couche.extent()).center()
    t = territoires.a_la_position(geo.x(), geo.y())
    passer_en_metres(projet, QgsCoordinateReferenceSystem(f"EPSG:{t.epsg if t else 2154}"), feedback)
    projet.addMapLayer(couche)
    if iface is None:
        return
    emprise = QgsCoordinateTransform(
        couche.crs(), projet.crs(), projet).transformBoundingBox(couche.extent())
    iface.mapCanvas().setExtent(emprise)
    iface.mapCanvas().refresh()


def ouvrir_navigateur(page):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(page)))
