# Bâtiments 3D (roofer) — extension QGIS

> **Version expérimentale (0.8.0), non officielle.**

**Dernière version : [0.8.0](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/releases/tag/v0.8.0)** · [toutes les versions](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/releases)

Reconstruit en 3D (LoD 2.2) les bâtiments d'une zone à partir de la **BD TOPO** et du
**LiDAR HD** de la Géoplateforme, avec [roofer](https://github.com/3DBAG/roofer), sous Windows
et sans Docker.

![Bâtiments de Saint-Mandé en 3D Tiles dans la vue 3D de QGIS](docs/vue3d_qgis.png)

*3D Tiles produits par l'extension, affichés dans la vue 3D de QGIS (Saint-Mandé).*

**Site** : <https://ignf-xavier.github.io/qgis_bati3d_roofer/> (tutoriel, documentation, captures).



**[Documentation complète](docs/DOCUMENTATION.md)** : installation, calcul, formats, 3D Tiles,
traitements Processing, paramètres et dépannage.

## Installation

Testé sous Windows 11 avec QGIS 3.44.8 et 3.44.16.

1. Télécharger [batiments3d.zip](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/releases/download/v0.8.0/batiments3d.zip) (dernière version : 0.8.0).
2. Dans QGIS : Extensions > Installer/Gérer les extensions > Installer depuis un ZIP.
3. Après une mise à jour, redémarrer QGIS.

roofer est téléchargé au premier calcul.

## Utilisation

**Panneau « Bâtiments 3D »** : saisir une adresse ou prendre l'emprise de la carte, choisir les
options, cliquer sur « Calculer ». Un résultat se rouvre en GeoPackage, CityJSON, 3D Tiles ou
vue navigateur.

**Boîte à outils Processing**, rubrique « Bâtiments 3D » :

| Identifiant | Rôle |
|---|---|
| `batiments3d:installer` | installe ou vérifie roofer |
| `batiments3d:calculer` | calcule une zone (option : écrire aussi des 3D Tiles) |
| `batiments3d:afficher` | rouvre un résultat |
| `batiments3d:ouvrir_cityjson` | ouvre un CityJSON (extension CityJSON Loader requise) |
| `batiments3d:tuiles3d` | convertit un CityJSON en 3D Tiles et le charge dans QGIS |
| `batiments3d:vue_navigateur` | ouvre la vue 3D d'un résultat dans le navigateur |
| `batiments3d:tout_enchainer` | modèle : calcul d'une zone puis 3D Tiles ([documentation](docs/DOCUMENTATION.md#8-traitements-processing)) |

**En ligne de commande**, sans ouvrir QGIS : [`scripts/calculer_zone.py`](scripts/calculer_zone.py)
([mode d'emploi](docs/DOCUMENTATION.md#8-traitements-processing)).

## Fichiers produits

| Fichier | Contenu |
|---|---|
| `batiments.city.json` | modèle de référence (CityJSON 2.0, Lambert-93 ou UTM outre-mer, solides LoD 2.2) |
| `batiments_3d.gpkg` | surfaces 3D pour QGIS |
| `batiments_3d.geojson` | surfaces avec altitudes en WGS84 (le GeoJSON ne porte pas de solides) |
| `tuiles3d/tileset.json` | 3D Tiles 1.1, glTF sans compression (facultatif) |
| `parametres_roofer.txt` | version, options et commande roofer utilisées |

Les 3D Tiles ont des murs gris clair et des toits rouges, et portent l'identifiant `cleabs` de
chaque bâtiment. Les altitudes sont celles des données sources (IGN69 en métropole).
Outre-mer, la projection locale est choisie automatiquement : essayé à La Réunion et en
Guadeloupe ([détail](docs/DOCUMENTATION.md#4-calculer-une-zone)).

## Paramétrage et sources

La chaîne de calcul et son réglage sont repris du dépôt
[ignfab/roofer-with-ignf-datasets](https://github.com/ignfab/roofer-with-ignf-datasets)
(licence MIT, révision `ed56418`) :

| Réglage | Valeur | Source |
|---|---|---|
| Emprises | WFS Géoplateforme, `BDTOPO_V3:batiment` | dépôt IGNfab |
| Dalles LiDAR HD (COPC) | WFS, `IGNF_LIDAR-HD_METADONNEE:metadata` | dépôt IGNfab |
| Zone tampon LiDAR | 10 m | valeur par défaut du dépôt IGNfab (`run.sh`) |
| Classe LiDAR `67` | reclassée en `6` (bâtiment) | dépôt IGNfab, `scripts/build_pdal_pipeline.py` |
| `--h-terrain-strategy` | `buffer_user` | dépôt IGNfab, `scripts/run_workflow.sh` |
| `--h-terrain-attribute` | `altitude_minimale_sol` | idem |
| `--h-roof-attribute` | `altitude_maximale_toit` | idem |
| `--id-attribute` | `cleabs` | idem |
| Autres options de roofer | valeurs par défaut de roofer 1.0.0 | [3DBAG/roofer](https://github.com/3DBAG/roofer) |

- `build_pdal_pipeline.py` est repris du dépôt IGNfab ; sa licence est jointe
  ([LICENSE_ignfab.txt](extension/batiments3d/LICENSE_ignfab.txt)).
- La classe `67` est décrite dans le
  [descriptif de contenu du LiDAR HD](https://geoservices.ign.fr/sites/default/files/2024-09/DC_LiDAR_HD_1-0.pdf).
- Le panneau permet d'ajouter des options de roofer ou un fichier `.toml`.
- Les réglages utilisés par batiment3d.ign.fr ne sont pas repris ici : l'extension suit le dépôt
  IGNfab.

## Contenu du dépôt

| Dossier | Contenu |
|---|---|
| `extension/batiments3d/` | l'extension QGIS |
| `scripts/` | scripts autonomes |
| `comparaison/` | comparaison avec batiment3d.ign.fr ([notice](comparaison/LISEZ-MOI.txt)) et entre deux CityJSON |

## Licence

© 2026 Xavier Thauvin. Distribué sous licence [GNU GPL version 3](LICENSE).
Le fichier `build_pdal_pipeline.py`, repris d'IGNfab, reste sous licence MIT
([texte](extension/batiments3d/LICENSE_ignfab.txt)).

## Crédits

Reconstruction : [roofer](https://github.com/3DBAG/roofer) (3DBAG, GPLv3), téléchargé depuis sa
publication officielle. Chaîne de calcul : IGNfab. Données : IGN (BD TOPO, LiDAR HD, BD ORTHO)
via la Géoplateforme.
