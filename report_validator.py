# ==============================================================================
# 🦅 mercabot_qwen | REPORT VALIDATOR v1.1.0 — Analizador Estadístico de Señales
# ------------------------------------------------------------------------------
# Script independiente que lee la base de datos de C4 y genera un informe
# de métricas reales para validar el edge del sistema.
#
# Métricas calculadas:
#   - Hit Rate por ventana (4h, 8h, 24h)
#   - Profit Factor y PnL promedio
#   - Max Drawdown y Equity Curve
#   - Desglose por régimen, calidad, activo, tipo
#   - Recomendaciones automáticas basadas en datos
#
# Uso:
#   python report_validator.py              # informe completo en consola
#   python report_validator.py --html       # además genera HTML en reportes/
#   python report_validator.py --json       # además exporta JSON
#
# v1.0.1 (patch): fix IndexError en --html cuando no hay resueltas (line 728).
#                 .get('equity_curve', [0]) no protege cuando la key existe
#                 con valor []. Se reemplaza por `(x or [0.0])[-1]`.
# ==============================================================================
from __future__ import annotations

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
# CONFIGURACIÓN
# ──────────────────────────────────────────────────────────────────────────────
DB_PATH = Path("data/vault_v2.db")
REPORT_DIR = Path("reportes")
REPORT_PATH = REPORT_DIR / "validacion_senales.html"
JSON_PATH = REPORT_DIR / "validacion_senales.json"

VENTANAS = [4, 8, 24]
BREAKEVEN_PCT = 0.05  # ±0.05% se considera breakeven

# Umbrales de significancia estadística
MIN_SENALES_PARA_ANALISIS = 30
MIN_SENALES_PARA_RECOMENDACION = 10

# ── Sección 10: CRUCE TIPO × RÉGIMEN (ADR 001, Fase A) ──────────────────────
# n mínimo por celda para poder declarar "edge". Por debajo de este umbral la
# celda se marca como INSUFICIENTE y NO cuenta para el veredicto H1/H2.
MIN_N_CELL = 150
# Bootstrap para el IC del Profit Factor (semilla fija → reproducible)
N_BOOT = 2000
BOOT_SEED = 20261130
# Confianza de los intervalos
Z_CI = 1.96
# Umbrales pre-registrados (ver decisiones/001-filtro-regimen-long.md)
PF_LIMITE_FAVORABLE = 1.00   # favorable: IC inferior del PF >= 1.0
PF_LIMITE_ADVERSO = 1.00     # adverso:   IC superior del PF <  1.0
REGIMENES = ["TREND_UP", "TREND_DOWN", "RANGE", "CHAOS", "UNKNOWN"]
TIPOS = ["LONG", "SHORT"]
# Regímenes "favorables" y "adversos" para la hipótesis H1 (filtrable)
REGIMENES_FAVORABLES = ["TREND_UP", "RANGE"]
REGIMENES_ADVERSOS = ["TREND_DOWN", "CHAOS"]
# Endurecimiento A PRIORI del H2 (v1.1, 2026-11-30).
# H2 afirma que "LONG pierde en TODOS los regímenes". Eso solo es afirmable si se
# observaron al menos 2 regímenes elegibles Y al menos uno de ellos es adverso
# (TREND_DOWN/CHAOS): con un único régimen observado no hay forma de distinguir
# "LONG es estructuralmente malo" de "el régimen adverso —donde un filtro
# tendría más chances de morder— es justamente donde LONG funciona".
# Se fijó ANTES de mirar el resultado (ver decisiones/001-filtro-regimen-long.md).
MIN_REGIMENES_PARA_H2 = 2

# ── T_0 del deploy: 2026-10-19 18:00:00 UTC (Unix 1792432800) ────────────────
# El pre-T_0 es IS (in-sample). El estándar pre-registrado de la Fase A (ADR 001)
# exige "Muestra: Post-T_0 exclusivamente (el pre-T_0 es IS) → Aislamiento
# muestral". La sección 10 aplica ese filtro de forma consistente en TODAS sus
# queries (distribución, rango y celdas). Las secciones 1–9 conservan su
# semántica original y no se filtran.
T0_TIMESTAMP = 1792432800

# Colores ANSI
_G = "\033[92m"
_R = "\033[91m"
_Y = "\033[93m"
_C = "\033[96m"
_B = "\033[94m"
_RST = "\033[0m"
_BOLD = "\033[1m"


# ──────────────────────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────────────────────
def _last_or_zero(seq: Optional[List[Any]]) -> float:
    """
    Devuelve el último elemento de una secuencia, o 0.0 si está vacía/None.

    v1.0.1: helper seguro para reemplazar el patrón
    `seq.get('equity_curve', [0])[-1]` que rompe cuando la key existe
    pero el valor es [] (Python no aplica el default en ese caso).
    """
    if not seq:
        return 0.0
    last = seq[-1]
    return float(last) if last is not None else 0.0


def section(title: str) -> None:
    print(f"\n{_C}{'═' * 78}{_RST}")
    print(f"{_C}  {title}{_RST}")
    print(f"{_C}{'═' * 78}{_RST}")


def subsection(title: str) -> None:
    print(f"\n{_B}  ── {title} ──{_RST}")


def color_pct(value: float, positive_is_good: bool = True) -> str:
    """Colorea un porcentaje según si es bueno o malo."""
    if positive_is_good:
        return _G if value > 0 else (_R if value < 0 else _Y)
    else:
        return _R if value > 0 else (_G if value < 0 else _Y)


def check_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """
    Verifica que la DB existe y tiene las tablas necesarias.

    Solo lectura: el validador no escribe nunca (no hay INSERT/UPDATE/DELETE en
    el código). Se abre con mode=ro para garantizar que ni la cabecera del
    archivo pueda ser modificada — relevante cuando la DB es una copia de
    producción restaurada desde R2.
    """
    if not db_path.exists():
        print(f"{_R}❌ Base de datos no encontrada: {db_path}{_RST}")
        print(f"   Ejecute primero: python main.py --celdas 3")
        sys.exit(1)

    try:
        conn = sqlite3.connect(
            f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True, timeout=10.0
        )
    except sqlite3.OperationalError as e:
        print(f"{_R}❌ No se pudo abrir la DB en modo solo-lectura: {e}{_RST}")
        print(f"   Si la DB tiene un WAL pendiente, ciérrela antes de analizarla.")
        sys.exit(1)

    # Verificar tablas críticas
    required = ["senales_validadas", "price_snapshots"]
    for table in required:
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table,),
        ).fetchone()
        if not exists:
            print(f"{_R}❌ Tabla requerida no existe: {table}{_RST}")
            print(f"   Ejecute primero: python main.py --celdas 3")
            conn.close()
            sys.exit(1)

    return conn


# ──────────────────────────────────────────────────────────────────────────────
# CÁLCULO DE MÉTRICAS
# ──────────────────────────────────────────────────────────────────────────────
def calcular_metricas_ventana(
    conn: sqlite3.Connection,
    ventana: int,
    filtro_where: str = "1=1",
    filtro_params: tuple = (),
) -> Dict[str, Any]:
    """
    Calcula métricas para una ventana específica (4h, 8h, 24h).

    Args:
        conn: Conexión SQLite.
        ventana: Ventana en horas (4, 8, 24).
        filtro_where: Cláusula WHERE adicional (ej: "calidad_senal = 'ALTA'").
        filtro_params: Parámetros para el filtro.

    Returns:
        Dict con métricas calculadas.
    """
    col_pnl = f"pnl_pct_{ventana}h"
    col_hit = f"hit_{ventana}h"
    col_resuelto = f"resuelto_{ventana}h"
    col_resultado = f"resultado_{ventana}h"

    query = f"""
        SELECT {col_pnl}, {col_hit}, {col_resultado}
        FROM senales_validadas
        WHERE {col_resuelto} = 1 AND {filtro_where}
    """

    rows = conn.execute(query, filtro_params).fetchall()

    if not rows:
        return {
            "total": 0,
            "hits": 0,
            "losses": 0,
            "breakevens": 0,
            "hit_rate": 0.0,
            "profit_factor": 0.0,
            "avg_pnl": 0.0,
            "median_pnl": 0.0,
            "max_win": 0.0,
            "max_loss": 0.0,
            "std_pnl": 0.0,
            "expectancy": 0.0,
            "equity_curve": [],
            "max_drawdown": 0.0,
        }

    pnls = [r[0] for r in rows if r[0] is not None]
    hits = sum(1 for r in rows if r[1] == 1)
    losses = sum(1 for r in rows if r[2] == "LOSS")
    breakevens = sum(1 for r in rows if r[2] == "BREAKEVEN")

    total = len(pnls)
    hit_rate = (hits / total * 100) if total > 0 else 0.0

    # Profit Factor
    gross_profit = sum(p for p in pnls if p > 0)
    gross_loss = abs(sum(p for p in pnls if p < 0))
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (
        float("inf") if gross_profit > 0 else 0.0
    )

    # Estadísticas de PnL
    avg_pnl = float(np.mean(pnls)) if pnls else 0.0
    median_pnl = float(np.median(pnls)) if pnls else 0.0
    max_win = max(pnls) if pnls else 0.0
    max_loss = min(pnls) if pnls else 0.0
    std_pnl = float(np.std(pnls)) if len(pnls) > 1 else 0.0

    # Expectancy (esperanza matemática por trade)
    win_rate = hits / total if total > 0 else 0.0
    avg_win = np.mean([p for p in pnls if p > 0]) if any(p > 0 for p in pnls) else 0.0
    avg_loss = abs(np.mean([p for p in pnls if p < 0])) if any(p < 0 for p in pnls) else 0.0
    expectancy = (win_rate * avg_win) - ((1 - win_rate) * avg_loss)

    # Equity Curve y Max Drawdown
    equity_curve = np.cumsum(pnls).tolist()
    if equity_curve:
        peak = np.maximum.accumulate(equity_curve)
        drawdown = peak - np.array(equity_curve)
        max_drawdown = float(np.max(drawdown))
    else:
        max_drawdown = 0.0

    return {
        "total": total,
        "hits": hits,
        "losses": losses,
        "breakevens": breakevens,
        "hit_rate": hit_rate,
        "profit_factor": profit_factor,
        "avg_pnl": avg_pnl,
        "median_pnl": median_pnl,
        "max_win": max_win,
        "max_loss": max_loss,
        "std_pnl": std_pnl,
        "expectancy": expectancy,
        "equity_curve": equity_curve,
        "max_drawdown": max_drawdown,
    }


# ──────────────────────────────────────────────────────────────────────────────
# INFORME EN CONSOLA
# ──────────────────────────────────────────────────────────────────────────────
def imprimir_resumen_global(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Imprime resumen global de señales."""
    section("1. RESUMEN GLOBAL")

    total = conn.execute("SELECT COUNT(*) FROM senales_validadas").fetchone()[0]
    pendientes = conn.execute(
        "SELECT COUNT(*) FROM senales_validadas WHERE estado = 'PENDIENTE'"
    ).fetchone()[0]
    resueltas = conn.execute(
        "SELECT COUNT(*) FROM senales_validadas WHERE estado = 'RESUELTA'"
    ).fetchone()[0]

    # Primera y última señal
    primera = conn.execute(
        "SELECT MIN(fecha_hora_emision) FROM senales_validadas"
    ).fetchone()[0]
    ultima = conn.execute(
        "SELECT MAX(fecha_hora_emision) FROM senales_validadas"
    ).fetchone()[0]

    # Snapshots
    snapshots = conn.execute("SELECT COUNT(*) FROM price_snapshots").fetchone()[0]

    print(f"  📊 Total de señales registradas: {_BOLD}{total}{_RST}")
    print(f"     • Pendientes de resolver: {pendientes}")
    print(f"     • Resueltas (24h): {resueltas}")
    print(f"  📸 Snapshots de precio capturados: {_BOLD}{snapshots}{_RST}")
    print(f"  📅 Rango temporal: {primera or 'N/A'} → {ultima or 'N/A'}")

    if total < MIN_SENALES_PARA_ANALISIS:
        print(f"\n  {_Y}⚠️  Muestra insuficiente para análisis estadístico robusto.{_RST}")
        print(f"     Se recomiendan ≥{MIN_SENALES_PARA_ANALISIS} señales resueltas.")
        print(f"     Continúe ejecutando el pipeline para acumular datos.")

    return {
        "total": total,
        "pendientes": pendientes,
        "resueltas": resueltas,
        "snapshots": snapshots,
        "primera": primera,
        "ultima": ultima,
    }


def imprimir_hit_rate(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    """Imprime Hit Rate por ventana."""
    section("2. HIT RATE POR VENTANA")

    resultados = {}
    for ventana in VENTANAS:
        m = calcular_metricas_ventana(conn, ventana)
        resultados[ventana] = m

        if m["total"] == 0:
            print(f"\n  📏 Ventana {ventana}h: {_Y}Sin datos resueltos{_RST}")
            continue

        hr_color = _G if m["hit_rate"] >= 55 else (_Y if m["hit_rate"] >= 45 else _R)
        print(f"\n  📏 Ventana {ventana}h ({m['total']} señales resueltas):")
        print(f"     • Hit Rate: {hr_color}{m['hit_rate']:.1f}%{_RST}")
        print(f"     • Wins: {m['hits']} | Losses: {m['losses']} | Breakevens: {m['breakevens']}")

    return resultados


def imprimir_profitabilidad(conn: sqlite3.Connection) -> Dict[int, Dict[str, Any]]:
    """Imprime métricas de rentabilidad."""
    section("3. RENTABILIDAD Y RIESGO")

    resultados = {}
    for ventana in VENTANAS:
        m = calcular_metricas_ventana(conn, ventana)
        resultados[ventana] = m

        if m["total"] == 0:
            continue

        # Color para Profit Factor
        if m["profit_factor"] == float("inf"):
            pf_str = f"{_G}∞ (sin pérdidas){_RST}"
        elif m["profit_factor"] >= 1.5:
            pf_str = f"{_G}{m['profit_factor']:.2f}{_RST}"
        elif m["profit_factor"] >= 1.0:
            pf_str = f"{_Y}{m['profit_factor']:.2f}{_RST}"
        else:
            pf_str = f"{_R}{m['profit_factor']:.2f}{_RST}"

        print(f"\n  💰 Ventana {ventana}h:")
        print(f"     • Profit Factor: {pf_str}")
        print(f"     • PnL Promedio: {color_pct(m['avg_pnl'])}{m['avg_pnl']:+.3f}%{_RST}")
        print(f"     • PnL Mediana: {color_pct(m['median_pnl'])}{m['median_pnl']:+.3f}%{_RST}")
        print(f"     • Expectancy: {color_pct(m['expectancy'])}{m['expectancy']:+.3f}%{_RST} por trade")
        print(f"     • Max Win: {_G}{m['max_win']:+.3f}%{_RST} | Max Loss: {_R}{m['max_loss']:+.3f}%{_RST}")
        print(f"     • Desviación Std: {m['std_pnl']:.3f}%")
        print(f"     • Max Drawdown: {_R}{m['max_drawdown']:.3f}%{_RST}")

    return resultados


def imprimir_desglose_regimen(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Desglose por régimen de mercado."""
    section("4. DESGLOSE POR RÉGIMEN DE MERCADO")

    regimenes = ["TREND_UP", "TREND_DOWN", "RANGE", "CHAOS", "UNKNOWN"]
    resultados = {}

    print(f"\n  {'RÉGIMEN':<14} {'TOTAL':>6} {'HR 24h':>8} {'PF 24h':>8} {'AVG PnL':>10} {'EVAL':>10}")
    print(f"  {'─' * 14} {'─' * 6} {'─' * 8} {'─' * 8} {'─' * 10} {'─' * 10}")

    for regime in regimenes:
        m = calcular_metricas_ventana(
            conn, 24, "regime_state = ?", (regime,)
        )
        resultados[regime] = m

        if m["total"] == 0:
            print(f"  {regime:<14} {'0':>6} {'—':>8} {'—':>8} {'—':>10} {'—':>10}")
            continue

        # Evaluación
        if m["total"] < MIN_SENALES_PARA_RECOMENDACION:
            eval_str = f"{_Y}pocos datos{_RST}"
        elif m["hit_rate"] >= 55 and m["profit_factor"] >= 1.2:
            eval_str = f"{_G}✅ EDGE{_RST}"
        elif m["hit_rate"] >= 50 or m["profit_factor"] >= 1.0:
            eval_str = f"{_Y}⚠️  marginal{_RST}"
        else:
            eval_str = f"{_R}❌ sin edge{_RST}"

        pf_str = f"{m['profit_factor']:.2f}" if m["profit_factor"] != float("inf") else "∞"

        print(
            f"  {regime:<14} {m['total']:>6} "
            f"{m['hit_rate']:>7.1f}% "
            f"{pf_str:>8} "
            f"{color_pct(m['avg_pnl'])}{m['avg_pnl']:>+9.3f}%{_RST} "
            f"{eval_str}"
        )

    return resultados


def imprimir_desglose_calidad(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Desglose por calidad de señal."""
    section("5. DESGLOSE POR CALIDAD DE SEÑAL")

    calidades = ["ALTA", "MEDIA", "BAJA", "RUIDO"]

    print(f"\n  {'CALIDAD':<10} {'TOTAL':>6} {'HR 24h':>8} {'PF 24h':>8} {'AVG PnL':>10}")
    print(f"  {'─' * 10} {'─' * 6} {'─' * 8} {'─' * 8} {'─' * 10}")

    resultados = {}
    for calidad in calidades:
        m = calcular_metricas_ventana(
            conn, 24, "calidad_senal = ?", (calidad,)
        )
        resultados[calidad] = m

        if m["total"] == 0:
            print(f"  {calidad:<10} {'0':>6} {'—':>8} {'—':>8} {'—':>10}")
            continue

        pf_str = f"{m['profit_factor']:.2f}" if m["profit_factor"] != float("inf") else "∞"

        print(
            f"  {calidad:<10} {m['total']:>6} "
            f"{m['hit_rate']:>7.1f}% "
            f"{pf_str:>8} "
            f"{color_pct(m['avg_pnl'])}{m['avg_pnl']:>+9.3f}%{_RST}"
        )

    return resultados


def imprimir_desglose_activo(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Desglose por activo."""
    section("6. DESGLOSE POR ACTIVO")

    activos = [
        r[0] for r in conn.execute(
            "SELECT DISTINCT activo FROM senales_validadas ORDER BY activo"
        ).fetchall()
    ]

    print(f"\n  {'ACTIVO':<14} {'TOTAL':>6} {'HR 24h':>8} {'PF 24h':>8} {'AVG PnL':>10} {'PnL Acum':>10}")
    print(f"  {'─' * 14} {'─' * 6} {'─' * 8} {'─' * 8} {'─' * 10} {'─' * 10}")

    resultados = {}
    for activo in activos:
        m = calcular_metricas_ventana(
            conn, 24, "activo = ?", (activo,)
        )
        resultados[activo] = m

        if m["total"] == 0:
            print(f"  {activo:<14} {'0':>6} {'—':>8} {'─':>8} {'─':>10} {'─':>10}")
            continue

        pf_str = f"{m['profit_factor']:.2f}" if m["profit_factor"] != float("inf") else "∞"
        # v1.0.1: usar helper seguro
        pnl_acum = _last_or_zero(m["equity_curve"])

        print(
            f"  {activo:<14} {m['total']:>6} "
            f"{m['hit_rate']:>7.1f}% "
            f"{pf_str:>8} "
            f"{color_pct(m['avg_pnl'])}{m['avg_pnl']:>+9.3f}%{_RST} "
            f"{color_pct(pnl_acum)}{pnl_acum:>+9.3f}%{_RST}"
        )

    return resultados


def imprimir_desglose_tipo(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Desglose por tipo de señal (LONG/SHORT)."""
    section("7. DESGLOSE POR TIPO DE SEÑAL")

    tipos = ["LONG", "SHORT"]

    print(f"\n  {'TIPO':<10} {'TOTAL':>6} {'HR 24h':>8} {'PF 24h':>8} {'AVG PnL':>10}")
    print(f"  {'─' * 10} {'─' * 6} {'─' * 8} {'─' * 8} {'─' * 10}")

    resultados = {}
    for tipo in tipos:
        m = calcular_metricas_ventana(
            conn, 24, "tipo_senal = ?", (tipo,)
        )
        resultados[tipo] = m

        if m["total"] == 0:
            print(f"  {tipo:<10} {'0':>6} {'—':>8} {'—':>8} {'—':>10}")
            continue

        pf_str = f"{m['profit_factor']:.2f}" if m["profit_factor"] != float("inf") else "∞"

        print(
            f"  {tipo:<10} {m['total']:>6} "
            f"{m['hit_rate']:>7.1f}% "
            f"{pf_str:>8} "
            f"{color_pct(m['avg_pnl'])}{m['avg_pnl']:>+9.3f}%{_RST}"
        )

    return resultados


def imprimir_recomendaciones(
    conn: sqlite3.Connection,
    por_regimen: Dict[str, Dict[str, Any]],
    por_calidad: Dict[str, Dict[str, Any]],
    por_activo: Dict[str, Dict[str, Any]],
) -> List[str]:
    """Genera recomendaciones automáticas basadas en los datos."""
    section("8. RECOMENDACIONES AUTOMÁTICAS")

    recomendaciones: List[str] = []

    # Análisis por régimen
    regimenes_edge = []
    regimenes_sin_edge = []
    for regime, m in por_regimen.items():
        if m["total"] < MIN_SENALES_PARA_RECOMENDACION:
            continue
        if m["hit_rate"] >= 55 and m["profit_factor"] >= 1.2:
            regimenes_edge.append(regime)
        elif m["hit_rate"] < 45 or m["profit_factor"] < 0.8:
            regimenes_sin_edge.append(regime)

    if regimenes_edge:
        msg = f"✅ Régimen con edge validado: {', '.join(regimenes_edge)}"
        print(f"  {msg}")
        recomendaciones.append(msg)

    if regimenes_sin_edge:
        msg = f"❌ Régimen sin edge (considerar filtrar): {', '.join(regimenes_sin_edge)}"
        print(f"  {msg}")
        recomendaciones.append(msg)

    # Análisis por calidad
    calidades_edge = []
    for calidad, m in por_calidad.items():
        if m["total"] < MIN_SENALES_PARA_RECOMENDACION:
            continue
        if m["hit_rate"] >= 55 and m["profit_factor"] >= 1.2:
            calidades_edge.append(calidad)

    if calidades_edge:
        msg = f"✅ Calidad de señal con edge: {', '.join(calidades_edge)}"
        print(f"  {msg}")
        recomendaciones.append(msg)

    # Análisis por activo
    activos_top = []
    activos_bottom = []
    for activo, m in por_activo.items():
        if m["total"] < MIN_SENALES_PARA_RECOMENDACION:
            continue
        if m["hit_rate"] >= 60 and m["profit_factor"] >= 1.5:
            activos_top.append((activo, m["hit_rate"]))
        elif m["hit_rate"] < 40 or m["profit_factor"] < 0.7:
            activos_bottom.append((activo, m["hit_rate"]))

    if activos_top:
        activos_top.sort(key=lambda x: -x[1])
        msg = f"✅ Activos con mejor performance: {', '.join(a[0] for a in activos_top[:3])}"
        print(f"  {msg}")
        recomendaciones.append(msg)

    if activos_bottom:
        msg = f"❌ Activos con peor performance (considerar excluir): {', '.join(a[0] for a in activos_bottom[:3])}"
        print(f"  {msg}")
        recomendaciones.append(msg)

    # Análisis general
    m_24h = calcular_metricas_ventana(conn, 24)
    if m_24h["total"] >= MIN_SENALES_PARA_ANALISIS:
        if m_24h["profit_factor"] >= 1.5 and m_24h["hit_rate"] >= 55:
            msg = f"{_G}🎯 SISTEMA CON EDGE ESTADÍSTICO VALIDADO{_RST}"
            print(f"\n  {msg}")
            recomendaciones.append("SISTEMA CON EDGE VALIDADO")
        elif m_24h["profit_factor"] >= 1.0:
            msg = f"{_Y}⚠️  SISTEMA MARGINAL - requiere más datos o ajuste de parámetros{_RST}"
            print(f"\n  {msg}")
            recomendaciones.append("SISTEMA MARGINAL")
        else:
            msg = f"{_R}❌ SISTEMA SIN EDGE - revisar lógica de señales{_RST}"
            print(f"\n  {msg}")
            recomendaciones.append("SISTEMA SIN EDGE")
    else:
        msg = f"{_Y}⏳ Acumular más datos (≥{MIN_SENALES_PARA_ANALISIS} señales) para validar edge{_RST}"
        print(f"\n  {msg}")
        recomendaciones.append("ACUMULAR MÁS DATOS")

    if not recomendaciones:
        print(f"  {_Y}⚠️  Datos insuficientes para generar recomendaciones{_RST}")

    return recomendaciones


def imprimir_evolucion_macro(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Muestra la evolución del contexto macro por activo (snapshot histórico)."""
    section("9. EVOLUCIÓN DEL CONTEXTO MACRO (snapshot por ciclo)")

    resultados = {}
    try:
        rows = conn.execute(
            """SELECT coin, COUNT(*) as ciclos, COUNT(DISTINCT cycle_id) as ciclos_unicos,
                      MAX(timestamp_unix) as ultimo_ts
               FROM gem_macro_snapshot
               WHERE cycle_id != 'PRE_REGIME'
               GROUP BY coin ORDER BY coin"""
        ).fetchall()

        if not rows:
            print(f"  {_Y}Sin datos de gem_macro_snapshot todavía.{_RST}")
            return resultados

        print(f"\n  {'ACTIVO':<14} {'CICLOS':>8} {'ULTIMO_BIAS':>14} {'ULTIMO_REGIMEN':>16} {'CONF':>8}")
        print(f"  {'─'*14} {'─'*8} {'─'*14} {'─'*16} {'─'*8}")

        for coin, ciclos, _, _ in rows:
            last = conn.execute(
                """SELECT bias_visual, regime, regime_confidence
                   FROM gem_macro_snapshot
                   WHERE coin = ? AND cycle_id != 'PRE_REGIME'
                   ORDER BY id DESC LIMIT 1""",
                (coin,)
            ).fetchone()
            if last:
                bv, rg, cf = last
                bv_s = bv or "—"
                rg_s = rg or "—"
                cf_s = f"{cf:.1f}" if cf is not None else "—"
                print(f"  {coin:<14} {ciclos:>8} {bv_s:>14} {rg_s:>16} {cf_s:>8}")
                resultados[coin] = {"ciclos": ciclos, "bias": bv, "regime": rg, "conf": cf}

        # Cuántos PRE_REGIME quedaron sin actualizar (debería ser 0)
        pending = conn.execute(
            "SELECT COUNT(*) FROM gem_macro_snapshot WHERE cycle_id = 'PRE_REGIME'"
        ).fetchone()[0]
        if pending > 0:
            print(f"\n  {_Y}⚠️ {pending} snapshots PRE_REGIME sin actualizar por C3.5.{_RST}")

    except sqlite3.Error as exc:
        print(f"  {_Y}Error leyendo gem_macro_snapshot: {exc}{_RST}")

    return resultados


# ──────────────────────────────────────────────────────────────────────────────
# 10. CRUCE TIPO × RÉGIMEN (ADR 001 Fase A — SOLO LECTURA)
# ──────────────────────────────────────────────────────────────────────────────
# Objetivo: contrastar las hipótesis mutuamente excluyentes del ADR 001 sobre
# el sesgo direccional LONG, SIN tocar la lógica del score ni del pipeline.
#
#   H1 (filtrable)  → las LONG pierden concentradas en regímenes adversos;
#                      un gate de régimen por.asset recuperaría PF.
#   H2 (estructural) → las LONG pierden en TODOS los regímenes; el problema
#                      está en el score, no en el régimen.
#   INCONCLUSIVO     → no hay potencia suficiente (celdas con n < MIN_N_CELL).
#
# Los umbrales están pre-registrados en decisiones/001-filtro-regimen-long.md y
# se aplican por intervalos de confianza, para que el veredicto no dependa de
# que una celda cruce un valor puntual por azar.

def _wilson_ci(k: int, n: int, z: float = Z_CI) -> Tuple[Optional[float], Optional[float]]:
    """
    Intervalo de confianza de Wilson al (1 - α) para una proporción.

    Se prefiere a la aproximación normal porque con n pequeños y p cerca de 0.5
    la aproximación normal produce intervalos demasiado estrechos.

    Args:
        k: número de aciertos.
        n: número total de observaciones.
        z: valor z del intervalo (1.96 → 95%).

    Returns:
        (límite_inferior, límite_superior) o (None, None) si n == 0.
    """
    if n <= 0:
        return (None, None)
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2 * n)) / denom
    half = (z / denom) * math.sqrt(p * (1 - p) / n + (z * z) / (4 * n * n))
    return (max(0.0, center - half), min(1.0, center + half))


def _bootstrap_pf_ci(
    pnls: List[float],
    n_boot: int = N_BOOT,
    seed: int = BOOT_SEED,
) -> Tuple[Optional[float], Optional[float]]:
    """
    IC del Profit Factor por bootstrap percentile, con semilla fija.

    El PF es un ratio de sumas de magnitudes positivas, por lo que su
    distribución es asimétrica y la aproximación normal no es válida. El
    bootstrap con semilla fija da un intervalo reproducible (misma DB → mismo
    número), que es lo que exige un criterio pre-registrado.

    Args:
        pnls: lista de PnL por señal (en %).
        n_boot: número de remuestreos.
        seed: semilla (determinismo).

    Returns:
        (límite_inferior, límite_superior) o (None, None) si no es estimable.
    """
    n = len(pnls)
    if n < 10:
        return (None, None)

    arr = np.asarray(pnls, dtype=float)
    gl = abs(arr[arr < 0].sum())
    if gl <= 0:
        # sin pérdidas: PF indefinido en el límite
        return (float("inf"), float("inf"))

    rng = np.random.default_rng(seed)
    # Remuestreo por bloques para no reservar n_boot × n floats de golpe
    chunk = max(1, min(200, n_boot))
    pfs: List[np.ndarray] = []
    done = 0
    while done < n_boot:
        k = min(chunk, n_boot - done)
        idx = rng.integers(0, n, size=(k, n))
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


def _pnls_celda(
    conn: sqlite3.Connection,
    ventana: int,
    filtro_where: str,
    filtro_params: tuple = (),
) -> List[Tuple[float, str]]:
    """
    PnL + resultado de las señales resueltas que cumplen un filtro.

    Solo lectura. Devuelve [(pnl_pct, resultado)] en orden de emisión para que
    cualquier métrica de riesgo (drawdown) sea reproducible.
    """
    col_pnl = f"pnl_pct_{ventana}h"
    col_resuelto = f"resuelto_{ventana}h"
    col_resultado = f"resultado_{ventana}h"
    rows = conn.execute(
        f"""
        SELECT {col_pnl}, {col_resultado}
        FROM senales_validadas
        WHERE {col_resuelto} = 1
          AND {filtro_where}
          AND {col_pnl} IS NOT NULL
        ORDER BY timestamp_emision
        """,
        filtro_params,
    ).fetchall()
    return [(float(r[0]), r[1]) for r in rows]


def _metricas_celda(
    conn: sqlite3.Connection,
    tipo: str,
    regime: str,
    ventana: int = 24,
) -> Dict[str, Any]:
    """
    Métricas de una celda (tipo × régimen) con intervalos de confianza.

    Las métricas base (n, wins, losses, breakevens, PF, avg PnL) usan las
    MISMAS fórmulas que `calcular_metricas_ventana()` para que los números de
    esta sección sean comparables con las secciones 2-7 del reporte.
    """
    where = "tipo_senal = ? AND regime_state = ? AND timestamp_emision >= ?"
    params = (tipo, regime, T0_TIMESTAMP)

    base = calcular_metricas_ventana(conn, ventana, where, params)
    filas = _pnls_celda(conn, ventana, where, params)

    n = len(filas)
    pnls = [p for p, _ in filas]
    wins = sum(1 for _, res in filas if res == "WIN")
    losses = sum(1 for _, res in filas if res == "LOSS")
    breakevens = n - wins - losses

    # HR direccional (excluye breakevens) + IC de Wilson
    dir_acc = wins + losses
    hr_dir = (wins / dir_acc * 100) if dir_acc > 0 else 0.0
    hr_lo, hr_hi = _wilson_ci(wins, dir_acc)

    # IC del PF por bootstrap
    pf_lo, pf_hi = _bootstrap_pf_ci(pnls)

    pf = base["profit_factor"]
    pf_txt = "∞" if pf == float("inf") else f"{pf:.2f}"

    # Drawdown ordenado por tiempo (NO el de las secciones 2-7, que suma PnL
    # en orden de fila de SQLite; aquí la serie está ordenada por emisión)
    dd = 0.0
    if pnls:
        cum, peak, max_dd = 0.0, 0.0, 0.0
        for p in pnls:
            cum += p
            peak = max(peak, cum)
            max_dd = max(max_dd, peak - cum)
        dd = max_dd

    suficiente = n >= MIN_N_CELL
    if not suficiente:
        veredicto = "INSUFICIENTE"
    elif pf_lo is not None and pf_hi is not None and pf_lo >= PF_LIMITE_FAVORABLE:
        veredicto = "EDGE"
    elif pf_hi is not None and pf_hi < PF_LIMITE_ADVERSO:
        veredicto = "SIN EDGE"
    else:
        veredicto = "NEUTRO"

    return {
        "tipo": tipo,
        "regime": regime,
        "n": n,
        "wins": wins,
        "losses": losses,
        "breakevens": breakevens,
        "hr_incl": base["hit_rate"],
        "hr_dir": round(hr_dir, 2),
        "hr_ci_low": round(hr_lo * 100, 2) if hr_lo is not None else None,
        "hr_ci_high": round(hr_hi * 100, 2) if hr_hi is not None else None,
        "pf": pf,
        "pf_txt": pf_txt,
        "pf_ci_low": round(pf_lo, 3) if pf_lo is not None and np.isfinite(pf_lo) else (
            None if pf_lo is None else float("inf")
        ),
        "pf_ci_high": round(pf_hi, 3) if pf_hi is not None and np.isfinite(pf_hi) else (
            None if pf_hi is None else float("inf")
        ),
        "avg_pnl": round(base["avg_pnl"], 4),
        "drawdown_pp": round(dd, 2),
        "n_suficiente": suficiente,
        "veredicto": veredicto,
    }


def _veredicto_cruce(celdas: List[Dict[str, Any]]) -> Tuple[str, str, Dict[str, Any]]:
    """
    Aplica las reglas pre-registradas del ADR 001 y devuelve
    (veredicto, razón, cobertura).

    Reglas (endurecidas a priori en v1.1, 2026-11-30 — fijadas ANTES de mirar el
    resultado de producción; aplicadas por IC y no por valor puntual):

      H1 (filtrable)  ∃ régimen FAVORABLE elegible (n ≥ MIN_N_CELL) cuyo IC
                      inferior del PF ≥ 1.0  Y  ∃ régimen ADVERSO elegible
                      (n ≥ MIN_N_CELL) cuyo IC superior del PF < 1.0.
      H2 (estructural) TODAS las celdas LONG elegibles tienen IC superior del
                      PF < 1.0  Y  se observaron ≥ MIN_REGIMENES_PARA_H2 regímenes
                      elegibles  Y  al menos uno de ellos es adverso.
      INCONCLUSIVO     cualquier otro caso, incluidos los de potencia u
                      observación insuficiente.

    La cobertura indica qué fracción de las señales LONG resueltas cae en
    regímenes elegibles: con un solo régimen elegible, "pierde en todos los
    regímenes" es una afirmación sin respaldo.
    """
    long_elig = [c for c in celdas if c["tipo"] == "LONG" and c["n_suficiente"]]
    n_long_total = sum(c["n"] for c in celdas if c["tipo"] == "LONG")
    n_long_elegible = sum(c["n"] for c in long_elig)

    reg_elig = sorted({c["regime"] for c in long_elig})
    reg_observados = sorted({c["regime"] for c in celdas if c["n"] > 0})

    cobertura: Dict[str, Any] = {
        "n_long_total": n_long_total,
        "n_long_elegible": n_long_elegible,
        "pct_cobertura": round(n_long_elegible / n_long_total * 100, 2) if n_long_total else 0.0,
        "regimenes_observados": reg_observados,
        "regimenes_elegibles": reg_elig,
        "n_regimenes_elegibles": len(reg_elig),
        "min_regimenes_para_h2": MIN_REGIMENES_PARA_H2,
    }

    if not long_elig:
        n_max = max((c["n"] for c in celdas if c["tipo"] == "LONG"), default=0)
        return (
            "INCONCLUSIVO",
            f"Potencia insuficiente: ninguna celda LONG alcanza n >= {MIN_N_CELL} "
            f"(máximo observado: {n_max}).",
            cobertura,
        )

    fav = [c for c in long_elig if c["regime"] in REGIMENES_FAVORABLES]
    adv = [c for c in long_elig if c["regime"] in REGIMENES_ADVERSOS]

    fav_ok = [c for c in fav if c["pf_ci_low"] is not None and c["pf_ci_low"] >= PF_LIMITE_FAVORABLE]
    adv_ok = [c for c in adv if c["pf_ci_high"] is not None and c["pf_ci_high"] < PF_LIMITE_ADVERSO]

    # --- H2: perder en todos los regímenes elegibles ---
    # Endurecimiento a priori: exige ≥ MIN_REGIMENES_PARA_H2 regímenes elegibles
    # Y ≥ 1 régimen adverso elegible. Sin ambas condiciones, H1 y H2 no son
    # distinguibles con esta evidencia.
    todos_bajo = all(
        c["pf_ci_high"] is not None and c["pf_ci_high"] < PF_LIMITE_ADVERSO
        for c in long_elig
    )
    if todos_bajo and len(reg_elig) >= MIN_REGIMENES_PARA_H2 and adv_ok:
        detalle = ", ".join(f"{c['regime']} PF={c['pf_txt']}" for c in long_elig)
        return (
            "H2_ESTRUCTURAL",
            f"LONG significativamente por debajo de PF 1.0 en todos los regímenes elegibles "
            f"({detalle}), con {len(reg_elig)} regímenes elegibles y al menos uno adverso.",
            cobertura,
        )

    # --- H1: favorable > 1 con IC, adverso < 1 con IC ---
    if fav_ok and adv_ok:
        f = max(fav_ok, key=lambda c: c["pf"])
        a = min(adv_ok, key=lambda c: c["pf"])
        return (
            "H1_FILTRABLE",
            f"LONG con edge en {f['regime']} (PF={f['pf_txt']}, IC [{f['pf_ci_low']}, {f['pf_ci_high']}]) "
            f"y déficit en {a['regime']} (PF={a['pf_txt']}, IC [{a['pf_ci_low']}, {a['pf_ci_high']}]).",
            cobertura,
        )

    # --- INCONCLUSIVO, con la causa concreta ---
    if len(reg_elig) < MIN_REGIMENES_PARA_H2:
        razon = (
            f"Observación insuficiente: solo {len(reg_elig)} régimen(es) elegible(s) "
            f"(n >= {MIN_N_CELL}) y el H2 exige >= {MIN_REGIMENES_PARA_H2} "
            f"(afirmar que LONG pierde en TODOS los regímenes exige haber observado más de uno). "
            f"Regímenes observados: {', '.join(reg_observados) or '—'}. "
            f"No se implementa filtro ni se rediseña el score con esta evidencia."
        )
    elif not adv_ok:
        razon = (
            "Ningún régimen adverso elegible (TREND_DOWN/CHAOS) alcanza n >= "
            f"{MIN_N_CELL}, de modo que H1 (filtrable) y H2 (estructural) no son "
            "distinguibles con esta evidencia. No se implementa filtro ni se rediseña "
            "el score con esta evidencia."
        )
    else:
        razon = (
            "Ninguna combinación favorable/adversa alcanza significación con los umbrales pre-registrados. "
            "No se implementa filtro ni se rediseña el score con esta evidencia."
        )
    return ("INCONCLUSIVO", razon, cobertura)


def imprimir_cruce_tipo_regimen(
    conn: sqlite3.Connection,
    ventana: int = 24,
) -> Dict[str, Any]:
    """
    Sección 10: cruce tipo de señal × régimen, con n, IC y veredicto.

    Solo lectura. No escribe nada en la DB.
    """
    section("10. CRUCE TIPO × RÉGIMEN (diagnóstico LONG — ADR 001 Fase A)")

    # ── 10.1 Distribución de regímenes de la muestra ──
    subsection("10.1 DISTRIBUCIÓN DE REGÍMENES DE LA MUESTRA")

    # Filtro post-T_0 (ADR 001, "Muestra: Post-T_0 exclusivamente"): el pre-T_0 es
    # IS y no entra en la Fase A. Se informa cuántas señales quedan fuera.
    n_pre_t0 = conn.execute(
        f"""
        SELECT COUNT(*) FROM senales_validadas
        WHERE resuelto_{ventana}h = 1 AND timestamp_emision < {T0_TIMESTAMP}
        """
    ).fetchone()[0]
    print(
        f"  🔍 Filtro post-T_0 activo: timestamp_emision >= {T0_TIMESTAMP} "
        f"(2026-10-19 18:00 UTC) — {n_pre_t0:,} señales pre-T_0 (IS) excluidas."
    )

    # Chequeo de integridad de etiquetas: si la DB guardara 'LONG ' con espacio
    # final, el WHERE 'LONG' = 'LONG ' no coincide y TODAS las celdas darían n=0
    # sin avisar. Este chequeo convierte ese fallo silencioso en uno visible.
    vals_tipo = sorted(
        r[0] for r in conn.execute(
            "SELECT DISTINCT tipo_senal FROM senales_validadas WHERE tipo_senal IS NOT NULL"
        ).fetchall()
    )
    vals_reg = sorted(
        r[0] for r in conn.execute(
            "SELECT DISTINCT regime_state FROM senales_validadas WHERE regime_state IS NOT NULL"
        ).fetchall()
    )
    sospechoso = [v for v in vals_tipo + vals_reg if isinstance(v, str) and v != v.strip()]
    if sospechoso:
        print(f"  {_R}⚠️  Etiquetas con espacios alrededor: {sospechoso}{_RST}")
        print(f"     {_R}Las celdas pueden dar n=0 por desalineación de etiquetas.{_RST}")
    print(f"  Etiquetas presentes en la DB → tipos: {', '.join(vals_tipo) or '—'}")
    print(f"                              regímenes: {', '.join(vals_reg) or '—'}")

    dist_rows = conn.execute(
        f"""
        SELECT regime_state,
               COUNT(*) AS n,
               SUM(CASE WHEN tipo_senal = 'LONG' THEN 1 ELSE 0 END) AS n_long,
               SUM(CASE WHEN tipo_senal = 'SHORT' THEN 1 ELSE 0 END) AS n_short
        FROM senales_validadas
        WHERE resuelto_{ventana}h = 1 AND regime_state IS NOT NULL
          AND timestamp_emision >= {T0_TIMESTAMP}
        GROUP BY regime_state
        ORDER BY n DESC
        """
    ).fetchall()

    dist = []
    total_muestra = sum(r[1] for r in dist_rows)
    if not dist_rows:
        print(f"  {_Y}Sin señales resueltas a {ventana}h (post-T_0).{_RST}")
        return {"ventana": ventana, "min_n_celda": MIN_N_CELL, "celdas": [], "veredicto": "INCONCLUSIVO",
                "razon": "Sin datos resueltos post-T_0.", "distribucion_regimenes": [], "cobertura": {},
                "n_pre_t0_excluidas": n_pre_t0, "rango_fechas": "—"}

    print(f"\n  {'RÉGIMEN':<14}{'n':>8}{'% MUESTRA':>12}{'LONG':>8}{'SHORT':>8}  {'NOTA':>12}")
    print("  " + "─" * 62)
    for regime, n, n_long, n_short in dist_rows:
        pct = (n / total_muestra * 100) if total_muestra else 0.0
        # El peso de la muestra NO determina si una celda es fina: eso lo decide
        # el n por celda (tipo × régimen) en la tabla 10.2.
        nota = "mayoritario" if pct > 50 else ""
        dist.append({
            "regime": regime,
            "n": n,
            "pct": round(pct, 2),
            "n_long": n_long or 0,
            "n_short": n_short or 0,
        })
        print(f"  {regime:<14}{n:>8}{pct:>11.1f}%{n_long or 0:>8}{n_short or 0:>8}  {nota:>12}")

    # ── 10.2 Rango temporal ──
    rango = conn.execute(
        f"""
        SELECT MIN(fecha_hora_emision), MAX(fecha_hora_emision), COUNT(*)
        FROM senales_validadas
        WHERE resuelto_{ventana}h = 1
          AND timestamp_emision >= {T0_TIMESTAMP}
        """
    ).fetchone()
    rango_txt = f"{rango[0] or '—'} → {rango[1] or '—'} ({rango[2]:,} señales resueltas post-T_0)"

    # ── 10.3 Tabla de celdas ──
    subsection(f"10.2 CRUCE (ventana {ventana}h) — n, HR y PF con IC 95%")
    print(f"\n  n mínimo por celda para declarar edge: {MIN_N_CELL}   |   bootstrap PF: {N_BOOT} resampling, semilla {BOOT_SEED}")
    print(f"\n  {'TIPO':<6}{'RÉGIMEN':<14}{'n':>7}{'HR_dir':>9}{'IC HR':>16}{'PF':>8}{'IC PF':>16}{'PnL avg':>10}  {'VEREDICTO':<12}")
    print("  " + "─" * 104)

    celdas: List[Dict[str, Any]] = []
    for tipo in TIPOS:
        for regime in REGIMENES:
            c = _metricas_celda(conn, tipo, regime, ventana)
            celdas.append(c)
            hr_ic = (
                f"[{c['hr_ci_low']:.1f},{c['hr_ci_high']:.1f}]"
                if c["hr_ci_low"] is not None else "—"
            )
            pf_ic = (
                f"[{c['pf_ci_low']:.2f},{c['pf_ci_high']:.2f}]"
                if c["pf_ci_low"] is not None else "—"
            )
            print(
                f"  {tipo:<6}{c['regime']:<14}{c['n']:>7}{c['hr_dir']:>8.1f}%{hr_ic:>16}"
                f"{c['pf_txt']:>8}{pf_ic:>16}{c['avg_pnl']:>9.3f}%  {c['veredicto']:<12}"
            )

    # ── 10.4 Veredicto pre-registrado ──
    subsection("10.3 VEREDICTO PRE-REGISTRADO")
    veredicto, razon, cobertura = _veredicto_cruce(celdas)
    color = _G if veredicto == "H1_FILTRABLE" else (_R if veredicto == "H2_ESTRUCTURAL" else _Y)
    print(f"\n  {color}{veredicto}{_RST}")
    print(f"  {razon}")

    # Cobertura: qué fracción de las LONG resueltas cae en regímenes elegibles.
    # Con un solo régimen elegible, "pierde en todos los regímenes" no tiene base.
    reg_obs = cobertura["regimenes_observados"]
    reg_elig = cobertura["regimenes_elegibles"]
    print(
        f"\n  Cobertura LONG: {cobertura['n_long_elegible']:,} / {cobertura['n_long_total']:,} "
        f"señales ({cobertura['pct_cobertura']:.1f}%) en regímenes elegibles (n >= {MIN_N_CELL})."
    )
    print(
        f"  Regímenes observados: {', '.join(reg_obs) if reg_obs else '—'}  |  "
        f"Elegibles: {', '.join(reg_elig) if reg_elig else '—'} "
        f"({cobertura['n_regimenes_elegibles']} de {MIN_REGIMENES_PARA_H2} mínimos para H2)."
    )

    finas = [c for c in celdas if c["tipo"] == "LONG" and 0 < c["n"] < MIN_N_CELL]
    sufi = "1 celda" if len(finas) == 1 else f"{len(finas)} celdas"
    print(f"\n  {sufi} LONG quedan por debajo de n={MIN_N_CELL} y no cuentan para el veredicto.")
    print(f"  {rango_txt}")

    return {
        "ventana": ventana,
        "min_n_celda": MIN_N_CELL,
        "n_boot": N_BOOT,
        "boot_seed": BOOT_SEED,
        "distribucion_regimenes": dist,
        "celdas": celdas,
        "veredicto": veredicto,
        "razon": razon,
        "cobertura": cobertura,
        "n_pre_t0_excluidas": n_pre_t0,
        "rango_fechas": rango_txt,
    }


# ──────────────────────────────────────────────────────────────────────────────
# EXPORT A HTML
# ──────────────────────────────────────────────────────────────────────────────
def exportar_html(
    resumen: Dict[str, Any],
    por_ventana: Dict[int, Dict[str, Any]],
    por_regimen: Dict[str, Dict[str, Any]],
    por_calidad: Dict[str, Dict[str, Any]],
    por_activo: Dict[str, Dict[str, Any]],
    por_tipo: Dict[str, Dict[str, Any]],
    recomendaciones: List[str],
    cruce: Optional[Dict[str, Any]] = None,
) -> Path:
    """Exporta el informe a HTML."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Generar tabla de equity curve (24h)
    m_24h = por_ventana.get(24, {})
    equity_html = ""
    if m_24h.get("equity_curve"):
        # Simplificar a 50 puntos para visualización
        curve = m_24h["equity_curve"]
        step = max(1, len(curve) // 50)
        simplified = curve[::step]
        max_val = max(abs(min(simplified)), abs(max(simplified)), 1)

        bars = []
        for i, val in enumerate(simplified):
            height = abs(val) / max_val * 100
            color = "#22c55e" if val >= 0 else "#ef4444"
            direction = "up" if val >= 0 else "down"
            bars.append(
                f'<div class="bar {direction}" style="height:{height:.1f}%;background:{color};" '
                f'title="Trade {i+1}: {val:+.3f}%"></div>'
            )
        equity_html = f'<div class="equity-chart">{"".join(bars)}</div>'

    # v1.0.1: cálculo SEGURO del último valor de equity curve.
    # El bug era `m_24h.get('equity_curve', [0])[-1]` que reventaba
    # cuando la key existe con valor [] (Python no aplica el default ahí).
    _eq_last = _last_or_zero(m_24h.get("equity_curve"))
    _eq_class = "positive" if _eq_last >= 0 else "negative"

    # Panel del cruce tipo × régimen (sección 10)
    cruce_html = ""
    if cruce and cruce.get("celdas"):
        _v_cls = {
            "H1_FILTRABLE": "good",
            "H2_ESTRUCTURAL": "bad",
        }.get(cruce.get("veredicto", ""), "warn")

        _dist_rows = "".join(
            f"<tr><td><strong>{d['regime']}</strong></td><td>{d['n']}</td>"
            f"<td>{d['pct']:.1f}%</td><td>{d['n_long']}</td><td>{d['n_short']}</td></tr>"
            for d in cruce.get("distribucion_regimenes", [])
        )

        def _celda_row(c: Dict[str, Any]) -> str:
            hr_ic = (
                f"[{c['hr_ci_low']:.1f}, {c['hr_ci_high']:.1f}]"
                if c.get("hr_ci_low") is not None else "—"
            )
            pf_ci = (
                f"[{c['pf_ci_low']:.2f}, {c['pf_ci_high']:.2f}]"
                if c.get("pf_ci_low") is not None else "—"
            )
            _cls = (
                "positive" if c.get("veredicto") == "EDGE"
                else ("negative" if c.get("veredicto") == "SIN EDGE" else "")
            )
            return (
                f"<tr><td><strong>{c['tipo']}</strong></td><td>{c['regime']}</td>"
                f"<td>{c['n']}</td><td>{c['hr_dir']:.1f}%</td><td>{hr_ic}</td>"
                f"<td class=\"{_cls}\">{c['pf_txt']}</td><td>{pf_ci}</td>"
                f"<td>{c['avg_pnl']:+.3f}%</td><td>{c['veredicto']}</td></tr>"
            )

        _celdas_rows = "".join(_celda_row(c) for c in cruce.get("celdas", []))

        _cob = cruce.get("cobertura", {}) or {}
        _reg_obs = ", ".join(_cob.get("regimenes_observados", [])) or "—"
        _reg_elig = ", ".join(_cob.get("regimenes_elegibles", [])) or "—"
        _cob_html = (
            f"<p style=\"margin-top:0.6em;opacity:0.75;\">"
            f"Cobertura LONG: {_cob.get('n_long_elegible', 0):,} / {_cob.get('n_long_total', 0):,} "
            f"señales ({_cob.get('pct_cobertura', 0.0):.1f}%) en regímenes elegibles "
            f"(n ≥ {_cob.get('min_n_celda', MIN_N_CELL)}). "
            f"Regímenes observados: {_reg_obs} · Elegibles: {_reg_elig} "
            f"({_cob.get('n_regimenes_elegibles', 0)} de {_cob.get('min_regimenes_para_h2', MIN_REGIMENES_PARA_H2)} "
            f"mínimos para H2).</p>"
            f"<p style=\"margin-top:0.4em;opacity:0.75;\">"
            f"Muestra post-T_0 exclusivamente (timestamp_emision ≥ {T0_TIMESTAMP} · 2026-10-19 18:00 UTC): "
            f"{cruce.get('n_pre_t0_excluidas', 0):,} señales pre-T_0 (IS) excluidas.</p>"
        )

        cruce_html = f"""
    <div class="panel">
        <h2>🧭 Cruce Tipo × Régimen ({cruce.get('ventana', 24)}h)</h2>
        <div class="recommendation {_v_cls}">
            <strong>{cruce.get('veredicto', '—')}</strong> — {cruce.get('razon', '')}
        </div>
        <p style="margin-top:0.8em;opacity:0.75;">
            Rango: {cruce.get('rango_fechas', '—')} · n mínimo por celda: {cruce.get('min_n_celda', MIN_N_CELL)} ·
            IC del PF por bootstrap ({cruce.get('n_boot', N_BOOT)} resampling, semilla {cruce.get('boot_seed', BOOT_SEED)}).
            Celdas con n &lt; {cruce.get('min_n_celda', MIN_N_CELL)} no cuentan para el veredicto.
        </p>
        {_cob_html}

        <h2>Distribución de regímenes</h2>
        <table>
            <thead><tr><th>Régimen</th><th>n</th><th>% muestra</th><th>LONG</th><th>SHORT</th></tr></thead>
            <tbody>{_dist_rows}</tbody>
        </table>

        <h2>Tabla de celdas</h2>
        <table>
            <thead><tr><th>Tipo</th><th>Régimen</th><th>n</th><th>HR dir.</th><th>IC HR 95%</th>
            <th>PF</th><th>IC PF 95%</th><th>PnL avg</th><th>Veredicto celda</th></tr></thead>
            <tbody>{_celdas_rows}</tbody>
        </table>
    </div>
        """

    # Tablas de desglose
    def _make_table(data: Dict, cols: List[str]) -> str:
        rows_html = ""
        for key, m in data.items():
            if m["total"] == 0:
                continue
            pf_str = f"{m['profit_factor']:.2f}" if m["profit_factor"] != float("inf") else "∞"
            # v1.0.1: usar helper seguro
            pnl_acum = _last_or_zero(m["equity_curve"])
            rows_html += f"""
                <tr>
                    <td><strong>{key}</strong></td>
                    <td>{m['total']}</td>
                    <td>{m['hit_rate']:.1f}%</td>
                    <td>{pf_str}</td>
                    <td class="{'positive' if m['avg_pnl'] >= 0 else 'negative'}">{m['avg_pnl']:+.3f}%</td>
                    <td class="{'positive' if pnl_acum >= 0 else 'negative'}">{pnl_acum:+.3f}%</td>
                </tr>
            """
        return f"""
            <table>
                <thead>
                    <tr>{''.join(f'<th>{c}</th>' for c in cols)}</tr>
                </thead>
                <tbody>{rows_html}</tbody>
            </table>
        """

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <title>🦅 Validación de Señales — {datetime.now().strftime('%Y-%m-%d %H:%M')}</title>
    <style>
        :root {{
            --bg: #0f172a;
            --fg: #e2e8f0;
            --panel: #1e293b;
            --border: #334155;
            --green: #22c55e;
            --red: #ef4444;
            --yellow: #eab308;
            --blue: #3b82f6;
        }}
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: 'Segoe UI', system-ui, sans-serif;
            background: var(--bg);
            color: var(--fg);
            padding: 2em;
            line-height: 1.6;
        }}
        h1 {{ color: var(--blue); margin-bottom: 0.5em; font-size: 1.8em; }}
        h2 {{ color: var(--fg); margin: 1.5em 0 0.8em; font-size: 1.3em; border-bottom: 1px solid var(--border); padding-bottom: 0.3em; }}
        .panel {{
            background: var(--panel);
            border-radius: 8px;
            padding: 1.5em;
            margin-bottom: 1.5em;
            border: 1px solid var(--border);
        }}
        .stat {{ display: inline-block; margin-right: 2em; }}
        .stat-value {{ font-size: 1.8em; font-weight: bold; }}
        .stat-label {{ font-size: 0.85em; opacity: 0.7; }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin-top: 0.5em;
            font-size: 0.95em;
        }}
        th, td {{
            padding: 0.6em 0.8em;
            text-align: left;
            border-bottom: 1px solid var(--border);
        }}
        th {{ background: rgba(59, 130, 246, 0.1); color: var(--blue); font-weight: 600; }}
        .positive {{ color: var(--green); font-weight: 600; }}
        .negative {{ color: var(--red); font-weight: 600; }}
        .equity-chart {{
            display: flex;
            align-items: flex-end;
            height: 150px;
            gap: 2px;
            margin: 1em 0;
            padding: 0.5em;
            background: rgba(0,0,0,0.2);
            border-radius: 4px;
        }}
        .bar {{
            flex: 1;
            min-width: 4px;
            border-radius: 2px 2px 0 0;
            transition: opacity 0.2s;
        }}
        .bar:hover {{ opacity: 0.7; }}
        .recommendation {{
            padding: 0.8em 1em;
            margin: 0.5em 0;
            border-radius: 6px;
            border-left: 4px solid var(--blue);
            background: rgba(59, 130, 246, 0.1);
        }}
        .recommendation.good {{ border-left-color: var(--green); background: rgba(34, 197, 94, 0.1); }}
        .recommendation.bad {{ border-left-color: var(--red); background: rgba(239, 68, 68, 0.1); }}
        .recommendation.warn {{ border-left-color: var(--yellow); background: rgba(234, 179, 8, 0.1); }}
        .footer {{
            text-align: center;
            margin-top: 2em;
            opacity: 0.6;
            font-size: 0.85em;
        }}
    </style>
</head>
<body>
    <h1>🦅 Validación Estadística de Señales</h1>
    <p style="opacity:0.7;">Generado: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>

    <div class="panel">
        <h2>📊 Resumen Global</h2>
        <div class="stat">
            <div class="stat-value">{resumen['total']}</div>
            <div class="stat-label">Señales totales</div>
        </div>
        <div class="stat">
            <div class="stat-value">{resumen['resueltas']}</div>
            <div class="stat-label">Resueltas (24h)</div>
        </div>
        <div class="stat">
            <div class="stat-value">{resumen['pendientes']}</div>
            <div class="stat-label">Pendientes</div>
        </div>
        <div class="stat">
            <div class="stat-value">{resumen['snapshots']}</div>
            <div class="stat-label">Snapshots</div>
        </div>
        <p style="margin-top:1em;opacity:0.7;">
            Rango temporal: {resumen['primera'] or 'N/A'} → {resumen['ultima'] or 'N/A'}
        </p>
    </div>

    <div class="panel">
        <h2>💹 Equity Curve (24h)</h2>
        {equity_html if equity_html else '<p style="opacity:0.6;">Sin datos suficientes</p>'}
        <p style="margin-top:0.5em;">
            PnL acumulado: <span class="{_eq_class}">{_eq_last:+.3f}%</span>
            | Max Drawdown: <span class="negative">{m_24h.get('max_drawdown', 0):.3f}%</span>
        </p>
    </div>

    <div class="panel">
        <h2>📈 Hit Rate por Ventana</h2>
        <table>
            <thead>
                <tr><th>Ventana</th><th>Total</th><th>Hit Rate</th><th>Profit Factor</th><th>Avg PnL</th><th>Expectancy</th></tr>
            </thead>
            <tbody>
                {''.join(f"""
                    <tr>
                        <td><strong>{v}h</strong></td>
                        <td>{m['total']}</td>
                        <td>{m['hit_rate']:.1f}%</td>
                        <td>{f"{m['profit_factor']:.2f}" if m['profit_factor'] != float('inf') else '∞'}</td>
                        <td class="{'positive' if m['avg_pnl'] >= 0 else 'negative'}">{m['avg_pnl']:+.3f}%</td>
                        <td class="{'positive' if m['expectancy'] >= 0 else 'negative'}">{m['expectancy']:+.3f}%</td>
                    </tr>
                """ for v, m in por_ventana.items() if m['total'] > 0)}
            </tbody>
        </table>
    </div>

    <div class="panel">
        <h2>🎯 Desglose por Régimen</h2>
        {_make_table(por_regimen, ['Régimen', 'Total', 'Hit Rate', 'Profit Factor', 'Avg PnL', 'PnL Acum'])}
    </div>

    <div class="panel">
        <h2>⭐ Desglose por Calidad</h2>
        {_make_table(por_calidad, ['Calidad', 'Total', 'Hit Rate', 'Profit Factor', 'Avg PnL', 'PnL Acum'])}
    </div>

    <div class="panel">
        <h2>💎 Desglose por Activo</h2>
        {_make_table(por_activo, ['Activo', 'Total', 'Hit Rate', 'Profit Factor', 'Avg PnL', 'PnL Acum'])}
    </div>

    <div class="panel">
        <h2>↕️ Desglose por Tipo</h2>
        {_make_table(por_tipo, ['Tipo', 'Total', 'Hit Rate', 'Profit Factor', 'Avg PnL', 'PnL Acum'])}
    </div>

    {cruce_html}

    <div class="panel">
        <h2>🎯 Recomendaciones</h2>
        {''.join(f'<div class="recommendation">{r}</div>' for r in recomendaciones)}
    </div>

    <div class="footer">
        Reporte generado por report_validator.py v1.1.0 · mercabot_qwen
    </div>
</body>
</html>
"""

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write(html)

    return REPORT_PATH


def exportar_json(
    resumen: Dict[str, Any],
    por_ventana: Dict[int, Dict[str, Any]],
    por_regimen: Dict[str, Dict[str, Any]],
    por_calidad: Dict[str, Dict[str, Any]],
    por_activo: Dict[str, Dict[str, Any]],
    por_tipo: Dict[str, Dict[str, Any]],
    recomendaciones: List[str],
    cruce: Optional[Dict[str, Any]] = None,
) -> Path:
    """Exporta el informe a JSON."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Convertir numpy arrays a listas para JSON
    def _clean(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: _clean(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [_clean(v) for v in obj]
        elif isinstance(obj, (np.integer,)):
            return int(obj)
        elif isinstance(obj, (np.floating,)):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        elif obj == float("inf"):
            return "Infinity"
        return obj

    data = {
        "timestamp": datetime.now().isoformat(),
        "resumen": resumen,
        "por_ventana": {str(k): _clean(v) for k, v in por_ventana.items()},
        "por_regimen": _clean(por_regimen),
        "por_calidad": _clean(por_calidad),
        "por_activo": _clean(por_activo),
        "por_tipo": _clean(por_tipo),
        "recomendaciones": recomendaciones,
        "cruce_tipo_regimen": _clean(cruce) if cruce else {},
    }

    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    return JSON_PATH


# ──────────────────────────────────────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(description="Analizador estadístico de señales C4")
    parser.add_argument("--html", action="store_true", help="Exportar informe a HTML")
    parser.add_argument("--json", action="store_true", help="Exportar informe a JSON")
    parser.add_argument(
        "--db",
        default=str(DB_PATH),
        help=f"Ruta de la DB a analizar (default: {DB_PATH}). "
             "Ej: --db data/vault_v2_cloud.db para analizar la copia de producción.",
    )
    args = parser.parse_args()

    db_path = Path(args.db)

    print(f"\n{_C}{'═' * 78}{_RST}")
    print(f"{_C}  🦅 mercabot_qwen | REPORT VALIDATOR v1.1.0{_RST}")
    print(f"{_C}{'═' * 78}{_RST}")
    print(f"  📅 Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  🗄️  Base de datos: {db_path.resolve()}")
    print(f"  🔒 Modo: solo lectura (la DB nunca se modifica)")

    conn = check_db(db_path)

    try:
        # Ejecutar análisis
        resumen = imprimir_resumen_global(conn)
        por_ventana = imprimir_hit_rate(conn)
        por_rentabilidad = imprimir_profitabilidad(conn)
        por_regimen = imprimir_desglose_regimen(conn)
        por_calidad = imprimir_desglose_calidad(conn)
        por_activo = imprimir_desglose_activo(conn)
        por_tipo = imprimir_desglose_tipo(conn)
        recomendaciones = imprimir_recomendaciones(conn, por_regimen, por_calidad, por_activo)

        # Seccion 9: evolucion del macro
        if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='gem_macro_snapshot'").fetchone():
            imprimir_evolucion_macro(conn)

        # Seccion 10: cruce tipo x regimen (ADR 001 Fase A) — solo lectura
        cruce = imprimir_cruce_tipo_regimen(conn)

        # Exportar si se solicita
        if args.html:
            path = exportar_html(
                resumen, por_ventana, por_regimen, por_calidad, por_activo, por_tipo, recomendaciones, cruce
            )
            print(f"\n{_G}✅ Informe HTML exportado: {path.resolve()}{_RST}")

        if args.json:
            path = exportar_json(
                resumen, por_ventana, por_regimen, por_calidad, por_activo, por_tipo, recomendaciones, cruce
            )
            print(f"\n{_G}✅ Informe JSON exportado: {path.resolve()}{_RST}")

        print(f"\n{_C}{'═' * 78}{_RST}")
        print(f"{_G}  ✅ Análisis completado{_RST}")
        print(f"{_C}{'═' * 78}{_RST}\n")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
