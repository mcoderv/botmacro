#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analisis_percentiles_v2.py — Recalculo de §6.2/§6.3 con percentiles rodantes (spec §5.1).

QUE HACE
--------
El spec (docs/spec-ms-v2-MACRO2.md) §5.1 define la calidad de la señal con
percentiles RODANTES sobre |macro_score_v2|, con ventana movil de 30 dias:

    RUIDO    |S| < P_50          (~50% de la poblacion)
    MODERADA P_50 <= |S| < P_85   (~35%)
    FUERTE   |S| >= P_85         (~15%)

C4 (C4_SENIAL_VALIDATOR.py v1.3) NO implementa eso: clasifica con umbrales
absolutos (|score_v2| >= 4 -> FUERTE, >= 2 -> MODERADA, resto RUIDO). Es un atajo
de implementacion. Este script reconstruye los estratos TAL COMO los define el
spec y vuelve a medir los criterios de adopcion §6.2 y §6.3 sobre esa
definicion, en comparacion lado a lado con los estratos que C4 registro.

NO ES AJUSTE POST-HOC: el umbral P_85 no se elige aqui — esta escrito en el spec
y el ADR 002 §3 ya mandaba "recalcular los estratos por percentil sobre la
distribucion observada". Lo que se cambia aqui es el INSTRUMENTO de medicion
para que coincida con la especificacion, no la especificacion.

SOLO LECTURA
-------------
Abre la DB con mode=ro y hace exclusivamente SELECT. No escribe, no modifica,
no crea tablas. La DB no puede ser alterada por este script.

USO
---
    python analisis_percentiles_v2.py --db data/vault_v2_cloud.db
    python analisis_percentiles_v2.py --db data/vault_v2_cloud.db --json
    python analisis_percentiles_v2.py --db data/vault_v2_cloud.db --modo por-activo

CRITERIOS EVALUADOS (spec §6, ventana 24h)
------------------------------------------
    #2  HR_direccional (FUERTE v2, 24h) > 55%
    #3  Profit_Factor  (FUERTE v2, 24h) > 1.2

Se reporta el intervalo de confianza de cada uno:
  - HR  : Wilson 95%
  - PF  : bootstrap percentile 95% (2.000 resampling, semilla fija 20261130)

El veredicto usa el LIMITE INFERIOR del IC, no el valor puntual: un PF de 1,19
con IC inferior 1,05 NO cumple el criterio aunque "roce" el 1,2.
"""
import argparse
import json
import math
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# ──────────────────────────────────────────────────────────────────────────────
# CONFIGURACION
# ──────────────────────────────────────────────────────────────────────────────
DB_PATH = Path("data/vault_v2.db")

# T_0 del deploy: 2026-10-19 18:00:00 UTC (Unix 1792432800).
# El pre-T_0 es IS (in-sample) y queda fuera de TODA la evaluacion de
# rendimiento (ADR 001, estandar estadistico pre-registrado).
T0_TIMESTAMP = 1792432800

# Spec §5.1: "Ventana movil: ultimos 30 dias".
VENTANA_PCTL_DIAS = 30
VENTANA_PCTL_SEG = VENTANA_PCTL_DIAS * 86400

# Percentiles del spec §5.1.
P_RUIDO_MAX = 50.0     # |S| <  P_50  -> RUIDO
P_FUERTE_MIN = 85.0    # |S| >= P_85  -> FUERTE

# Bootstrap para el IC del Profit Factor (semilla fija -> reproducible).
N_BOOT = 2000
BOOT_SEED = 20261130
Z_CI = 1.96

BREAKEVEN_PCT = 0.05   # ±0.05% se considera breakeven (mismo criterio que C4)

# n minimo por estrato para poder declarar un veredicto. Coherente con
# MIN_N_CELL = 150 de la seccion 10 de report_validator.py.
MIN_N_CELL = 150

# Criterios de adopcion del spec §6.
HR_UMBRAL = 55.0
PF_UMBRAL = 1.20

NIVELES = ["FUERTE", "MODERADA", "RUIDO"]

# Colores ANSI
_G = "\033[92m"
_R = "\033[91m"
_Y = "\033[93m"
_C = "\033[96m"
_B = "\033[94m"
_RST = "\033[0m"


# ──────────────────────────────────────────────────────────────────────────────
# HELPERS DE PRESENTACION
# ──────────────────────────────────────────────────────────────────────────────
def section(titulo: str) -> None:
    print(f"\n{_C}{'═' * 84}{_RST}")
    print(f"{_C}  {titulo}{_RST}")
    print(f"{_C}{'═' * 84}{_RST}")


def subsection(titulo: str) -> None:
    print(f"\n{_B}  ── {titulo} ──{_RST}")


def _conectar(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        print(f"{_R}❌ Base de datos no encontrada: {db_path}{_RST}")
        sys.exit(1)
    conn = sqlite3.connect(
        f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True, timeout=15.0
    )
    conn.row_factory = sqlite3.Row
    return conn


# ──────────────────────────────────────────────────────────────────────────────
# ESTADISTICA
# ──────────────────────────────────────────────────────────────────────────────
def _wilson_ci(wins: int, n: int, z: float = Z_CI) -> Tuple[Optional[float], Optional[float]]:
    """Intervalo de Wilson 95% para una proportion."""
    if n <= 0:
        return (None, None)
    p = wins / n
    d = 1.0 + z * z / n
    centro = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centro - half), min(1.0, centro + half))


def _bootstrap_pf_ci(
    pnls: List[float],
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
) -> Tuple[Optional[float], Optional[float]]:
    """
    IC 95% del Profit Factor por bootstrap percentile.

    El PF es un ratio de sumas: su distribucion es asimetrica y no admite
    aproximacion normal. Resampling conReplacement sobre la serie de PnL,
    en bloques para no reservar n_boot x n floats de golpe.
    """
    if not pnls:
        return (None, None)
    arr = np.asarray(pnls, dtype=float)
    gl = abs(arr[arr < 0].sum())
    if gl <= 0:
        return (float("inf"), float("inf"))

    rng = np.random.default_rng(seed)
    chunk = max(1, min(200, n_boot))
    pfs: List[np.ndarray] = []
    done = 0
    while done < n_boot:
        k = min(chunk, n_boot - done)
        idx = rng.integers(0, len(arr), size=(k, len(arr)))
        boots = arr[idx]
        gpv = boots.clip(min=0).sum(axis=1)
        glv = (-boots.clip(max=0)).sum(axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            pf = np.where(glv > 0, gpv / glv, np.inf)
        pfs.append(pf)
        done += k

    pf_all = np.concatenate(pfs)
    finite = pf_all[np.isfinite(pf_all)]
    if len(finite) < 20:
        return (None, None)
    lo, hi = np.percentile(finite, [2.5, 97.5])
    return (float(lo), float(hi))


def _metricas(pnls: List[float], resultados: List[str]) -> Dict[str, Any]:
    """Metricas de un estrato. Mismas formulas que report_validator.py."""
    n = len(pnls)
    if n == 0:
        return {"n": 0}

    wins = sum(1 for r in resultados if r == "WIN")
    losses = sum(1 for r in resultados if r == "LOSS")
    breakevens = n - wins - losses
    dir_acc = wins + losses
    hr_dir = (wins / dir_acc * 100) if dir_acc > 0 else 0.0
    hr_lo, hr_hi = _wilson_ci(wins, dir_acc)

    gp = sum(p for p in pnls if p > 0)
    gl = abs(sum(p for p in pnls if p < 0))
    pf = (gp / gl) if gl > 0 else (float("inf") if gp > 0 else 0.0)
    pf_lo, pf_hi = _bootstrap_pf_ci(pnls)

    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "hr_incl": (wins / n * 100),
        "hr_dir": hr_dir,
        "hr_ci_low": (hr_lo * 100) if hr_lo is not None else None,
        "hr_ci_high": (hr_hi * 100) if hr_hi is not None else None,
        "pf": pf,
        "pf_ci_low": pf_lo,
        "pf_ci_high": pf_hi,
        "avg_pnl": sum(pnls) / n,
    }


# ──────────────────────────────────────────────────────────────────────────────
# CARGA DE DATOS
# ──────────────────────────────────────────────────────────────────────────────
def _cargar(conn: sqlite3.Connection, ventana: int) -> List[Dict[str, Any]]:
    """Carga las señales resueltas con su score v2 y su etiqueta C4."""
    col_pnl = f"pnl_pct_{ventana}h"
    col_resuelto = f"resuelto_{ventana}h"
    col_resultado = f"resultado_{ventana}h"

    rows = conn.execute(
        f"""
        SELECT timestamp_emision, fecha_hora_emision, activo, tipo_senal,
               macro_score_v2, calidad_senal_v2,
               {col_pnl} AS pnl, {col_resultado} AS resultado
        FROM senales_validadas
        WHERE {col_resuelto} = 1
          AND {col_pnl} IS NOT NULL
          AND macro_score_v2 IS NOT NULL
        ORDER BY timestamp_emision
        """
    ).fetchall()

    out: List[Dict[str, Any]] = []
    for r in rows:
        try:
            s = float(r["macro_score_v2"])
        except (TypeError, ValueError):
            continue
        try:
            pnl = float(r["pnl"])
        except (TypeError, ValueError):
            continue
        out.append({
            "ts": int(r["timestamp_emision"]),
            "fecha": r["fecha_hora_emision"],
            "activo": r["activo"],
            "tipo": r["tipo_senal"],
            "s": s,
            "abs_s": abs(s),
            "c4": r["calidad_senal_v2"],
            "pnl": pnl,
            "resultado": r["resultado"],
        })
    return out


def _asignar_percentiles(
    filas: List[Dict[str, Any]],
    modo: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Asigna a cada fila su nivel (FUERTE/MODERADA/RUIDO) segun los percentiles
    rodantes del spec §5.1.

    modo = "pooled"    -> la poblacion del percentil es TODAS las señales de la
                          ventana (sin distinguir activo).
    modo = "por-activo" -> la poblacion es la del propio activo en la ventana.

    La ambigüedad es real: el spec dice "percentiles rodantes sobre |S|" sin
    especificar la poblacion. Se calculan ambos y se comparan.

    Devuelve (filas, stats) donde stats describe el tamaño de la ventana
    rodante observada (para auditar el truncamiento del primer mes).
    """
    if modo == "por-activo":
        grupos: Dict[str, List[Dict[str, Any]]] = {}
        for f in filas:
            grupos.setdefault(f["activo"], []).append(f)
        todas_stats: List[int] = []
        truncados = 0
        minimo = 10 ** 9
        for activo in sorted(grupos):
            g, st = _percentiles_en_grupo(grupos[activo])
            for f in g:
                f["nivel_pctl"] = f["nivel"]
            todas_stats.append(st["ventana_mediana"])
            truncados += st["n_ventana_truncada"]
            minimo = min(minimo, st["ventana_min"])
        stats = {
            "ventana_min": (minimo if minimo < 10 ** 9 else 0),
            "ventana_mediana": (int(np.median(todas_stats)) if todas_stats else 0),
            "n_ventana_truncada": truncados,
            "n_grupos": len(grupos),
        }
        return filas, stats

    filas, stats = _percentiles_en_grupo(filas)
    for f in filas:
        f["nivel_pctl"] = f["nivel"]
    return filas, stats


def _percentiles_en_grupo(filas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Percentiles rodantes sobre una lista ordenada por timestamp."""
    filas = sorted(filas, key=lambda x: x["ts"])
    vals = np.array([f["abs_s"] for f in filas], dtype=float)
    n = len(filas)
    inicio = 0
    tam_ventanas: List[int] = []
    for i in range(n):
        limite = filas[i]["ts"] - VENTANA_PCTL_SEG
        while inicio < i and filas[inicio]["ts"] < limite:
            inicio += 1
        ventana = vals[inicio:i + 1]
        tam_ventanas.append(len(ventana))
        if len(ventana) == 0:
            filas[i]["nivel"] = "RUIDO"
            filas[i]["p50"] = float("nan")
            filas[i]["p85"] = float("nan")
            continue
        p50, p85 = np.percentile(ventana, [P_RUIDO_MAX, P_FUERTE_MIN])
        filas[i]["p50"] = float(p50)
        filas[i]["p85"] = float(p85)
        if filas[i]["abs_s"] >= p85:
            filas[i]["nivel"] = "FUERTE"
        elif filas[i]["abs_s"] >= p50:
            filas[i]["nivel"] = "MODERADA"
        else:
            filas[i]["nivel"] = "RUIDO"
    if tam_ventanas:
        _tam = np.array(tam_ventanas, dtype=float)
        stats = {
            "ventana_min": int(_tam.min()),
            "ventana_mediana": int(np.median(_tam)),
            "n_ventana_truncada": int((_tam < max(1, int(np.median(_tam) * 0.5))).sum()),
        }
    else:
        stats = {"ventana_min": 0, "ventana_mediana": 0, "n_ventana_truncada": 0}
    return filas, stats


# ──────────────────────────────────────────────────────────────────────────────
# EVALUACION
# ──────────────────────────────────────────────────────────────────────────────
def _evaluar_estrato(filas: List[Dict[str, Any]]) -> Dict[str, Any]:
    m = _metricas([f["pnl"] for f in filas], [f["resultado"] for f in filas])
    if m.get("n", 0) == 0:
        return {"n": 0, "veredicto": "SIN DATOS"}

    suficiente = m["n"] >= MIN_N_CELL
    pf = m["pf"]
    pf_txt = "∞" if pf == float("inf") else f"{pf:.2f}"
    m["pf_txt"] = pf_txt
    m["n_suficiente"] = suficiente

    # Criterio #2: HR direccional > 55%.  Usa el limite INFERIOR del IC.
    hr_ok = (
        m["hr_ci_low"] is not None and m["hr_ci_low"] > HR_UMBRAL
    )
    # Criterio #3: PF > 1.2.  Usa el limite INFERIOR del IC.
    pf_ok = (
        m["pf_ci_low"] is not None and m["pf_ci_low"] > PF_UMBRAL
    )

    if not suficiente:
        m["veredicto"] = "INSUFICIENTE"
        m["criterio_hr"] = "NO EVALUABLE"
        m["criterio_pf"] = "NO EVALUABLE"
    else:
        m["criterio_hr"] = "CUMPLE" if hr_ok else "NO CUMPLE"
        m["criterio_pf"] = "CUMPLE" if pf_ok else "NO CUMPLE"
        if hr_ok and pf_ok:
            m["veredicto"] = "EDGE"
        elif not hr_ok and not pf_ok:
            m["veredicto"] = "SIN EDGE"
        else:
            m["veredicto"] = "NEUTRO"
    return m


def _distribucion_niveles(filas: List[Dict[str, Any]], clave: str) -> Dict[str, int]:
    dist = {n: 0 for n in NIVELES}
    for f in filas:
        v = f.get(clave)
        if v in dist:
            dist[v] += 1
    return dist


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(
        description="Recalculo de §6.2/§6.3 con percentiles rodantes (spec §5.1). Read-only."
    )
    ap.add_argument("--db", default=str(DB_PATH), help="Ruta de la DB (default: data/vault_v2.db)")
    ap.add_argument("--ventana", type=int, default=24, help="Ventana de resolución en horas (default 24)")
    ap.add_argument("--modo", default="ambos", choices=["ambos", "pooled", "por-activo"],
                    help="Población del percentil rodante (default: ambos)")
    ap.add_argument("--json", action="store_true", help="Exportar resultado a JSON")
    args = ap.parse_args()

    db_path = Path(args.db)

    print(f"\n{_C}{'═' * 84}{_RST}")
    print(f"{_C}  🦅 mercabot_qwen | PERCENTILES v2 (READ-ONLY){_RST}")
    print(f"{_C}{'═' * 84}{_RST}")
    print(f"  📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}   |   ventana: {args.ventana}h")
    print(f"  🗄️  DB: {db_path.resolve()}")
    print(f"  🔒 Solo lectura (mode=ro) — ningún SELECT escribe nada.")
    print(f"  📐 Spec §5.1: ventana rodante {VENTANA_PCTL_DIAS} días · "
          f"RUIDO |S|<P_50 · MODERADA P_50..P_85 · FUERTE |S|>=P_85")

    conn = _conectar(db_path)
    try:
        todas = _cargar(conn, args.ventana)
    finally:
        conn.close()

    if not todas:
        print(f"{_R}❌ No hay señales resueltas a {args.ventana}h con macro_score_v2.{_RST}")
        return

    post = [f for f in todas if f["ts"] >= T0_TIMESTAMP]
    pre = [f for f in todas if f["ts"] < T0_TIMESTAMP]

    # ── Diagnóstico de la muestra ──
    section("1. MUESTRA Y DIAGNÓSTICO DEL SCORE")
    print(f"  Señales resueltas ({args.ventana}h) con score v2 : {len(todas):,}")
    print(f"    • post-T_0 (OOS, evaluadas)                    : {len(post):,}")
    print(f"    • pre-T_0  (IS, excluidas de la evaluación)   : {len(pre):,}")

    scores = np.array([f["s"] for f in post], dtype=float)
    abss = np.abs(scores)
    q = np.percentile(abss, [0, 25, 50, 75, 85, 95, 100])
    print(f"\n  Distribución de macro_score_v2 (post-T_0):")
    print(f"    min {q[0]:+.3f} · p25 {q[1]:+.3f} · p50 {q[2]:+.3f} · p75 {q[3]:+.3f} · "
          f"p85 {q[4]:+.3f} · p95 {q[5]:+.3f} · max {q[6]:+.3f}")
    print(f"    |S|: p50 {np.percentile(abss, 50):.3f} · p85 {np.percentile(abss, 85):.3f} · "
          f"max {abss.max():.3f}")

    # ¿Cuántos valores distintos de macro_score_v2 hay por ciclo?
    por_ciclo: Dict[Tuple[Any, ...], set] = {}
    for f in post:
        por_ciclo.setdefault(f["fecha"][:16], set()).add(round(f["s"], 6))
    multi = sum(1 for v in por_ciclo.values() if len(v) > 1)
    print(f"\n  Variabilidad intra-ciclo de macro_score_v2: {multi} de {len(por_ciclo)} "
          f"minutos-ciclo con más de un valor distinto → el score es POR ACTIVO.")

    # ¿Qué percentil de la distribución corresponde al umbral absoluto de C4 (|S|>=4)?
    pct_de_4 = float((abss < 4.0).mean() * 100.0)
    print(f"  Umbral absoluto de C4 (|S| >= 4 = FUERTE) deja por debajo el p{pct_de_4:.1f} "
          f"de la población post-T_0 → es un ~{100 - pct_de_4:.1f}% de la muestra,")
    print(f"  mientras el spec §5.1 define FUERTE como el ~15% (P_85).")

    resultado: Dict[str, Any] = {
        "timestamp": datetime.now().isoformat(),
        "db": str(db_path.resolve()),
        "ventana": args.ventana,
        "t0_timestamp": T0_TIMESTAMP,
        "ventana_pctl_dias": VENTANA_PCTL_DIAS,
        "n_boot": N_BOOT,
        "boot_seed": BOOT_SEED,
        "min_n_celda": MIN_N_CELL,
        "hr_umbral": HR_UMBRAL,
        "pf_umbral": PF_UMBRAL,
        "muestra": {
            "total": len(todas),
            "post_t0": len(post),
            "pre_t0": len(pre),
        },
    }

    # ── Esquemas a comparar ──
    modos = ["pooled", "por-activo"] if args.modo == "ambos" else [args.modo]
    esquemas: Dict[str, Any] = {}

    for modo in modos:
        filas, stats_pctl = _asignar_percentiles([dict(f) for f in post], modo)

        dist_c4 = _distribucion_niveles(filas, "c4")
        dist_pc = _distribucion_niveles(filas, "nivel_pctl")

        subsection(f"2.{modos.index(modo) + 1} ESQUEMA: {modo.upper()}  "
                   f"(población del percentil)")
        print(f"  Ventana rodante observada: mediana {stats_pctl['ventana_mediana']:,} observaciones "
              f"(mín {stats_pctl['ventana_min']:,}) · "
              f"{stats_pctl['n_ventana_truncada']:,} señales con ventana < 50% de la mediana "
              f"(primer mes, percentil menos fiable).")

        print(f"\n  {'ESTRATO':<10}{'C4 n':>8}{'C4 %':>8}{'PCTL n':>10}{'PCTL %':>9}")
        print("  " + "─" * 47)
        for nivel in NIVELES:
            n_c4 = dist_c4.get(nivel, 0)
            n_pc = dist_pc.get(nivel, 0)
            pc_c4 = (n_c4 / len(filas) * 100) if filas else 0.0
            pc_pc = (n_pc / len(filas) * 100) if filas else 0.0
            print(f"  {nivel:<10}{n_c4:>8}{pc_c4:>7.1f}%{n_pc:>10}{pc_pc:>8.1f}%")

        bloques: Dict[str, Any] = {}
        for etiqueta, clave in (("C4 (umbrales absolutos)", "c4"), ("SPEC §5.1 (percentiles)", "nivel_pctl")):
            subsection(f"   {etiqueta} — métricas a {args.ventana}h")
            print(f"\n  {'ESTRATO':<10}{'n':>7}{'HR_dir':>9}{'IC HR 95%':>18}"
                  f"{'PF':>8}{'IC PF 95%':>18}{'PnL avg':>10}  {'VEREDICTO':<12}")
            print("  " + "─" * 96)
            sub: Dict[str, Any] = {}
            for nivel in NIVELES:
                sel = [f for f in filas if f.get(clave) == nivel]
                m = _evaluar_estrato(sel)
                hr_ic = (f"[{m['hr_ci_low']:.1f}, {m['hr_ci_high']:.1f}]"
                         if m.get("hr_ci_low") is not None else "—")
                pf_ic = (f"[{m['pf_ci_low']:.2f}, {m['pf_ci_high']:.2f}]"
                         if m.get("pf_ci_low") is not None else "—")
                print(f"  {nivel:<10}{m.get('n', 0):>7}{m.get('hr_dir', 0.0):>8.1f}%{hr_ic:>18}"
                      f"{m.get('pf_txt', '—'):>8}{pf_ic:>18}{m.get('avg_pnl', 0.0):>9.3f}%"
                      f"  {m.get('veredicto', '—'):<12}")
                sub[nivel] = m
            bloques[etiqueta] = sub

        # ── Veredictos de los criterios §6.2/§6.3 ──
        subsection(f"   CRITERIOS §6.2 / §6.3 sobre FUERTE ({modo})")
        lineas: List[str] = []
        for etiqueta, sub in bloques.items():
            fte = sub.get("FUERTE", {})
            hr = fte.get("hr_ci_low")
            pf_lo = fte.get("pf_ci_low")
            hr_punt = fte.get("hr_dir")
            pf_punt = fte.get("pf")

            if fte.get("n", 0) < MIN_N_CELL:
                v_hr = v_pf = "NO EVALUABLE (n < %d)" % MIN_N_CELL
            else:
                v_hr = "CUMPLE" if (hr is not None and hr > HR_UMBRAL) else "NO CUMPLE"
                v_pf = "CUMPLE" if (pf_lo is not None and pf_lo > PF_UMBRAL) else "NO CUMPLE"

            print(f"\n  · {etiqueta}")
            print(f"      #2 HR_dir(FUERTE) = {hr_punt:.1f}%  IC inf = "
                  f"{'—' if hr is None else f'{hr:.1f}%'}  (umbral > {HR_UMBRAL}%)  → {v_hr}")
            print(f"      #3 PF   (FUERTE) = {'∞' if pf_punt == float('inf') else f'{pf_punt:.2f}'}  "
                  f"IC inf = {'—' if pf_lo is None else f'{pf_lo:.2f}'}  (umbral > {PF_UMBRAL})  → {v_pf}")
            if (hr is not None and pf_lo is not None
                    and hr > HR_UMBRAL and pf_lo > PF_UMBRAL):
                concl = "AMBOS CUMPLEN"
            elif (hr is not None and hr <= HR_UMBRAL
                    and pf_lo is not None and pf_lo <= PF_UMBRAL):
                concl = "NINGUNO CUMPLE"
            else:
                concl = "MIXTO (uno cumple, otro no)"
            print(f"      → {concl}")
            lineas.append(concl)
            fte["_criterios"] = {
                "hr": v_hr, "pf": v_pf, "conclusion": concl,
                "hr_puntual": hr_punt, "pf_puntual": pf_punt,
            }

        esquemas[modo] = {
            "distribucion_c4": dist_c4,
            "distribucion_pctl": dist_pc,
            "stats_ventana": stats_pctl,
            "bloques": bloques,
        }

    resultado["esquemas"] = esquemas

    # ── Conclusión ──
    section("3. CONCLUSIÓN")
    print("  Comparación lado a lado de los dos esquemas sobre la MISMA muestra post-T_0:")
    for modo, data in esquemas.items():
        bloques = data["bloques"]
        c4 = bloques.get("C4 (umbrales absolutos)", {}).get("FUERTE", {})
        pc = bloques.get("SPEC §5.1 (percentiles)", {}).get("FUERTE", {})
        pc_txt = "∞" if c4.get("pf") == float("inf") else f"{c4.get('pf', 0.0):.2f}"
        pp_txt = "∞" if pc.get("pf") == float("inf") else f"{pc.get('pf', 0.0):.2f}"
        print(f"\n  · {modo}:")
        print(f"      FUERTE según C4      : n={c4.get('n', 0):<6} HR {c4.get('hr_dir', 0):.1f}%  PF {pc_txt}")
        print(f"      FUERTE según spec §5.1: n={pc.get('n', 0):<6} HR {pc.get('hr_dir', 0):.1f}%  PF {pp_txt}")
        c4c = c4.get("_criterios", {})
        pcc = pc.get("_criterios", {})
        print(f"      §6.2/§6.3 con C4      : #2 {c4c.get('hr', '—')} · #3 {c4c.get('pf', '—')} → {c4c.get('conclusion', '—')}")
        print(f"      §6.2/§6.3 con spec    : #2 {pcc.get('hr', '—')} · #3 {pcc.get('pf', '—')} → {pcc.get('conclusion', '—')}")

    print(f"\n  ⚠️  Recordatorio: el veredicto usa el límite INFERIOR del IC. Un PF de 1,19 con")
    print(f"      IC inferior 1,05 NO cumple el criterio #3 aunque 'roce' el umbral de 1,2.")

    if args.json:
        out_path = Path("reportes") / "analisis_percentiles_v2.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(resultado, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"\n{_G}✅ JSON exportado: {out_path.resolve()}{_RST}")

    print(f"\n{_C}{'═' * 84}{_RST}")
    print(f"{_G}  ✅ Análisis completado (read-only){_RST}")
    print(f"{_C}{'═' * 84}{_RST}\n")


if __name__ == "__main__":
    main()
