# Notes de version

## 0.8.0 — 25 décembre 2026 — version expérimentale

- Outre-mer : la projection locale est choisie selon la zone (2975, 5490, 2972, 4471) au lieu d'imposer le Lambert-93, pour le calcul, les fonds, la zone 3D et les 3D Tiles. Essayé à La Réunion et en Guadeloupe.
- Hors territoires pris en charge, un message le dit.
- Script `scripts/calculer_zone.py` : calcul d'une zone et 3D Tiles en ligne de commande, sans ouvrir QGIS.

## 0.7.0 — 25 décembre 2026 — version expérimentale

- Modèle Processing « Tout enchaîner : bâtiments 3D et 3D Tiles » (`tout_enchainer.model3`) : adresse ou emprise, calcul puis 3D Tiles.
- Nouveau traitement « 6. Vue 3D dans le navigateur » ; « 3. Voir des bâtiments en 3D » a une option pour ne pas ouvrir le navigateur.
- Les boutons « Couches QGIS (GeoPackage) » et « Vue 3D dans le navigateur » du panneau passent par les traitements.

## 0.6.3 — 25 décembre 2026 — version expérimentale

- « Plus… > Aide (notice) » ouvre la notice (elle n'était pas dans le dossier de l'extension).

## 0.6.2 — 25 décembre 2026 — version expérimentale

- Le panneau « Bâtiments 3D » a un ascenseur : il n'agrandit plus la fenêtre de QGIS au-delà de l'écran.
- Notice : durée de calcul corrigée (3 à 4 minutes pour 500 m en ville).

## 0.6.1 — 8 décembre 2026 — version expérimentale

- Ajout de la licence GNU GPL version 3.

## 0.6.0 — 8 décembre 2026 — version expérimentale

- Reconstruction LoD 2.2 d'une zone (BD TOPO, LiDAR HD, roofer 1.0.0), sous Windows sans Docker.
- Panneau « Bâtiments 3D » et traitements Processing.
- Sorties CityJSON, GeoPackage, GeoJSON et 3D Tiles.
- Affichage dans la vue 3D de QGIS et dans le navigateur.
- Paramètres avancés de roofer.
- Scripts de comparaison avec batiment3d.ign.fr et entre deux CityJSON.

Testé sous Windows 11 avec QGIS 3.44.8 et 3.44.16.
