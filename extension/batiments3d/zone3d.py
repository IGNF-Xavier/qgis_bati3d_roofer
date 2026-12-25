"""Zone 3D : limite la vue 3D de QGIS a un carre de 1 km choisi d'un clic sur la carte.

QGIS 3.44 prend l'etendue d'une nouvelle vue 3D dans l'« emprise complete » des reglages
du projet, et place la camera sur l'emprise visible de la carte 2D. En fixant cette
emprise sur un carre, la vue 3D ne charge que ce carre, quelle que soit la surface des
couches chargees. Aucun appel a l'interieur de la vue 3D n'est necessaire.
"""
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsProject, QgsRectangle, QgsReferencedRectangle)
from qgis.gui import QgsMapToolEmitPoint, QgsRubberBand
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from . import territoires
from .chaine import COTE_3D

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
_cadre = {"bande": None}


def systeme_local(point, crs):
    """Projection en mètres du territoire où tombe le point (Lambert-93 hors territoires connus)."""
    geo = QgsCoordinateTransform(crs, WGS84, QgsProject.instance()).transform(point)
    t = territoires.a_la_position(geo.x(), geo.y())
    return QgsCoordinateReferenceSystem(f"EPSG:{t.epsg if t else 2154}")


def carre_autour(point, cote, crs):
    """Carré de côté donné (limité à 1 km) autour d'un point exprimé dans la projection crs."""
    d = min(cote, COTE_3D) / 2
    return QgsReferencedRectangle(
        QgsRectangle(point.x() - d, point.y() - d, point.x() + d, point.y() + d), crs)


def _vers_carte(rect, canvas):
    t = QgsCoordinateTransform(rect.crs(), canvas.mapSettings().destinationCrs(),
                               QgsProject.instance())
    return t.transformBoundingBox(rect)


def style_bande(bande, plein):
    bande.setColor(QColor(230, 90, 30, 255))
    bande.setFillColor(QColor(230, 90, 30, 40 if plein else 0))
    bande.setWidth(3)


def effacer_cadre():
    if _cadre["bande"] is not None:
        _cadre["bande"].reset(Qgis.GeometryType.Polygon)
        _cadre["bande"] = None


def definir(rect, canvas):
    """Fixe la zone 3D, la dessine sur la carte et cadre la carte dessus."""
    QgsProject.instance().viewSettings().setPresetFullExtent(rect)
    rect_carte = _vers_carte(rect, canvas)
    effacer_cadre()
    bande = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
    style_bande(bande, plein=False)
    bande.setToGeometry(QgsGeometry.fromRect(rect_carte), None)
    _cadre["bande"] = bande
    canvas.setExtent(rect_carte.buffered(max(rect_carte.width(), rect_carte.height()) * 0.05))
    canvas.refresh()


def retirer():
    QgsProject.instance().viewSettings().setPresetFullExtent(QgsReferencedRectangle())
    effacer_cadre()


def actuelle():
    """Zone 3D en cours (QgsReferencedRectangle en mètres) ou None."""
    r = QgsProject.instance().viewSettings().presetFullExtent()
    if r.isNull():
        return None
    local = systeme_local(r.center(), r.crs())
    t = QgsCoordinateTransform(r.crs(), local, QgsProject.instance())
    return QgsReferencedRectangle(t.transformBoundingBox(r), local)


def limiter_si_trop_grand(canvas, feedback):
    """Si les couches chargees depassent 1 km de cote, limite la vue 3D au centre."""
    projet = QgsProject.instance()
    if not projet.viewSettings().presetFullExtent().isNull():
        return
    e = projet.viewSettings().fullExtent()
    if e.isNull() or e.isEmpty():
        return
    local = systeme_local(e.center(), e.crs())
    r = QgsCoordinateTransform(e.crs(), local, projet).transformBoundingBox(e)
    if max(r.width(), r.height()) > COTE_3D:
        definir(carre_autour(r.center(), COTE_3D, local), canvas)
        feedback.pushInfo(
            f"Les couches dépassent {COTE_3D} m : la vue 3D est limitée à un carré de "
            f"{COTE_3D} m au centre. Pour la déplacer, utilisez « Choisir la zone 3D » "
            "dans le panneau Bâtiments 3D.")


class OutilZone3D(QgsMapToolEmitPoint):
    """Un clic sur la carte 2D : carre de cote donne centre sur le clic."""

    def __init__(self, canvas, cote, apres):
        super().__init__(canvas)
        self.canvas = canvas
        self.cote = cote          # fonction renvoyant le cote voulu (m)
        self.apres = apres        # fonction(rect) appelee au clic
        self.bande = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
        style_bande(self.bande, plein=True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def rect_sous(self, point_carte):
        carte = self.canvas.mapSettings().destinationCrs()
        local = systeme_local(point_carte, carte)
        t = QgsCoordinateTransform(carte, local, QgsProject.instance())
        return carre_autour(t.transform(point_carte), self.cote(), local)

    def canvasMoveEvent(self, evenement):
        rect = self.rect_sous(self.toMapCoordinates(evenement.pos()))
        self.bande.setToGeometry(QgsGeometry.fromRect(_vers_carte(rect, self.canvas)), None)

    def canvasReleaseEvent(self, evenement):
        if evenement.button() != Qt.MouseButton.LeftButton:
            return
        self.apres(self.rect_sous(self.toMapCoordinates(evenement.pos())))

    def deactivate(self):
        self.bande.reset(Qgis.GeometryType.Polygon)
        super().deactivate()
