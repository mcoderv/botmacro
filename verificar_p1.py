# -*- coding: utf-8 -*-
"""
verificar_p1.py — checklist de aceptacion para la salida de analisis_segmentos.py v1.0.1

    python verificar_p1.py segmentos_3011.json

Standalone: no importa nada del repo. Lee el JSON que produce
    python analisis_segmentos.py --db data/vault_v2_cloud.db --json > segmentos_3011.json

Tres familias de checks:
  M  metadatos del script (version + sha1 == hash del blob git del archivo entregado)
  E  estructura y correcciones de la v1.0.1 (gap%/senal, p directo, join de regimen)
  R  regresion numerica contra la corrida golden (corte 2026-11-30 14:13 UTC).
     Si el corte de datos es OTRO, la regresion se degrada a AVISO y se imprime el
     resumen de cifras para evaluacion manual.
"""
import json
import math
import sys

# -- constantes golden (corrida verificada, corte 2026-11-30 14:13 UTC) -------
GOLD_SHA1 = "59a9a6c841e1bb4d216b7b555f937daddd8d9019"
GOLD_CORTE_UNIX = 1796048025          # 2026-11-30 14:13:45 UTC
GOLD_N_SENALES = 5427
GOLD_N_SENALES_TABLA = 6369
GOLD_CICLOS_REGISTRADOS = 1294

GOLD_ESTRATOS = {
    "|S| <= 1": dict(n_senales=0,   n_ciclos=0,   gap=None),
    "|S| = 2":  dict(n_senales=1766, n_ciclos=262, gap=-0.1043, p_nw=0.6134,
                     p_iid=0.5598, pf=1.05, hit=0.520),
    "|S| = 3":  dict(n_senales=2194, n_ciclos=230, gap= 0.2994, p_nw=0.1293,
                     p_iid=0.0937, pf=1.33, hit=0.552),
    "|S| >= 4": dict(n_senales=1467, n_ciclos=102, gap= 0.4619, p_nw=0.3642,
                     p_iid=0.0818, pf=1.00, hit=0.491),
}
GOLD_P50, GOLD_P85 = 3.0, 4.0

# gap por senal (alpha transversal por senal) por estrato, corrida real
GOLD_GAP_SENAL = {"|S| = 2": -0.0206, "|S| = 3": 0.0439, "|S| >= 4": 0.0408}

# exposicion por regimen (v1.0.1): la suma de alpha debe igualar el alpha
# transversal de P0 (+85,25 pp) -> cross-check entre los dos scripts
GOLD_E_REGIMEN = {"RANGE": (1014, 82.41), "UNKNOWN": (2, 2.84)}
GOLD_ALPHA_TOTAL = 85.25
GOLD_P_IID_GLOBAL = 0.5100

GOLD_B = dict(n_ciclos_con_ic=773, n_dias=42, ic_medio=-0.0045, sigma=0.2493,
              icir=-0.0179, p_iid=0.9078, p_nw=0.8113)

GOLD_DECIL_SPEARMAN = {"score con signo (1 = mas bajo)": 0.1273,
                       "|score| (1 = mas bajo)": 0.1636}
GOLD_DECIL6_RDM = -0.2524

GOLD_BANDA = {0.05: 68034.0, 0.10: 17009.0, 0.21: 3857.0, 0.50: 680.0}

GOLD_D2 = {
    "xyz:CL":      (-0.9553, 0.0004),
    "HYPE":        ( 0.4428, 0.1226),
    "xyz:XYZ100":  ( 0.2184, 0.0572),
    "xyz:SP500":   ( 0.1777, 0.1873),
    "SOL":         (-0.1671, 0.1876),
    "xyz:GOLD":    ( 0.1656, 0.1777),
    "xyz:SILVER":  ( 0.1461, 0.3925),
    "BTC":         ( 0.1284, 0.2513),
    "AVAX":        ( 0.0316, 0.8688),
    "XRP":         (-0.0308, 0.8762),
    "xyz:EUR":     ( 0.0201, 0.9333),
    "ETH":         ( 0.0121, 0.9224),
}
GOLD_PESO_MIN, GOLD_PESO_MAX = 0.0705, 0.1012
GOLD_COB_MIN, GOLD_COB_MAX = 0.586, 0.732

GOLD_COB_SESGADA = {
    "con_gap":      dict(n_ciclos=613, n_senales=3489, pnl= 11.72,
                         abs_score_medio=2.906, mkt_medio=-0.7078, tam_medio=5.69),
    "un_solo_lado": dict(n_ciclos=403, n_senales=1938, pnl=669.01,
                         abs_score_medio=3.087, mkt_medio=-0.4370, tam_medio=4.81),
}

GOLD_F = dict(gap_global=0.064768, p_perm_intra_ciclo=0.4400,
              p_perm_por_activo=0.9600)
GOLD_NULL_INTRA = (-0.1379, 0.0046, 0.1271)

# tolerancias
T4, T3, T2, T1 = 0.002, 0.005, 0.02, 0.5
T_REL = 0.004

RES = []
REGRESION = True


def ok(cid, txt):
    RES.append(("OK", cid, txt))


def fail(cid, txt):
    RES.append(("FALLO", cid, txt))


def warn(cid, txt):
    RES.append(("AVISO", cid, txt))


def chk(cid, desc, cond, det=""):
    if cond:
        ok(cid, desc)
    else:
        fail(cid, desc + ("  ->  " + det if det else ""))


def chk_num(cid, desc, got, exp, tol, rel=False):
    if got is None:
        fail(cid, desc + "  ->  ausente (None)")
        return
    d = abs(got - exp)
    lim = max(abs(exp) * T_REL, tol) if rel else tol
    if d <= lim:
        ok(cid, desc)
    else:
        fail(cid, "%s  ->  got %.6f, esperado %.6f (dif %.6f > tol %.6f)"
             % (desc, got, exp, d, lim))


def rank(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def spearman(x, y):
    if len(x) < 2:
        return None
    rx, ry = rank(x), rank(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    dx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    dy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if dx == 0 or dy == 0:
        return None
    return num / (dx * dy)


def main(argv):
    if len(argv) < 2:
        print("uso: python verificar_p1.py segmentos_3011.json")
        return 2
    path = argv[1]
    try:
        with open(path, "r", encoding="utf-8") as fh:
            o = json.load(fh)
    except Exception as e:
        print("ERROR: no se pudo leer el JSON: %s" % e)
        return 2

    global REGRESION

    # -- M: metadatos ------------------------------------------------------
    chk("M1", "script == 'analisis_segmentos.py'", o.get("script") == "analisis_segmentos.py",
        repr(o.get("script")))
    chk("M2", "version == '1.0.1'", o.get("version") == "1.0.1", repr(o.get("version")))
    chk("M3", "sha1 (blob git) == " + GOLD_SHA1[:12], o.get("sha1") == GOLD_SHA1,
        repr(o.get("sha1")))

    corte = o.get("corte_de_datos") or {}
    ult = corte.get("ultima_senal")
    if ult == GOLD_CORTE_UNIX:
        ok("M4", "corte de datos == corte golden 2026-11-30 14:13 UTC")
    else:
        REGRESION = False
        warn("M4", "corte de datos distinto al golden (ultima_senal=%s vs %s): los "
                   "datos CRECIERON, la regresion numerica no aplica y NO es un fallo "
                   "del script" % (ult, GOLD_CORTE_UNIX))

    # -- E: estructura y correcciones v1.0.1 --------------------------------
    for k in ("A_estratos_magnitud", "B_ic_diario_legacy", "C_deciles",
              "D_banda_mde", "D2_proyecciones_por_activo", "E_exposicion_por_regimen",
              "E_mix_ponderado_por_activo", "E_cobertura_sesgada", "F_nulas"):
        chk("E0." + k, "presente la seccion " + k, k in o)

    a = o.get("A_estratos_magnitud") or {}
    estr = {e["etiqueta"]: e for e in a.get("estratos", [])}
    chk("E1", "los 7 estratos presentes (3 percentil + 4 absolutos)",
        len(a.get("estratos", [])) == 7, str(len(a.get("estratos", []))))
    chk("E2", "todo estrato con ciclos tiene factor_senal (permite gap%/senal)",
        all(("factor_senal" in e) for e in a.get("estratos", [])
            if e.get("n_ciclos", 0) > 0))
    tot_abs = sum(e.get("n_senales", 0) for k, e in estr.items() if k.startswith("|S|"))
    chk("E6", "los 4 estratos absolutos particionan las senales usadas",
        tot_abs == o.get("n_senales"), "%d vs n_senales=%s" % (tot_abs, o.get("n_senales")))

    f_ = o.get("F_nulas") or {}
    chk("E7", "F_nulas trae p_iid_global (nuevo en 1.0.1)", "p_iid_global" in f_)
    chk("E8", "F_nulas trae se_iid_global (nuevo en 1.0.1)", "se_iid_global" in f_)

    reg = o.get("E_exposicion_por_regimen") or {}
    rang = reg.get("RANGE") or {}
    chk("E9", "[E] exposicion por regimen: RANGE presente con n_ciclos > 0 "
             "(fix del join por timestamp de la v1.0.1)",
        bool(rang) and rang.get("n_ciclos", 0) > 0, "claves=%s" % sorted(reg.keys()))
    chk("E10", "[E] ya no es solo SIN_REGIMEN",
        len(reg) > 0 and "SIN_REGIMEN" not in list(reg.keys())[:1],
        "claves=%s" % sorted(reg.keys()))
    n_cic_reg = sum(v.get("n_ciclos", 0) for v in reg.values())
    n_sen_reg = sum(v.get("n_senales", 0) for v in reg.values())
    chk("E11", "[E] las senales por regimen cubren todas las senales usadas",
        n_sen_reg == o.get("n_senales"), "%d vs %s" % (n_sen_reg, o.get("n_senales")))

    cob = o.get("E_cobertura_sesgada") or {}
    chk("E12", "[E] con_gap + un_solo_lado = todos los ciclos con senales",
        (cob.get("con_gap", {}).get("n_ciclos", 0)
         + cob.get("un_solo_lado", {}).get("n_ciclos", 0)) == n_cic_reg,
        "%s + %s vs %s" % (cob.get("con_gap", {}).get("n_ciclos"),
                           cob.get("un_solo_lado", {}).get("n_ciclos"), n_cic_reg))

    banda = o.get("D_banda_mde") or []
    chk("E13", "[D] banda de MDE con 5 efectos", len(banda) == 5, str(len(banda)))
    if len(banda) == 5:
        ns = [b.get("n_requerido", 0) for b in banda]
        chk("E14", "[D] n_requerido decrece al aumentar el efecto pedido",
            all(ns[i] >= ns[i + 1] for i in range(len(ns) - 1)), str(ns))
        d1 = banda[-1]
        chk("E15", "[D] con delta=1.00 el efecto ya esta alcanzado (n_req <= n_actual)",
            d1.get("n_requerido", 1e18) <= d1.get("n_actual", 0),
            "n_req=%s n_actual=%s" % (d1.get("n_requerido"), d1.get("n_actual")))

    dec = o.get("C_deciles") or []
    chk("E16", "[C] dos series de deciles", len(dec) == 2, str(len(dec)))
    for s in dec:
        chk("E17", "[C] '" + str(s.get("etiqueta")) + "' tiene 10 deciles con n>0",
            len(s.get("deciles", [])) == 10
            and all(d.get("n", 0) > 0 for d in s.get("deciles", [])))

    # -- R: regresion numerica ---------------------------------------------
    if REGRESION:
        chk_num("R0", "n_senales == 5427", o.get("n_senales"), GOLD_N_SENALES, 0)
        chk_num("R1", "senales_total (tabla) == 6369", corte.get("senales_total"),
                GOLD_N_SENALES_TABLA, 0)
        chk_num("R2", "ciclos_registrados == 1294", corte.get("ciclos_registrados"),
                GOLD_CICLOS_REGISTRADOS, 0)
        chk("R2.1", "[A] P50(|S|) == 3.0",
            a.get("percentiles_abs_score", {}).get("p50") == GOLD_P50,
            repr(a.get("percentiles_abs_score", {}).get("p50")))
        chk("R2.2", "[A] P85(|S|) == 4.0",
            a.get("percentiles_abs_score", {}).get("p85") == GOLD_P85,
            repr(a.get("percentiles_abs_score", {}).get("p85")))
        chk("R2.3", "[A] el estrato |S|<=1 no tiene senales (score vive en {2,3,4,5})",
            (estr.get("|S| <= 1") or {}).get("n_senales") == 0,
            repr((estr.get("|S| <= 1") or {}).get("n_senales")))

        for et, g in GOLD_ESTRATOS.items():
            e = estr.get(et)
            if e is None:
                fail("R3." + et, "estrato " + et + " ausente")
                continue
            chk_num("R3.%s.n_sen" % et, et + " n_senales == %d" % g["n_senales"],
                    e.get("n_senales"), g["n_senales"], 0)
            chk_num("R3.%s.n_cic" % et, et + " n_ciclos == %d" % g["n_ciclos"],
                    e.get("n_ciclos"), g["n_ciclos"], 0)
            if g["gap"] is None:
                chk("R3.%s.gap" % et, et + " sin gap (estrato vacio)", e.get("gap") is None)
            else:
                chk_num("R3.%s.gap" % et, et + " gap == %+.4f %%/ciclo" % g["gap"],
                        e.get("gap"), g["gap"], T4)
                chk_num("R3.%s.p_nw" % et, et + " p NW == %.4f" % g["p_nw"],
                        e.get("p_nw"), g["p_nw"], T4)
                chk_num("R3.%s.p_iid" % et, et + " p iid == %.4f" % g["p_iid"],
                        e.get("p_iid"), g["p_iid"], T4)
                chk_num("R3.%s.pf" % et, et + " PF == %.2f" % g["pf"],
                        e.get("pf"), g["pf"], T2)
                chk_num("R3.%s.hit" % et, et + " hit == %.1f %%" % (g["hit"] * 100),
                        (e.get("hit") or 0) * 100, g["hit"] * 100, T1)
            if et in GOLD_GAP_SENAL:
                fs = e.get("factor_senal")
                gs = (e.get("gap") * fs) if (e.get("gap") is not None and fs) else None
                chk_num("R3.%s.gap_sen" % et, et + " gap por senal == %+.4f %%/senal"
                        % GOLD_GAP_SENAL[et], gs, GOLD_GAP_SENAL[et], T4)

        b = o.get("B_ic_diario_legacy") or {}
        chk_num("R4.1", "[B] ciclos con IC == 773", b.get("n_ciclos_con_ic"),
                GOLD_B["n_ciclos_con_ic"], 0)
        chk_num("R4.2", "[B] dias == 42", b.get("n_dias"), GOLD_B["n_dias"], 0)
        chk_num("R4.3", "[B] IC medio == %+.4f" % GOLD_B["ic_medio"], b.get("ic_medio"),
                GOLD_B["ic_medio"], T4)
        chk_num("R4.4", "[B] sigma == %.4f" % GOLD_B["sigma"], b.get("sigma"),
                GOLD_B["sigma"], T4)
        chk_num("R4.5", "[B] ICIR == %+.4f" % GOLD_B["icir"], b.get("icir"),
                GOLD_B["icir"], T4)
        chk_num("R4.6", "[B] p iid == %.4f" % GOLD_B["p_iid"], b.get("p_iid"),
                GOLD_B["p_iid"], T4)
        chk_num("R4.7", "[B] p NW(26) == %.4f" % GOLD_B["p_nw"],
                (b.get("nw_26") or {}).get("p"), GOLD_B["p_nw"], T4)

        for s in dec:
            et = s.get("etiqueta")
            sp = spearman([d["decil"] for d in s["deciles"]],
                          [d.get("r_demeaned_medio", 0.0) for d in s["deciles"]])
            chk_num("R5." + str(et), "[C] Spearman(decil, r demeaned) '" + str(et)
                    + "' == %+.4f" % GOLD_DECIL_SPEARMAN.get(et, 0.0), sp,
                    GOLD_DECIL_SPEARMAN.get(et, 0.0), T4)
        d6 = [d for s in dec for d in s["deciles"] if d["decil"] == 6]
        if d6:
            chk_num("R6", "[C] decil 6 r demeaned medio == %+.4f" % GOLD_DECIL6_RDM,
                    d6[0].get("r_demeaned_medio"), GOLD_DECIL6_RDM, T4)

        for d in banda:
            dl = d.get("delta_ciclo")
            if dl in GOLD_BANDA:
                chk_num("R7.%s" % dl, "[D] delta %.2f -> n_requerido == %.0f"
                        % (dl, GOLD_BANDA[dl]), d.get("n_requerido"),
                        GOLD_BANDA[dl], max(1.0, GOLD_BANDA[dl] * 0.01))

        d2 = o.get("D2_proyecciones_por_activo") or {}
        for act, (al, pv) in GOLD_D2.items():
            v = d2.get(act)
            if v is None:
                fail("R8." + act, "activo " + act + " ausente en D2")
                continue
            chk_num("R8.%s.a" % act, "[D2] " + act + " alpha == %+.4f %%/senal" % al,
                    v.get("alpha_medio"), al, T4)
            chk_num("R8.%s.p" % act, "[D2] " + act + " p NW == %.4f" % pv,
                    v.get("p_nw"), pv, T4)

        mix = o.get("E_mix_ponderado_por_activo") or {}
        pesos = [v.get("peso_relativo", 0) for v in mix.values()]
        cobs = [v.get("cobertura_estimando", 0) for v in mix.values()]
        chk_num("R9.1", "[E] peso relativo min == %.4f" % GOLD_PESO_MIN,
                min(pesos) if pesos else None, GOLD_PESO_MIN, T4)
        chk_num("R9.2", "[E] peso relativo max == %.4f" % GOLD_PESO_MAX,
                max(pesos) if pesos else None, GOLD_PESO_MAX, T4)
        chk_num("R9.3", "[E] cobertura estimando min == %.3f" % GOLD_COB_MIN,
                min(cobs) if cobs else None, GOLD_COB_MIN, T3)
        chk_num("R9.4", "[E] cobertura estimando max == %.3f" % GOLD_COB_MAX,
                max(cobs) if cobs else None, GOLD_COB_MAX, T3)
        chk("R9.5", "[E] los pesos relativos suman 1.0",
            abs(sum(pesos) - 1.0) < 1e-6, str(sum(pesos)))

        for g, gg in GOLD_COB_SESGADA.items():
            v = cob.get(g) or {}
            chk_num("R10.%s.cic" % g, "[E] " + g + " n_ciclos == %d" % gg["n_ciclos"],
                    v.get("n_ciclos"), gg["n_ciclos"], 0)
            chk_num("R10.%s.sen" % g, "[E] " + g + " n_senales == %d" % gg["n_senales"],
                    v.get("n_senales"), gg["n_senales"], 0)
            chk_num("R10.%s.pnl" % g, "[E] " + g + " PnL == %+.2f pp" % gg["pnl"],
                    v.get("pnl"), gg["pnl"], T2)
            chk_num("R10.%s.abs" % g, "[E] " + g + " |S| medio == %.3f" % gg["abs_score_medio"],
                    v.get("abs_score_medio"), gg["abs_score_medio"], T3)
            chk_num("R10.%s.mkt" % g, "[E] " + g + " mkt medio == %+.4f" % gg["mkt_medio"],
                    v.get("mkt_medio"), gg["mkt_medio"], T4)
            chk_num("R10.%s.tam" % g, "[E] " + g + " tamano medio == %.2f" % gg["tam_medio"],
                    v.get("tam_medio"), gg["tam_medio"], T2)

        chk_num("R11.1", "[F] gap global == %+.6f %%" % GOLD_F["gap_global"],
                f_.get("gap_global"), GOLD_F["gap_global"], 1e-5)
        chk_num("R11.2", "[F] p permutacion intra-ciclo == %.4f" % GOLD_F["p_perm_intra_ciclo"],
                f_.get("p_perm_intra_ciclo"), GOLD_F["p_perm_intra_ciclo"], T4)
        chk_num("R11.3", "[F] p permutacion por activo == %.4f" % GOLD_F["p_perm_por_activo"],
                f_.get("p_perm_por_activo"), GOLD_F["p_perm_por_activo"], T4)
        chk_num("R11.4", "[F] p iid global (nuevo en 1.0.1) == %.4f" % GOLD_P_IID_GLOBAL,
                f_.get("p_iid_global"), GOLD_P_IID_GLOBAL, T4)

        for reg_nombre, (n_cic, al) in GOLD_E_REGIMEN.items():
            v = reg.get(reg_nombre) or {}
            chk_num("R13.%s.cic" % reg_nombre, "[E] regimen " + reg_nombre
                    + " n_ciclos == %d" % n_cic, v.get("n_ciclos"), n_cic, 0)
            chk_num("R13.%s.alpha" % reg_nombre, "[E] regimen " + reg_nombre
                    + " alpha == %+.2f pp" % al, v.get("alpha"), al, T2)
        alpha_tot = sum(v.get("alpha", 0.0) for v in reg.values())
        chk_num("R13.total", "[E] alpha transversal total == %+.2f pp (debe coincidir "
                "con el alpha transversal de P0)" % GOLD_ALPHA_TOTAL, alpha_tot,
                GOLD_ALPHA_TOTAL, T2)
        ni = (f_.get("null_intra_resumen") or {})
        for k, exp in zip(("p05", "p50", "p95"), GOLD_NULL_INTRA):
            chk_num("R12." + k, "[F] null intra " + k + " == %+.4f" % exp,
                    ni.get(k), exp, T4)
    else:
        for cid in ("R0", "R1", "R2", "R2.1", "R2.2", "R2.3", "R3", "R4",
                    "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12"):
            warn(cid, "regresion golden OMITIDA: el corte de datos no es el de 2026-11-30")

    # -- salida ------------------------------------------------------------
    print("=" * 78)
    print("VERIFICACION DE analisis_segmentos.py v1.0.1  (archivo: " + path + ")")
    print("modo: " + ("REGRESION vs corte golden 2026-11-30" if REGRESION
                     else "ADAPTATIVO (corte de datos distinto)"))
    print("=" * 78)
    for est, cid, txt in RES:
        print("[%s] %-10s %s" % (est, cid, txt))
    nok = sum(1 for r in RES if r[0] == "OK")
    nfa = sum(1 for r in RES if r[0] == "FALLO")
    nwa = sum(1 for r in RES if r[0] == "AVISO")
    print("-" * 78)
    print("RESUMEN: %d OK  -  %d FALLO  -  %d AVISO" % (nok, nfa, nwa))

    print("")
    print("CITAS PARA EL ADR 003 v1.1 (leer de este JSON, no de memoria)")
    print("-" * 78)
    for et in ("|S| = 2", "|S| = 3", "|S| >= 4", "|S| <= 1"):
        e = estr.get(et) or {}
        g = e.get("gap")
        fs = e.get("factor_senal")
        gs = (g * fs) if (g is not None and fs) else None
        print("  %-12s n_sen %5s  n_cic %4s  gap/ciclo %s  gap/senal %s  "
              "p_NW %s  p_iid %s  PF %s  hit %s" % (
                  et, e.get("n_senales"), e.get("n_ciclos"),
                  ("%+.4f" % g) if g is not None else "n/d",
                  ("%+.4f" % gs) if gs is not None else "n/d",
                  ("%.4f" % e["p_nw"]) if e.get("p_nw") is not None else "n/d",
                  ("%.4f" % e["p_iid"]) if e.get("p_iid") is not None else "n/d",
                  ("%.2f" % e["pf"]) if e.get("pf") is not None else "n/d",
                  ("%.1f%%" % (e["hit"] * 100)) if e.get("hit") is not None else "n/d"))
    b = o.get("B_ic_diario_legacy") or {}
    print("  [B] IC%.4f  sigma %.4f  ICIR %+.4f  p_iid %.4f  p_NW26 %.4f  (%s ciclos, %s dias)" % (
        b.get("ic_medio", float("nan")), b.get("sigma", float("nan")),
        b.get("icir", float("nan")), b.get("p_iid", float("nan")),
        (b.get("nw_26") or {}).get("p", float("nan")),
        b.get("n_ciclos_con_ic"), b.get("n_dias")))
    for s in dec:
        sp = spearman([d["decil"] for d in s["deciles"]],
                      [d.get("r_demeaned_medio", 0.0) for d in s["deciles"]])
        print("  [C] %-28s Spearman(decil, r_dm) %+.4f" % (s.get("etiqueta"), sp))
    print("  [E] regimen: %s" % ", ".join(
        "%s(n_cic=%s, alpha=%+.2f)" % (k, v.get("n_ciclos"), v.get("alpha", 0.0))
        for k, v in (o.get("E_exposicion_por_regimen") or {}).items()))
    print("  [F] gap global %+.6f  p_iid_global %s  p_perm_intra %.4f  p_perm_activo %.4f" % (
        f_.get("gap_global", float("nan")),
        ("%.4f" % f_["p_iid_global"]) if f_.get("p_iid_global") is not None else "n/d",
        f_.get("p_perm_intra_ciclo", float("nan")),
        f_.get("p_perm_por_activo", float("nan"))))
    print("  corte: ultima_senal=%s  senales_tabla=%s  ciclos_registrados=%s" % (
        corte.get("ultima_senal"), corte.get("senales_total"),
        corte.get("ciclos_registrados")))

    return 1 if nfa else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
