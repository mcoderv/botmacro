#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analisis_segmentos.py  (P1 — mediciones adicionales pedidas por el auditor)

Responde a los tres puntos que el auditor externo pidio antes de aceptar el
reencuadre, mas los ajustes de forma que pidio:

  A) GAP CONDICIONADO A LA MAGNITUD DEL SCORE
     El estimando de P0 (ADR 003) mezcla todos los niveles de |score|. Aqui se
     descompone en estratos (percentil P50/P85 del spec §5.1 aplicado al score
     legacy, y absoluto |S| <= 1 / = 2 / = 3 / >= 4) y se prueba si el gap
     depende de la magnitud.

  B) IC DIARIO LEGACY ACTUALIZADO
     IC de Spearman transversal por ciclo (>= 4 activos), agregado a serie
     diaria, con ICIR, test clasico (iid) y Newey-West con el lag CORREGIDO
     (26, no 95) mas sensibilidad. Se reportan los cuatro p-valores pedidos:
     iid, NW(26), permutacion intra-ciclo, permutacion por activo.

  C) CURVA DE MONOTONICIDAD POR DECILES
     Deciles del score (con signo y en valor absoluto) contra el retorno
     (crudo y demeaniado por ciclo) y contra la accuracy direccional. Una
     curva monotona creciente implicaria que el score ordena bien los activos.

  D) BANDA DE MDE (no una fecha unica)
     Para un rango de efectos plausibles, cuantos ciclos hacen falta y que
     fecha implican. La proyeccion se presenta como banda, no como garantia.

  E) EXPOSICION POR REGIMEN, MIX PONDERADO Y COBERTURA SESGADA
     La exposicion (beta ciclo) desagregada por regimen; el factor de
     conversion ciclo->senal por activo; y que caracteriza a los ciclos que
     NO pueden entrar al estimando (un solo lado).

  F) NULAS RESUMIDAS

Todo READ-ONLY: abre la DB con mode=ro / immutable=1 segun su estado y no
escribe nada. Reutiliza la maquinaria de analisis_gap_direccional.py (misma
resolucion de precio que C4, mismos tests) para que las cifras sean
comparables con ADR 003.

Uso:
    python analisis_segmentos.py --db data\\vault_v2_cloud.db
    python analisis_segmentos.py --db data\\vault_v2_cloud.db --json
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
import sys
from collections import defaultdict

from analisis_gap_direccional import (
    T0, HORIZON, BREAKEVEN_PCT, MDE_FACTOR, Z_975, Z_80,
    load_db, load_snapshots, nearest_snapshot, newey_west_mean,
    block_bootstrap_mean, spearman, _mean, _quantile, _percentiles, _phi,
    MODOS_LECTURA,
)

SCRIPT_VERSION = "1.0.1"   # 1.0.1: sha1 en formato blob de git (igual que git hash-object)
SCRIPT_ID = "analisis_segmentos.py"

# Bandas de MDE: efectos plausibles en %/ciclo sobre el gap transversal.
DELTAS_CICLO = (0.05, 0.10, 0.21, 0.50, 1.00)

LAG_NW = 26            # cadencia real ~53 min/ciclo -> 24h ~ 27 ciclos solapados
LAGS_SENS = (13, 26, 52, 95)
SEED = 20261130
N_PERM = 200
MIN_ACTIVOS_IC = 4


# ─────────────────────────────────────────────────────────────────────────────
# UTILIDADES
# ─────────────────────────────────────────────────────────────────────────────
def self_hash() -> str:
    """Huella del script en FORMATO BLOB DE GIT: es la misma que devuelve
    'git hash-object analisis_segmentos.py'.

    OJO: el SHA-1 crudo (que devuelve certutil) NO es lo mismo, porque git
    antepone el encabezado 'blob <len>\0'. Hasta v1.0.0 este script reportaba
    el crudo mientras el P0 reportaba el blob, con el mismo nombre de campo:
    esa inconsistencia genero una falsa discrepancia de versiones.
    """
    try:
        with open(os.path.abspath(__file__), "rb") as fh:
            data = fh.read()
        return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    except OSError:
        return "n/d"


def cargar_signals(conn):
    """ senales post-T_0 resueltas a 24h, con r recalculado como en C4. """
    q = """
        SELECT signal_id, timestamp_emision, activo, tipo_senal, macro_score,
               macro_score_v2, cycle_id, pnl_pct_24h, funding_pct_emision,
               precio_emision
          FROM senales_validadas
         WHERE timestamp_emision >= ?
           AND resuelto_24h = 1
           AND pnl_pct_24h IS NOT NULL
           AND precio_emision IS NOT NULL AND precio_emision > 0
         ORDER BY timestamp_emision
    """
    cols = ["signal_id", "ts", "activo", "tipo", "score", "score_v2", "cycle_id",
            "pnl_stored", "funding", "precio_emision"]
    rows = [dict(zip(cols, r)) for r in conn.execute(q, (T0,))]
    by_activo, max_ts = load_snapshots(conn)
    out = []
    for s in rows:
        target = s["ts"] + HORIZON
        snap = nearest_snapshot(by_activo, s["activo"], target)
        if snap is None:
            continue
        r = (snap["precio"] / s["precio_emision"] - 1.0) * 100.0
        d = dict(s)
        d["r"] = r
        d["dir"] = 1 if s["tipo"] == "LONG" else -1
        d["abs_score"] = abs(s["score"] or 0)
        d["pnl_calc"] = d["dir"] * r
        d["drift_min"] = snap["drift_s"] / 60.0
        out.append(d)
    return out, by_activo, max_ts


def gaps_por_ciclo(sig, dirs=None):
    """Agrupa por ciclo y devuelve un gap por ciclo (solo ciclos con ambos lados).

    w_c = 2*a_c*b_c/n_c es el factor que convierte el gap del ciclo en
    contribucion de PnL. Es la base del mix ponderado.
    """
    cyc = defaultdict(list)
    for i, s in enumerate(sig):
        cid = (s.get("cycle_id") or "").strip()
        if not cid:
            continue
        cyc[cid].append((i, s))
    out = []
    for cid, items in cyc.items():
        lo = [s["r"] for i, s in items if (dirs[i] if dirs else s["dir"]) > 0]
        sh = [s["r"] for i, s in items if (dirs[i] if dirs else s["dir"]) < 0]
        if not lo or not sh:
            continue
        a, b, n = len(lo), len(sh), len(items)
        out.append({
            "cid": cid,
            "gap": _mean(lo) - _mean(sh),
            "w": 2.0 * a * b / n,
            "n": n,
            "ts": min(s["ts"] for i, s in items),
        })
    out.sort(key=lambda x: x["ts"])
    return out


def media_gap(rows):
    return _mean([r["gap"] for r in rows]) if rows else float("nan")


# ─────────────────────────────────────────────────────────────────────────────
# NULAS
# ─────────────────────────────────────────────────────────────────────────────
def perm_intra_ciclo(sig, n_semillas=N_PERM, seed=SEED):
    """Permuta los signos DENTRO del ciclo conservando el mix LONG/SHORT.

    Preserva la exposicion de mercado del ciclo (E[nula] = exposicion del bot)
    y destruye SOLO el timing transversal. Es la nula del estimando.
    """
    rng = random.Random(seed)
    idx_por_ciclo = defaultdict(list)
    for i, s in enumerate(sig):
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            idx_por_ciclo[cid].append(i)
    dirs_base = [s["dir"] for s in sig]
    gaps_null, tot_null = [], []
    for _ in range(n_semillas):
        dirs = list(dirs_base)
        for cid, idxs in idx_por_ciclo.items():
            k = sum(1 for i in idxs if dirs[i] > 0)
            if k == 0 or k == len(idxs):
                continue
            vals = [dirs[i] for i in idxs]
            rng.shuffle(vals)
            for pos, i in enumerate(idxs):
                dirs[i] = vals[pos]
        rows = gaps_por_ciclo(sig, dirs)
        if rows:
            gaps_null.append(media_gap(rows))
    gaps_null.sort()
    return gaps_null


def perm_por_activo(sig, n_semillas=N_PERM, seed=SEED + 1):
    """Nula condicionada al activo: conserva la exposicion NETA de cada activo.

    Para cada activo se reasignan sus signos entre sus propias senales,
    preservando cuantos LONG/SHORT recibio ese activo. Se destruye el timing
    pero se conserva, activo por activo, el lado que el bot tomo: laExposure
    por activo no cambia.
    """
    rng = random.Random(seed)
    idx_por_activo = defaultdict(list)
    for i, s in enumerate(sig):
        idx_por_activo[s["activo"]].append(i)
    dirs_base = [s["dir"] for s in sig]
    gaps_null = []
    for _ in range(n_semillas):
        dirs = list(dirs_base)
        for activo, idxs in idx_por_activo.items():
            k = sum(1 for i in idxs if dirs[i] > 0)
            if k == 0 or k == len(idxs):
                continue
            vals = [dirs[i] for i in idxs]
            rng.shuffle(vals)
            for pos, i in enumerate(idxs):
                dirs[i] = vals[pos]
        rows = gaps_por_ciclo(sig, dirs)
        if rows:
            gaps_null.append(media_gap(rows))
    gaps_null.sort()
    return gaps_null


def p_empirico(valor, null):
    """p bilateral empirico (dos colas) contra una nula simulada."""
    if not null:
        return float("nan")
    n = len(null)
    ge = sum(1 for x in null if x >= valor)
    le = sum(1 for x in null if x <= valor)
    return min(1.0, 2.0 * min(ge, le) / n)


# ─────────────────────────────────────────────────────────────────────────────
# BLOQUES DE MEDICION
# ─────────────────────────────────────────────────────────────────────────────
def medir_gap(sig, label, extra=None):
    """Medicion completa del gap sobre un subconjunto de senales."""
    rows = gaps_por_ciclo(sig)
    gaps = [r["gap"] for r in rows]
    res = {"etiqueta": label, "n_senales": len(sig), "n_ciclos": len(rows)}
    if extra:
        res.update(extra)
    if not rows:
        res["gap"] = None
        return res
    nw = newey_west_mean(gaps, LAG_NW)
    res["gap"] = nw["mean"]
    res["se_nw"] = nw["se"]
    res["t_nw"] = nw["t"]
    res["p_nw"] = nw["p"]
    res["se_iid"] = (sum((g - nw["mean"]) ** 2 for g in gaps) / (len(gaps) - 1)) ** 0.5 / len(gaps) ** 0.5 if len(gaps) > 1 else float("nan")
    if res["se_iid"] and math.isfinite(res["se_iid"]) and res["se_iid"] > 0:
        res["t_iid"] = nw["mean"] / res["se_iid"]
        res["p_iid"] = 2.0 * (1.0 - _phi(abs(res["t_iid"])))
    else:
        res["t_iid"] = float("nan")
        res["p_iid"] = float("nan")
    bs = block_bootstrap_mean(gaps, block=27, reps=2000, seed=SEED)
    res["ic95"] = bs["ci95"]
    res["p_boot"] = bs["p_emp"]
    res["sum_w"] = sum(r["w"] for r in rows)
    res["factor_senal"] = res["sum_w"] / len(sig) if sig else float("nan")
    pnl = [s["pnl_calc"] for s in sig]
    res["pnl_medio"] = _mean(pnl) if pnl else float("nan")
    pos = sum(p for p in pnl if p > 0)
    neg = abs(sum(p for p in pnl if p < 0))
    res["pf"] = pos / neg if neg > 0 else float("nan")
    res["hit"] = (sum(1 for p in pnl if p > 0) / len(pnl)) if pnl else float("nan")
    return res


def estratos_magnitud(sig):
    """Estratos por magnitud del score: percentil (P50/P85) y absolutos."""
    abs_s = sorted(s["abs_score"] for s in sig)
    p50 = _quantile(abs_s, 0.50)
    p85 = _quantile(abs_s, 0.85)
    out = []
    for etiqueta, cond in (
        (f"RUIDO  |S|<P50({p50:.1f})", lambda s: s["abs_score"] < p50),
        (f"MODERADA P50..P85({p50:.1f}-{p85:.1f})", lambda s: p50 <= s["abs_score"] < p85),
        (f"FUERTE |S|>=P85({p85:.1f})", lambda s: s["abs_score"] >= p85),
    ):
        sub = [s for s in sig if cond(s)]
        out.append((etiqueta, sub, _mean([s["abs_score"] for s in sub]) if sub else 0.0))
    for etiqueta, cond in (
        ("|S| <= 1", lambda s: s["abs_score"] <= 1),
        ("|S| = 2", lambda s: s["abs_score"] == 2),
        ("|S| = 3", lambda s: s["abs_score"] == 3),
        ("|S| >= 4", lambda s: s["abs_score"] >= 4),
    ):
        sub = [s for s in sig if cond(s)]
        out.append((etiqueta, sub, _mean([s["abs_score"] for s in sub]) if sub else 0.0))
    return out, {"p50": p50, "p85": p85}


def ic_diario(sig):
    """IC transversal de Spearman por ciclo (>=4 activos) y serie diaria."""
    cyc = defaultdict(list)
    for s in sig:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            cyc[cid].append(s)
    por_ciclo = []
    for cid, lst in cyc.items():
        if len(lst) < MIN_ACTIVOS_IC:
            continue
        xs = [float(s["score"] or 0) for s in lst]
        ys = [s["r"] for s in lst]
        ic = spearman(xs, ys)
        if ic is None or not math.isfinite(ic):
            continue
        por_ciclo.append({"cid": cid, "ts": min(s["ts"] for s in lst), "ic": ic,
                          "n_activos": len(lst)})
    por_ciclo.sort(key=lambda x: x["ts"])
    por_dia = defaultdict(list)
    for c in por_ciclo:
        por_dia[c["ts"] // 86400].append(c["ic"])
    dias = [{"dia": d, "ic": _mean(v), "n_ciclos": len(v)} for d, v in sorted(por_dia.items())]
    return por_ciclo, dias


def deciles(sig, key, etiqueta):
    """Deciles de una variable de senal contra el retorno (crudo y demeaned)."""
    por_ciclo_mkt = {}
    cyc = defaultdict(list)
    for s in sig:
        cid = (s.get("cycle_id") or "").strip()
        if cid:
            cyc[cid].append(s)
    for cid, lst in cyc.items():
        por_ciclo_mkt[cid] = _mean([s["r"] for s in lst])
    orden = sorted(sig, key=key)
    n = len(orden)
    bins = []
    for i, s in enumerate(orden):
        d = min(9, (i * 10) // max(1, n))
        s = dict(s)
        s["r_dm"] = s["r"] - por_ciclo_mkt.get((s.get("cycle_id") or "").strip(), 0.0)
        bins.append((d, s))
    out = []
    for d in range(10):
        sub = [s for dd, s in bins if dd == d]
        if not sub:
            out.append({"decil": d + 1, "n": 0})
            continue
        r = [s["r"] for s in sub]
        rdm = [s["r_dm"] for s in sub]
        out.append({
            "decil": d + 1,
            "n": len(sub),
            "score_medio": _mean([float(s["score"] or 0) for s in sub]),
            "abs_score_medio": _mean([s["abs_score"] for s in sub]),
            "r_medio": _mean(r),
            "r_demeaned_medio": _mean(rdm),
            "hit_direccional": (sum(1 for s in sub if (s["dir"] > 0) == (s["r"] > 0)) / len(sub)),
        })
    return {"etiqueta": etiqueta, "deciles": out}


def banda_mde(rows, sig, factor_senal, delta_ciclo):
    """n de ciclos y fecha para alcanzar un efecto delta_ciclo con potencia 80%."""
    if not rows or not math.isfinite(delta_ciclo) or delta_ciclo <= 0:
        return None
    gaps = [r["gap"] for r in rows]
    nw = newey_west_mean(gaps, LAG_NW)
    se = nw["se"]
    if not se or se <= 0:
        return None
    se_req = delta_ciclo / MDE_FACTOR
    n_req = len(gaps) * (se / se_req) ** 2
    rc = rows
    dias = (rc[-1]["ts"] - rc[0]["ts"]) / 86400.0
    tasa = len(gaps) / dias if dias > 0 else float("nan")
    dias_extra = (n_req - len(gaps)) / tasa if math.isfinite(tasa) and tasa > 0 else float("nan")
    fecha = None
    if math.isfinite(dias_extra) and dias_extra > 0:
        fecha = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=dias_extra)).strftime("%Y-%m-%d")
    return {
        "delta_ciclo": delta_ciclo,
        "n_actual": len(gaps),
        "n_requerido": n_req,
        "factor": n_req / len(gaps),
        "dias_adicionales": dias_extra,
        "fecha_estimada": fecha,
    }


def regimen_por_ciclo(conn):
    """Regimen por ciclo.

    Primero intenta unir por cycle_id. Si el formato del id no coincide (o
    viene vacio), cae a una union por TIMESTAMP MAS CERCANO dentro de una
    tolerancia, que es lo que realmente identifica al ciclo.
    """
    por_ciclo = defaultdict(list)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(regime_state)")]
    except Exception:
        return {}, []
    if "cycle_id" in cols:
        for cid, reg in conn.execute(
                "SELECT cycle_id, regime FROM regime_state "
                "WHERE timestamp_unix >= ? AND cycle_id IS NOT NULL AND cycle_id <> ''",
                (T0,)):
            por_ciclo[cid].append(reg)
    out = {}
    for cid, regs in por_ciclo.items():
        out[cid] = max(set(regs), key=regs.count)
    pts = sorted(conn.execute(
        "SELECT timestamp_unix, regime FROM regime_state "
        "WHERE timestamp_unix >= ? AND regime IS NOT NULL", (T0,)))
    return out, pts


def regime_de_ciclo(cid, ts, por_cid, pts, tolerancia=1800):
    """Regimen del ciclo: por id si existe; si no, por timestamp mas cercano."""
    if cid and cid in por_cid:
        return por_cid[cid]
    if not pts:
        return "SIN_REGIMEN"
    i = bisect.bisect_left([p[0] for p in pts], ts)
    mejor = None
    for j in (i - 1, i, i + 1):
        if 0 <= j < len(pts):
            d = abs(pts[j][0] - ts)
            if mejor is None or d < mejor[0]:
                mejor = (d, pts[j][1])
    if mejor and mejor[0] <= tolerancia:
        return mejor[1]
    return "SIN_REGIMEN"


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(description="P1: segmentos, IC diario y deciles")
    ap.add_argument("--db", default=os.path.join("data", "vault_v2.db"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(f"ERROR: no existe la DB: {args.db}", file=sys.stderr)
        return 2

    conn = load_db(args.db)
    try:
        sig, by_activo, max_ts = cargar_signals(conn)
        if not sig:
            print("ERROR: sin senales usables.", file=sys.stderr)
            return 3

        out = {"script": SCRIPT_ID, "version": SCRIPT_VERSION, "sha1": self_hash(),
               "db": args.db, "modo_lectura": MODOS_LECTURA.get(args.db),
               "n_senales": len(sig)}

        # ── A) estratos por magnitud ──────────────────────────────────────
        estratos, pcts = estratos_magnitud(sig)
        res_estratos = []
        for etiqueta, sub, abs_medio in estratos:
            m = medir_gap(sub, etiqueta, {"abs_score_medio": abs_medio})
            res_estratos.append(m)
        out["A_estratos_magnitud"] = {
            "percentiles_abs_score": pcts,
            "estratos": res_estratos,
            "monotonia_gap_vs_magnitud": spearman(
                [e["abs_score_medio"] for e in res_estratos if e.get("gap") is not None],
                [e["gap"] for e in res_estratos if e.get("gap") is not None]),
        }

        # ── B) IC diario legacy ────────────────────────────────────────────
        por_ciclo, dias = ic_diario(sig)
        ics = [d["ic"] for d in dias]
        if len(ics) > 1:
            media = _mean(ics)
            sd = (sum((x - media) ** 2 for x in ics) / (len(ics) - 1)) ** 0.5
            se_iid = sd / len(ics) ** 0.5
            t_iid = media / se_iid if se_iid > 0 else float("nan")
            icir = media / sd if sd > 0 else float("nan")
            sens = {}
            for lag in LAGS_SENS:
                if lag < len(ics):
                    r = newey_west_mean(ics, lag)
                    sens[str(lag)] = {"mean": r["mean"], "se": r["se"], "t": r["t"], "p": r["p"]}
            out["B_ic_diario_legacy"] = {
                "n_ciclos_con_ic": len(por_ciclo),
                "n_dias": len(dias),
                "ic_medio": media,
                "sigma": sd,
                "icir": icir,
                "se_iid": se_iid,
                "t_iid": t_iid,
                "p_iid": 2.0 * (1.0 - _phi(abs(t_iid))),
                "nw_26": sens.get("26"),
                "sensibilidad_lag": sens,
                "serie_diaria": dias,
            }
        else:
            out["B_ic_diario_legacy"] = {"n_dias": len(dias)}

        # ── C) deciles ─────────────────────────────────────────────────────
        out["C_deciles"] = [
            deciles(sig, lambda s: float(s["score"] or 0), "score con signo (1 = mas bajo)"),
            deciles(sig, lambda s: s["abs_score"], "|score| (1 = mas bajo)"),
        ]

        # ── D) banda de MDE ────────────────────────────────────────────────
        rows_global = gaps_por_ciclo(sig)
        banda = []
        for d in DELTAS_CICLO:
            b = banda_mde(rows_global, sig, None, d)
            if b:
                banda.append(b)
        out["D_banda_mde"] = banda

        # Proyecciones por activo: serie de alpha por senal (retorno demeaned
        # por el ciclo, ponderado por la direccion). La unidad es %/senal, la
        # misma del break-even, asi que el MDE es directamente comparable.
        _acc_mkt = defaultdict(list)
        for sg in sig:
            _cid = (sg.get("cycle_id") or "").strip()
            if _cid:
                _acc_mkt[_cid].append(sg["r"])
        mkt_ciclo = {c: _mean(v) for c, v in _acc_mkt.items()}
        por_activo = defaultdict(list)
        for sg in sig:
            cid = (sg.get("cycle_id") or "").strip()
            dm = sg["r"] - mkt_ciclo.get(cid, 0.0)
            por_activo[sg["activo"]].append((sg["ts"], sg["dir"] * dm))
        proj_act = {}
        for activo, xs in sorted(por_activo.items()):
            vals = [v for _, v in xs]
            nw = newey_west_mean(vals, LAG_NW)
            se = nw["se"]
            n = len(vals)
            se_req = BREAKEVEN_PCT / MDE_FACTOR
            n_req = n * (se / se_req) ** 2 if se and se > 0 else float("nan")
            ts_ord = sorted(t for t, _ in xs)
            dias = (ts_ord[-1] - ts_ord[0]) / 86400.0
            tasa = n / dias if dias > 0 else float("nan")
            dias_extra = (n_req - n) / tasa if math.isfinite(tasa) and tasa > 0 else float("nan")
            fecha = None
            if math.isfinite(dias_extra) and dias_extra > 0:
                fecha = (dt.datetime.now(dt.timezone.utc)
                         + dt.timedelta(days=dias_extra)).strftime("%Y-%m-%d")
            proj_act[activo] = {
                "n_senales": n,
                "alpha_medio": nw["mean"],
                "se_nw": se,
                "p_nw": nw["p"],
                "mde_80": MDE_FACTOR * se if se else float("nan"),
                "n_requerido_break_even": n_req,
                "factor": n_req / n if n else float("nan"),
                "dias_adicionales": dias_extra,
                "fecha_estimada": fecha,
                "senales_por_dia": tasa,
            }
        out["D2_proyecciones_por_activo"] = proj_act

        # ── E) exposicion por regimen, mix ponderado, cobertura sesgada ────
        reg_map, reg_pts = regimen_por_ciclo(conn)
        mkt_por_ciclo = defaultdict(list)
        for s in sig:
            cid = (s.get("cycle_id") or "").strip()
            if cid:
                mkt_por_ciclo[cid].append(s["r"])
        mkt = {c: _mean(v) for c, v in mkt_por_ciclo.items()}
        # exposicion por ciclo = (Suma dir) * mkt_c ; alpha = pnl_ciclo - exposicion
        expo2 = defaultdict(lambda: {"n_ciclos": 0, "exposicion": 0.0, "alpha": 0.0,
                                     "pnl": 0.0, "n_senales": 0})
        cyc_senales = defaultdict(list)
        for s in sig:
            cid = (s.get("cycle_id") or "").strip()
            if cid:
                cyc_senales[cid].append(s)
        for cid, lst in cyc_senales.items():
            reg = regime_de_ciclo(cid, min(s["ts"] for s in lst), reg_map, reg_pts)
            e = expo2[reg]
            e["n_ciclos"] += 1
            e["n_senales"] += len(lst)
            pnl_ciclo = sum(s["pnl_calc"] for s in lst)
            expos_ciclo = sum(s["dir"] for s in lst) * mkt.get(cid, 0.0)
            e["pnl"] += pnl_ciclo
            e["exposicion"] += expos_ciclo
            e["alpha"] += pnl_ciclo - expos_ciclo
        out["E_exposicion_por_regimen"] = {
            k: {"n_ciclos": v["n_ciclos"], "n_senales": v["n_senales"],
                "pnl": v["pnl"], "exposicion": v["exposicion"], "alpha": v["alpha"]}
            for k, v in sorted(expo2.items())
        }
        # Mix ponderado por activo: que parte del peso total del estimando
        # transversal carga cada activo. Se reparte el peso de cada ciclo
        # (w_c) entre los activos que aparecen en el, proporcionalmente a su
        # participacion en el ciclo: suma 1 entre los activos.
        n_por_activo_ciclo = defaultdict(lambda: defaultdict(int))
        n_por_ciclo_total = defaultdict(int)
        for sg in sig:
            cid = (sg.get("cycle_id") or "").strip()
            if not cid:
                continue
            n_por_activo_ciclo[cid][sg["activo"]] += 1
            n_por_ciclo_total[cid] += 1
        w_por_ciclo = {r["cid"]: r["w"] for r in rows_global}
        peso = defaultdict(float)
        for cid, r in w_por_ciclo.items():
            n_c = n_por_ciclo_total.get(cid, 0)
            if not n_c:
                continue
            for activo, n_a in n_por_activo_ciclo[cid].items():
                peso[activo] += r * (n_a / n_c)
        total_peso = sum(peso.values()) or 1.0
        con_gap = {r["cid"] for r in rows_global}
        con_gap_por_activo = defaultdict(int)
        n_total_por_activo = defaultdict(int)
        for sg in sig:
            n_total_por_activo[sg["activo"]] += 1
            if (sg.get("cycle_id") or "").strip() in con_gap:
                con_gap_por_activo[sg["activo"]] += 1
        mix = {}
        for activo in sorted(n_total_por_activo):
            mix[activo] = {
                "n_senales": n_total_por_activo[activo],
                "peso_relativo": peso[activo] / total_peso,
                "n_senales_en_ciclos_con_gap": con_gap_por_activo[activo],
                "cobertura_estimando": (con_gap_por_activo[activo]
                                        / n_total_por_activo[activo]
                                        if n_total_por_activo[activo] else float("nan")),
            }
        out["E_mix_ponderado_por_activo"] = mix
        # cobertura sesgada: ciclos con gap vs ciclos de un solo lado
        con_gap = {r["cid"] for r in rows_global}
        sel = {"con_gap": {"n_ciclos": 0, "n_senales": 0, "pnl": 0.0, "abs_score": 0.0,
                           "mkt": 0.0, "tam": 0.0},
               "un_solo_lado": {"n_ciclos": 0, "n_senales": 0, "pnl": 0.0, "abs_score": 0.0,
                                "mkt": 0.0, "tam": 0.0}}
        for cid, lst in cyc_senales.items():
            k = "con_gap" if cid in con_gap else "un_solo_lado"
            d = sel[k]
            d["n_ciclos"] += 1
            d["n_senales"] += len(lst)
            d["pnl"] += sum(s["pnl_calc"] for s in lst)
            d["abs_score"] += sum(s["abs_score"] for s in lst)
            d["mkt"] += mkt.get(cid, 0.0)
            d["tam"] += len(lst)
        for k, d in sel.items():
            d["abs_score_medio"] = d["abs_score"] / d["n_senales"] if d["n_senales"] else 0.0
            d["mkt_medio"] = d["mkt"] / d["n_ciclos"] if d["n_ciclos"] else 0.0
            d["tam_medio"] = d["tam"] / d["n_ciclos"] if d["n_ciclos"] else 0.0
        out["E_cobertura_sesgada"] = sel

        # ── F) nulas sobre el gap global ───────────────────────────────────
        g_global = media_gap(rows_global)
        null_intra = perm_intra_ciclo(sig)
        null_activo = perm_por_activo(sig)
        se_iid_g = float("nan")
        p_iid_g = float("nan")
        if len(rows_global) > 1:
            gs = [r["gap"] for r in rows_global]
            mg = _mean(gs)
            sdv = (sum((x - mg) ** 2 for x in gs) / (len(gs) - 1)) ** 0.5
            se_iid_g = sdv / len(gs) ** 0.5
            if se_iid_g > 0:
                p_iid_g = 2.0 * (1.0 - _phi(abs(mg / se_iid_g)))
        out["F_nulas"] = {
            "gap_global": g_global,
            "se_iid_global": se_iid_g,
            "p_iid_global": p_iid_g,
            "p_perm_intra_ciclo": p_empirico(g_global, null_intra),
            "p_perm_por_activo": p_empirico(g_global, null_activo),
            "null_intra_resumen": {"p05": _quantile(null_intra, 0.05),
                                   "p50": _quantile(null_intra, 0.50),
                                   "p95": _quantile(null_intra, 0.95)},
            "null_activo_resumen": {"p05": _quantile(null_activo, 0.05),
                                    "p50": _quantile(null_activo, 0.50),
                                    "p95": _quantile(null_activo, 0.95)},
        }

        # corte de datos
        try:
            out["corte_de_datos"] = {
                "ultima_senal": conn.execute(
                    "SELECT MAX(timestamp_emision) FROM senales_validadas").fetchone()[0],
                "ultimo_snapshot": conn.execute(
                    "SELECT MAX(timestamp_unix) FROM price_snapshots").fetchone()[0],
                "senales_total": conn.execute(
                    "SELECT COUNT(*) FROM senales_validadas").fetchone()[0],
                "ciclos_registrados": conn.execute(
                    "SELECT COUNT(DISTINCT cycle_id) FROM gem_macro_snapshot").fetchone()[0],
            }
        except Exception:
            pass
    finally:
        conn.close()

    if args.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(imprimir(out))
    return 0


def _f(x, nd=4):
    if x is None:
        return "n/d"
    if isinstance(x, float) and not math.isfinite(x):
        return "n/d"
    return f"{x:.{nd}f}"


def imprimir(o):
    L = []
    A = L.append
    A("=" * 78)
    A("P1 — SEGMENTOS, IC DIARIO Y DECILES (mediciones pedidas por el auditor)")
    A("=" * 78)
    A(f"  script: {o['script']} v{o['version']}  sha1={o['sha1']}")
    A(f"  DB: {o['db']}   modo: {o.get('modo_lectura')}")
    A(f"  señales usadas: {o['n_senales']}")
    A("")
    A("[A] GAP POR ESTRATO DE MAGNITUD DEL SCORE")
    A("    (percentiles P50/P85 del |S| observado + absoluto |S| <=1 / =2 / =3 / >=4)")
    a = o["A_estratos_magnitud"]
    A(f"    P50(|S|)={a['percentiles_abs_score']['p50']:.2f}  "
      f"P85(|S|)={a['percentiles_abs_score']['p85']:.2f}")
    A("")
    A(f"    {'estrato':<30} {'n sen':>7} {'n cic':>7} {'gap%/ciclo':>11} {'gap%/senal':>11} "
      f"{'SE':>9} {'p NW':>8} {'p iid':>8} {'PF':>7} {'hit%':>7}")
    A("    " + "-" * 104)
    for e in a["estratos"]:
        if not e.get("gap"):
            A(f"    {e['etiqueta']:<30} {e['n_senales']:>7} {e['n_ciclos']:>7} "
              f"{'n/d':>11} {'n/d':>11} {'':>9} {'':>8} {'':>8} {'':>7} {'':>7}")
            continue
        gsen = e["gap"] * e["factor_senal"]
        A(f"    {e['etiqueta']:<30} {e['n_senales']:>7} {e['n_ciclos']:>7} "
          f"{e['gap']:>11.4f} {gsen:>11.4f} {e['se_nw']:>9.4f} {e['p_nw']:>8.4f} "
          f"{e['p_iid']:>8.4f} {_f(e.get('pf'),2):>7} {e['hit']*100:>6.1f}%")
    A("    (break-even operativo = 0,0500 %/senal)")
    A(f"    monotonía gap vs magnitud (Spearman): {_f(a['monotonia_gap_vs_magnitud'])}")
    A("")
    A("[B] IC DIARIO LEGACY (Spearman transversal por ciclo, >= 4 activos)")
    b = o["B_ic_diario_legacy"]
    if b.get("n_dias", 0) > 1:
        A(f"    ciclos con IC: {b['n_ciclos_con_ic']}   días: {b['n_dias']}")
        A(f"    IC̄ diario = {b['ic_medio']:+.4f}   σ = {b['sigma']:.4f}   ICIR = {b['icir']:+.4f}")
        A(f"    test clásico (iid): SE = {b['se_iid']:.4f}  t = {b['t_iid']:.4f}  p = {b['p_iid']:.4f}")
        if b.get("nw_26"):
            n = b["nw_26"]
            A(f"    Newey-West lag 26: SE = {n['se']:.4f}  t = {n['t']:.4f}  p = {n['p']:.4f}")
        A("")
        A(f"    {'lag':>5} | {'SE':>10} | {'t':>9} | {'p':>9}")
        A("    " + "-" * 40)
        for lag, r in b["sensibilidad_lag"].items():
            A(f"    {lag:>5} | {r['se']:>10.5f} | {r['t']:>9.4f} | {r['p']:>9.5f}")
    else:
        A("    (serie diaria insuficiente)")
    A("")
    A("[C] CURVA DE MONOTONICIDAD POR DECILES")
    for d in o["C_deciles"]:
        A(f"  · {d['etiqueta']}")
        A(f"    {'dec':>4} {'n':>6} {'score':>8} {'r medio':>9} {'r demean':>10} {'hit%':>7}")
        A("    " + "-" * 48)
        for row in d["deciles"]:
            if not row.get("n"):
                A(f"    {row['decil']:>4} {0:>6}")
                continue
            A(f"    {row['decil']:>4} {row['n']:>6} {row['score_medio']:>8.2f} "
              f"{row['r_medio']:>9.4f} {row['r_demeaned_medio']:>10.4f} "
              f"{row['hit_direccional']*100:>6.1f}%")
        vals = [row for row in d["deciles"] if row.get("n")]
        if len(vals) > 2:
            A(f"    Spearman(decil, r_demeaned) = "
              f"{_f(spearman([r['decil'] for r in vals], [r['r_demeaned_medio'] for r in vals]))}")
    A("")
    A("[D] BANDA DE MDE (efecto -> ciclos necesarios -> fecha)")
    A(f"    {'delta/ciclo':>12} {'n actual':>10} {'n req':>10} {'factor':>8} "
      f"{'dias':>8} {'fecha':>12}")
    A("    " + "-" * 66)
    for bnd in o["D_banda_mde"]:
        dias = bnd["dias_adicionales"]
        etiq = f"{dias:>8.0f}" if dias > 0 else "   ya alc."
        fecha = str(bnd["fecha_estimada"]) if dias > 0 else "  -"
        A(f"    {bnd['delta_ciclo']:>12.2f} {bnd['n_actual']:>10} {bnd['n_requerido']:>10.0f} "
          f"{bnd['factor']:>8.1f} {etiq} {fecha:>12}")
    A("    (banda, no garantía: el SE puede no escalar como 1/sqrt(n))")
    A("")
    A("[D2] PROYECCIÓN POR ACTIVO (alpha por señal; MDE vs break-even 0,05%/senal)")
    A(f"    {'activo':<14} {'n sen':>7} {'alpha%':>9} {'SE':>9} {'p NW':>8} {'MDE%':>9} "
      f"{'n req':>9} {'fecha':>12}")
    A("    " + "-" * 82)
    for k, v in sorted(o["D2_proyecciones_por_activo"].items(),
                       key=lambda x: -abs(x[1]["alpha_medio"])):
        dias = v["dias_adicionales"]
        etiq = f"{dias:>8.0f}" if dias > 0 else "  ya alc."
        fecha = str(v["fecha_estimada"]) if dias > 0 else "-"
        A(f"    {k:<14} {v['n_senales']:>7} {v['alpha_medio']:>9.4f} {v['se_nw']:>9.4f} "
          f"{v['p_nw']:>8.4f} {v['mde_80']:>9.4f} {v['n_requerido_break_even']:>9.0f} "
          f"{fecha:>12}")
    A("")
    A("[E] EXPOSICIÓN POR RÉGIMEN")
    A(f"    {'régimen':<16} {'n cic':>7} {'n sen':>7} {'PnL':>11} {'exposición':>12} {'alpha':>11}")
    A("    " + "-" * 68)
    for k, v in o["E_exposicion_por_regimen"].items():
        A(f"    {k:<16} {v['n_ciclos']:>7} {v['n_senales']:>7} {v['pnl']:>11.2f} "
          f"{v['exposicion']:>12.2f} {v['alpha']:>11.2f}")
    A("")
    A("[E] MIX PONDERADO POR ACTIVO (peso relativo en el estimando transversal)")
    A(f"    {'activo':<14} {'n sen':>7} {'peso rel':>9} {'n en gap':>10} {'cobertura':>10}")
    A("    " + "-" * 54)
    for k, v in o["E_mix_ponderado_por_activo"].items():
        A(f"    {k:<14} {v['n_senales']:>7} {v['peso_relativo']*100:>8.2f}% "
          f"{v['n_senales_en_ciclos_con_gap']:>10} {v['cobertura_estimando']*100:>9.1f}%")
    A("")
    A("[E] COBERTURA SESGADA (ciclos con gap vs ciclos de un solo lado)")
    A(f"    {'grupo':<16} {'n cic':>7} {'n sen':>7} {'PnL':>11} {'|S| medio':>11} "
      f"{'mkt medio':>11} {'tamaño':>8}")
    A("    " + "-" * 74)
    for k, v in o["E_cobertura_sesgada"].items():
        A(f"    {k:<16} {v['n_ciclos']:>7} {v['n_senales']:>7} {v['pnl']:>11.2f} "
          f"{v['abs_score_medio']:>11.3f} {v['mkt_medio']:>11.4f} {v['tam_medio']:>8.2f}")
    A("")
    A("[F] NULAS sobre el gap global")
    f_ = o["F_nulas"]
    A(f"    gap global = {f_['gap_global']:+.6f} %")
    A(f"    p directo (test clasico iid sobre el gap medio) = {_f(f_['p_iid_global'])}"
      f"   SE = {_f(f_['se_iid_global'], 5)}")
    A(f"    p permutación intra-ciclo = {_f(f_['p_perm_intra_ciclo'])}")
    A(f"    p permutación por activo   = {_f(f_['p_perm_por_activo'])}")
    A(f"    null intra   p05/p50/p95 = {_f(f_['null_intra_resumen']['p05'],4)} / "
      f"{_f(f_['null_intra_resumen']['p50'],4)} / {_f(f_['null_intra_resumen']['p95'],4)}")
    A(f"    null activo  p05/p50/p95 = {_f(f_['null_activo_resumen']['p05'],4)} / "
      f"{_f(f_['null_activo_resumen']['p50'],4)} / {_f(f_['null_activo_resumen']['p95'],4)}")
    A("")
    A("=" * 78)
    return "\n".join(L)


if __name__ == "__main__":
    sys.exit(main())
