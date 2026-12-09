#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analisis_dispersion_tilt.py  (P2 — skill transversal vs factor mecanico)

PREGUNTA
  El corte 2026-12-08 mostro que el estimando transversal de P0 (gap_c por
  ciclo) pasa de +0,0648 %/ciclo (corte 30-11) a +0,4093 %/ciclo (corte
  08-12), y que el 91-93 % de esa suma proviene de una sola ventana de ~8
  dias. Al mismo tiempo:
    - el mercado cayo (always LONG = -3499 pp; always SHORT = +3499 pp),
    - la exposicion de mercado del bot fue ~0 (-13,39 pp),
    - en 11 de 12 activos r LONG > r SHORT (el bot asigno LONG a las senales
      donde el activo cayo MENOS y SHORT a las que cayo MAS),
    - el timing agregado NO predice el mercado (b = -0,372, p = 0,34;
      accuracy direccional 50,9 %).
  Esa combinacion es la firma de un TILT cross-seccional (estilo momentum:
  long los ganadores relativos / short los perdedores relativos) cosechado en
  un regimen de dispersion transversal extremo, NO de skill direccional.
  P2 mide si el estimando transversal se explica MECANICAMENTE por la
  dispersion del ciclo.

DISPERSION DEL CICLO
  disp_c     = desviacion estandar de r_i dentro del ciclo c, donde r_i es el
               retorno REALIZADO a 24 h (t0 -> t0+24h). Es EX-POST: se conoce
               solo despues de cerrarse la ventana, asi que NO sirve para
               filtrar en vivo. Se reporta como descriptiva.
  disp_abs_c = desviacion media absoluta |r_i - mkt_c| (robusta a outliers).
  disp_exante_c = dispersion transversal de los retornos de las 24h PREVIAS al
               inicio del ciclo (precio en t0-24h vs precio en t0), una
               observacion por senal del ciclo. Solo usa precios pasados: es
               calculable EN VIVO y es la version operable del filtro.

TESTS
  A  Modelos del gap contra la dispersion:
     A1 proporcional, SIN intercepto:  gap_c = kappa * disp_c + e_c
         (hipotesis mecanica pura: el tilt harvesta dispersion y el gap es
          proporcional a ella). Reporta kappa, SE HAC, R2 y el residuo e_c,
          que SI es testeable (su media no esta fijada por construccion).
     A2 con intercepto (descriptivo): gap_c = a + b*disp_c.
     Bloque bootstrap movil (27 ciclos) sobre la pendiente.
  B  Terciles de dispersion: gap medio, SE NW, bootstrap y p de permutacion
     en cada tercil, mas el alpha por senal de cada tercil.
     DISCRIMINADOR PRINCIPAL: si el gap solo aparece en el tercil de alta
     dispersion, el estimando es un cosechador de dispersion; si aparece
     tambien en el tercil de baja dispersion, hay skill independiente de la
     dispersion.
  C  Descomposicion del alpha y CONTRAFACTUAL a dispersion mediana
     ("que daria el estimando en regimen de dispersion normal").
  D  Test del residuo del modelo proporcional (NO vacuo).
  E  Estabilidad del tilt: postura cross-seccional por activo, split-half
     (primera mitad vs segunda mitad del sample) y correlacion con el alpha
     por activo.
  F  Nulas: permutacion intra-ciclo y por activo, sobre el gap y el residuo.

GATES PRE-REGISTRADOS (fijados antes de ver los resultados; no se ajustan)
  P_LOW_MIN  = 0,05   p (NW) del gap medio en el tercil de BAJA dispersion
  P_HIGH_MAX = 0,05   p (NW) del gap medio en el tercil de ALTA dispersion
  R2_PROP_MIN= 0,25   R2 minimo del modelo proporcional (A1)
  G1 DISPERSION_CONCENTRADO : p_low >= 0,05 Y p_high < 0,05 Y R2_prop >= 0,25
       -> el estimando NO muestra alpha a baja dispersion y si a alta:
          el alpha es un viento de dispersion, no hay evidencia de skill.
  G2 SKILL_TRANSVERSAL : p_low < 0,05
       -> hay alpha incluso en el tercil de baja dispersion: skill
          transversal genuino, independiente de la dispersion.
  G3 INCONCLUSIVO : cualquier otro caso.
  Los tres gates se evaluan DOS VECES: sobre la dispersion EX-POST (descriptiva,
  no operable por look-ahead) y sobre la dispersion EX-ANTE (operable). El
  veredicto que manda es el EX-ANTE.

METODOLOGIA
  - Resolucion de precio IDENTICA a P0/C4 (se reusa P0.nearest_snapshot).
  - Control de consistencia: los gaps calculados aqui deben coincidir ciclo a
    ciclo con los de P0.compute().
  - Newey-West lag 26 (mismo criterio que P0/P1), sensibilidad 13/26/52/95.
  - Todo READ-ONLY: abre la DB en solo lectura, no escribe nada.

DEPENDENCIA
  Importa analisis_gap_direccional.py (P0): ambos deben estar en la raiz del
  repo.

Uso:
    python analisis_dispersion_tilt.py --db data\\vault_v2_check.db
    python analisis_dispersion_tilt.py --db data\\vault_v2_check.db --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
from collections import defaultdict

try:
    import analisis_gap_direccional as P0
except ImportError:
    sys.stderr.write(
        "ERROR: no se encuentra analisis_gap_direccional.py en el mismo "
        "directorio. P2 depende de P0 (misma resolucion de precio).\n")
    raise

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────────────────────────────────────
SCRIPT_VERSION = "1.2.1"   # 1.2.1: el gate EX-ANTE imprime el R2 que usa de
                                # verdad (el EX-ANTE); antes imprimia el EX-POST
                                # junto al veredicto EX-ANTE (enganoso, no
                                # cambiaba el veredicto).
                                # 1.2.0: dispersion EX-ANTE (operable) ademas de la
                                # EX-POST (descriptiva, con look-ahead); alpha por
                                # operacion real de cada tercil; contingencia
                                # ex-ante -> ex-post.
                                # 1.1.0: gates sobre terciles de dispersion
                                # (el test del residuo con intercepto era vacuo)
SCRIPT_ID = "analisis_dispersion_tilt.py"

LAG_NW = 26
LAGS_SENS = (13, 26, 52, 95)
BLOCK_BOOT = 27          # ciclos ~ 1 dia
SEED = 20261208
REPS_BOOT = 2000
N_PERM = 200
N_TERCILES = 3

# Gates pre-registrados
P_LOW_MIN = 0.05
P_HIGH_MAX = 0.05
R2_PROP_MIN = 0.25


# ─────────────────────────────────────────────────────────────────────────────
# UTILIDADES
# ─────────────────────────────────────────────────────────────────────────────
def self_hash() -> str:
    """Huella del script en formato blob de git (igual que git hash-object)."""
    try:
        with open(os.path.abspath(__file__), "rb") as fh:
            data = fh.read()
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    except OSError:
        return "n/d"


def _mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def _stdev(xs) -> float:
    xs = list(xs)
    if len(xs) < 2:
        return float("nan")
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _quantile(sorted_xs, q: float) -> float:
    return P0._quantile(sorted_xs, q)


def _pearson(x, y):
    x = list(x); y = list(y)
    n = len(x)
    if n < 3 or n != len(y):
        return float("nan")
    mx = _mean(x); my = _mean(y)
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    den = math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
    return num / den if den > 0 else float("nan")


def p_empirico(obs: float, nulls) -> float:
    """p bilateral empirico, igual que en P1: 2*min(ge,le)/n."""
    nulls = list(nulls)
    n = len(nulls)
    if n == 0:
        return float("nan")
    ge = sum(1 for v in nulls if v >= obs)
    le = sum(1 for v in nulls if v <= obs)
    return 2.0 * min(ge, le) / n


def nw_ols_slope_0(y, x, lag: int) -> dict:
    """OLS SIN intercepto: y = b*x + e, con SE HAC (Bartlett) para b.
    A diferencia de la version con intercepto, aqui la media del residuo NO
    esta fijada por construccion: es testeable."""
    y = list(y); x = list(x)
    n = len(x)
    if n < 5:
        return {"b": float("nan"), "se": float("nan"), "t": float("nan"),
                "p": float("nan"), "n": n}
    sxx = sum(xi * xi for xi in x)
    if sxx <= 0:
        return {"b": float("nan"), "se": float("nan"), "t": float("nan"),
                "p": float("nan"), "n": n}
    b = sum(x[i] * y[i] for i in range(n)) / sxx
    e = [y[i] - b * x[i] for i in range(n)]
    s = sum((x[i] * e[i]) ** 2 for i in range(n))
    for l in range(1, min(lag, n - 1) + 1):
        sl = sum(x[i] * e[i] * x[i - l] * e[i - l] for i in range(l, n))
        w = 1.0 - l / (lag + 1.0)
        s += 2.0 * w * sl
    var_b = max(s, 0.0) / (sxx * sxx)
    se = math.sqrt(var_b)
    t = (b / se) if se > 0 else (float("inf") if b > 0 else float("-inf"))
    return {"b": b, "se": se, "t": t, "p": P0.p_value_two_sided(t), "n": n}


def r2_ols_0(y, x):
    """R2 (centrada) del modelo SIN intercepto y = b*x."""
    y = list(y); x = list(x)
    n = len(y)
    if n < 3:
        return float("nan")
    my = _mean(y)
    sxx = sum(xi * xi for xi in x)
    if sxx <= 0:
        return float("nan")
    b = sum(x[i] * y[i] for i in range(n)) / sxx
    sst = sum((v - my) ** 2 for v in y)
    sse = sum((y[i] - b * x[i]) ** 2 for i in range(n))
    return (1.0 - sse / sst) if sst > 0 else float("nan")


def block_bootstrap_slope(y, x, block=BLOCK_BOOT, reps=REPS_BOOT, seed=SEED,
                          con_intercepto=True):
    """Block bootstrap movil sobre la PENDIENTE (resamplea pares (y,x))."""
    y = list(y); x = list(x)
    n = len(y)
    if n < 10:
        return {"b": float("nan"), "ci95": [float("nan")] * 2,
                "p_emp": float("nan"), "block": block, "reps": reps, "seed": seed}
    rng = random.Random(seed)
    block = max(1, min(block, n))
    nblocks = math.ceil(n / block)
    slopes = []
    for _ in range(reps):
        idx = []
        for _b in range(nblocks):
            st = rng.randrange(0, max(1, n - block + 1))
            idx.extend(range(st, min(st + block, n)))
        ys = [y[i] for i in idx]
        xs = [x[i] for i in idx]
        if con_intercepto:
            mx = _mean(xs); my = _mean(ys)
            sxx = sum((v - mx) ** 2 for v in xs)
            if sxx <= 0:
                continue
            slopes.append(sum((xs[i] - mx) * (ys[i] - my) for i in range(len(xs))) / sxx)
        else:
            sxx = sum(v * v for v in xs)
            if sxx <= 0:
                continue
            slopes.append(sum(xs[i] * ys[i] for i in range(len(xs))) / sxx)
    slopes.sort()
    mx = _mean(x); my = _mean(y)
    if con_intercepto:
        sxx = sum((v - mx) ** 2 for v in x)
        obs = (sum((x[i] - mx) * (y[i] - my) for i in range(n)) / sxx) if sxx > 0 else float("nan")
    else:
        sxx = sum(v * v for v in x)
        obs = (sum(x[i] * y[i] for i in range(n)) / sxx) if sxx > 0 else float("nan")
    return {
        "b": obs,
        "ci95": [_quantile(slopes, 0.025), _quantile(slopes, 0.975)],
        "p_emp": ((1.0 + sum(1 for s in slopes if s <= 0.0)) / (len(slopes) + 1.0)
                  if slopes else float("nan")),
        "block": block, "reps": reps, "seed": seed, "n_slopes": len(slopes),
    }


# ─────────────────────────────────────────────────────────────────────────────
# CARGA (reusa la resolucion de precio canonica de P0)
# ─────────────────────────────────────────────────────────────────────────────
def enriquecer(conn, drift_max=None, corte=None):
    """corte: epoch maximo de emision admitido. Las señales posteriores se
    descartan, pero la resolucion de precio usa TODA la tabla de snapshots
    (incluidos los posteriores al corte): asi la medicion a un corte pasado es
    reproducible sin restaurar una DB vieja, y ademas queda SIN censura por
    la derecha (las senales del ultimo dia si tienen su precio a 24h)."""
    sigs = P0.load_signals(conn)
    n_fuera = 0
    if corte is not None:
        n_fuera = sum(1 for s in sigs if s["ts"] > corte)
        sigs = [s for s in sigs if s["ts"] <= corte]
    snaps, max_ts = P0.load_snapshots(conn)
    enriched = []
    censurados = 0
    for s in sigs:
        target = s["ts"] + P0.HORIZON
        snap = P0.nearest_snapshot(snaps, s["activo"], target)
        if snap is None:
            continue
        censureado = target > max_ts.get(s["activo"], 0)
        if censureado:
            censurados += 1
        r = (snap["precio"] / s["precio_emision"] - 1.0) * 100.0
        dirn = 1 if s["tipo"] == "LONG" else -1
        s2 = dict(s)
        s2.update({
            "r": r,
            "dir": dirn,
            "drift_min": snap["drift_s"] / 60.0,
            "pnl_calc": dirn * r,
            "censurado": censureado,
        })
        enriched.append(s2)
    used = [s for s in enriched if drift_max is None or s["drift_min"] <= drift_max]
    return used, enriched, censurados, n_fuera


def _precio_en(snaps, activo, ts):
    snap = P0.nearest_snapshot(snaps, activo, ts)
    return snap["precio"] if snap else None


def dispersion_exante(used, snaps):
    """Dispersion transversal EX-ANTE por ciclo.

    Para cada ciclo: t0 = primer timestamp del ciclo. Para cada senal del
    ciclo se toma el retorno de las 24h PREVIAS a t0 de su activo (precio en
    t0-24h contra precio en t0) y se dispersiona igual que la version
    ex-post (una observacion por senal, de modo que la comparacion entre
    ambas es directa). Solo usa precios pasados: es calculable en vivo.
    """
    senales_por_ciclo = defaultdict(list)
    for s in used:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            senales_por_ciclo[cid].append(s)
    cache = {}
    out = {}
    for cid, lst in senales_por_ciclo.items():
        t0 = min(s["ts"] for s in lst)
        rs = []
        for s in lst:
            k = (s["activo"], t0)
            if k not in cache:
                p0 = _precio_en(snaps, s["activo"], t0 - P0.HORIZON)
                p1 = _precio_en(snaps, s["activo"], t0)
                cache[k] = (None if (p0 is None or p1 is None or p0 <= 0)
                            else (p1 / p0 - 1.0) * 100.0)
            if cache[k] is not None:
                rs.append(cache[k])
        out[cid] = _stdev(rs) if len(rs) >= 3 else float("nan")
    return out


def terciles_por_dispersion(rows, key, n_used, reps, seed):
    """Terciles de la variable key (dispersion ex-post o ex-ante).

    Publica el alpha POR OPERACION REAL del tercil (alpha_pp dividido por las
    senales del tercil) y, aparte, la contribucion al alpha global por senal
    total (alpha_contrib_por_senal_global, que es la que publicaba v1.1.0 y
    que puede leerse mal como si fuera por operacion). Tambien devuelve la
    etiqueta de tercil de cada ciclo, para la tabla de contingencia.
    """
    alpha_total = sum(r["w"] * r["gap"] for r in rows)
    vals = [(i, r[key]) for i, r in enumerate(rows) if math.isfinite(r[key])]
    n = len(vals)
    orden = [i for i, _ in sorted(vals, key=lambda t: t[1])]
    etiqueta = {}
    out = []
    tam = n // N_TERCILES
    for t in range(N_TERCILES):
        ini = t * tam
        fin = n if t == N_TERCILES - 1 else (t + 1) * tam
        idx = orden[ini:fin]
        for i in idx:
            etiqueta[i] = t + 1
        g = [rows[i]["gap"] for i in idx]
        d = [rows[i][key] for i in idx]
        n_sen = sum(rows[i]["n"] for i in idx)
        nw = P0.newey_west_mean(g, LAG_NW)
        bs = P0.block_bootstrap_mean(g, BLOCK_BOOT, reps, seed)
        alpha_t = sum(rows[i]["w"] * rows[i]["gap"] for i in idx)
        out.append({
            "tercil": t + 1,
            "n_ciclos": len(idx),
            "n_senales": n_sen,
            "disp_min": min(d), "disp_mediana": _quantile(sorted(d), 0.5),
            "disp_max": max(d),
            "gap": nw["mean"], "se_nw": nw["se"], "t_nw": nw["t"], "p_nw": nw["p"],
            "ic95": bs["ci95"], "p_boot": bs["p_emp"],
            "alpha_pp": alpha_t,
            "alpha_por_operacion_del_tercil": (alpha_t / n_sen) if n_sen else float("nan"),
            "alpha_contrib_por_senal_global": (alpha_t / n_used) if n_used else float("nan"),
            "share_alpha_total": (alpha_t / alpha_total) if alpha_total else float("nan"),
        })
    return out, etiqueta


def construir_ciclos(used):
    cyc = defaultdict(list)
    for s in used:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            cyc[cid].append(s)
    rows = []
    for cid, lst in cyc.items():
        longs = [s for s in lst if s["dir"] > 0]
        shorts = [s for s in lst if s["dir"] < 0]
        if not longs or not shorts:
            continue
        rs = [s["r"] for s in lst]
        mkt = _mean(rs)
        a_c, b_c, n_c = len(longs), len(shorts), len(lst)
        rows.append({
            "cycle_id": cid,
            "ts": min(s["ts"] for s in lst),
            "gap": _mean([s["r"] for s in longs]) - _mean([s["r"] for s in shorts]),
            "n": n_c,
            "n_long": a_c,
            "n_short": b_c,
            "w": 2.0 * a_c * b_c / n_c,
            "mkt": mkt,
            "stance": _mean([s["dir"] for s in lst]),
            "disp": _stdev(rs),
            "disp_abs": _mean([abs(x - mkt) for x in rs]),
            "rango": (max(rs) - min(rs)) if rs else float("nan"),
            "n_activos": len(set(s["activo"] for s in lst)),
        })
    rows.sort(key=lambda r: r["ts"])
    return rows


def postura_por_activo(used):
    acc = defaultdict(list)
    for s in used:
        acc[s["activo"]].append(s["dir"])
    return {a: _mean(v) for a, v in acc.items()}


def alpha_por_activo(rows, used):
    mkt_c = {r["cycle_id"]: r["mkt"] for r in rows}
    acc = defaultdict(list)
    for s in used:
        acc[s["activo"]].append(s["pnl_calc"] - s["dir"] * mkt_c.get(s["cycle_id"], 0.0))
    return {a: sum(v) for a, v in acc.items()}, {a: len(v) for a, v in acc.items()}


def _gaps_con_dirs(used, dirs):
    filas = defaultdict(lambda: ([], []))
    for i, s in enumerate(used):
        cid = (s.get("cycle_id") or "").strip()
        if not cid:
            continue
        if dirs[i] > 0:
            filas[cid][0].append(s["r"])
        else:
            filas[cid][1].append(s["r"])
    gaps = []
    for cid, (lo, sh) in filas.items():
        if lo and sh:
            gaps.append(_mean(lo) - _mean(sh))
    return gaps


def perm_por_activo(used, n_semillas=N_PERM, seed=SEED + 1):
    """Nula condicionada al activo: reasigna los signos de cada activo entre
    sus propias senales conservando cuantos LONG/SHORT recibio. Preserva la
    exposicion neta por activo; destruye el timing."""
    rng = random.Random(seed)
    by_activo = defaultdict(list)
    for i, s in enumerate(used):
        by_activo[s["activo"]].append(i)
    dirs_base = [s["dir"] for s in used]
    out = []
    for _ in range(n_semillas):
        dirs = list(dirs_base)
        for _a, idxs in by_activo.items():
            k = sum(1 for i in idxs if dirs[i] > 0)
            if k == 0 or k == len(idxs):
                continue
            vals = [dirs[i] for i in idxs]
            rng.shuffle(vals)
            for pos, i in enumerate(idxs):
                dirs[i] = vals[pos]
        gaps = _gaps_con_dirs(used, dirs)
        if gaps:
            out.append(_mean(gaps))
    out.sort()
    return out


def perm_intra_ciclo(used, n_semillas=N_PERM, seed=SEED):
    """Permuta los signos DENTRO del ciclo conservando el mix LONG/SHORT."""
    rng = random.Random(seed)
    idx_por_ciclo = defaultdict(list)
    for i, s in enumerate(used):
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            idx_por_ciclo[cid].append(i)
    dirs_base = [s["dir"] for s in used]
    out = []
    for _ in range(n_semillas):
        dirs = list(dirs_base)
        for _cid, idxs in idx_por_ciclo.items():
            k = sum(1 for i in idxs if dirs[i] > 0)
            if k == 0 or k == len(idxs):
                continue
            vals = [dirs[i] for i in idxs]
            rng.shuffle(vals)
            for pos, i in enumerate(idxs):
                dirs[i] = vals[pos]
        gaps = _gaps_con_dirs(used, dirs)
        if gaps:
            out.append(_mean(gaps))
    out.sort()
    return out


# ─────────────────────────────────────────────────────────────────────────────
# CALCULO
# ─────────────────────────────────────────────────────────────────────────────
def compute(conn, drift_max=None, lags=LAGS_SENS, reps=REPS_BOOT, seed=SEED,
             corte=None):
    used, enriched, censurados, n_fuera = enriquecer(conn, drift_max, corte)
    rows = construir_ciclos(used)
    # Dispersion EX-ANTE por ciclo: calculable en vivo (solo precios pasados).
    _snaps, _max_ts = P0.load_snapshots(conn)
    dxc = dispersion_exante(used, _snaps)
    for _r in rows:
        _r["disp_exante"] = dxc.get(_r["cycle_id"], float("nan"))
    if not rows:
        raise SystemExit("P2: no hay ciclos con gap definido; nada que analizar.")

    gaps = [r["gap"] for r in rows]
    disps = [r["disp"] for r in rows]
    n = len(rows)

    # ── control de consistencia contra P0 ───────────────────────────────
    res_p0 = P0.compute(conn, drift_max=drift_max)
    rows_p0 = {r["cycle_id"]: r["gap"] for r in res_p0["rows_cycle"]}
    difs = [abs(rows_p0.get(r["cycle_id"], float("nan")) - r["gap"])
            for r in rows if r["cycle_id"] in rows_p0]
    consistencia = {
        "ciclos_p0_total": len(rows_p0),
        "ciclos_p2": n,
        "ciclos_comparados": len(difs),
        "max_abs_dif_gap": max(difs) if difs else float("nan"),
        # con --corte el total de P0 es mayor: solo se comparan los ciclos
        # presentes en ambos.
        "ok": bool(difs) and len(difs) == n and max(difs) < 1e-9,
    }

    # ── A) modelos gap ~ dispersion ─────────────────────────────────────
    prop = nw_ols_slope_0(gaps, disps, LAG_NW)
    r2_prop = r2_ols_0(gaps, disps)
    boot_prop = block_bootstrap_slope(gaps, disps, BLOCK_BOOT, reps, seed,
                                       con_intercepto=False)
    reg = P0.nw_ols_slope(gaps, disps, LAG_NW)          # con intercepto
    # R2 del modelo con intercepto (descriptivo)
    mx = _mean(disps); my = _mean(gaps)
    sxx = sum((v - mx) ** 2 for v in disps)
    if sxx > 0:
        b_int = sum((disps[i] - mx) * (gaps[i] - my) for i in range(n)) / sxx
        a_int = my - b_int * mx
        sst = sum((v - my) ** 2 for v in gaps)
        sse = sum((gaps[i] - a_int - b_int * disps[i]) ** 2 for i in range(n))
        r2_int = (1.0 - sse / sst) if sst > 0 else float("nan")
    else:
        b_int, a_int, r2_int = float("nan"), float("nan"), float("nan")
    reg_abs = P0.nw_ols_slope(gaps, [r["disp_abs"] for r in rows], LAG_NW)

    sens_lags = {}
    for lg in lags:
        rr = nw_ols_slope_0(gaps, disps, lg)
        sens_lags[str(lg)] = {"b": rr["b"], "se": rr["se"], "t": rr["t"], "p": rr["p"]}

    # identificabilidad: cuanta dispersion relativa hay
    identif = {
        "disp_media": _mean(disps),
        "disp_sd": _stdev(disps),
        "disp_cv": (_stdev(disps) / _mean(disps)) if _mean(disps) else float("nan"),
        "disp_p10": _quantile(sorted(disps), 0.10),
        "disp_p90": _quantile(sorted(disps), 0.90),
        "ratio_p90_p10": (_quantile(sorted(disps), 0.90) / _quantile(sorted(disps), 0.10))
                         if _quantile(sorted(disps), 0.10) else float("nan"),
    }

    # ── B) terciles de dispersion ───────────────────────────────────────
    # EX-POST (descriptiva, con look-ahead) y EX-ANTE (operable en vivo).
    sum_w = sum(r["w"] for r in rows)
    n_used = len(used)
    factor_senal = sum_w / n_used if n_used else float("nan")
    terciles, etq_post = terciles_por_dispersion(rows, "disp", n_used, reps, seed)
    terciles_ex, etq_ex = terciles_por_dispersion(rows, "disp_exante", n_used, reps, seed)

    # Modelo proporcional sobre la dispersion EX-ANTE (operable).
    ex_pares = [(r["disp_exante"], r["gap"]) for r in rows
                if math.isfinite(r["disp_exante"])]
    ex_d = [x for x, _ in ex_pares]
    ex_g = [y for _, y in ex_pares]
    prop_ex = nw_ols_slope_0(ex_g, ex_d, LAG_NW)
    r2_ex = r2_ols_0(ex_g, ex_d)
    boot_ex = block_bootstrap_slope(ex_g, ex_d, BLOCK_BOOT, reps, seed,
                                     con_intercepto=False)
    # Contingencia: tercil EX-ANTE -> tercil EX-POST (¿predice lo que va a pasar?)
    cont = defaultdict(int)
    for i in range(len(rows)):
        a = etq_ex.get(i); b = etq_post.get(i)
        if a and b:
            cont[(a, b)] += 1
    n_cont = sum(cont.values())
    diag = sum(cont[(t, t)] for t in (1, 2, N_TERCILES))
    top_ex = [i for i in range(len(rows)) if etq_ex.get(i) == N_TERCILES]
    hit_top = sum(1 for i in top_ex if etq_post.get(i) == N_TERCILES)
    p_top = (hit_top / len(top_ex)) if top_ex else float("nan")

    # ── C) descomposicion del alpha ─────────────────────────────────────
    alpha_obs = sum(r["w"] * r["gap"] for r in rows)
    alpha_prop = sum(r["w"] * (prop["b"] * r["disp"]) for r in rows)
    alpha_resid = alpha_obs - alpha_prop
    disp_med = _quantile(sorted(disps), 0.5)
    gap_cf_prop = prop["b"] * disp_med
    alpha_cf_prop = factor_senal * gap_cf_prop * n_used if n_used else float("nan")
    gap_cf_int = a_int + b_int * disp_med
    alpha_cf_int = factor_senal * gap_cf_int * n_used if n_used else float("nan")

    t_fin = rows[-1]["ts"]
    corte_14d = t_fin - 14 * 86400
    ult = [r for r in rows if r["ts"] >= corte_14d]
    prev = [r for r in rows if r["ts"] < corte_14d]
    ventana = {
        "t_corte_14d": corte_14d,
        "n_ciclos_14d": len(ult),
        "disp_mediana_14d": _quantile(sorted([r["disp"] for r in ult]), 0.5) if ult else float("nan"),
        "disp_mediana_historica": disp_med,
        "ratio_disp_mediana": (_quantile(sorted([r["disp"] for r in ult]), 0.5) / disp_med)
                              if (ult and disp_med) else float("nan"),
        "disp_media_14d": _mean([r["disp"] for r in ult]) if ult else float("nan"),
        "disp_media_previo": _mean([r["disp"] for r in prev]) if prev else float("nan"),
        "disp_p90_14d": _quantile(sorted([r["disp"] for r in ult]), 0.90) if ult else float("nan"),
        "disp_p90_historico": _quantile(sorted(disps), 0.90),
        "gap_medio_14d": _mean([r["gap"] for r in ult]) if ult else float("nan"),
        "gap_medio_previo": _mean([r["gap"] for r in prev]) if prev else float("nan"),
        "share_gap_total_14d": (sum(r["w"] * r["gap"] for r in ult) / alpha_obs)
                              if alpha_obs else float("nan"),
        "share_ciclos_p90_disp": (sum(1 for r in rows if r["disp"] >= identif["disp_p90"]) / n)
                                if n else float("nan"),
    }

    # ── D) test del residuo del modelo proporcional ─────────────────────
    residuos = [r["gap"] - prop["b"] * r["disp"] for r in rows]
    nw_res = P0.newey_west_mean(residuos, LAG_NW)
    bs_res = P0.block_bootstrap_mean(residuos, BLOCK_BOOT, reps, seed)

    null_intra = perm_intra_ciclo(used)
    null_activo = perm_por_activo(used)
    p_gap_intra = p_empirico(_mean(gaps), null_intra)
    p_gap_activo = p_empirico(_mean(gaps), null_activo)
    # NOTA: la permutacion aplicada al RESIDUO es identica (salvo un shift
    # constante) a la permutacion sobre el gap: no aporta informacion nueva y
    # por eso no se reporta aqui. Ver F_nulas.
    kappa = prop["b"]

    # ── E) estabilidad del tilt ─────────────────────────────────────────
    dirs_por_ciclo_activo = defaultdict(lambda: defaultdict(list))
    for s in used:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            dirs_por_ciclo_activo[cid][s["activo"]].append(s["dir"])
    mitad = n // 2
    post_1 = defaultdict(list)
    post_2 = defaultdict(list)
    for i, r in enumerate(rows):
        for a, v in dirs_por_ciclo_activo.get(r["cycle_id"], {}).items():
            (post_1 if i < mitad else post_2)[a].append(_mean(v))
    p1 = {a: _mean(v) for a, v in post_1.items()}
    p2 = {a: _mean(v) for a, v in post_2.items()}
    comunes = sorted(set(p1) & set(p2))
    estabilidad = {
        "n_activos": len(comunes),
        "postura_1a_mitad": {a: p1[a] for a in comunes},
        "postura_2a_mitad": {a: p2[a] for a in comunes},
        "pearson_split_half": _pearson([p1[a] for a in comunes], [p2[a] for a in comunes]),
        "spearman_split_half": P0.spearman([p1[a] for a in comunes], [p2[a] for a in comunes]),
    }
    alpha_a, n_a = alpha_por_activo(rows, used)
    postura_a = postura_por_activo(used)
    comunes2 = sorted(set(alpha_a) & set(postura_a))
    estabilidad["postura_por_activo"] = {
        a: {"postura": postura_a[a], "alpha_total": alpha_a[a], "n": n_a[a]} for a in comunes2}
    estabilidad["pearson_postura_alpha"] = _pearson(
        [postura_a[a] for a in comunes2], [alpha_a[a] for a in comunes2])
    estabilidad["spearman_postura_alpha"] = P0.spearman(
        [postura_a[a] for a in comunes2], [alpha_a[a] for a in comunes2])

    # ── gates pre-registrados ───────────────────────────────────────────
    # OPERATIVOS: dispersion EX-ANTE (filtrable en vivo, sin look-ahead).
    p_low = terciles_ex[0]["p_nw"]
    p_high = terciles_ex[-1]["p_nw"]
    r2_gate = r2_ex
    if (p_low >= P_LOW_MIN) and (p_high < P_HIGH_MAX) and (r2_gate >= R2_PROP_MIN):
        veredicto = "DISPERSION_CONCENTRADO_EXANTE"
        lectura = ("Con dispersion EX-ANTE (la unica filtrable en vivo) el "
                   "estimando NO muestra alpha a baja dispersion y si a alta: "
                   "el alpha medido es un viento de dispersion, no skill.")
    elif p_low < P_LOW_MIN:
        veredicto = "SKILL_TRANSVERSAL_EXANTE"
        lectura = ("Con dispersion EX-ANTE hay alpha detectible incluso a baja "
                   "dispersion: el componente medido no se explica solo por "
                   "dispersion.")
    else:
        veredicto = "INCONCLUSIVO_EXANTE"
        lectura = ("Ni el contraste entre terciles EX-ANTE ni el residuo del "
                   "modelo proporcional alcanzan para separar skill de factor "
                   "mecanico.")
    # DESCRIPTIVO: dispersion EX-POST (no operable por look-ahead).
    p_low_post = terciles[0]["p_nw"]
    p_high_post = terciles[-1]["p_nw"]
    if (p_low_post >= P_LOW_MIN) and (p_high_post < P_HIGH_MAX) and (r2_prop >= R2_PROP_MIN):
        veredicto_post = "DISPERSION_CONCENTRADO"
    elif p_low_post < P_LOW_MIN:
        veredicto_post = "SKILL_TRANSVERSAL"
    else:
        veredicto_post = "INCONCLUSIVO"

    out = {
        "script": SCRIPT_ID,
        "version": SCRIPT_VERSION,
        "sha1": self_hash(),
        "db": None,
        "modo_lectura": None,
        "n_senales_usadas": n_used,
        "n_senales_con_precio": len(enriched),
        "n_censurados_borde": censurados,
        "n_senales_fuera_del_corte": n_fuera,
        "corte_de_datos": {
            "corte_epoch": corte,
            "ultima_senal_usada": max((s["ts"] for s in used), default=None),
            "primer_ts_usado": min((s["ts"] for s in used), default=None),
        },
        "n_ciclos_con_gap": n,
        "consistencia_con_P0": consistencia,
        "A_dispersion_vs_gap": {
            "gap_medio": _mean(gaps),
            "identificabilidad_dispersion": identif,
            "modelo_proporcional": {
                "b": prop["b"], "se": prop["se"], "t": prop["t"], "p": prop["p"],
                "n": prop["n"], "r2": r2_prop,
                "bootstrap": boot_prop,
            },
            "modelo_con_intercepto": {
                "a": a_int, "b": b_int, "se": reg["se"], "t": reg["t"],
                "p": reg["p"], "r2": r2_int,
            },
            "robustez_disp_abs": {"b": reg_abs["b"], "se": reg_abs["se"],
                                  "p": reg_abs["p"]},
            "sens_lags_proporcional": sens_lags,
        },
        "B_estratos_dispersion": terciles,
        "B_estratos_dispersion_EXANTE": terciles_ex,
        "A_exante": {
            "n_ciclos_con_disp_exante": len(ex_d),
            "disp_exante_media": _mean(ex_d),
            "disp_exante_mediana": _quantile(sorted(ex_d), 0.5) if ex_d else float("nan"),
            "disp_exante_sd": _stdev(ex_d),
            "modelo_proporcional": {
                "b": prop_ex["b"], "se": prop_ex["se"], "t": prop_ex["t"],
                "p": prop_ex["p"], "n": prop_ex["n"], "r2": r2_ex,
                "bootstrap": boot_ex,
            },
            "contingencia_exante_expost": {
                "n_ciclos": n_cont,
                "diagonal": diag,
                "share_diagonal": (diag / n_cont) if n_cont else float("nan"),
                "n_exante_alto": len(top_ex),
                "n_exante_alto_que_cayo_alto": hit_top,
                "tasa_exante_alto_a_expost_alto": p_top,
                "tabla": {f"{a}->{b}": c for (a, b), c in sorted(cont.items())},
            },
        },
        "C_descomposicion_alpha": {
            "alpha_observado_pp": alpha_obs,
            "alpha_proporcional_pp": alpha_prop,
            "alpha_residuo_pp": alpha_resid,
            "share_proporcional": (alpha_prop / alpha_obs) if alpha_obs else float("nan"),
            "factor_senal": factor_senal,
            "alpha_observado_por_senal": (alpha_obs / n_used) if n_used else float("nan"),
            "alpha_proporcional_por_senal": (alpha_prop / n_used) if n_used else float("nan"),
            "alpha_residuo_por_senal": (alpha_resid / n_used) if n_used else float("nan"),
            "contrafactual_disp_mediana": {
                "gap_ciclo_proporcional": gap_cf_prop,
                "alpha_total_pp": alpha_cf_prop,
                "alpha_por_senal": (alpha_cf_prop / n_used) if n_used else float("nan"),
                "gap_ciclo_con_intercepto": gap_cf_int,
                "alpha_por_senal_con_intercepto": (alpha_cf_int / n_used) if n_used else float("nan"),
                "break_even_por_senal": P0.BREAKEVEN_PCT,
            },
            "ventana_final_14d": ventana,
        },
        "D_test_residuo": {
            "residuo_medio": nw_res["mean"],
            "se_nw": nw_res["se"], "t_nw": nw_res["t"], "p_nw": nw_res["p"],
            "ic95": bs_res["ci95"], "p_boot": bs_res["p_emp"],
        },
        "E_estabilidad_tilt": estabilidad,
        "F_nulas": {
            "gap_medio": _mean(gaps),
            "p_perm_intra_ciclo": p_gap_intra,
            "p_perm_por_activo": p_gap_activo,
            "null_intra_resumen": {"p05": _quantile(null_intra, 0.05),
                                   "p50": _quantile(null_intra, 0.50),
                                   "p95": _quantile(null_intra, 0.95)},
            "null_activo_resumen": {"p05": _quantile(null_activo, 0.05),
                                    "p50": _quantile(null_activo, 0.50),
                                    "p95": _quantile(null_activo, 0.95)},
        },
        "gates": {
            "P_LOW_MIN": P_LOW_MIN,
            "P_HIGH_MAX": P_HIGH_MAX,
            "R2_PROP_MIN": R2_PROP_MIN,
            "p_low": p_low,
            "p_high": p_high,
            "r2_proporcional": r2_prop,          # EX-POST (descriptivo)
            "r2_proporcional_exante": r2_ex,     # el que usa el gate EX-ANTE
            "r2_proporcional_expost": r2_prop,
            "p_residuo": nw_res["p"],
        },
        "veredicto": veredicto,
        "lectura": lectura,
        "veredicto_EXPOST_descriptivo": veredicto_post,
    }
    return out


# ─────────────────────────────────────────────────────────────────────────────
# INFORME
# ─────────────────────────────────────────────────────────────────────────────
def _f(x, nd=6):
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def imprimir(o):
    L = []
    A = L.append
    A("=" * 78)
    A(f"P2 — DISPERSION vs TILT   ({o['script']} v{o['version']})")
    A("=" * 78)
    A(f"  senales usadas  : {o['n_senales_usadas']}")
    cd = o.get("corte_de_datos") or {}
    if cd.get("corte_epoch"):
        A(f"  corte de emision : {cd['corte_epoch']} (descartadas {o['n_senales_fuera_del_corte']} senales posteriores)")
    A(f"  ciclos con gap  : {o['n_ciclos_con_gap']}")
    A(f"  censurados borde: {o['n_censurados_borde']}")
    cons = o["consistencia_con_P0"]
    A(f"  consistencia P0 : {cons['ciclos_p2']}/{cons['ciclos_p0_total']} ciclos, "
      f"max|dif gap| = {cons['max_abs_dif_gap']:.2e}  -> {'OK' if cons['ok'] else 'REVISAR'}")
    A("")
    A("[A] GAP TRANSVERSAL vs DISPERSION DEL CICLO")
    a = o["A_dispersion_vs_gap"]
    idt = a["identificabilidad_dispersion"]
    A(f"  gap medio            = {_f(a['gap_medio'],4)} %/ciclo")
    A(f"  dispersion           = media {_f(idt['disp_media'],4)} % | sd {_f(idt['disp_sd'],4)} "
      f"| CV {_f(idt['disp_cv'],3)} | p90/p10 {_f(idt['ratio_p90_p10'],2)}")
    p = a["modelo_proporcional"]
    A(f"  MODELO PROPORCIONAL (sin intercepto) gap = kappa*disp:")
    A(f"    kappa = {p['b']:+.6f}  SE = {p['se']:.6f}  t = {p['t']:.4f}  p = {p['p']:.6f}  "
      f"R2 = {_f(p['r2'],4)}")
    bs = p["bootstrap"]
    A(f"    bootstrap: b = {_f(bs['b'],6)}  IC95 = [{_f(bs['ci95'][0],4)}, {_f(bs['ci95'][1],4)}]  "
      f"p_emp = {_f(bs['p_emp'],4)}")
    m = a["modelo_con_intercepto"]
    A(f"  MODELO CON INTERCEPTO (descriptivo): a = {m['a']:+.6f}  b = {m['b']:+.6f}  "
      f"p = {m['p']:.6f}  R2 = {_f(m['r2'],4)}")
    A("  sensibilidad lag NW (proporcional): " + " | ".join(
        f"lag {k}: b={v['b']:+.4f} p={v['p']:.4f}" for k, v in a["sens_lags_proporcional"].items()))
    A("")
    A("[B] GAP POR TERCIL DE DISPERSION EX-POST  (DESCRIPTIVA: tiene look-ahead,")
    A("    los terciles se forman con el retorno futuro de 24h, no son filtrables en vivo)")
    A(f"  {'tercil':<8}{'n cic':>7}{'n sen':>8}{'disp med':>11}{'gap %/ciclo':>14}"
      f"{'p NW':>9}{'p boot':>9}{'a %/op':>11}{'a contrib':>11}{'share a':>9}")
    A("  " + "-" * 92)
    for t in o["B_estratos_dispersion"]:
        A(f"  {t['tercil']:<8}{t['n_ciclos']:>7}{t['n_senales']:>8}{t['disp_mediana']:>11.4f}"
          f"{t['gap']:>14.4f}{t['p_nw']:>9.4f}{t['p_boot']:>9.4f}"
          f"{t['alpha_por_operacion_del_tercil']:>11.5f}"
          f"{t['alpha_contrib_por_senal_global']:>11.6f}{100*t['share_alpha_total']:>8.1f}%")
    A("")
    A("[B2] GAP POR TERCIL DE DISPERSION EX-ANTE  (OPERABLE: solo precios pasados)")
    A(f"  {'tercil':<8}{'n cic':>7}{'n sen':>8}{'disp med':>11}{'gap %/ciclo':>14}"
      f"{'p NW':>9}{'p boot':>9}{'a %/op':>11}{'a contrib':>11}{'share a':>9}")
    A("  " + "-" * 92)
    for t in o["B_estratos_dispersion_EXANTE"]:
        A(f"  {t['tercil']:<8}{t['n_ciclos']:>7}{t['n_senales']:>8}{t['disp_mediana']:>11.4f}"
          f"{t['gap']:>14.4f}{t['p_nw']:>9.4f}{t['p_boot']:>9.4f}"
          f"{t['alpha_por_operacion_del_tercil']:>11.5f}"
          f"{t['alpha_contrib_por_senal_global']:>11.6f}{100*t['share_alpha_total']:>8.1f}%")
    ax = o["A_exante"]
    pe = ax["modelo_proporcional"]
    ct = ax["contingencia_exante_expost"]
    A("")
    A(f"  dispersion ex-ante: media {ax['disp_exante_media']:.4f} % | mediana "
      f"{ax['disp_exante_mediana']:.4f} % | sd {ax['disp_exante_sd']:.4f} | "
      f"ciclos con dato {ax['n_ciclos_con_disp_exante']}")
    A(f"  modelo proporcional ex-ante: b = {pe['b']:+.6f}  SE = {pe['se']:.6f}  "
      f"t = {pe['t']:.4f}  p = {pe['p']:.6f}  R2 = {pe['r2']:.4f}")
    A(f"  contingencia ex-ante -> ex-post: {ct['n_ciclos']} ciclos, diagonal "
      f"{ct['diagonal']} ({100*ct['share_diagonal']:.1f} %)")
    A(f"    ex-ante alto -> ex-post alto: {ct['n_exante_alto_que_cayo_alto']} de "
      f"{ct['n_exante_alto']} ({100*ct['tasa_exante_alto_a_expost_alto']:.1f} %; "
      f"base 33,3 %)")
    A("")
    A("[C] DESCOMPOSICION DEL ALPHA")
    c = o["C_descomposicion_alpha"]
    A(f"  alpha observado        = {c['alpha_observado_pp']:>10.2f} pp "
      f"({c['alpha_observado_por_senal']:.6f} %/senal)")
    A(f"  alpha proporcional     = {c['alpha_proporcional_pp']:>10.2f} pp "
      f"({c['alpha_proporcional_por_senal']:.6f} %/senal)")
    A(f"  alpha residuo          = {c['alpha_residuo_pp']:>10.2f} pp "
      f"({c['alpha_residuo_por_senal']:.6f} %/senal)")
    A(f"  share proporcional     = {100*c['share_proporcional']:.1f} %")
    cf = c["contrafactual_disp_mediana"]
    A(f"  CONTRAFACTUAL a dispersion mediana (modelo proporcional):")
    A(f"    gap = {_f(cf['gap_ciclo_proporcional'],4)} %/ciclo -> alpha = "
      f"{cf['alpha_por_senal']:.6f} %/senal   (break-even {cf['break_even_por_senal']})")
    A(f"    (modelo con intercepto: gap = {_f(cf['gap_ciclo_con_intercepto'],4)} %/ciclo -> "
      f"{cf['alpha_por_senal_con_intercepto']:.6f} %/senal)")
    v = c["ventana_final_14d"]
    A(f"  ventana final 14d: n={v['n_ciclos_14d']}")
    A(f"    dispersion mediana {_f(v['disp_mediana_14d'],4)} (hist {_f(v['disp_mediana_historica'],4)}, "
      f"ratio {_f(v['ratio_disp_mediana'],2)}) | media {_f(v['disp_media_14d'],4)} "
      f"(previo {_f(v['disp_media_previo'],4)})")
    A(f"    p90 dispersion 14d {_f(v['disp_p90_14d'],4)} vs historico {_f(v['disp_p90_historico'],4)}")
    A(f"    gap medio 14d = {_f(v['gap_medio_14d'],4)} vs previo {_f(v['gap_medio_previo'],4)}")
    A(f"    share del alpha en la ventana final = {100*v['share_gap_total_14d']:.1f} %")
    A("")
    A("[D] TEST DEL RESIDUO (modelo proporcional, no vacuo)")
    d = o["D_test_residuo"]
    A(f"  residuo medio = {_f(d['residuo_medio'],6)} %/ciclo  SE(NW) = {_f(d['se_nw'],6)}  "
      f"t = {d['t_nw']:.4f}  p = {d['p_nw']:.6f}")
    A(f"  IC95 bootstrap = [{_f(d['ic95'][0],4)}, {_f(d['ic95'][1],4)}]  p_emp = {_f(d['p_boot'],4)}")
    A("  (la permutacion sobre el residuo es la misma que sobre el gap: ver [F])")
    A("")
    A("[E] ESTABILIDAD DEL TILT")
    e = o["E_estabilidad_tilt"]
    A(f"  pearson split-half (postura 1a mitad vs 2a mitad) = {_f(e['pearson_split_half'],4)}")
    A(f"  spearman split-half                               = {_f(e['spearman_split_half'],4)}")
    A(f"  pearson(postura por activo, alpha por activo)    = {_f(e['pearson_postura_alpha'],4)}")
    A(f"  spearman(postura por activo, alpha por activo)   = {_f(e['spearman_postura_alpha'],4)}")
    A(f"  {'activo':<14}{'postura':>10}{'alpha total':>14}")
    A("  " + "-" * 38)
    for a_ in sorted(e["postura_por_activo"].items(),
                     key=lambda kv: -abs(kv[1]["alpha_total"])):
        A(f"  {a_[0]:<14}{a_[1]['postura']:>10.4f}{a_[1]['alpha_total']:>14.2f}")
    A("")
    A("[F] NULAS sobre el gap")
    f_ = o["F_nulas"]
    A(f"  gap medio = {_f(f_['gap_medio'],6)}   p perm intra-ciclo = {_f(f_['p_perm_intra_ciclo'],4)}"
      f"   p perm por activo = {_f(f_['p_perm_por_activo'],4)}")
    A(f"  null intra  p05/p50/p95 = {_f(f_['null_intra_resumen']['p05'],4)} / "
      f"{_f(f_['null_intra_resumen']['p50'],4)} / {_f(f_['null_intra_resumen']['p95'],4)}")
    A("")
    A("[GATES PRE-REGISTRADOS]")
    g = o["gates"]
    A(f"  p_low = {_f(g['p_low'],4)} (min {g['P_LOW_MIN']})   "
      f"p_high = {_f(g['p_high'],4)} (max {g['P_HIGH_MAX']})")
    A(f"  R2 proporcional EX-ANTE (el que usa el gate) = "
      f"{_f(g['r2_proporcional_exante'],4)} (min {g['R2_PROP_MIN']})")
    A(f"  R2 proporcional EX-POST (descriptivo)        = "
      f"{_f(g['r2_proporcional_expost'],4)}")
    A(f"  VEREDICTO (EX-ANTE, operable): {o['veredicto']}")
    A(f"  {o['lectura']}")
    A(f"  VEREDICTO EX-POST (descriptivo): {o['veredicto_EXPOST_descriptivo']}")
    A("")
    A("=" * 78)
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="P2: dispersion vs tilt")
    ap.add_argument("--db", default=os.path.join("data", "vault_v2.db"))
    ap.add_argument("--drift-max", type=float, default=None)
    ap.add_argument("--corte", type=int, default=None,
                    help="epoch maximo de emision admitido (reproducibilidad "
                         "de una medicion a un corte pasado)")
    ap.add_argument("--lags", default="13,26,52,95")
    ap.add_argument("--reps", type=int, default=REPS_BOOT)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    lags = tuple(int(x) for x in str(args.lags).split(",") if str(x).strip())
    conn = P0.load_db(args.db)
    try:
        out = compute(conn, drift_max=args.drift_max, lags=lags,
                      reps=args.reps, seed=args.seed, corte=args.corte)
    finally:
        conn.close()
    out["db"] = args.db
    out["modo_lectura"] = P0.MODOS_LECTURA.get(args.db)
    out["_trazabilidad"] = {
        "script": SCRIPT_ID,
        "version": SCRIPT_VERSION,
        "sha1": self_hash(),
        "db": args.db,
        "drift_max": args.drift_max,
        "corte": args.corte,
        "lags": list(lags),
        "seed": args.seed,
        "reps": args.reps,
        "dependencia": "analisis_gap_direccional.py (P0)",
    }
    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(imprimir(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
