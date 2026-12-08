from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import Qt

from .panneau import Panneau
from .provider import Fournisseur

MENU = "Bâtiments 3D"


class Batiments3D:
    """Un seul bouton : le panneau « Bâtiments 3D ». Les traitements restent aussi
    disponibles dans la boite a outils Processing."""

    def __init__(self, iface):
        self.iface = iface
        self.fournisseur = None
        self.panneau = None
        self.barre = None
        self.action = None

    def initProcessing(self):
        self.fournisseur = Fournisseur()
        QgsApplication.processingRegistry().addProvider(self.fournisseur)

    def initGui(self):
        self.initProcessing()
        self.panneau = Panneau(self.iface)
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.panneau)
        self.action = self.panneau.toggleViewAction()
        self.action.setText("Bâtiments 3D")
        self.action.setIcon(QgsApplication.getThemeIcon("/mActionNew3DMap.svg"))
        self.barre = self.iface.addToolBar(MENU)
        self.barre.setObjectName("Batiments3DBarre")
        self.barre.addAction(self.action)
        self.barre.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.iface.addPluginToMenu(MENU, self.action)
        reglages = QgsSettings()
        if not reglages.value("batiments3d/panneau_vu", False, type=bool):
            self.panneau.show()  # a la premiere installation seulement
            reglages.setValue("batiments3d/panneau_vu", True)

    def unload(self):
        if self.panneau is not None:
            self.panneau.annuler()
            self.iface.removeDockWidget(self.panneau)
            self.panneau.deleteLater()
            self.panneau = None
        if self.action is not None:
            self.iface.removePluginMenu(MENU, self.action)
            self.action = None
        if self.barre is not None:
            self.barre.deleteLater()
            self.barre = None
        if self.fournisseur is not None:
            QgsApplication.processingRegistry().removeProvider(self.fournisseur)
            self.fournisseur = None
