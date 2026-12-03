#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analisis_ic_icir.py — Medición READ-ONLY del IC de Spearman transversal y el
ICIR de `macro_score` (legacy) vs `macro_score_v2` (ms_v2).

Implementa la métrica principal y el test de hipótesis que define
`docs/spec-ms-v2-MACRO2.md` §4 y §4.3, que hasta ahora NO estaba medida:

  §4.1  IC transversal por ciclo:
        IC_t = ρ_Spearman(S_t, R_{t→t+H})  sobre N activos, H ∈ {4h, 8h, 24h}
        IC̄ = media(IC_t)   ·   ICIR = IC̄ / σ(IC_t)
  §4.3  Test pareado sobre los IC **diarios**:
        H_0: IC̄_v2 − IC̄_legacy ≤ 0   ·   rechazo si t_NW > 1.96
        (Newey-West para corregir la autocorrelación por solapamiento)

POR QUÉ NO SE USA `senales_validadas` PARA EL IC
-------------------------------------------------
C4 solo registra señales de activos con bias BULL/BEAR (los RANGO se
descartan). La sección transversal del spec asume N = 12 activos por ciclo, por
lo que la población de `senales_validadas` está SELECCIONADA y sesgaría el IC.
Este script reconstruye el ciclo completo desde:
  · `gem_macro_snapshot` → score (legacy y v2) de los 12 activos por ciclo
  · `price_snapshots`   → precios de entrada (mismo ciclo) y de salida (t+H)

NO MODIFICA NADA. Abre la DB en modo solo-lectura (mode=ro) y solo hace SELECT.

Uso (desde la raíz del proyecto, con el venv activo):
    python analisis_ic_icir.py
    python analisis_ic_icir.py --horizontes 24 --json
    python analisis_ic_icir.py --db data/vault_v2.db --min-activos 4 --lag 95
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURACIÓN
# ──────────────────────────────────────────────────────────────────────────────
DB_PATH = Path("data/vault_v2.db")
JSON_PATH = Path("reportes/analisis_ic_icir.json")
TZ_NAME = "America/Caracas"

# T_0 oficial del freeze: 2026-10-19 18:00:00 UTC = 1792432800
# (docs/data-lineage.md §7 usa 1729360800, que corresponde a 2024-10-19: error
#  de un año en ese literal — ver decisiones/002-reconciliacion-n-muestra.md)
T0_TIMESTAMP = 1792432800

# §4.1: horizontes de resolución
HORIZONTES_DEFAULT = [4, 8, 24]

# Mínimo de activos para que un IC transversal sea interpretable.
# Spearman con 3 activos tiene 6 permutaciones: se acepta 4 como mínimo.
MIN_ACTIVOS_DEFAULT = 4

# Tolerancias (segundos) para emparejar el snapshot de entrada y el de salida
TOL_ENTRADA_S = 3600      # el snapshot del ciclo puede capturarse minutos después
TOL_SALIDA_S = 3600       # el snapshot en t+H puede retrasarse hasta un ciclo

# §4.2: L = 24h / 15min = 96 → lag de Newey-West = L − 1
LAG_NW_DEFAULT = 95

# §4.3: dos lados, α = 0.05
Z_ALFA = 1.959964
# poder 80% → z_β = 0.8416 → MDE ≈ (z_α + z_β) × SE
Z_PODER = 0.841621

_C = "\033[96m"
_G = "\033[92m"
_R = "\033[91m"
_Y = "\033[93m"
_RST = "\033[0m"
_B = "\033[94m"


# ──────────────────────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────────────────────
def seccion(titulo: str) -> None:
    print(f"\n{_C}{'═' * 78}{_RST}")
    print(f"{_C}  {titulo}{_RST}")
    print(f"{_C}{'═' * 78}{_RST}")


def subseccion(titulo: str) -> None:
    print(f"\n{_B}  ── {titulo} ──{_RST}")


def _conectar(db_path: Path) -> sqlite3.Connection:
    """Abre la DB en modo SOLO LECTURA."""
    if not db_path.exists():
        print(f"{_R}❌ Base de datos no encontrada: {db_path}{_RST}")
        print(f"   Ejecuta primero: python main.py --celdas 3")
        sys.exit(1)
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _spearman(x: Sequence[float], y: Sequence[float]) -> Optional[float]:
    """
    Correlación de rangos de Spearman (con rangos promedio para empates).

    Implementada sobre numpy para no depender de scipy en el runner.
    """
    n = len(x)
    if n < 3:
        return None
    a = np.asarray(x, dtype=float)
    b = np.asarray(y, dtype=float)
    if np.isnan(a).any() or np.isnan(b).any():
        return None
    ra = _rank(a)
    rb = _rank(b)
    ra = ra - ra.mean()
    rb = rb - rb.mean()
    denom = math.sqrt(float((ra ** 2).sum()) * float((rb ** 2).sum()))
    if denom <= 0:
        return None
    return float((ra * rb).sum() / denom)


def _rank(v: np.ndarray) -> np.ndarray:
    """Rangos promedio (1-based) de un vector, manejando empates."""
    order = np.argsort(v, kind="mergesort")
    ranks = np.empty(len(v), dtype=float)
    sv = v[order]
    i = 0
    while i < len(sv):
        j = i
        while j + 1 < len(sv) and sv[j + 1] == sv[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def _nuey_west(x: Sequence[float], lag: Optional[int] = None) -> Optional[Dict[str, float]]:
    """
    Test de la media con error estándar HAC (Newey-West, kernel de Bartlett).

    H_0: media = 0. Se usa porque la serie de IC diarios está autocorrelacionada
    (los retornos de 24h se solapan) y el error clásico_subestimaría el SE.

    Returns:
        {"mean", "se", "t", "n", "lag"} o None si no es estimable.
    """
    arr = np.asarray(x, dtype=float)
    t = len(arr)
    if t < 5:
        return None
    e = arr - arr.mean()
    l = int(lag if lag is not None else max(1, t // 4))
    l = max(1, min(l, t - 1))

    gamma0 = float((e ** 2).sum()) / t
    var = gamma0
    for k in range(1, l + 1):
        gk = float((e[k:] * e[:-k]).sum()) / t
        var += 2.0 * (1.0 - k / (l + 1.0)) * gk

    if var <= 0:
        return None
    se = math.sqrt(var / t)
    if se <= 0:
        return None
    return {
        "mean": float(arr.mean()),
        "se": se,
        "t": float(arr.mean() / se),
        "n": t,
        "lag": l,
    }


def _t_clasico(x: Sequence[float]) -> Optional[Dict[str, float]]:
    """Test t clásico (referencia; NO se usa para decidir)."""
    arr = np.asarray(x, dtype=float)
    t = len(arr)
    if t < 3:
        return None
    sd = float(arr.std(ddof=1))
    if sd <= 0:
        return None
    se = sd / math.sqrt(t)
    return {"mean": float(arr.mean()), "se": se, "t": float(arr.mean() / se), "n": t}


def _icir(ics: Sequence[float]) -> Optional[Dict[str, float]]:
    """ICIR = media(IC) / σ(IC) (§4.1)."""
    arr = np.asarray([i for i in ics if i is not None], dtype=float)
    if len(arr) < 3:
        return None
    sd = float(arr.std(ddof=1))
    m = float(arr.mean())
    return {
        "n": int(len(arr)),
        "media": m,
        "sigma": sd,
        "icir": (m / sd) if sd > 0 else None,
    }


# ──────────────────────────────────────────────────────────────────────────────
# CARGA DE DATOS
# ──────────────────────────────────────────────────────────────────────────────
def _cargar_ciclos(conn: sqlite3.Connection, incluir_pre_t0: bool) -> Dict[str, Dict[str, Any]]:
    """
    Ciclos desde `gem_macro_snapshot` (excluye los 'PRE_REGIME' que C3 inserta
    antes de que C3.5 complete el regime).

    Returns:
        {cycle_id: {"ts": int, "scores": {coin: (legacy, v2)}}}
    """
    rows = conn.execute(
        """SELECT cycle_id, timestamp_unix, coin, macro_score, macro_score_v2
           FROM gem_macro_snapshot
           WHERE cycle_id != 'PRE_REGIME'"""
    ).fetchall()

    ciclos: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        cid = r["cycle_id"]
        ts = int(r["timestamp_unix"])
        if not incluir_pre_t0 and ts < T0_TIMESTAMP:
            continue
        c = ciclos.setdefault(cid, {"ts": ts, "scores": {}})
        c["ts"] = min(c["ts"], ts)
        c["scores"][r["coin"]] = (r["macro_score"], r["macro_score_v2"])
    return ciclos


def _cargar_precios(conn: sqlite3.Connection) -> Dict[str, List[Tuple[int, float]]]:
    """{activo: [(ts, precio), ...]} ordenado por ts."""
    rows = conn.execute(
        "SELECT timestamp_unix, activo, precio FROM price_snapshots ORDER BY activo, timestamp_unix"
    ).fetchall()
    precios: Dict[str, List[Tuple[int, float]]] = defaultdict(list)
    for r in rows:
        precios[r["activo"]].append((int(r["timestamp_unix"]), float(r["precio"])))
    return dict(precios)


def _precio_en_o_despues(
    serie: List[Tuple[int, float]],
    ts_objetivo: int,
    tolerancia: int,
) -> Optional[float]:
    """
    Primer snapshot con ts >= ts_objetivo, si está dentro de la tolerancia.

    Se usa "primer snapshot en o después" (no el más cercano) para que la entrada
    y la salida de TODOS los activos usen la misma convención temporal y el IC
    transversal no mezcle precios anteriores y posteriores al ciclo.
    """
    if not serie:
        return None
    idx = bisect.bisect_left([t for t, _ in serie], ts_objetivo)
    if idx >= len(serie):
        return None
    ts, precio = serie[idx]
    if ts - ts_objetivo > tolerancia:
        return None
    return precio


def _fecha_local(ts: int) -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo(TZ_NAME)).strftime("%Y-%m-%d")
    except Exception:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


# ──────────────────────────────────────────────────────────────────────────────
# CÁLCULO DEL IC
# ──────────────────────────────────────────────────────────────────────────────
def calcular_ic(
    conn: sqlite3.Connection,
    horizonte_h: int,
    min_activos: int = MIN_ACTIVOS_DEFAULT,
    lag_nw: int = LAG_NW_DEFAULT,
    incluir_pre_t0: bool = False,
    verbose: bool = True,
) -> Dict[str, Any]:
    """
    Calcula el IC transversal por ciclo y sus agregados para un horizonte.

    Returns:
        dict con IC por ciclo, series diarias, ICIR, test pareado NW y
        diagnósticos de cobertura.
    """
    ciclos = _cargar_ciclos(conn, incluir_pre_t0)
    precios = _cargar_precios(conn)

    ic_ciclo: List[Dict[str, Any]] = []
    drops = {"sin_scores": 0, "pocos_activos": 0, "sin_precio_entrada": 0, "sin_precio_salida": 0}
    activos_por_ciclo: List[int] = []

    for cid, ciclo in sorted(ciclos.items(), key=lambda kv: kv[1]["ts"]):
        t0 = ciclo["ts"]
        xs_legacy, xs_v2, rets, coins = [], [], [], []

        for coin, (ms, ms2) in ciclo["scores"].items():
            if ms is None or ms2 is None:
                continue
            serie = precios.get(coin)
            if not serie:
                continue
            p_in = _precio_en_o_despues(serie, t0, TOL_ENTRADA_S)
            if p_in is None:
                continue
            p_out = _precio_en_o_despues(serie, t0 + horizonte_h * 3600, TOL_SALIDA_S)
            if p_out is None:
                continue
            if p_in <= 0:
                continue
            xs_legacy.append(float(ms))
            xs_v2.append(float(ms2))
            rets.append((p_out - p_in) / p_in)
            coins.append(coin)

        n = len(rets)
        activos_por_ciclo.append(n)
        if n == 0:
            drops["sin_precio_salida"] += 1
            continue
        if n < min_activos:
            drops["pocos_activos"] += 1
            continue

        ic_l = _spearman(xs_legacy, rets)
        ic_v = _spearman(xs_v2, rets)
        if ic_l is None or ic_v is None:
            drops["pocos_activos"] += 1
            continue

        ic_ciclo.append({
            "cycle_id": cid,
            "ts": t0,
            "fecha": _fecha_local(t0),
            "n_activos": n,
            "ic_legacy": ic_l,
            "ic_v2": ic_v,
        })

    # ── Agregado diario (§4.3) ──
    por_dia: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in ic_ciclo:
        por_dia[c["fecha"]].append(c)

    dias: List[Dict[str, Any]] = []
    for fecha in sorted(por_dia):
        cs = por_dia[fecha]
        dias.append({
            "fecha": fecha,
            "ciclos": len(cs),
            "ic_legacy": float(np.mean([c["ic_legacy"] for c in cs])),
            "ic_v2": float(np.mean([c["ic_v2"] for c in cs])),
        })

    dif = [d["ic_v2"] - d["ic_legacy"] for d in dias]

    icir_ciclo_l = _icir([c["ic_legacy"] for c in ic_ciclo])
    icir_ciclo_v = _icir([c["ic_v2"] for c in ic_ciclo])
    icir_dia_l = _icir([d["ic_legacy"] for d in dias])
    icir_dia_v = _icir([d["ic_v2"] for d in dias])

    nw = _nuey_west(dif, lag_nw) if dif else None
    clasico = _t_clasico(dif) if dif else None

    mde = None
    if nw and nw["se"] > 0:
        mde = (Z_ALFA + Z_PODER) * nw["se"]

    apc = np.asarray(activos_por_ciclo, dtype=float)
    cobertura = {
        "ciclos_en_db": len(ciclos),
        "ciclos_usados": len(ic_ciclo),
        "ciclos_descartados": drops,
        "activos_por_ciclo_media": float(apc.mean()) if len(apc) else 0.0,
        "activos_por_ciclo_min": int(apc.min()) if len(apc) else 0,
        "activos_por_ciclo_max": int(apc.max()) if len(apc) else 0,
        "dias_con_ic": len(dias),
    }

    return {
        "horizonte_h": horizonte_h,
        "min_activos": min_activos,
        "lag_nw": lag_nw,
        "ic_ciclo": ic_ciclo,
        "dias": dias,
        "delta_diario": dif,
        "icir_ciclo_legacy": icir_ciclo_l,
        "icir_ciclo_v2": icir_ciclo_v,
        "icir_dia_legacy": icir_dia_l,
        "icir_dia_v2": icir_dia_v,
        "test_pareado_nw": nw,
        "test_pareado_clasico": clasico,
        "mde_80pct": mde,
        "cobertura": cobertura,
    }


# ──────────────────────────────────────────────────────────────────────────────
# REPORTE
# ──────────────────────────────────────────────────────────────────────────────
def imprimir_resultado(res: Dict[str, Any]) -> None:
    h = res["horizonte_h"]
    cov = res["cobertura"]

    seccion(f"IC TRANSVERSAL · HORIZONTE {h}h")
    print(f"\n  Ciclos en DB: {cov['ciclos_en_db']:,}  |  ciclos usados: {cov['ciclos_usados']:,}  "
          f"|  días con IC: {cov['dias_con_ic']}")
    print(f"  Activos por ciclo: media {cov['activos_por_ciclo_media']:.1f} "
          f"(min {cov['activos_por_ciclo_min']}, max {cov['activos_por_ciclo_max']})  "
          f"|  mínimo exigido: {res['min_activos']}")
    d = cov["ciclos_descartados"]
    print(f"  Ciclos descartados: {sum(d.values()):,} "
          f"(pocos activos {d['pocos_activos']:,} · sin precio salida {d['sin_precio_salida']:,})")

    subseccion("ICIR (§4.1)")
    print(f"\n  {'NIVEL':<10}{'MÉTRICA':<12}{'n':>8}{'IC̄':>12}{'σ':>12}{'ICIR':>10}")
    print("  " + "─" * 66)
    for nivel, legacy, v2 in (
        ("ciclo", res["icir_ciclo_legacy"], res["icir_ciclo_v2"]),
        ("día", res["icir_dia_legacy"], res["icir_dia_v2"]),
    ):
        for nombre, m in (("legacy", legacy), ("v2", v2)):
            if not m:
                print(f"  {nivel:<10}{nombre:<12}{'—':>8}{'—':>12}{'—':>12}{'—':>10}")
                continue
            icir = "n/d" if m["icir"] is None else f"{m['icir']:.4f}"
            print(f"  {nivel:<10}{nombre:<12}{m['n']:>8}{m['media']:>12.4f}{m['sigma']:>12.4f}{icir:>10}")

    subseccion("TEST PAREADO SOBRE IC DIARIOS (§4.3)")
    nw = res["test_pareado_nw"]
    if not nw:
        print(f"\n  {_Y}Serie diaria insuficiente para el test pareado.{_RST}")
        return

    rechazo = nw["t"] > Z_ALFA
    print(f"\n  H_0: IC̄_v2 − IC̄_legacy ≤ 0")
    print(f"  ΔIC diario (v2 − legacy) = {nw['mean']:+.5f}   SE(NW) = {nw['se']:.5f}   "
          f"t_NW = {nw['t']:.3f}   n = {nw['n']} días   lag = {nw['lag']}")
    print(f"  Rechazo H_0 (t_NW > {Z_ALFA:.2f}): {'✅ SÍ' if rechazo else '❌ NO'}")
    print(f"  MDE al 80% de poder ≈ {(res['mde_80pct'] or 0):.5f} "
          f"(diferencia mínima detectable en ΔIC diario)")
    if res["test_pareado_clasico"]:
        c = res["test_pareado_clasico"]
        print(f"  [referencia] t clásico (sin corrección de autocorrelación) = {c['t']:.3f}")

    if res["icir_dia_legacy"] and res["icir_dia_v2"]:
        cl, cv = res["icir_dia_legacy"], res["icir_dia_v2"]
        if cl["icir"] is not None and cv["icir"] is not None:
            mejor = "v2" if cv["icir"] > cl["icir"] else "legacy"
            print(f"\n  Criterio §6.1 (ICIR_v2 > ICIR_legacy): "
                  f"{'✅ se cumple' if cv['icir'] > cl['icir'] else '❌ NO se cumple'} "
                  f"(v2 {cv['icir']:.4f} vs legacy {cl['icir']:.4f} → gana {mejor})")


def reconciliacion_muestra(res: Dict[str, Any]) -> None:
    """
    Reconciliación del tamaño de muestra (§4.2) — ver
    decisiones/002-reconciliacion-n-muestra.md.

    Muestra las TRES lecturas posibles de §4.2 con la cadencia REAL observada
    (ciclos/día y señales/día) y cuál es la vigente.
    """
    seccion("RECONCILIACIÓN DEL TAMAÑO DE MUESTRA (§4.2)")
    h = res["horizonte_h"]
    cov = res["cobertura"]

    ciclos = cov["ciclos_usados"]
    dias = cov["dias_con_ic"]
    if not dias or not ciclos:
        print(f"\n  {_Y}Sin muestra suficiente para reconciliar.{_RST}")
        return

    ciclos_dia = ciclos / max(dias, 1)
    sen_dia = cov["ciclos_usados"] * 12 / max(dias, 1)   # aprox. 12 activos por ciclo

    print(f"\n  Cadencia observada: {ciclos:.0f} ciclos / {dias} días = {ciclos_dia:.1f} ciclos/día")
    print(f"  (≈ {sen_dia:.0f} activos-ciclo/día)")

    print(f"\n  {'LECTURA DE §4.2':<50}{'N ALCANZABLE':>16}{'HORIZONTE':>22}")
    print("  " + "─" * 90)

    # Lectura A: 3.134 observaciones independientes × L=96 ciclos → inviable
    n_a = 3134 * 96
    dias_a = n_a / max(ciclos_dia, 1e-9)
    print(f"  {'A) 3.134 independientes × L=96':<50}{n_a:>16,}{f'{dias_a/365.25:.1f} años':>22}")

    # Lectura B: N_total = 155 días × 80 señales/día, ÷ L=96 → muy por debajo
    n_b = 155 * 80
    print(f"  {'B) 155 días × 80 señales/día, ÷ L=96':<50}{n_b/96:>16,.0f}"
          f"{'insuficiente':>22}")

    # Lectura C: 3.134 ciclos con Newey-West (coherente con §4.3) → viable
    dias_c = 3134 / max(ciclos_dia, 1e-9)
    from datetime import date as _date
    from datetime import timedelta as _td
    fecha_c = _date.fromtimestamp(T0_TIMESTAMP)
    print(f"  {'C) 3.134 ciclos con Newey-West (§4.3)':<50}{3134:>16,}"
          f"{f'{dias_c:.0f} días → {(fecha_c + _td(days=int(dias_c))).isoformat()}':>22}")

    print(f"\n  {_Y}§4.2 no reconcilia: las lecturas A y C difieren en un factor ~{n_a/3134:.0f}.{_RST}")
    print(f"  {_B}Lectura vigente (ADR 002): C — test pareado sobre IC diarios con Newey-West.{_RST}")
    print(f"  Umbral mínimo: 3.134 ciclos ≈ {dias_c:.0f} días desde T_0 "
          f"(≈ {(fecha_c + _td(days=int(dias_c))).isoformat()}).")
    print(f"  Horizonte ideal del freeze (155 días): "
          f"{(fecha_c + _td(days=155)).isoformat()} ≈ {155 * ciclos_dia:.0f} ciclos.")

    mde = res.get("mde_80pct")
    if mde:
        print(f"\n  Con la muestra actual ({dias} días), el MDE al 80% de poder es "
              f"{mde:.5f} en ΔIC diario.")
        print(f"  Es decir: si el ΔIC real es menor que ~{mde:.4f}, esta muestra NO puede "
              f"distinguirlo de cero.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="IC de Spearman transversal e ICIR: legacy vs ms_v2 (solo lectura).")
    parser.add_argument("--db", default=str(DB_PATH), help="Ruta de la DB (default: data/vault_v2.db)")
    parser.add_argument("--horizontes", type=int, nargs="+", default=HORIZONTES_DEFAULT,
                        choices=[4, 8, 24], help="Horizontes de resolución en horas")
    parser.add_argument("--min-activos", type=int, default=MIN_ACTIVOS_DEFAULT,
                        help="Mínimo de activos por ciclo para calcular IC")
    parser.add_argument("--lag", type=int, default=LAG_NW_DEFAULT,
                        help="Lag de Newey-West (§4.2: L−1 = 95)")
    parser.add_argument("--todos", action="store_true",
                        help="Incluir ciclos pre-T_0 (IS). Por defecto solo OOS.")
    parser.add_argument("--json", action="store_true", help="Exportar resultados a JSON")
    args = parser.parse_args()

    db_path = Path(args.db)
    print(f"{_C}{'═' * 78}{_RST}")
    print(f"{_C}  🦅 mercabot_qwen | IC TRANSVERSAL + ICIR (READ-ONLY){_RST}")
    print(f"{_C}{'═' * 78}{_RST}")
    print(f"  🗄️  DB: {db_path.resolve()}")
    print(f"  📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}   |   "
          f"min activos/ciclo: {args.min_activos}   |   lag NW: {args.lag}")
    print(f"  ⚠️  NO modifica nada. Solo SELECT.")

    conn = _conectar(db_path)
    resultados: Dict[str, Any] = {}
    try:
        for h in args.horizontes:
            res = calcular_ic(
                conn,
                horizonte_h=h,
                min_activos=args.min_activos,
                lag_nw=args.lag,
                incluir_pre_t0=args.todos,
            )
            resultados[str(h)] = res
            imprimir_resultado(res)
            print()
            reconciliacion_muestra(res)
    finally:
        conn.close()

    if args.json:
        JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Sin las series crudas para no producir un JSON enorme
        resumen = {
            h: {
                k: v for k, v in r.items()
                if k not in ("ic_ciclo", "dias", "delta_diario")
            }
            for h, r in resultados.items()
        }
        with open(JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(resumen, f, indent=2, ensure_ascii=False, default=str)
        print(f"\n{_G}✅ JSON exportado: {JSON_PATH.resolve()}{_RST}")

    print(f"\n{_C}{'═' * 78}{_RST}")
    print(f"{_G}  ✅ Análisis IC/ICIR completado (read-only){_RST}")
    print(f"{_C}{'═' * 78}{_RST}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
