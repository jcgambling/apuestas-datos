"""Agente Recolector Futbol: fuerza de ataque/defensa + probabilidades Poisson (football-data.org)."""
import os
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

from comun import guardar, hora_cdmx, poisson_1x2

BASE = "https://api.football-data.org/v4"
H = {"X-Auth-Token": os.environ["FOOTBALLDATA_KEY"].strip()}
LIGAS = {
    "PL": "Premier League",
    "PD": "LaLiga",
    "SA": "Serie A",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
    "CL": "Champions League",
}
PESO_PREVIO = 5  # partidos "imaginarios" de equipo promedio para no exagerar muestras chicas


def pedir(ruta):
    for intento in range(4):
        r = requests.get(f"{BASE}/{ruta}", headers=H, timeout=30)
        if r.status_code == 429:
            time.sleep(65)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"football-data no respondio: {ruta}")


def utc(txt):
    return datetime.fromisoformat(txt.replace("Z", "+00:00"))


def suavizar(valor, n):
    return (valor * n + 1.0 * PESO_PREVIO) / (n + PESO_PREVIO)


ahora = datetime.now(timezone.utc)
salida = {"deporte": "Futbol", "ligas": {}, "juegos": []}

for codigo, nombre in LIGAS.items():
    try:
        datos = pedir(f"competitions/{codigo}/matches")
    except Exception as e:  # una liga caida no tumba a las demas
        print(f"ERROR {codigo}: {e}")
        time.sleep(7)
        continue
    partidos = datos.get("matches", [])
    hechos = [p for p in partidos if p["status"] == "FINISHED"
              and p["score"]["fullTime"]["home"] is not None]
    hechos.sort(key=lambda p: p["utcDate"])

    goles_local = sum(p["score"]["fullTime"]["home"] for p in hechos)
    goles_visita = sum(p["score"]["fullTime"]["away"] for p in hechos)
    n = len(hechos) or 1
    media_local, media_visita = goles_local / n or 1.4, goles_visita / n or 1.1

    eq = defaultdict(lambda: {"casa": [], "fuera": [], "todos": []})
    for p in hechos:
        hl, ha = p["score"]["fullTime"]["home"], p["score"]["fullTime"]["away"]
        l, v = p["homeTeam"]["name"], p["awayTeam"]["name"]
        fecha = p["utcDate"][:10]
        eq[l]["casa"].append((hl, ha))
        eq[v]["fuera"].append((ha, hl))
        eq[l]["todos"].append((fecha, v, hl, ha, "L"))
        eq[v]["todos"].append((fecha, l, ha, hl, "V"))

    equipos = {}
    for nom, d in eq.items():
        c, f = d["casa"], d["fuera"]
        forma = "".join("G" if a > b else "E" if a == b else "P" for _, _, a, b, _ in d["todos"][-5:])
        equipos[nom] = {
            "pj": len(d["todos"]),
            "ataque_casa": suavizar(sum(x[0] for x in c) / len(c) / media_local, len(c)) if c else 1.0,
            "defensa_casa": suavizar(sum(x[1] for x in c) / len(c) / media_visita, len(c)) if c else 1.0,
            "ataque_fuera": suavizar(sum(x[0] for x in f) / len(f) / media_visita, len(f)) if f else 1.0,
            "defensa_fuera": suavizar(sum(x[1] for x in f) / len(f) / media_local, len(f)) if f else 1.0,
            "gf_juego": sum(x[2] for x in d["todos"]) / len(d["todos"]),
            "gc_juego": sum(x[3] for x in d["todos"]) / len(d["todos"]),
            "forma_ult5": forma,
        }

    salida["ligas"][codigo] = {
        "nombre": nombre,
        "partidos_jugados": len(hechos),
        "goles_local_prom": media_local,
        "goles_visita_prom": media_visita,
        "equipos": equipos,
    }

    for p in partidos:
        if p["status"] not in ("SCHEDULED", "TIMED"):
            continue
        inicio = utc(p["utcDate"])
        if not (ahora - timedelta(hours=3) <= inicio <= ahora + timedelta(days=3)):
            continue
        l, v = p["homeTeam"]["name"], p["awayTeam"]["name"]
        el, ev = equipos.get(l), equipos.get(v)
        prob = lam_l = lam_v = None
        if el and ev:
            lam_l = el["ataque_casa"] * ev["defensa_fuera"] * media_local
            lam_v = ev["ataque_fuera"] * el["defensa_casa"] * media_visita
            prob = poisson_1x2(lam_l, lam_v)
        h2h = [f"{f}: {l} {a}-{b} {v} ({'en casa' if s == 'L' else 'de visita'})"
               for f, r, a, b, s in eq[l]["todos"] if r == v]
        salida["juegos"].append({
            "id": p["id"],
            "liga": nombre,
            "jornada": p.get("matchday"),
            "fase": p.get("stage"),
            "hora_cdmx": hora_cdmx(inicio),
            "local": l,
            "visita": v,
            "goles_esperados": {"local": lam_l, "visita": lam_v},
            "probabilidades_modelo": prob,
            "h2h_temporada": h2h,
            "equipo_local": el,
            "equipo_visita": ev,
        })
    time.sleep(7)  # plan gratis: 10 peticiones por minuto

salida["juegos"].sort(key=lambda x: x["hora_cdmx"] or "")
salida["nota"] = ("Modelo Poisson con fuerza de ataque/defensa casa-fuera suavizada. "
                  "Sin ajustar por lesiones, rotaciones ni Champions entre semana (eso lo hace el Analista).")
guardar("futbol.json", salida)
