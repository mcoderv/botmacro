#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analisis_gap_direccional.py  (P0 — medición central del freeze)
Pregunta: ¿el macro_score tiene poder predictivo DIRECCIONAL, o el P&L
observado es beta de mercado?

ESTIMANDOS

  (1) Alpha transversal  [principal]
      gap_c = media(r_i | LONG, ciclo c) - media(r_i | SHORT, ciclo c)
      donde r_i es el retorno de mercado (precio) del activo i en las 24h
      posteriores a la emisión. Ambos grupos comparten la ventana de mercado,
      de modo que la deriva del beta se cancela dentro del ciclo. Responde:
      ¿los activos que el bot marcó LONG rieron más que los que marcó SHORT?
      Inferencia: media(gap) con SE Newey-West sobre la serie de ciclos.

  (2) Beta de la posicion (descomposicion)
      PnL_bot = E[dir*r] = E[dir]*E[r]  +  Cov(dir, r)
                            <--- beta --->     <-- alpha -->
      El script reporta ambas partes y el residuo de alpha.

  (3) Timing time-series  [secundario]
      ¿El sesgo direccional AGREGADO del bot predice la direccion del mercado?
      Por ciclo: stance_c = mean(dir_i), mkt_c = mean(r_i).
      Regresion mkt_c = a + b*stance_c con SE Newey-West (test b != 0).

  (4) Direccion como clasificador binario (signo)
      accuracy de predecir sign(r) por ciclo, contra 50% de referencia.

METODOLOGIA
  - Resolucion de precio IDENTICA a C4._get_price_at_time:
    ORDER BY ABS(timestamp_unix - (emision+24h)) ASC LIMIT 1.
    Control: |pnl recalculado - pnl_pct_24h almacenado| debe ser ~0.
  - Newey-West (HAC, kernel Bartlett), lag por defecto 26
    (cadencia real ~53 min/ciclo => 24h ~ 27 ciclos solapados),
    sensitivity {13, 26, 52, 95}.
  - Block bootstrap movil (bloque 27 ciclos ~ 1 dia) como cross-check.
  - MDE al 80% de potencia contra el break-even operativo del bot (0.05%).

Todo READ-ONLY: abre la DB con mode=ro y no escribe nada.

Uso:
    python analisis_gap_direccional.py --db data\\vault_v2_cloud.db
    python analisis_gap_direccional.py --db data\\vault_v2_cloud.db --json
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import hashlib
import json
import math
import os
import random
import sqlite3
import sys
from collections import defaultdict

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────
SCRIPT_VERSION = "2.1.0"   # 2.1.0: + trazabilidad (version + sha1) en la salida
T0 = 1792432800            # 2026-10-19 18:00 UTC — inicio del freeze OOS
HORIZON = 24 * 3600        # horizonte de resolución, igual que C4
Z_975 = 1.959964          # normal 97.5%
Z_80 = 0.841621           # normal 80% (para MDE al 80% de potencia)
MDE_FACTOR = Z_975 + Z_80

# C4_BREAKEVEN_THRESHOLD_PCT = 0.05  (break-even operativo del bot)
# OJO CON LAS UNIDADES: ese 0.05 es POR SENAL. El estimando principal
# (gap_c) es POR CICLO. La conversion no es 1:1 y se calcula empiricamente.
#   PnL_ciclo = w_c * gap_c      con w_c = 2*a_c*b_c / n_c
#   (a_c = LONGs del ciclo, b_c = SHORTs, n_c = senales del ciclo)
#   alpha por senal = (Suma_c w_c) / N  *  gap   ->  factor_senal
# Con ciclos equilibrados (a=b) el factor es 0.5: un gap de 0.10%/ciclo son
# 0.05%/senal. Comparar el MDE por ciclo contra un umbral por senal subestima
# (o sobreestima) el poder por un factor ~2. El factor se mide, no se supone.
BREAKEVEN_PCT = 0.05

# Costos de transaccion round-trip (taker Hyperliquid ~0,045%/lado).
# Escenarios, no certezas.
COST_ESCENARIOS = {
    "optimista_0.04": 0.040,
    "central_0.09": 0.090,
    "pesimista_0.12": 0.120,
}

# Modo de lectura efectivo por DB (sqlite3.Connection no admite atributos).
MODOS_LECTURA: dict = {}


def _self_hash() -> str:
    """Huella del propio script en formato blob de git (igual que git hash-object).

    Asi la salida JSON dice de donde salio cada cifra y el auditor puede
    verificarla con: git hash-object analisis_gap_direccional.py
    """
    try:
        with open(os.path.abspath(__file__), "rb") as fh:
            data = fh.read()
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    except OSError:
        return "n/d"

# Funding: Hyperliquid liquida el funding por hora, de modo que una posicion
# abierta 24h atraviesa 24 intervalos. Es un SUPUESTO a validar; el script
# muestra sensibilidad para 1 / 3 / 24 intervalos por dia.
FUNDING_INTERVALS_DEFAULT = 24


# ─────────────────────────────────────────────────────────────────────────────
# UTILIDADES ESTADISTICAS (sin numpy: corre en cualquier venv)
# ─────────────────────────────────────────────────────────────────────────────
def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def p_value_two_sided(t: float) -> float:
    if not math.isfinite(t):
        return float("nan")
    return 2.0 * (1.0 - _phi(abs(t)))


def _mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def _quantile(sorted_xs, q: float) -> float:
    if not sorted_xs:
        return float("nan")
    if len(sorted_xs) == 1:
        return float(sorted_xs[0])
    pos = (len(sorted_xs) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_xs[int(pos)])
    frac = pos - lo
    return float(sorted_xs[lo]) * (1 - frac) + float(sorted_xs[hi]) * frac


def _percentiles(xs) -> dict:
    s = sorted(xs)
    return {
        "p50": _quantile(s, 0.50),
        "p85": _quantile(s, 0.85),
        "p95": _quantile(s, 0.95),
        "max": s[-1] if s else float("nan"),
        "min": s[0] if s else float("nan"),
        "mean": _mean(s),
    }


def newey_west_mean(values, lag: int) -> dict:
    """Media con SE HAC (Newey-West, kernel Bartlett) para la media muestral."""
    v = list(values)
    n = len(v)
    if n < 3:
        return {"mean": _mean(v), "se": float("nan"), "t": float("nan"),
                "p": float("nan"), "n": n, "lag": lag}
    m = _mean(v)
    dev = [x - m for x in v]
    s0 = sum(d * d for d in dev)
    for l in range(1, min(lag, n - 1) + 1):
        sl = sum(dev[i] * dev[i - l] for i in range(l, n))
        w = 1.0 - l / (lag + 1.0)
        s0 += 2.0 * w * sl
    var_hat = max(s0 / n, 0.0)
    se = math.sqrt(var_hat / n)
    t = (m / se) if se > 0 else (float("inf") if m > 0 else float("-inf"))
    return {"mean": m, "se": se, "t": t, "p": p_value_two_sided(t), "n": n, "lag": lag}


def nw_ols_slope(y, x, lag: int) -> dict:
    """OLS simple y = a + b*x con SE Newey-West (Bartlett) para b."""
    n = len(x)
    if n < 5:
        return {"b": float("nan"), "se": float("nan"), "t": float("nan"),
                "p": float("nan"), "a": float("nan"), "n": n}
    mx = _mean(x)
    my = _mean(y)
    sxx = sum((xi - mx) ** 2 for xi in x)
    if sxx <= 0:
        return {"b": float("nan"), "se": float("nan"), "t": float("nan"),
                "p": float("nan"), "a": my, "n": n}
    sxy = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    b = sxy / sxx
    a = my - b * mx
    e = [yi - a - b * xi for xi, yi in zip(x, y)]
    # Sandwich HAC Bartlett
    g0 = sum((xi * ei) ** 2 for xi, ei in zip(x, e))
    s = g0
    for l in range(1, min(lag, n - 1) + 1):
        gl = sum(x[i - l] * e[i - l] * x[i] * e[i] for i in range(l, n))
        w = 1.0 - l / (lag + 1.0)
        s += 2.0 * w * gl
    var_b = max(s, 0.0) / (sxx * sxx)
    se = math.sqrt(var_b)
    t = (b / se) if se > 0 else (float("inf") if b > 0 else float("-inf"))
    return {"b": b, "a": a, "se": se, "t": t, "p": p_value_two_sided(t), "n": n}


def _rankdata(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(x, y):
    if len(x) < 3:
        return float("nan")
    rx = _rankdata(x)
    ry = _rankdata(y)
    mx, my = _mean(rx), _mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den > 0 else float("nan")


def block_bootstrap_mean(values, block: int, reps: int, seed: int) -> dict:
    """Block bootstrap movil sobre la media."""
    v = list(values)
    n = len(v)
    if n < 5:
        return {"mean": float("nan"), "ci95": [float("nan")] * 2,
                "p_emp": float("nan"), "block": block, "reps": reps, "seed": seed}
    rng = random.Random(seed)
    block = max(1, min(block, n))
    nblocks = math.ceil(n / block)
    means = []
    for _ in range(reps):
        sample = []
        for _b in range(nblocks):
            start = rng.randrange(0, n - block + 1)
            sample.extend(v[start:start + block])
        sample = sample[:n]
        means.append(sum(sample) / len(sample))
    means.sort()
    obs = _mean(v)
    p_emp = (1.0 + sum(1 for mm in means if mm <= 0.0)) / (reps + 1.0)
    return {
        "mean": obs,
        "ci95": [_quantile(means, 0.025), _quantile(means, 0.975)],
        "p_emp": p_emp,
        "block": block,
        "reps": reps,
        "seed": seed,
    }


# ─────────────────────────────────────────────────────────────────────────────
# CARGA DE DATOS
# ─────────────────────────────────────────────────────────────────────────────
def load_db(db_path: str):
    """Abre la DB en solo lectura eligiendo el modo segun su estado.

    mode=ro (sin immutable): SQLite crea los sidecars -shm/-wal al abrir en
    lectura, incluso sin escribir. Sobre la DB de produccion eso deja archivos
    nuevos junto al dataset.

    mode=ro&immutable=1: no crea sidecars, PERO ignora cualquier -wal
    presente (lee solo lo consolidado en el .db).

    Regla: si hay un -wal con datos -> hay que leerlo (mode=ro, aunque cree
    sidecars); si no hay -> immutable=1 para no ensuciar el dataset.
    """
    if hay_wal_con_datos(db_path):
        uri = "file:" + db_path.replace("\\", "/") + "?mode=ro"
        modo = "mode=ro (lee -wal; puede crear sidecars)"
    else:
        uri = "file:" + db_path.replace("\\", "/") + "?mode=ro&immutable=1"
        modo = "mode=ro&immutable=1 (sin sidecars; -wal ignorado: no hay datos ahi)"
    conn = sqlite3.connect(uri, uri=True)
    # sqlite3.Connection no admite atributos arbitrarios: se lleva aparte.
    MODOS_LECTURA[db_path] = modo
    return conn


def hay_wal_con_datos(db_path: str) -> bool:
    """True si existe un -wal no trivial (datos no consolidados en el .db)."""
    wal = db_path + "-wal"
    if not os.path.exists(wal):
        return False
    try:
        return os.path.getsize(wal) > 0
    except OSError:
        return False


def load_signals(conn):
    q = """
        SELECT signal_id, timestamp_emision, activo, tipo_senal, macro_score,
               cycle_id, pnl_pct_24h, funding_pct_emision, precio_emision
          FROM senales_validadas
         WHERE timestamp_emision >= ?
           AND resuelto_24h = 1
           AND pnl_pct_24h IS NOT NULL
           AND precio_emision IS NOT NULL AND precio_emision > 0
         ORDER BY timestamp_emision
    """
    cols = ["signal_id", "ts", "activo", "tipo", "score", "cycle_id",
            "pnl_stored", "funding", "precio_emision"]
    return [dict(zip(cols, r)) for r in conn.execute(q, (T0,))]


def load_snapshots(conn):
    by_activo = defaultdict(lambda: ([], []))
    for ts, activo, precio in conn.execute(
            "SELECT timestamp_unix, activo, precio FROM price_snapshots "
            "WHERE precio IS NOT NULL AND precio > 0 ORDER BY activo, timestamp_unix"):
        ts_list, px_list = by_activo[activo]
        ts_list.append(ts)
        px_list.append(float(precio))
    max_ts = {a: lst[-1] for a, (lst, _) in by_activo.items() if lst}
    return by_activo, max_ts


def nearest_snapshot(by_activo, activo, target_ts):
    """Reproduce C4._get_price_at_time: ORDER BY ABS(timestamp_unix - ?) ASC LIMIT 1.
    Empates -> snapshot anterior (determinista)."""
    ts_list, px_list = by_activo.get(activo, (None, None))
    if not ts_list:
        return None
    i = bisect.bisect_left(ts_list, target_ts)
    best = None
    for j in (i - 1, i, i + 1):
        if 0 <= j < len(ts_list):
            d = abs(ts_list[j] - target_ts)
            if best is None or d < best[0] or (d == best[0] and ts_list[j] < best[1]):
                best = (d, ts_list[j], px_list[j])
    if best is None:
        return None
    return {"drift_s": best[0], "snap_ts": best[1], "precio": best[2]}


# ─────────────────────────────────────────────────────────────────────────────
# CALCULO
# ─────────────────────────────────────────────────────────────────────────────
def compute(conn, drift_max=None):
    sigs = load_signals(conn)
    snaps, max_ts = load_snapshots(conn)

    enriched = []
    censados = 0
    for s in sigs:
        target = s["ts"] + HORIZON
        snap = nearest_snapshot(snaps, s["activo"], target)
        if snap is None:
            continue
        # Censura de borde: no existe snapshot todavia para el objetivo 24h.
        # _get_price_at_time devuelve el mas cercano, que puede estar 24h antes
        # -> PnL de ventana corta, NO de 24h. Se marcan aparte.
        censureado = target > max_ts.get(s["activo"], 0)
        if censureado:
            censados += 1
        r = (snap["precio"] / s["precio_emision"] - 1.0) * 100.0
        dirn = 1 if s["tipo"] == "LONG" else -1
        s2 = dict(s)
        s2.update({
            "r": r,
            "dir": dirn,
            "drift_min": snap["drift_s"] / 60.0,
            "pnl_calc": dirn * r,
            "target_ts": target,
            "snap_ts": snap["snap_ts"],
            "censurado": censureado,
        })
        enriched.append(s2)

    used = [s for s in enriched if drift_max is None or s["drift_min"] <= drift_max]

    # ── Agrupacion por ciclo ───────────────────────────────────────────────
    # cycle_id vacio o nulo: se descarta (agruparia senales sin relacion en un
    # unico ciclo falso y contaminaria el estimando).
    n_sin_cycle = sum(1 for s in used if not (s.get("cycle_id") or "").strip())
    cyc = defaultdict(list)
    for s in used:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            cyc[cid].append(s)

    rows_cycle = []
    for cid, lst in cyc.items():
        longs = [s["r"] for s in lst if s["dir"] == 1]
        shorts = [s["r"] for s in lst if s["dir"] == -1]
        if not longs or not shorts:
            continue
        all_r = [s["r"] for s in lst]
        a_c, b_c, n_c = len(longs), len(shorts), len(lst)
        w_c = 2.0 * a_c * b_c / n_c          # PnL_ciclo = w_c * gap_c
        rows_cycle.append({
            "cycle_id": cid,
            "ts": min(s["ts"] for s in lst),
            "gap": _mean(longs) - _mean(shorts),
            "n_long": a_c,
            "n_short": b_c,
            "n": n_c,
            "w": w_c,
            "f": w_c / n_c,                  # gap por ciclo -> alpha por senal
            "mkt": _mean(all_r),
            "stance": _mean([s["dir"] for s in lst]),
        })
    rows_cycle.sort(key=lambda x: x["ts"])
    gaps = [c["gap"] for c in rows_cycle]

    # ── Benchmarks de nivel ────────────────────────────────────────────────
    tot_bot = sum(s["pnl_calc"] for s in used)
    tot_always_long = sum(s["r"] for s in used)
    tot_always_short = -tot_always_long
    tot_anti = -tot_bot
    mkt_c = {cid: _mean([s["r"] for s in cc]) for cid, cc in cyc.items()}
    tot_bh = sum(mkt_c[s["cycle_id"]] for s in used)
    tot_bot_beta = sum(s["dir"] * mkt_c[s["cycle_id"]] for s in used)
    tot_alpha = tot_bot - tot_bot_beta

    # Descomposicion E[dir*r] = E[dir]*E[r] + Cov(dir,r)
    n_used = len(used)
    e_dir = _mean([s["dir"] for s in used])
    e_r = _mean([s["r"] for s in used])
    cov_dir_r = (tot_bot / n_used) - e_dir * e_r
    beta_part = e_dir * e_r * n_used
    alpha_part = cov_dir_r * n_used

    # ── Nula: coin flip por señal ─────────────────────────────────────────
    rng_master = random.Random(20261130)
    r_by_signal = [s["r"] for s in used]
    cyc_index = defaultdict(list)
    for i, s in enumerate(used):
        cyc_index[s["cycle_id"]].append(i)
    rand_totals, rand_gap_means = [], []
    for _ in range(200):
        signs = [1 if rng_master.random() < 0.5 else -1 for _ in r_by_signal]
        rand_totals.append(sum(sg * r for sg, r in zip(signs, r_by_signal)))
        gvals = []
        for cid, idxs in cyc_index.items():
            lo = [r_by_signal[i] for i in idxs if signs[i] == 1]
            sh = [r_by_signal[i] for i in idxs if signs[i] == -1]
            if lo and sh:
                gvals.append(_mean(lo) - _mean(sh))
        if gvals:
            rand_gap_means.append(_mean(gvals))
    rand_totals.sort()
    rand_gap_means.sort()

    # ── Nula 2: permutacion DENTRO del ciclo (conserva el mix LONG/SHORT) ──
    # Esta es la nula que corresponde al estimando. La de arriba (signos i.i.d.
    # por senal) destruye la exposicion de mercado: un portfolio aleatorio no
    # puede capturar el 87% del P&L que viene de la exposicion del ciclo, asi
    # que comparar contra ella confunde beta con alpha. Aqui se permuta QUE
    # activo recibe cada signo DENTRO del ciclo, preservando cuantos LONG/SHORT
    # hay: la exposicion de mercado se conserva y solo se destruye el timing
    # transversal.
    #   E[total nula] = Suma_c (a_c - b_c) * mkt_c  = exposicion del bot
    #   bot - E[nula]  = alpha transversal (el estimando, en pp)
    rng_perm = random.Random(20261130)
    dir_por_senal = [s["dir"] for s in used]
    perm_totals, perm_gaps = [], []
    for _ in range(200):
        total = 0.0
        gvals = []
        for cid, idxs in cyc_index.items():
            k = sum(1 for i in idxs if dir_por_senal[i] == 1)
            if k == 0 or k == len(idxs):
                # un solo lado: la permutacion no cambia nada
                total += sum(dir_por_senal[i] * r_by_signal[i] for i in idxs)
                continue
            idx_perm = idxs[:]
            rng_perm.shuffle(idx_perm)
            lo = [r_by_signal[i] for i in idx_perm[:k]]
            sh = [r_by_signal[i] for i in idx_perm[k:]]
            total += sum(lo) - sum(sh)
            gvals.append(_mean(lo) - _mean(sh))
        perm_totals.append(total)
        if gvals:
            perm_gaps.append(_mean(gvals))
    perm_totals.sort()
    perm_gaps.sort()
    perm_mean = _mean(perm_totals) if perm_totals else float("nan")
    perm_sd = (math.sqrt(sum((x - perm_mean) ** 2 for x in perm_totals) / len(perm_totals))
               if len(perm_totals) > 1 else float("nan"))
    perm_p = ((1 + sum(1 for x in perm_totals if x >= tot_bot)) / (1 + len(perm_totals))
              if perm_totals else float("nan"))
    perm_z = ((tot_bot - perm_mean) / perm_sd
              if perm_totals and perm_sd and perm_sd > 0 else float("nan"))

    # ── Conversion gap (por ciclo) -> alpha (por senal) ────────────────────
    # alpha_total = Suma_c w_c * gap_c ; alpha_medio_por_senal = alpha_total / N
    # => un gap uniforme de g produce alpha por senal = g * factor_senal
    sum_w = sum(c["w"] for c in rows_cycle)
    factor_senal = sum_w / n_used if n_used else float("nan")
    umbral_gap_ciclo = (BREAKEVEN_PCT / factor_senal) if factor_senal else float("nan")
    alpha_total_ponderado = sum(c["w"] * c["gap"] for c in rows_cycle)
    alpha_por_senal = alpha_total_ponderado / n_used if n_used else float("nan")

    # ── Descomposicion por activo ─────────────────────────────────────────
    by_activo = defaultdict(list)
    for s in used:
        by_activo[s["activo"]].append(s)
    activo_rows = []
    for a, lst in sorted(by_activo.items()):
        r_long = [s["r"] for s in lst if s["dir"] == 1]
        r_short = [s["r"] for s in lst if s["dir"] == -1]
        alpha_i = [s["pnl_calc"] - s["dir"] * mkt_c[s["cycle_id"]] for s in lst]
        activo_rows.append({
            "activo": a,
            "n": len(lst),
            "n_long": len(r_long),
            "n_short": len(r_short),
            "pnl_total": sum(s["pnl_calc"] for s in lst),
            "pnl_medio": _mean([s["pnl_calc"] for s in lst]),
            "alpha_total": sum(alpha_i),
            "alpha_medio": _mean(alpha_i),
            "r_medio_long": _mean(r_long) if r_long else None,
            "r_medio_short": _mean(r_short) if r_short else None,
            "funding_medio": _mean([s["funding"] for s in lst]),
        })

    # ── Estabilidad temporal ──────────────────────────────────────────────
    rolling = []
    if rows_cycle:
        t_ini, t_fin = rows_cycle[0]["ts"], rows_cycle[-1]["ts"]
        win = 14 * 86400
        start = t_ini
        while start <= t_fin:
            end = start + win
            sub = [c["gap"] for c in rows_cycle if start <= c["ts"] < end]
            if len(sub) >= 5:
                rolling.append({"ini": start, "fin": end, "n": len(sub), "gap": _mean(sub)})
            start = end

    # ── Timing time-series ────────────────────────────────────────────────
    stance = [c["stance"] for c in rows_cycle]
    mkt = [c["mkt"] for c in rows_cycle]
    ts_corr = spearman(stance, mkt)

    # ── Accuracy direccional binaria (por ciclo) ──────────────────────────
    hits, tot_cls = 0, 0
    for cid, lst in cyc.items():
        for s in lst:
            if abs(s["r"]) < 1e-12:
                continue
            tot_cls += 1
            if (s["dir"] > 0) == (s["r"] > 0):
                hits += 1
    acc = hits / tot_cls if tot_cls else float("nan")

    # ── Funding ───────────────────────────────────────────────────────────
    fund_long = [s["funding"] for s in used if s["dir"] == 1]
    fund_short = [s["funding"] for s in used if s["dir"] == -1]
    # Impacto en PnL: LONG paga cuando funding>0, SHORT cobra.
    # PnL_impacto = -dir * funding * intervalos
    funding_impact = {k: sum((-s["dir"]) * s["funding"] * k for s in used)
                      for k in (1, 3, 24)}
    pnl_medio = tot_bot / n_used if n_used else float("nan")

    drifts = [s["drift_min"] for s in enriched]
    diff_resol = [abs(s["pnl_calc"] - s["pnl_stored"]) for s in enriched]
    n_censurados = sum(1 for s in enriched if s["censurado"])

    # ── Corte de datos: la DB de produccion CRECE (el bot sigue vivo) ─────
    # Sin esto, una medicion medida hoy no es reproducible manana: el mismo
    # script sobre un restore posterior dara otros numeros. Se registra el
    # estado exacto del dataset sobre el que se midio.
    corte = {}
    try:
        corte["senales_max_emision"] = conn.execute(
            "SELECT MAX(timestamp_emision) FROM senales_validadas").fetchone()[0]
        corte["snapshots_max_ts"] = conn.execute(
            "SELECT MAX(timestamp_unix) FROM price_snapshots").fetchone()[0]
        corte["gem_snapshot_max_ts"] = conn.execute(
            "SELECT MAX(timestamp_unix) FROM gem_macro_snapshot").fetchone()[0]
        corte["ciclos_registrados_max"] = conn.execute(
            "SELECT COUNT(DISTINCT cycle_id) FROM gem_macro_snapshot").fetchone()[0]
        corte["senales_total_tabla"] = conn.execute(
            "SELECT COUNT(*) FROM senales_validadas").fetchone()[0]
    except sqlite3.Error:
        pass

    return {
        "n_senales_post_t0": len(sigs),
        "n_senales_con_precio": len(enriched),
        "n_senales_usadas": n_used,
        "n_censurados_borde": n_censurados,
        "n_ciclos_total": len(cyc),
        "n_ciclos_con_gap": len(rows_cycle),
        "ciclos_descartados_sin_lado": len(cyc) - len(rows_cycle),
        "n_senales_sin_cycle_id": n_sin_cycle,
        "corte_de_datos": corte,
        "ventana": {
            "t_ini": rows_cycle[0]["ts"] if rows_cycle else None,
            "t_fin": rows_cycle[-1]["ts"] if rows_cycle else None,
        },
        "gaps": gaps,
        "rows_cycle": rows_cycle,
        "drift_min": _percentiles(drifts),
        "drift_sobre_60min": sum(1 for d in drifts if d > 60.0),
        "drift_sobre_30min": sum(1 for d in drifts if d > 30.0),
        "resolucion_vs_almacenado": _percentiles(diff_resol),
        "benchmarks": {
            "bot_total_pct": tot_bot,
            "bot_medio_por_senal": pnl_medio,
            "always_long_total_pct": tot_always_long,
            "always_short_total_pct": tot_always_short,
            "anti_senal_total_pct": tot_anti,
            "buy_hold_basket_total_pct": tot_bh,
            "bot_con_retorno_basket_total_pct": tot_bot_beta,
            "alpha_transversal_total_pct": tot_alpha,
            "beta_posicion_total_pct": beta_part,
            "alpha_covarianza_total_pct": alpha_part,
            "e_dir": e_dir,
            "e_r": e_r,
            "random_total_p05": _quantile(rand_totals, 0.05),
            "random_total_p50": _quantile(rand_totals, 0.50),
            "random_total_p95": _quantile(rand_totals, 0.95),
            "random_gap_p05": _quantile(rand_gap_means, 0.05),
            "random_gap_p50": _quantile(rand_gap_means, 0.50),
            "random_gap_p95": _quantile(rand_gap_means, 0.95),
            "n_semillas_random": 200,
            "perm_total_p05": _quantile(perm_totals, 0.05),
            "perm_total_p50": _quantile(perm_totals, 0.50),
            "perm_total_p95": _quantile(perm_totals, 0.95),
            "perm_mean": perm_mean,
            "perm_sd": perm_sd,
            "perm_p": perm_p,
            "perm_z": perm_z,
            "perm_gap_p05": _quantile(perm_gaps, 0.05),
            "perm_gap_p50": _quantile(perm_gaps, 0.50),
            "perm_gap_p95": _quantile(perm_gaps, 0.95),
            "n_semillas_perm": 200,
        },
        "conversion": {
            "factor_senal": factor_senal,
            "umbral_gap_ciclo": umbral_gap_ciclo,
            "alpha_total_ponderado": alpha_total_ponderado,
            "alpha_por_senal": alpha_por_senal,
        },
        "timing_ts": {
            "spearman_stance_mkt": ts_corr,
            "accuracy_direccional": acc,
            "n_clasificados": tot_cls,
        },
        "por_activo": activo_rows,
        "rolling_14d": rolling,
        "funding": {
            "media_long": _mean(fund_long) if fund_long else None,
            "media_short": _mean(fund_short) if fund_short else None,
            "impacto_pnl_por_intervalos": funding_impact,
        },
    }


# ─────────────────────────────────────────────────────────────────────────────
# INFERENCIA
# ─────────────────────────────────────────────────────────────────────────────
def inferencia(res, lags=(13, 26, 52, 95), reps=5000, seed=20261130, drift_max=None):
    gaps = res["gaps"]
    out = {"lags": {}}
    for lag in lags:
        out["lags"][str(lag)] = newey_west_mean(gaps, lag)
    out["bootstrap"] = block_bootstrap_mean(gaps, block=27, reps=reps, seed=seed)

    rc = res["rows_cycle"]
    out["ols_ts"] = {str(l): nw_ols_slope([c["mkt"] for c in rc],
                                           [c["stance"] for c in rc], l)
                     for l in lags}

    principal = out["lags"]["26"]
    mde = MDE_FACTOR * principal["se"] if math.isfinite(principal["se"]) else float("nan")
    out["mde_80"] = mde
    out["n_ciclos"] = len(gaps)

    # Conversion a unidades por senal (el gap es por ciclo, el break-even por senal)
    conv = res.get("conversion") or {}
    f = conv.get("factor_senal") or float("nan")
    out["factor_senal"] = f
    out["mde_80_por_senal"] = mde * f if math.isfinite(mde) and math.isfinite(f) else float("nan")
    out["umbral_gap_ciclo"] = conv.get("umbral_gap_ciclo")
    out["mde_80_es_util"] = bool(math.isfinite(out["mde_80_por_senal"])
                                 and out["mde_80_por_senal"] < BREAKEVEN_PCT)

    # Proyeccion de potencia: cuantos ciclos/dias faltan para resolver la pregunta
    proj = {}
    umbral = out.get("umbral_gap_ciclo")
    se = principal["se"]
    n = len(gaps)
    rc = res["rows_cycle"]
    dias = ((rc[-1]["ts"] - rc[0]["ts"]) / 86400.0) if len(rc) > 1 else float("nan")
    tasa = (n / dias) if (math.isfinite(dias) and dias > 0) else float("nan")
    if umbral and math.isfinite(umbral) and umbral > 0 and math.isfinite(se) and se > 0:
        se_req = umbral / MDE_FACTOR
        n_req = n * (se / se_req) ** 2
        se_ci = umbral / Z_975
        n_ci = n * (se / se_ci) ** 2
        ahora = dt.datetime.now(dt.timezone.utc)

        def _fecha(dias_extra):
            if not (math.isfinite(dias_extra) and dias_extra > 0):
                return None
            return (ahora + dt.timedelta(days=dias_extra)).strftime("%Y-%m-%d")

        d_req = (n_req - n) / tasa if math.isfinite(tasa) and tasa > 0 else float("nan")
        d_ci = (n_ci - n) / tasa if math.isfinite(tasa) and tasa > 0 else float("nan")
        proj = {
            "n_ciclos_actual": n,
            "n_ciclos_requeridos": n_req,
            "factor_muestra": n_req / n if n else float("nan"),
            "cadencia_ciclos_dia": tasa,
            "dias_adicionales": d_req,
            "fecha_estimada": _fecha(d_req),
            "n_ciclos_para_descartar": n_ci,
            "dias_adicionales_ci": d_ci,
            "fecha_estimada_ci": _fecha(d_ci),
            "umbral_gap_ciclo": umbral,
        }
    out["potencia"] = proj

    # Sensibilidad al drift: recalcular el gap solo con senales de drift bajo
    if drift_max is None:
        out["sens_drift"] = {}
    return out


def _gap_con_drift(conn, drift_max, lag=26):
    """Recalcula el estimando principal restringiendo por drift."""
    r2 = compute(conn, drift_max=drift_max)
    return newey_west_mean(r2["gaps"], lag)


def veredicto(res, inf):
    """Gates pre-registrados (respuesta al auditor, seccion 4)."""
    # Los umbrales se comparan SIEMPRE en las mismas unidades:
    #   - el estimando gap_c es POR CICLO
    #   - el break-even operativo 0.05% es POR SENAL
    #   - la conversion se mide (factor_senal), no se supone.
    g = inf["lags"]["26"]
    p, gap, mde = g["p"], g["mean"], inf["mde_80"]
    mde_sen = inf.get("mde_80_por_senal", float("nan"))
    umbral = inf.get("umbral_gap_ciclo")
    proj = inf.get("potencia") or {}
    gates = []

    gap_sen = gap * inf.get("factor_senal", float("nan"))
    # ORDEN DE LOS GATES, corregido: un resultado significativo NUNCA se anula
    # por un calculo de potencia. El gate de potencia solo aplica cuando la
    # significancia NO resuelve la pregunta (p >= 0.05): ahi cabe que la
    # muestra no alcance. (Defecto propio detectado en la validacion con mocks:
    # con alpha plantado de 0.08%/senal el gate viejo devolvia
    # INCONCLUSIVO_POR_MUESTRA pese a p < 1e-6 y efecto 6x el break-even.)
    if p < 0.05 and gap > 0 and umbral is not None and gap >= umbral:
        gates.append({
            "gate": "SIGNIFICANCIA",
            "estado": "PODER_PREDICTIVO_CONFIRMADO",
            "detalle": (f"gap = {gap:.4f}%/ciclo ({gap_sen:.4f}%/senal), p = {p:.4f}, "
                        f"MDE = {mde:.4f}%/ciclo. El score tiene poder predictivo "
                        f"direccional y el efecto supera el break-even operativo."),
        })
    elif p < 0.05 and gap > 0:
        gates.append({
            "gate": "SIGNIFICANCIA",
            "estado": "SIGNIFICATIVO_PERO_ABAJO_BREAKEVEN",
            "detalle": (f"gap = {gap:.4f}%/ciclo ({gap_sen:.4f}%/senal, p = {p:.4f}) pero "
                        f"el break-even operativo es {BREAKEVEN_PCT}%/senal = "
                        f"{umbral:.4f}%/ciclo. Hay senal, no hay edge negocio."),
        })
    elif p < 0.05:
        gates.append({
            "gate": "SIGNIFICANCIA",
            "estado": "SIN_PODER_PREDICTIVO",
            "detalle": (f"gap = {gap:.4f}%/ciclo ({gap_sen:.4f}%/senal), p = {p:.4f}. "
                        f"El score no separa el activo que sube del que baja dentro del "
                        f"ciclo: el P&L observado es beta."),
        })
    elif not inf["mde_80_es_util"]:
        gates.append({
            "gate": "POTENCIA",
            "estado": "INCONCLUSIVO_POR_MUESTRA",
            "detalle": (f"gap = {gap:.4f}%/ciclo ({gap_sen:.4f}%/senal), p = {p:.4f} "
                        f"(no significativo). El MDE al 80% es {mde:.4f}%/ciclo = "
                        f"{mde_sen:.4f}%/senal, por encima del break-even de "
                        f"{BREAKEVEN_PCT}%/senal: la muestra no alcanza para resolver "
                        f"la pregunta ni a favor ni en contra."
                        + (f" Se necesitan {proj['n_ciclos_requeridos']:.0f} ciclos con "
                           f"gap ({proj['factor_muestra']:.1f}x la muestra actual) a la "
                           f"cadencia medida de {proj['cadencia_ciclos_dia']:.2f} "
                           f"ciclos/dia: ~{proj['dias_adicionales']:.0f} dias mas "
                           f"(fecha estimada {proj['fecha_estimada']})."
                           if proj else "")),
        })
    else:
        gates.append({
            "gate": "SIGNIFICANCIA",
            "estado": "SIN_PODER_PREDICTIVO",
            "detalle": (f"gap = {gap:.4f}%/ciclo ({gap_sen:.4f}%/senal), p = {p:.4f}. "
                        f"La muestra tiene potencia para detectar el break-even "
                        f"(MDE = {mde_sen:.4f}%/senal < {BREAKEVEN_PCT}%/senal) y no lo "
                        f"encuentra: el score no separa el activo que sube del que baja "
                        f"dentro del ciclo."),
        })
    return {"gate_principal": gates[-1]["estado"], "gates": gates}


# ─────────────────────────────────────────────────────────────────────────────
# REPORTE
# ─────────────────────────────────────────────────────────────────────────────
def fmt(x, nd=4):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "n/d"
    return f"{x:.{nd}f}"


def _f(ts):
    if ts is None:
        return "n/d"
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")


def imprimir(res, inf, verd, args):
    L = []
    A = L.append
    A("=" * 78)
    A("P0 — GAP DIRECCIONAL POR CICLO  (¿alpha o beta?)")
    A("=" * 78)
    A(f"  script: analisis_gap_direccional.py v{SCRIPT_VERSION}  sha1(git)={_self_hash()}")
    A("")
    A("[MUESTRA]")
    A(f"  senales post-T_0 resueltas 24h      : {res['n_senales_post_t0']}")
    A(f"  senales con precio de resolucion   : {res['n_senales_con_precio']}")
    A(f"  senales usadas                     : {res['n_senales_usadas']}")
    A(f"  ciclos totales                     : {res['n_ciclos_total']}")
    A(f"  ciclos con gap definido            : {res['n_ciclos_con_gap']}")
    A(f"  ciclos descartados (un solo lado)   : {res['ciclos_descartados_sin_lado']}")
    if res.get("n_senales_sin_cycle_id"):
        A(f"  senales sin cycle_id (descartadas) : {res['n_senales_sin_cycle_id']}")
    if res["ventana"]["t_ini"]:
        A(f"  ventana                             : {_f(res['ventana']['t_ini'])} -> "
          f"{_f(res['ventana']['t_fin'])} UTC")
    co = res.get("corte_de_datos") or {}
    if co:
        A("")
        A("[CORTE DE DATOS] (la DB de produccion CRECE: el bot sigue vivo)")
        A(f"  ultima senal registrada            : {_f(co['senales_max_emision'])} UTC"
          if co.get("senales_max_emision") else "  (n/d)")
        A(f"  ultimo snapshot de precio          : {_f(co['snapshots_max_ts'])} UTC"
          if co.get("snapshots_max_ts") else "  (n/d)")
        A(f"  filas totales en senales_validadas : {co.get('senales_total_tabla', 'n/d')}")
        A(f"  ciclos registrados (toda la DB)    : {co.get('ciclos_registrados_max', 'n/d')}")
        A("  -> Esta medicion es reproducible solo contra ESTE corte.")
        A("     Un restore posterior dara numeros distintos (mas datos).")
    A("")
    A("[CONTROL] LOOKUP DE PRECIO (debe reproducir C4)")
    A(f"  modo de lectura                     : {res.get('modo_lectura', 'n/d')}")
    d = res["drift_min"]
    A(f"  drift |ts_snapshot - (emision+24h)| : p50 {fmt(d['p50'],1)} min"
      f" | p95 {fmt(d['p95'],1)} min | max {fmt(d['max'],1)} min")
    A(f"  senales con drift > 30 min          : {res['drift_sobre_30min']}"
      f" ({100.0*res['drift_sobre_30min']/max(1,res['n_senales_con_precio']):.1f}%)")
    A(f"  senales con drift > 60 min          : {res['drift_sobre_60min']}"
      f" ({100.0*res['drift_sobre_60min']/max(1,res['n_senales_con_precio']):.1f}%)")
    A(f"  senales censuradas por borde        : {res['n_censurados_borde']}"
      f"  (objetivo 24h mas alla del ultimo snapshot -> ventana < 24h)")
    rv = res["resolucion_vs_almacenado"]
    A(f"  |pnl recalculado - pnl almacenado|  : p50 {rv['p50']:.2e}% | p95 {rv['p95']:.2e}%"
      f" | max {rv['max']:.2e}%")
    A("")
    A("[1] ESTIMANDO PRINCIPAL — gap transversal por ciclo")
    A("    gap_c = media(r | LONG, ciclo) - media(r | SHORT, ciclo)")
    g = inf["lags"]["26"]
    A(f"  mean(gap)   = {g['mean']:.6f} %")
    A(f"  SE (NW,26)  = {g['se']:.6f} %")
    A(f"  t           = {g['t']:.4f}")
    A(f"  p-valor     = {g['p']:.6f}")
    A(f"  n ciclos    = {g['n']}")
    bs = inf["bootstrap"]
    A(f"  block bootstrap (bloque=27, {bs['reps']} reps, seed={bs['seed']}):")
    A(f"      IC95%              = [{bs['ci95'][0]:.6f}, {bs['ci95'][1]:.6f}] %")
    A(f"      p empirico P(<=0)  = {bs['p_emp']:.6f}")
    A("")
    A("[2] SENSIBILIDAD AL LAG DE NEWEY-WEST")
    A(f"  {'lag':>5} | {'SE':>12} | {'t':>10} | {'p':>10}")
    A("  " + "-" * 46)
    for lag in ("13", "26", "52", "95"):
        r = inf["lags"][lag]
        A(f"  {lag:>5} | {r['se']:>12.6f} | {r['t']:>10.4f} | {r['p']:>10.6f}")
    A("")
    A("[2b] SENSIBILIDAD AL DRIFT DEL LOOKUP (señalas con drift > N minutos)")
    sd = inf.get("sens_drift") or {}
    if not sd:
        A("  (no disponible)")
    else:
        for dm, r in sd.items():
            A(f"  drift <= {dm:>4} min : mean(gap) = {r['mean']:+.6f} % | SE = {r['se']:.6f}"
              f" | t = {r['t']:.4f} | p = {r['p']:.6f}")
    A("  (el look-up toma el snapshot MAS CERCANO; price_snapshots CRECE, asi que el")
    A("   snapshot mas cercano de hoy puede no ser el que uso C4 el dia del calculo)")
    A("")
    A("[3] MDE AL 80% DE POTENCIA (break-even operativo = "
      f"{BREAKEVEN_PCT}%/senal)")
    conv = res.get("conversion") or {}
    A(f"  factor ciclo->senal (medido)     : {conv.get('factor_senal', float('nan')):.4f}")
    A(f"  MDE = (z97.5 + z80) * SE         : {inf['mde_80']:.6f} %/ciclo")
    A(f"    equivalente por senal           : {inf.get('mde_80_por_senal', float('nan')):.6f} %/senal")
    A(f"  break-even {BREAKEVEN_PCT}%/senal  ->  gap minimo de: "
      f"{inf.get('umbral_gap_ciclo', float('nan')):.6f} %/ciclo")
    A(f"  El test puede resolver la pregunta? : "
      f"{'SI' if inf['mde_80_es_util'] else 'NO -> INCONCLUSIVO POR MUESTRA'}")
    pr = inf.get("potencia") or {}
    if pr:
        A("")
        A("  PROYECCION DE MUESTRA NECESARIA (cadencia real medida, no la de la spec):")
        A(f"      ciclos con gap hoy                 : {pr['n_ciclos_actual']:.0f}")
        A(f"      cadencia medida                    : {pr['cadencia_ciclos_dia']:.2f} ciclos/dia")
        A(f"      ciclos para potencia 80%           : {pr['n_ciclos_requeridos']:.0f}"
          f"  ({pr['factor_muestra']:.1f}x la muestra actual)")
        A(f"      dias adicionales                   : ~{pr['dias_adicionales']:.0f}"
          f"   (fecha estimada {pr['fecha_estimada']})")
        A(f"      ciclos para DESCARTAR break-even por CI: {pr['n_ciclos_para_descartar']:.0f}"
          f"  -> ~{pr['dias_adicionales_ci']:.0f} dias (fecha {pr['fecha_estimada_ci']})")
    A("")
    A("[4] DESCOMPOSICION DEL P&L: ALPHA vs BETA")
    b = res["benchmarks"]
    A("  Descomposicion CONTABLE (la que responde la pregunta):")
    A(f"  PnL bruto del bot                     = {b['bot_total_pct']:>12.2f} pp")
    A(f"    exposicion de mercado (beta ciclo) = {b['bot_con_retorno_basket_total_pct']:>12.2f} pp"
      f"   ({100.0*b['bot_con_retorno_basket_total_pct']/max(1e-9,abs(b['bot_total_pct'])):.0f}% del bruto)")
    A(f"    alpha transversal (residuo)        = {b['alpha_transversal_total_pct']:>12.2f} pp")
    A(f"      -> por senal                     = "
      f"{b['alpha_transversal_total_pct']/max(1,res['n_senales_usadas']):.6f} %/senal"
      f"   (break-even {BREAKEVEN_PCT}%/senal)")
    A(f"    alpha via estimando gap (ponderado) = {conv.get('alpha_total_ponderado', float('nan')):>12.2f} pp"
      f"   -> {conv.get('alpha_por_senal', float('nan')):.6f} %/senal")
    A("")
    A("  Descomposicion INCONDICIONAL (Cov) - contexto, NO es el estimando:")
    A(f"  E[dir] (sesgo direccional del bot)  = {b['e_dir']:+.4f}")
    A(f"  E[r]   (retorno medio de mercado)    = {b['e_r']:+.4f} %")
    A(f"  beta de la posicion  E[dir]*E[r]*N   = {b['beta_posicion_total_pct']:>12.2f} pp")
    A(f"  alpha por covarianza Cov(dir,r)*N    = {b['alpha_covarianza_total_pct']:>12.2f} pp")
    A("  (mezcla el factor de mercado: NO debe leerse como 'alpha del timing')")
    A("")
    A("[5] BENCHMARKS (mismas senales, misma funcion de resolucion)")
    A(f"  bot (direccion del score)       : {b['bot_total_pct']:>12.2f} pp"
      f"   (medio {b['bot_medio_por_senal']:.4f}%/senal)")
    A(f"  siempre LONG                    : {b['always_long_total_pct']:>12.2f} pp")
    A(f"  siempre SHORT                   : {b['always_short_total_pct']:>12.2f} pp")
    A(f"  anti-senal (todo al reves)      : {b['anti_senal_total_pct']:>12.2f} pp")
    A(f"  buy-and-hold basket equal-weight : {b['buy_hold_basket_total_pct']:>12.2f} pp")
    A(f"  bot con retorno del basket      : {b['bot_con_retorno_basket_total_pct']:>12.2f} pp")
    A(f"  random signos i.i.d. ({b['n_semillas_random']} semillas) - NO es la nula del estimando:")
    A(f"      total  p05 {b['random_total_p05']:.2f} | p50 {b['random_total_p50']:.2f}"
      f" | p95 {b['random_total_p95']:.2f} pp")
    A(f"      gap    p05 {b['random_gap_p05']:.6f} | p50 {b['random_gap_p50']:.6f}"
      f" | p95 {b['random_gap_p95']:.6f} %")
    A("      (destruye la exposicion de mercado: un portfolio aleatorio no puede")
    A("       capturar el beta del ciclo, asi que compara beta contra 'alpha')")
    A("")
    A(f"  NULA CORRECTA: permutacion DENTRO del ciclo, conserva el mix LONG/SHORT")
    A(f"      ({b['n_semillas_perm']} semillas) - destruye SOLO el timing transversal:")
    A(f"      total  p05 {b['perm_total_p05']:.2f} | p50 {b['perm_total_p50']:.2f}"
      f" | p95 {b['perm_total_p95']:.2f} pp  (media {b['perm_mean']:.2f} | sd {b['perm_sd']:.2f})")
    A(f"      gap    p05 {b['perm_gap_p05']:.6f} | p50 {b['perm_gap_p50']:.6f}"
      f" | p95 {b['perm_gap_p95']:.6f} %")
    A(f"      bot vs nula: z = {b['perm_z']:.3f} | p empirico = {b['perm_p']:.4f}")
    A(f"      (bot - E[nula] = {b['bot_total_pct'] - b['perm_mean']:.2f} pp = alpha transversal)")
    A("")
    A("[6] TIMING TIME-SERIES (¿el sesgo agregado predice el mercado?)")
    ts = inf["ols_ts"]["26"]
    A(f"  regresion mkt_c = a + b*stance_c   : b = {ts['b']:+.6f} | SE = {ts['se']:.6f}"
      f" | t = {ts['t']:.4f} | p = {ts['p']:.6f} | n = {ts['n']}")
    A(f"  Spearman(stance, mkt)             : {res['timing_ts']['spearman_stance_mkt']:+.6f}")
    A(f"  accuracy direccional (signo)      : {res['timing_ts']['accuracy_direccional']*100:.2f}%"
      f"  (n senales = {res['timing_ts']['n_clasificados']}, referencia 50%)")
    A("      OJO: las senales NO son independientes (ventanas 24h solapadas, factor")
    A("      de mercado comun). El n efectivo es el de ciclos con gap, no el de senales:")
    A("      leerlo como un z de senales independientes sobreestima la evidencia.")
    A("")
    A("[7] DESCOMPOSICION POR ACTIVO")
    A(f"  {'activo':<12} {'n':>5} {'L/S':>9} {'PnL total':>11} {'PnL medio':>10}"
      f" {'alpha tot':>11} {'r LONG':>9} {'r SHORT':>9}")
    A("  " + "-" * 84)
    for r in res["por_activo"]:
        A(f"  {r['activo']:<12} {r['n']:>5} {str(r['n_long'])+'/'+str(r['n_short']):>9}"
          f" {r['pnl_total']:>11.2f} {r['pnl_medio']:>10.4f} {r['alpha_total']:>11.2f}"
          f" {fmt(r['r_medio_long']):>9} {fmt(r['r_medio_short']):>9}")
    A("")
    A("[8] ESTABILIDAD TEMPORAL — gap medio por ventana de 14 dias")
    if not res["rolling_14d"]:
        A("  (insuficientes ventanas)")
    else:
        for w in res["rolling_14d"]:
            A(f"  {_f(w['ini'])[:10]} -> {_f(w['fin'])[:10]}   n={w['n']:>4}"
              f"   gap = {w['gap']:+.4f} %")
    A("")
    A("[9] FUNDING Y COSTOS")
    fu = res["funding"]
    A(f"  funding medio en senales LONG   : {fmt(fu['media_long'],5)} %/intervalo")
    A(f"  funding medio en senales SHORT  : {fmt(fu['media_short'],5)} %/intervalo")
    A(f"  PnL bruto medio por senal       : {b['bot_medio_por_senal']:.4f} %")
    A("")
    A("  El valor almacenado es el funding POR INTERVALO de liquidacion.")
    A("  Impacto en PnL segun cuantas liquidaciones caen dentro de las 24h:")
    for k in (1, 3, 24):
        imp = fu["impacto_pnl_por_intervalos"][k]
        A(f"      {k:>2} int/dia -> impacto en PnL {imp:>10.2f} pp"
          f"  ({imp/max(1,res['n_senales_usadas']):+.5f}%/senal)")
    A("  (LONG paga cuando el funding es positivo; SHORT cobra)")
    A("")
    A(f"  {'escenario':<18} {'costo RT':>9} | {'PnL neto':>12} | {'medio/senal':>12}")
    A("  " + "-" * 60)
    imp24 = fu["impacto_pnl_por_intervalos"][24]
    for name, cost in COST_ESCENARIOS.items():
        neto = b["bot_total_pct"] + imp24 - cost * res["n_senales_usadas"]
        A(f"  {name:<18} {cost:>8.3f}% | {neto:>12.2f} |"
          f" {neto/max(1,res['n_senales_usadas']):>12.4f}%")
    A("  (P&L de senales validadas: el pipeline no tiene capa de ejecucion)")
    A("")
    A("[10] VEREDICTO (gates pre-registrados)")
    for gt in verd["gates"]:
        A(f"  [{gt['estado']}] {gt['gate']}")
        A(f"      {gt['detalle']}")
    A("")
    A("=" * 78)
    return "\n".join(L)


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(description="P0: gap direccional por ciclo")
    ap.add_argument("--db", default=os.path.join("data", "vault_v2.db"),
                    help="ruta de la DB (default: data/vault_v2.db)")
    ap.add_argument("--drift-max", type=float, default=None,
                    help="descartar senales con drift > N minutos (default: todas)")
    ap.add_argument("--lags", default="13,26,52,95", help="lags de Newey-West")
    ap.add_argument("--reps", type=int, default=5000, help="reps del bootstrap")
    ap.add_argument("--seed", type=int, default=20261130)
    ap.add_argument("--json", action="store_true", help="salida JSON")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(f"ERROR: no existe la DB: {args.db}", file=sys.stderr)
        return 2

    conn = load_db(args.db)
    modo = MODOS_LECTURA.get(args.db, "n/d")
    try:
        res = compute(conn, drift_max=args.drift_max)
        if res["n_ciclos_con_gap"] < 10:
            print("ERROR: menos de 10 ciclos con gap definido; no se puede inferir.",
                  file=sys.stderr)
            return 3
        lags = tuple(int(x) for x in args.lags.split(","))
        inf = inferencia(res, lags=lags, reps=args.reps, seed=args.seed)
        # sensibilidad al drift
        sens = {}
        for dm in (30.0, 60.0):
            try:
                sens[str(dm)] = _gap_con_drift(conn, dm)
            except Exception:
                sens[str(dm)] = {"mean": float("nan"), "se": float("nan"),
                                 "t": float("nan"), "p": float("nan")}
        inf["sens_drift"] = sens
        verd = veredicto(res, inf)
        res["modo_lectura"] = modo
    finally:
        conn.close()

    if args.json:
        out = {k: v for k, v in res.items() if k != "rows_cycle"}
        out["inferencia"] = inf
        out["veredicto"] = verd
        # Trazabilidad: que script y que version produjo estas cifras.
        out["_trazabilidad"] = {
            "script": "analisis_gap_direccional.py",
            "version": SCRIPT_VERSION,
            "sha1": _self_hash(),
            "db": args.db,
            "drift_max": args.drift_max,
            "lags": list(lags),
            "seed": args.seed,
            "reps": args.reps,
        }
        print(json.dumps(out, indent=2, default=str))
    else:
        print(imprimir(res, inf, verd, args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
