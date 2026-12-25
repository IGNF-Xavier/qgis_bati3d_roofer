"""La projection en mètres à utiliser selon le territoire : métropole ou outre-mer.

Module sans dépendance à QGIS : il sert aussi à l'écriture des 3D Tiles.
"""
import math
import re
from collections import namedtuple

Territoire = namedtuple("Territoire", "nom epsg cadre mnt nodata utm")
# cadre = (lon_min, lat_min, lon_max, lat_max) ; mnt = couche WMS du relief ; utm = (zone, sud) ou None

_MNT = "IGNF_LIDAR-HD_MNT_ELEVATION.ELEVATIONGRIDCOVERAGE."
TERRITOIRES = (
    Territoire("Métropole", 2154, ((-5.6, 41.2, 9.8, 51.3),), _MNT + "LAMB93", -99999, None),
    Territoire("Antilles", 5490, ((-61.9, 15.8, -60.9, 16.6), (-61.3, 14.3, -60.7, 14.95)),
               _MNT + "WGS84G", -9999, (20, False)),
    Territoire("Guyane", 2972, ((-54.7, 2.0, -51.5, 5.9),), _MNT + "WGS84G", -9999, (22, False)),
    Territoire("La Réunion", 2975, ((55.1, -21.5, 55.9, -20.8),), _MNT + "RGR92UTM40S", -9999,
               (40, True)),
    Territoire("Mayotte", 4471, ((44.9, -13.1, 45.4, -12.5),), _MNT + "WGS84G", -9999, (38, True)),
)
PRIS_EN_CHARGE = "métropole, Guadeloupe, Martinique, Guyane, La Réunion, Mayotte"


def a_la_position(lon, lat):
    """Territoire contenant le point (degrés), ou None."""
    for t in TERRITOIRES:
        if any(x1 <= lon <= x2 and y1 <= lat <= y2 for x1, y1, x2, y2 in t.cadre):
            return t
    return None


def par_epsg(epsg):
    for t in TERRITOIRES:
        if t.epsg == int(epsg):
            return t
    raise ValueError(f"projection EPSG:{epsg} non prise en charge")


def epsg_du_cityjson(ville):
    """Code EPSG de metadata.referenceSystem ; 2154 si absent."""
    reference = str((ville.get("metadata") or {}).get("referenceSystem") or "")
    trouve = re.search(r"(\d+)\s*$", reference)
    return int(trouve.group(1)) if trouve else 2154


# --- UTM -> geographiques (ellipsoide GRS80, series de Snyder) --------------------

_A, _F, _K0 = 6378137.0, 1 / 298.257222101, 0.9996
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_E1 = (1 - math.sqrt(1 - _E2)) / (1 + math.sqrt(1 - _E2))


def utm_vers_geo(x, y, zone, sud):
    """(longitude, latitude) en radians, convergence des méridiens et facteur d'échelle."""
    x, y = x - 500000.0, y - (10000000.0 if sud else 0.0)
    mu = y / _K0 / (_A * (1 - _E2 / 4 - 3 * _E2 ** 2 / 64 - 5 * _E2 ** 3 / 256))
    p = (mu + (3 * _E1 / 2 - 27 * _E1 ** 3 / 32) * math.sin(2 * mu)
         + (21 * _E1 ** 2 / 16 - 55 * _E1 ** 4 / 32) * math.sin(4 * mu)
         + 151 * _E1 ** 3 / 96 * math.sin(6 * mu) + 1097 * _E1 ** 4 / 512 * math.sin(8 * mu))
    s, c, tg = math.sin(p), math.cos(p), math.tan(p)
    c1, t1 = _EP2 * c * c, tg * tg
    n1 = _A / math.sqrt(1 - _E2 * s * s)
    r1 = _A * (1 - _E2) / (1 - _E2 * s * s) ** 1.5
    d = x / (n1 * _K0)
    lat = p - n1 * tg / r1 * (
        d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * _EP2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * _EP2 - 3 * c1 ** 2) * d ** 6 / 720)
    dlon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6
            + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * _EP2 + 24 * t1 ** 2) * d ** 5 / 120) / c
    lon = math.radians(zone * 6 - 183) + dlon
    convergence = math.atan(math.tan(dlon) * math.sin(lat))
    a2 = (dlon * math.cos(lat)) ** 2
    echelle = _K0 * (1 + a2 / 2 * (1 + _EP2 * math.cos(lat) ** 2))
    return lon, lat, convergence, echelle
