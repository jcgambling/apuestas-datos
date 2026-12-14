"""Agente Recolector NBA: rating SRS, forma, descanso, H2H y juegos proximos (BALLDONTLIE)."""
import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

import requests

from comun import guardar, hora_cdmx

BASE = "https://api.balldontlie.io/v1"
H = {"Authorization": os.environ["BDL_API_KEY"]}
PAUSA = 13  # plan gratis: 5 peticiones por minuto


def pedir(ruta, params):
    for intento in range(5):
        r = requests.get(f"{BASE}/{ruta}", headers=H, params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(65)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("BALLDONTLIE no respondio tras varios intentos")


hoy = date.today()
temporada = hoy.year if hoy.month >= 9 else hoy.year - 1

# ---------- Descargar todos los juegos de la temporada ----------
juegos, cursor = [], None
while True:
    params = {"seasons[]": temporada, "per_page": 100}
    if cursor:
        params["cursor"] = cursor
    resp = pedir("games", params)
    juegos.extend(resp.get("data", []))
    cursor = (resp.get("meta") or {}).get("next_cursor")
    if not cursor:
        break
    time.sleep(PAUSA)
print(f"Juegos descargados: {len(juegos)}")


def fecha(j):
    return date.fromisoformat(str(j["date"])[:10])


def inicio_utc(j):
    txt = j.get("datetime")
    if not txt:
        return None
    try:
        return datetime.fromisoformat(txt.replace("Z", "+00:00"))
    except ValueError:
        return None


terminados = [j for j in juegos if j.get("status") == "Final" and j.get("home_team_score")]
terminados.sort(key=fecha)

# ---------- Ventaja de local y SRS (Simple Rating System) ----------
margenes_local = [j["home_team_score"] - j["visitor_team_score"] for j in terminados]
ventaja_local = sum(margenes_local) / len(margenes_local) if margenes_local else 2.0

por_equipo = defaultdict(list)
for j in terminados:
    l, v = j["home_team"]["abbreviation"], j["visitor_team"]["abbreviation"]
    m = j["home_team_score"] - j["visitor_team_score"]
    por_equipo[l].append({"fecha": fecha(j), "rival": v, "local": True,
                          "pf": j["home_team_score"], "pc": j["visitor_team_score"], "margen": m})
    por_equipo[v].append({"fecha": fecha(j), "rival": l, "local": False,
                          "pf": j["visitor_team_score"], "pc": j["home_team_score"], "margen": -m})

srs = {eq: 0.0 for eq in por_equipo}
for _ in range(100):
    nuevo = {}
    for eq, js in por_equipo.items():
        ajustado = [x["margen"] - (ventaja_local if x["local"] else -ventaja_local) for x in js]
        nuevo[eq] = sum(ajustado) / len(js) + sum(srs[x["rival"]] for x in js) / len(js)
    media = sum(nuevo.values()) / len(nuevo)
    srs = {eq: val - media for eq, val in nuevo.items()}


def resumen(js):
    if not js:
        return {}
    n = len(js)
    return {
        "record": f'{sum(x["margen"] > 0 for x in js)}-{sum(x["margen"] < 0 for x in js)}',
        "pf_juego": sum(x["pf"] for x in js) / n,
        "pc_juego": sum(x["pc"] for x in js) / n,
        "margen": sum(x["margen"] for x in js) / n,
    }


equipos = {}
for eq, js in por_equipo.items():
    equipos[eq] = {
        "equipo": eq,
        "srs": srs[eq],
        "temporada": resumen(js),
        "local": resumen([x for x in js if x["local"]]),
        "visita": resumen([x for x in js if not x["local"]]),
        "ultimos_10": resumen(js[-10:]),
        "ultimo_juego": js[-1]["fecha"].isoformat(),
    }


def descanso(eq, dia):
    previos = [x["fecha"] for x in por_equipo.get(eq, []) if x["fecha"] < dia]
    if not previos:
        return {"dias": None, "back_to_back": False, "juegos_ult_4_noches": 0}
    dias = (dia - max(previos)).days - 1
    ult4 = sum(1 for f in previos if (dia - f).days <= 3)
    return {"dias": dias, "back_to_back": dias == 0, "juegos_ult_4_noches": ult4}


def h2h(a, b):
    return [
        f'{x["fecha"]}: {a} {x["pf"]}-{x["pc"]} {b} ({"local" if x["local"] else "visita"})'
        for x in por_equipo.get(a, []) if x["rival"] == b
    ]


# ---------- Juegos de hoy y manana ----------
proximos = []
for j in juegos:
    if j.get("status") == "Final":
        continue
    dia = fecha(j)
    if not (hoy <= dia <= hoy + timedelta(days=1)):
        continue
    l, v = j["home_team"]["abbreviation"], j["visitor_team"]["abbreviation"]
    el, ev = equipos.get(l, {}), equipos.get(v, {})
    margen = None
    total = None
    if el and ev:
        margen = el["srs"] - ev["srs"] + ventaja_local
        total = (el["temporada"]["pf_juego"] + ev["temporada"]["pc_juego"]
                 + ev["temporada"]["pf_juego"] + el["temporada"]["pc_juego"]) / 2
    proximos.append({
        "id": j["id"],
        "fecha": dia.isoformat(),
        "hora_cdmx": hora_cdmx(inicio_utc(j)),
        "visita": v,
        "local": l,
        "descanso_visita": descanso(v, dia),
        "descanso_local": descanso(l, dia),
        "proyeccion_base": {
            "margen_local": margen,
            "total": total,
            "nota": "SRS + ventaja de local, sin ajustar por lesiones ni descanso (eso lo hace el Analista)",
        },
        "h2h_temporada": h2h(l, v),
        "equipo_visita": ev,
        "equipo_local": el,
    })

guardar("nba.json", {
    "deporte": "NBA",
    "temporada": f"{temporada}-{str(temporada + 1)[-2:]}",
    "ventaja_local_pts": ventaja_local,
    "juegos_terminados": len(terminados),
    "nota": "srs = puntos por encima/debajo de un equipo promedio, ajustado por rivales y localia.",
    "juegos": sorted(proximos, key=lambda x: (x["fecha"], x["hora_cdmx"] or "")),
    "equipos": sorted(equipos.values(), key=lambda t: -t["srs"]),
})
