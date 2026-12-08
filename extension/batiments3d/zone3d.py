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

from .chaine import COTE_3D

L93 = QgsCoordinateReferenceSystem("EPSG:2154")
_cadre = {"bande": None}


def carre_autour(point_l93, cote):
    d = min(cote, COTE_3D) / 2
    return QgsRectangle(point_l93.x() - d, point_l93.y() - d,
                        point_l93.x() + d, point_l93.y() + d)


def _vers_carte(rect_l93, canvas):
    t = QgsCoordinateTransform(L93, canvas.mapSettings().destinationCrs(), QgsProject.instance())
    return t.transformBoundingBox(rect_l93)


def style_bande(bande, plein):
    bande.setColor(QColor(230, 90, 30, 255))
    bande.setFillColor(QColor(230, 90, 30, 40 if plein else 0))
    bande.setWidth(3)


def effacer_cadre():
    if _cadre["bande"] is not None:
        _cadre["bande"].reset(Qgis.GeometryType.Polygon)
        _cadre["bande"] = None


def definir(rect_l93, canvas):
    """Fixe la zone 3D, la dessine sur la carte et cadre la carte dessus."""
    QgsProject.instance().viewSettings().setPresetFullExtent(
        QgsReferencedRectangle(rect_l93, L93))
    rect_carte = _vers_carte(rect_l93, canvas)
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
    """Zone 3D en cours (QgsRectangle en Lambert-93) ou None."""
    r = QgsProject.instance().viewSettings().presetFullExtent()
    if r.isNull():
        return None
    t = QgsCoordinateTransform(r.crs(), L93, QgsProject.instance())
    return t.transformBoundingBox(r)


def limiter_si_trop_grand(canvas, feedback):
    """Si les couches chargees depassent 1 km de cote, limite la vue 3D au centre."""
    projet = QgsProject.instance()
    if not projet.viewSettings().presetFullExtent().isNull():
        return
    e = projet.viewSettings().fullExtent()
    if e.isNull() or e.isEmpty():
        return
    r = QgsCoordinateTransform(e.crs(), L93, projet).transformBoundingBox(e)
    if max(r.width(), r.height()) > COTE_3D:
        definir(carre_autour(r.center(), COTE_3D), canvas)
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
        self.apres = apres        # fonction(rect_l93) appelee au clic
        self.bande = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
        style_bande(self.bande, plein=True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def rect_sous(self, point_carte):
        t = QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(), L93,
                                   QgsProject.instance())
        return carre_autour(t.transform(point_carte), self.cote())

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
