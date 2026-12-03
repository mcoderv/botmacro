#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cobertura_auditoria.py

Verifica que las tablas de auditoria del pipeline tengan cobertura post-T_0
en la DB de produccion. Responde a dos preguntas del auditor que NO requieren
construir nada nuevo:

  (a) Descomposicion del score: `macro_audit_log` guarda los componentes
      (poc_score, caja_score, fvg_score, cvd_raw_ultimo, atr_multiplier,
      rvd_ultimo) y `estado_estrategia` guarda el JSON completo por activo
      (clave `zona{coin}`), que incluye `score_desglose`.
  (b) Accuracy del clasificador de regimen: `regime_state` guarda las
      probabilidades por ciclo/activo y `regime_features` las features crudas
      (ffd_slope, vol_norm, autocorr_1, autocorr_5, dir_consistency,
      dir_mean, range_ratio).

Todo READ-ONLY: abre la DB con mode=ro.

Uso:
    python cobertura_auditoria.py --db data\\vault_v2_cloud.db
    python cobertura_auditoria.py --db data\\vault_v2_cloud.db --json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

T0 = 1792432800            # 2026-10-19 18:00 UTC

TABLAS = [
    ("senales_validadas", "timestamp_emision"),
    ("price_snapshots", "timestamp_unix"),
    ("gem_macro_snapshot", "timestamp_unix"),
    ("macro_audit_log", "timestamp_unix"),
    ("regime_state", "timestamp_unix"),
    ("regime_features", "timestamp_unix"),
    ("estado_estrategia", "ultima_actualizacion"),
]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cobertura de tablas de auditoria")
    ap.add_argument("--db", default=os.path.join("data", "vault_v2.db"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(f"ERROR: no existe la DB: {args.db}", file=sys.stderr)
        return 2

    # Modo de lectura: si hay un -wal con datos hay que leerlo (mode=ro);
    # si no hay, immutable=1 evita dejar sidecars -shm/-wal junto al dataset.
    wal = args.db + "-wal"
    hay_wal = os.path.exists(wal) and os.path.getsize(wal) > 0
    if hay_wal:
        uri = "file:" + args.db.replace("\\", "/") + "?mode=ro"
        modo = "mode=ro (lee -wal; puede crear sidecars)"
    else:
        uri = "file:" + args.db.replace("\\", "/") + "?mode=ro&immutable=1"
        modo = "mode=ro&immutable=1 (sin sidecars)"
    conn = sqlite3.connect(uri, uri=True)

    existentes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}

    out = {"db": args.db, "tablas": {}, "faltantes": []}
    rows = []
    for tabla, col in TABLAS:
        if tabla not in existentes:
            out["faltantes"].append(tabla)
            rows.append((tabla, "AUSENTE", "-", "-", "-"))
            continue
        try:
            total = conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]
            post = conn.execute(
                f"SELECT COUNT(*) FROM {tabla} WHERE {col} >= ?", (T0,)).fetchone()[0]
            prev = total - post
        except sqlite3.Error as exc:
            out["faltantes"].append(f"{tabla} ({exc})")
            rows.append((tabla, "ERROR", str(exc)[:30], "-", "-"))
            continue
        out["tablas"][tabla] = {"total": total, "post_t0": post, "pre_t0": prev,
                                 "col_tiempo": col}
        rows.append((tabla, "OK", total, post, prev))

    # Distribucion de regimen en regime_state (para responder "99,4% RANGE")
    regimen = None
    if "regime_state" in existentes:
        try:
            regimen = conn.execute(
                "SELECT regime, COUNT(*) FROM regime_state "
                "WHERE timestamp_unix >= ? GROUP BY regime ORDER BY 2 DESC", (T0,)
            ).fetchall()
            out["regimen_state_post_t0"] = [{"regime": r, "n": n} for r, n in regimen]
            out["regime_confianza_media"] = conn.execute(
                "SELECT ROUND(AVG(confidence),4) FROM regime_state "
                "WHERE timestamp_unix >= ?", (T0,)).fetchone()[0]
        except sqlite3.Error:
            pass

    conn.close()

    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0

    print("=" * 74)
    print("COBERTURA DE TABLAS DE AUDITORIA (post-T_0)")
    print("=" * 74)
    print(f"  DB: {args.db}")
    print(f"  modo de lectura: {modo}")
    print()
    print(f"  {'tabla':<22} {'estado':<8} {'total':>10} {'post_T_0':>10} {'pre_T_0':>10}")
    print("  " + "-" * 66)
    for t, st, tot, post, prev in rows:
        if st == "OK":
            print(f"  {t:<22} {st:<8} {tot:>10} {post:>10} {prev:>10}")
        else:
            print(f"  {t:<22} {st:<8} {tot:>10} {post:>10} {prev:>10}")
    if regimen:
        print()
        print("  Distribucion de regimen (regime_state, post-T_0):")
        total_reg = sum(n for _, n in regimen)
        for r, n in regimen:
            print(f"      {r:<14} {n:>8}  ({100.0*n/max(1,total_reg):.1f}%)")
        print(f"  confianza media: {out.get('regime_confianza_media')}")
    print()
    if out["faltantes"]:
        print("  FALTANTES (no hay cobertura):")
        for f in out["faltantes"]:
            print(f"      - {f}")
    else:
        print("  Todas las tablas de auditoria tienen cobertura post-T_0.")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
