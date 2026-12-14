"""Agente Recolector NFL: metricas por equipo (nflverse) + juegos proximos + H2H."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import nflreadpy as nfl
import polars as pl

from comun import guardar, hora_cdmx

ET = ZoneInfo("America/New_York")
temporada = nfl.get_current_season()

# ---------- Play by play: EPA y success rate ----------
pbp = nfl.load_pbp([temporada])
jugadas = pbp.filter(
    pl.col("play_type").is_in(["pass", "run"]) & pl.col("epa").is_not_null()
)
ultima_semana = jugadas["week"].max()
recientes = jugadas.filter(pl.col("week") > ultima_semana - 4)


def metricas(df, col_equipo, pref):
    return df.group_by(col_equipo).agg(
        pl.col("epa").mean().alias(f"{pref}_epa"),
        pl.col("success").mean().alias(f"{pref}_success"),
        pl.col("epa").filter(pl.col("play_type") == "pass").mean().alias(f"{pref}_epa_pase"),
        pl.col("epa").filter(pl.col("play_type") == "run").mean().alias(f"{pref}_epa_carrera"),
        pl.len().alias(f"{pref}_jugadas"),
    ).rename({col_equipo: "equipo"})


equipos = (
    metricas(jugadas, "posteam", "of")
    .join(metricas(jugadas, "defteam", "def"), on="equipo")
    .join(metricas(recientes, "posteam", "of_u4"), on="equipo", how="left")
    .join(metricas(recientes, "defteam", "def_u4"), on="equipo", how="left")
    .with_columns(
        (pl.col("of_epa") - pl.col("def_epa")).alias("epa_neto"),
        (pl.col("of_u4_epa") - pl.col("def_u4_epa")).alias("epa_neto_u4"),
    )
)
tabla = {r["equipo"]: r for r in equipos.to_dicts()}

# ---------- Calendario: record, puntos, juegos proximos ----------
cal = nfl.load_schedules([temporada])
jugados = cal.filter(pl.col("home_score").is_not_null())

for r in jugados.to_dicts():
    for eq, pf, pc, local in (
        (r["home_team"], r["home_score"], r["away_score"], True),
        (r["away_team"], r["away_score"], r["home_score"], False),
    ):
        t = tabla.setdefault(eq, {"equipo": eq})
        t.setdefault("juegos", []).append(
            {"semana": r["week"], "pf": pf, "pc": pc, "local": local}
        )

for eq, t in tabla.items():
    js = sorted(t.pop("juegos", []), key=lambda x: x["semana"])
    g = sum(1 for j in js if j["pf"] > j["pc"])
    p = sum(1 for j in js if j["pf"] < j["pc"])
    e = len(js) - g - p
    t["record"] = f"{g}-{p}" + (f"-{e}" if e else "")
    t["pj"] = len(js)
    if js:
        t["pf_juego"] = sum(j["pf"] for j in js) / len(js)
        t["pc_juego"] = sum(j["pc"] for j in js) / len(js)
        u4 = js[-4:]
        t["margen_u4"] = sum(j["pf"] - j["pc"] for j in u4) / len(u4)

# ---------- H2H ultimas 5 temporadas ----------
hist = nfl.load_schedules(list(range(temporada - 4, temporada + 1))).filter(
    pl.col("home_score").is_not_null()
)


def h2h(a, b):
    df = hist.filter(
        ((pl.col("home_team") == a) & (pl.col("away_team") == b))
        | ((pl.col("home_team") == b) & (pl.col("away_team") == a))
    ).sort("gameday", descending=True)
    salida = []
    for r in df.head(6).to_dicts():
        salida.append(
            f'{r["gameday"]}: {r["away_team"]} {r["away_score"]} @ {r["home_team"]} {r["home_score"]}'
        )
    return salida


hoy = date.today()
proximos = cal.filter(pl.col("home_score").is_null()).to_dicts()
juegos = []
for r in proximos:
    dia = date.fromisoformat(r["gameday"])
    if not (hoy - timedelta(days=1) <= dia <= hoy + timedelta(days=8)):
        continue
    inicio = None
    if r.get("gametime"):
        inicio = datetime.fromisoformat(f'{r["gameday"]}T{r["gametime"]}').replace(tzinfo=ET)
    juegos.append({
        "id": r["game_id"],
        "semana": r["week"],
        "visita": r["away_team"],
        "local": r["home_team"],
        "hora_cdmx": hora_cdmx(inicio),
        "descanso_visita": r["away_rest"],
        "descanso_local": r["home_rest"],
        "qb_visita": r["away_qb_name"],
        "qb_local": r["home_qb_name"],
        "techo": r["roof"],
        "estadio": r["stadium"],
        "divisional": bool(r["div_game"]),
        "linea_referencia_nflverse": {"margen_local": r["spread_line"], "total": r["total_line"], "nota": "margen_local positivo = local favorito por esos puntos"},
        "h2h": h2h(r["home_team"], r["away_team"]),
        "equipo_visita": tabla.get(r["away_team"]),
        "equipo_local": tabla.get(r["home_team"]),
    })

guardar("nfl.json", {
    "deporte": "NFL",
    "temporada": temporada,
    "semana_con_datos": ultima_semana,
    "nota": "epa_neto = EPA ofensiva por jugada - EPA defensiva permitida. u4 = ultimas 4 semanas. qb_* son QB probables: el Verificador debe confirmarlos.",
    "juegos": juegos,
    "equipos": sorted(tabla.values(), key=lambda t: -(t.get("epa_neto") or -9)),
})
