# Tutoriel : premier quartier en 3D

Ce tutoriel reconstruit un carré de 500 m à Saint-Mandé (94), autour du 73 avenue de Paris.
Comptez 3 à 4 minutes de calcul, plus l'installation.

## Étape 1 — Installer l'extension

1. Téléchargez `batiments3d.zip` sur la [page des versions](https://github.com/IGNF-Xavier/qgis_bati3d_roofer/releases).
2. Dans QGIS : **Extensions > Installer/Gérer les extensions > Installer depuis un ZIP**.
3. Choisissez le fichier, puis **Installer l'extension**.
4. Le panneau « Bâtiments 3D » apparaît à droite.

## Étape 2 — Choisir la zone

![Le panneau Bâtiments 3D](img/panneau.png "Le panneau, adresse saisie et options par défaut")

1. Dans le champ d'adresse, tapez `73 avenue de Paris Saint-Mandé` et choisissez la suggestion.
2. Gardez **Carré autour de l'adresse**, côté **500 m**.

## Étape 3 — Choisir les options

| Case | Pour ce tutoriel |
|---|---|
| Orthophoto au sol | cochée |
| Routes (emprise au sol) | cochée |
| Écrire aussi des 3D Tiles | cochée |
| Ouvrir la vue 3D dans le navigateur | cochée |
| Ouvrir la vue 3D de QGIS | au choix, après avoir enregistré le projet |

## Étape 4 — Calculer

Cliquez sur **Calculer**. Le journal du panneau suit les étapes : bâtiments BD TOPO, dalles
LiDAR HD, téléchargement des points, reconstruction par roofer, contrôle. roofer est
téléchargé à la première utilisation.

## Étape 5 — Regarder le résultat

### Dans la carte

![Carte 2D du résultat](img/carte2d.jpg "Bâtiments reconstruits sur l'orthophoto. La zone pixellisée l'est à la source.")

### Dans le navigateur

![Vue 3D dans le navigateur](img/navigateur.jpg "323 bâtiments en 3D sur les 363 de la zone, avec l'orthophoto et les routes")

Glissez pour tourner, clic droit pour vous déplacer, molette pour zoomer. Les cases en haut à
gauche masquent les bâtiments, la photo ou les routes.

### Dans la vue 3D de QGIS avec les 3D Tiles

Dans « Rouvrir un résultat déjà calculé », choisissez le dossier du calcul puis
**3D Tiles dans QGIS**. Ouvrez ensuite la vue 3D : menu **Vue > Vue 3D > Nouvelle vue
cartographique 3D**.

![3D Tiles dans la vue 3D de QGIS](img/vue3d_qgis.png "3D Tiles : toits rouges, murs gris clair")

Dans la vue 3D, ne chargez qu'une représentation à la fois (GeoPackage, CityJSON ou 3D Tiles).

## Étape 6 — Récupérer les fichiers

Le dossier du calcul se trouve dans `Documents\Batiments3D`. Le modèle de référence est
`batiments.city.json` ; les 3D Tiles sont dans `tuiles3d`. Voir
[les fichiers produits](documentation.html#6-fichiers-produits).

## Et ensuite

- Essayer votre propre adresse, ou « Emprise visible dans la carte ».
- Lancer le calcul depuis la [boîte à outils Processing](documentation.html#8-traitements-processing).
- Tout enchaîner jusqu'aux 3D Tiles avec le modèle livré, « Tout enchaîner : bâtiments 3D et 3D Tiles ».
- Modifier les [réglages de roofer](documentation.html#9-paramètres-avancés-de-roofer).
