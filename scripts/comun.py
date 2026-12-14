"""Funciones compartidas por los agentes recolectores."""
import json
import math
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CDMX = ZoneInfo("America/Mexico_City")


def limpiar(obj):
    """Quita NaN/inf (JSON invalido) y redondea decimales."""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return round(obj, 4)
    if isinstance(obj, dict):
        return {str(k): limpiar(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [limpiar(v) for v in obj]
    return obj


def guardar(nombre, datos):
    os.makedirs("data", exist_ok=True)
    datos = dict(datos)
    datos["generado_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ruta = os.path.join("data", nombre)
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(limpiar(datos), f, ensure_ascii=False, indent=1)
    print(f"OK -> {ruta}")


def hora_cdmx(dt_utc):
    """datetime con zona -> texto 'YYYY-MM-DD HH:MM' en hora CDMX."""
    if dt_utc is None:
        return None
    return dt_utc.astimezone(CDMX).strftime("%Y-%m-%d %H:%M")


def poisson_1x2(lam_local, lam_visita, linea_total=2.5, max_goles=10):
    """Probabilidades 1X2 y over/under con modelo de Poisson independiente."""
    def pmf(k, lam):
        return math.exp(-lam) * lam ** k / math.factorial(k)

    pl = [pmf(i, lam_local) for i in range(max_goles + 1)]
    pv = [pmf(j, lam_visita) for j in range(max_goles + 1)]
    local = empate = visita = over = 0.0
    for i, a in enumerate(pl):
        for j, b in enumerate(pv):
            p = a * b
            if i > j:
                local += p
            elif i == j:
                empate += p
            else:
                visita += p
            if i + j > linea_total:
                over += p
    total = local + empate + visita
    return {
        "local": local / total,
        "empate": empate / total,
        "visita": visita / total,
        f"over_{linea_total}": over / total,
        f"under_{linea_total}": 1 - over / total,
    }
