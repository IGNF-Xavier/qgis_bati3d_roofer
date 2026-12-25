# Documentation — Bâtiments 3D (roofer)

Tutoriel en vidéo (sous-titrée) : <https://ignf-xavier.github.io/qgis_bati3d_roofer/video.html>

> Version expérimentale, non officielle.

- [1. Principe](#1-principe)
- [2. Prérequis](#2-prérequis)
- [3. Installation](#3-installation)
- [4. Calculer une zone](#4-calculer-une-zone)
- [5. Voir les résultats](#5-voir-les-résultats)
- [6. Fichiers produits](#6-fichiers-produits)
- [7. 3D Tiles](#7-3d-tiles)
- [8. Traitements Processing](#8-traitements-processing)
- [9. Paramètres avancés de roofer](#9-paramètres-avancés-de-roofer)
- [10. Scripts de comparaison](#10-scripts-de-comparaison)
- [11. En cas de problème](#11-en-cas-de-problème)

## 1. Principe

![Bâtiments en 3D dans QGIS](vue3d_qgis.png)

| Étape | Outil | Donnée |
|---|---|---|
| Emprises des bâtiments | service WFS de la Géoplateforme | BD TOPO |
| Nuage de points | PDAL (fourni avec QGIS) | LiDAR HD (COPC) |
| Reconstruction des toits et des murs | roofer 1.0.0 | emprises et points |
| Affichage | QGIS et navigateur | CityJSON, GeoPackage, 3D Tiles |

Le calcul se fait sur votre poste. La Géoplateforme fournit les données d'entrée.

Les sources de chaque réglage sont listées dans le
[README](../README.md#paramétrage-et-sources).

## 2. Prérequis

- Windows 11, 64 bits.
- QGIS 3.44 installé avec l'installateur de <https://qgis.org> (testé : 3.44.8 et 3.44.16).
- Accès à `data.geopf.fr`, `github.com` et `cdn.jsdelivr.net`.
- Un navigateur récent.
- 1 Go libre, davantage pour les grandes zones.
- Une zone couverte par le LiDAR HD.

Ni Docker ni installation de Python.

## 3. Installation

1. Télécharger `batiments3d.zip` depuis la
   [page des versions](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/releases).
2. QGIS : **Extensions > Installer/Gérer les extensions > Installer depuis un ZIP**.
3. Le panneau « Bâtiments 3D » apparaît à droite ; un bouton de la barre d'outils l'affiche ou
   le masque.
4. roofer (13 Mo) est téléchargé au premier calcul.

Après une mise à jour, redémarrer QGIS.

## 4. Calculer une zone

1. **Adresse** : saisir et choisir une suggestion.
2. **Zone** : « Carré autour de l'adresse » (500 m conseillés) ou « Emprise visible dans la
   carte ».
3. **Options** : orthophoto, routes, 3D Tiles, ouverture des vues 3D.
4. **Calculer**. QGIS reste utilisable ; « Annuler » arrête le calcul.

| Zone | Ordre de grandeur |
|---|---|
| 500 m en ville | 3 à 4 minutes |
| 4,2 × 3,2 km | environ 45 minutes |
| 4,8 × 3,8 km | environ 2 heures |

Les durées dépendent surtout du téléchargement du LiDAR et du nombre de bâtiments.
La limite est de 5000 m de côté.

### Métropole et outre-mer

La projection est choisie automatiquement selon l'emplacement de la zone ; tous les fichiers
sont produits dans cette projection (le GeoJSON reste en WGS84).

| Territoire | Projection | Essayé |
|---|---|---|
| Métropole | Lambert-93 (EPSG:2154) | calcul complet |
| La Réunion | EPSG:2975 | calcul complet à Saint-Denis |
| Guadeloupe | EPSG:5490 | calcul complet à Pointe-à-Pitre |
| Martinique | EPSG:5490 | pas de LiDAR HD à Fort-de-France |
| Guyane | EPSG:2972 | pas de LiDAR HD à Cayenne |
| Mayotte | EPSG:4471 | pas de LiDAR HD à Mamoudzou |

Sans LiDAR HD sur la zone, le calcul s'arrête avec le message « Pas de LiDAR HD sur cette
zone » (état au 25 décembre 2026 aux points cités).

**Règle de zone** : tout bâtiment qui touche la zone est inclus en entier.

## 5. Voir les résultats

Rubrique « Rouvrir un résultat déjà calculé » : choisir un dossier, puis un bouton.

| Bouton | Effet |
|---|---|
| Couches QGIS (GeoPackage) | bâtiments, orthophoto, relief et routes |
| Vue 3D dans le navigateur | ouvre `vue3d.html` (zones jusqu'à 2500 m de côté) |
| CityJSON dans QGIS | ouvre le modèle avec l'extension « CityJSON Loader » |
| 3D Tiles dans QGIS | convertit le CityJSON et charge les tuiles |

Dans la vue 3D de QGIS, ne charger qu'une seule de ces représentations à la fois, sinon les
bâtiments sont en double. Enregistrer le projet avant d'ouvrir une vue 3D.

**Zone 3D** : pour le GeoPackage et le CityJSON, la vue 3D est limitée à un carré de 1 km.
« Choisir la zone 3D d'un clic sur la carte » déplace ce carré ; « Retirer la limite » le
supprime.

**Navigateur** : glisser pour tourner, clic droit pour se déplacer, molette pour zoomer.

## 6. Fichiers produits

Un dossier par calcul, par défaut dans `Documents\Batiments3D`.

| Fichier | Contenu |
|---|---|
| `batiments.city.json` | **modèle de référence** : CityJSON 2.0, Lambert-93 ou UTM outre-mer, solides LoD 2.2, attributs BD TOPO |
| `batiments_3d.gpkg` | les mêmes surfaces pour QGIS |
| `batiments_3d.geojson` | surfaces avec altitudes, WGS84 |
| `tuiles3d\tileset.json` | 3D Tiles (si demandés) |
| `vue3d.html` | vue 3D pour le navigateur |
| `ortho.tif`, `mnt.tif`, `routes.gpkg` | fonds |
| `controle_cityjson.txt` | contrôle de complétude |
| `parametres_roofer.txt` | version, options et commande utilisées |
| `zone.json` | zone demandée |

**Quel format choisir ?**

- **CityJSON** : le modèle complet, avec solides et types de surfaces.
- **GeoPackage** : le plus simple à manipuler dans QGIS.
- **GeoJSON** : échange avec des outils web ; il porte des surfaces avec altitudes, pas des solides.
- **3D Tiles** : diffusion et visualisation 3D.

**Complétude** : le CityJSON est comparé aux bâtiments BD TOPO téléchargés. Les bâtiments que le
LiDAR ne permet pas de reconstruire y figurent avec leur seule emprise.

## 7. 3D Tiles

Format de diffusion 3D : un index `tileset.json` et des tuiles glTF.

- 3D Tiles 1.1, glTF 2.0 sans compression.
- Murs gris clair, toits rouges.
- Identifiant `cleabs` de chaque bâtiment écrit dans les tuiles.
- Altitudes des données sources (IGN69 en métropole, système local outre-mer).

Trois accès : la case « Écrire aussi des 3D Tiles » avant un calcul, le bouton « 3D Tiles dans
QGIS », ou le traitement `batiments3d:tuiles3d`. Le chargement par l'extension ajoute à la couche
son rendu 3D ; un projet en degrés passe en Lambert-93 (outre-mer, le projet passe
dans la projection locale). Les triangles gris sur la carte 2D sont
normaux.

## 8. Traitements Processing

Boîte à outils, rubrique « Bâtiments 3D ». Le panneau s'appuie sur ces traitements (calcul,
réouverture d'un résultat, vue navigateur, CityJSON, 3D Tiles, installation).

### Modèle « Tout enchaîner » (`batiments3d:tout_enchainer`)

Un modèle Processing livré avec l'extension enchaîne le calcul d'une zone puis la création des
3D Tiles. Dans la boîte à outils : « Bâtiments 3D » > « Modèle » > « Tout enchaîner : bâtiments 3D
et 3D Tiles ».

![Boîte de dialogue du modèle](modele_dialogue.png)

| Paramètre | Rôle | Défaut |
|---|---|---|
| `adresse` | adresse ou lieu | vide |
| `cote` | côté du carré autour de l'adresse (m) | 500 |
| `emprise` | emprise, si l'adresse est vide | — |
| `dossier` | dossier des résultats | à choisir |
| `routes` | emprise des routes | oui |
| `decalage_z` | décalage vertical des 3D Tiles (m) | 0 |

Résultat : un sous-dossier daté avec le CityJSON, le GeoPackage, le GeoJSON, la page
`vue3d.html` et les 3D Tiles (`tuiles3d`). Les couches sont chargées dans le projet ; le modèle
n'ouvre pas de vue 3D.

Exemple dans la console Python de QGIS :

```python
processing.run("batiments3d:tout_enchainer",
               {"adresse": "73 avenue de Paris, Saint-Mandé", "cote": 500,
                "dossier": r"C:\chemin\resultats", "routes": True, "decalage_z": 0})
```

Pour l'adapter : dans le Modeleur de QGIS, « Modèle » > « Ouvrir un modèle », choisir
`tout_enchainer.model3` dans le dossier de l'extension, puis l'enregistrer sous un autre nom.

![Le modèle dans le Modeleur](modeleur.png)

### `batiments3d:calculer`

| Paramètre | Rôle | Défaut |
|---|---|---|
| `ADRESSE` | adresse ou lieu | vide |
| `COTE` | côté du carré (m), 100 à 5000 | 500 |
| `EMPRISE` | emprise, si l'adresse est vide | — |
| `DOSSIER` | dossier des résultats | `Documents\Batiments3D` |
| `ORTHO` | orthophoto au sol | oui |
| `ROUTES` | emprise des routes | non |
| `TUILES` | écrire aussi des 3D Tiles | non |
| `VUE3D` | ouvrir la vue navigateur | oui |
| `VUE3D_QGIS` | ouvrir la vue 3D de QGIS | oui |
| `ROOFER_OPTIONS`, `ROOFER_CONFIG` | réglages avancés | vides |

Sorties : `CITYJSON`, `GPKG`, `GEOJSON`.

### Autres traitements

| Identifiant | Paramètres |
|---|---|
| `batiments3d:installer` | aucun |
| `batiments3d:afficher` | `GPKG`, `NAVIGATEUR`, `VUE3D_QGIS` |
| `batiments3d:ouvrir_cityjson` | `CITYJSON`, `FOND`, `VUE3D_QGIS` |
| `batiments3d:tuiles3d` | `CITYJSON`, `SORTIE`, `DECALAGE_Z`, `CHARGER`, `VUE3D_QGIS` |
| `batiments3d:vue_navigateur` | `CITYJSON`, `OUVRIR` |

Exemple dans la console Python de QGIS :

```python
processing.run("batiments3d:tuiles3d",
               {"CITYJSON": r"C:\chemin\batiments.city.json", "CHARGER": True})
```

### En ligne de commande, sans ouvrir QGIS

Le script [`scripts/calculer_zone.py`](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/blob/main/scripts/calculer_zone.py) exécute le même modèle depuis
un terminal. Il ne fait pas partie du ZIP de l'extension : télécharger
[les sources du dépôt](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/archive/refs/heads/main.zip),
les décompresser, puis, depuis le dossier obtenu, dans PowerShell :

```powershell
& "C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" scripts\calculer_zone.py --adresse "73 avenue de Paris, Saint-Mandé" --cote 500 --dossier C:\resultats
```

Adapter le chemin à la version de QGIS installée (essayé avec QGIS 3.44.16).

| Argument | Rôle | Défaut |
|---|---|---|
| `--adresse` | adresse ou lieu ; un carré est pris autour | — |
| `--emprise XMIN YMIN XMAX YMAX` | emprise en mètres, à la place de l'adresse | — |
| `--epsg` | projection de `--emprise` (par exemple 2975 à La Réunion) | 2154 |
| `--cote` | côté du carré autour de l'adresse (m), 100 à 5000 | 500 |
| `--dossier` | dossier des résultats (créé au besoin) | obligatoire |
| `--sans-routes` | ne pas ajouter les routes | routes ajoutées |
| `--decalage-z` | décalage vertical des 3D Tiles (m) | 0 |

Les résultats sont ceux du modèle, sans projet QGIS ni vue 3D ouverte. Code de sortie : `0` si
tout va bien, `1` si le calcul échoue, `2` si les arguments sont refusés. roofer est rangé dans
le profil QGIS `default` ; la variable d'environnement `BATIMENTS3D_OUTILS` permet de choisir un
autre dossier.

## 9. Paramètres avancés de roofer

Cocher « Paramètres avancés de roofer » :

- **Options** : options de roofer séparées par des espaces, par exemple
  `--lod11-fallback-planes 900`. Elles remplacent celles de l'extension en cas de recoupement.
- **Fichier de configuration** : un fichier `.toml` de roofer.
- **Voir les options de roofer** : liste complète et valeurs par défaut.

Les options d'aide ou de version et `--no-lod22` sont refusées. Chaque calcul garde son réglage
dans `parametres_roofer.txt`.

## 10. Scripts de comparaison

Dans le dossier [`comparaison`](../comparaison) :

- comparaison avec batiment3d.ign.fr, réglages dans `parametres.toml`
  ([notice](../comparaison/LISEZ-MOI.txt)) ;
- `comparer_cityjson.py` : comparaison de deux CityJSON, bâtiment par bâtiment.

## 11. En cas de problème

| Message ou symptôme | Que faire |
|---|---|
| « Visual C++ » | installer <https://aka.ms/vs/17/release/vc_redist.x64.exe> |
| « Erreur réseau » | vérifier la connexion et le proxy de Windows |
| « Pas de LiDAR HD sur cette zone » | la zone n'est pas couverte |
| Extension signalée « corrompue » | réinstaller la dernière version et redémarrer QGIS |
| Bâtiments en double en 3D | ne garder qu'une représentation chargée |

Pour signaler un problème : [tickets du dépôt](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/issues),
avec le message affiché dans le journal du panneau.
