# decisiones/003-gap-direccional-alpha-vs-beta.md — El objeto de medición del freeze: gap transversal por ciclo (alpha vs beta)

**ADR** — Architecture Decision Record. Documenta una decisión técnica de MACRO2 y sus consecuencias. NO se modifica retroactivamente. Si la decisión cambia, se crea un nuevo ADR que apunte a este.

**Estado**: Propuesto (pendiente de OK explícito del dueño del proyecto)
**Fecha**: 2026-12-03
**Relacionado**: `decisiones/000-render-litestream-r2.md`, `decisiones/001-filtro-regimen-long.md`, `decisiones/002-reconciliacion-n-muestra.md` (v2.0), `ESTADO.md`, `docs/spec-ms-v2-MACRO2.md` (§4, §6).

> **Nota de numeración**: el repositorio contiene además `decisiones/001-umbral-dinamico-volatilidad-PENDIENTE.md`, del dueño del proyecto, que **colisiona** con `001-filtro-regimen-long.md`. Recomendación: renombrar el PENDIENTE a `004-umbral-dinamico-volatilidad-PENDIENTE.md` (está en estado PENDIENTE, nunca aceptado, y no tiene referencias entrantes). La serie 001–003 de esta cadena queda contigua y es la que ya recibió el auditor externo.

## Contexto

### Qué cambió en la pregunta

El freeze OOS (T_0 = 2026-10-19 18:00 UTC) se reencuadró durante su curso. La pregunta original del spec —"¿adoptamos `ms_v2`?"— ya no es la pregunta relevante, porque `ms_v2` está **descartado** por medición (HR 47,5–49,5 %, PF 0,81–0,89; IC transversal superior bajo umbral). La pregunta vigente es:

> **¿El `macro_score` tiene poder predictivo direccional, o el P&L observado es beta de mercado?**

El auditor externo validó ese diagnóstico como el hallazgo más importante del proyecto, y coincidió en que la decisión de adopting `ms_v2` es subordinada a esta.

### Por qué el P&L observado no podía leerse como alpha

Sobre el corte del 2026-11-30, el mercado cayó ~0,6–1,2 %/24h en 9 de 12 activos. Los benchmarks de nivel:

| Estrategia | PnL acumulado (post-T_0, 24h) |
|---|---|
| Siempre LONG | −2.760,46 pp |
| Siempre SHORT | +2.760,46 pp |
| **Bot (dirección del score)** | **+680,73 pp** |
| Anti-señal (invertir el score) | −680,73 pp |

El bot capturó el **24,7 %** del rango always-SHORT. Eso es consistente con una exposición de mercado, no con un edge. Excluyendo CL y EUR (los dos activos que pierden), el neto sube a +1.034 pp (+58 %) — pero el desequilibrio LONG/SHORT persiste (LONG −700,76 pp vs SHORT +1.735,26 pp).

El problema: **ninguna de esas cifras separa el timing del factor de mercado.** Un P&L bruto no distingue "acertó la dirección" de "estuvo en el lado correcto del mercado por construcción".

### El estimando que faltaba

Hace falta un estimando que **cancele la deriva del mercado dentro de cada ciclo**. Ese es el objeto que este ADR define, y es lo que faltaba en el spec.

## Decisión

### 1. El estimando principal — gap transversal por ciclo

Para cada ciclo `c` del bot:

```
gap_c = media(r_i | LONG, ciclo c) − media(r_i | SHORT, ciclo c)
```

donde `r_i` es el **retorno de mercado** (no el P&L) del activo `i` en las 24h posteriores a su emisión.

**Propiedades:**
- La deriva del beta **se cancela dentro del ciclo**: en un ciclo dado, todos los activos comparten la ventana de mercado, así que lo que sobrevive es la diferencia entre "los activos que el bot marcó LONG rieron más" y "los que marcó SHORT rieron más". Eso es exactamente el timing transversal.
- Es **invariante a la exposición**: un bot que.market exposure sesgado a un lado tiene `gap_c = 0` si no distingue activos.
- Inferencia: media de la serie `gap_c` sobre ciclos, con **SE Newey-West (HAC, Bartlett)** por la autocorrelación por solapamiento de ventanas 24h, y **block bootstrap móvil** (bloque 27 ciclos ≈ 1 día) como cross-check.

**Resolución de precio**: idéntica a `C4_SENIAL_VALIDATOR._get_price_at_time` — `ORDER BY ABS(timestamp_unix − (emision+24h)) ASC LIMIT 1` (el snapshot **más cercano en valor absoluto**, no el primero posterior). Control de fidelidad: `|pnl recalculado − pnl_pct_24h almacenado|` con p50 = 3,55e-15 % y p95 = 1,04e-14 % sobre el corte.

**Población** (corte 2026-11-30):

| Concepto | Valor |
|---|---|
| Señales post-T_0 resueltas a 24h | 5.427 (de 5.603 registradas; 766 pre-T_0 son IS) |
| Ciclos totales con señales | 1.016 |
| **Ciclos con gap definido** (ambos lados presentes) | **613** |
| Ciclos descartados (un solo lado) | 403 |
| Ventana del estimando | 2026-10-19 18:07 → 2026-11-29 13:52 UTC |
| Sentencias censuradas por borde | 0 |

**Limitación estructural que hay que declarar**: los 403 ciclos de un solo lado **no aportan nada al estimando** — su contribución al residuo contable es algebraicamente cero (en un ciclo todo-LONG, el retorno del basket *es* el retorno de ese ciclo). Esos ciclos concentran ~55 % de las señales. El estimando, por lo tanto, se apoya en ~45 % de la muestra, en ciclos chicos y equilibrados.

### 2. Conversión de unidades (medida, no supuesta)

El estimando es **por ciclo**; el break-even operativo de C4 (`BREAKEVEN_THRESHOLD_PCT = 0.05`) es **por señal**. La conversión no es 1:1 y no puede suponerse:

```
PnL_ciclo            = w_c · gap_c           con w_c = 2·a_c·b_c / n_c
alpha_por_señal      = (Σ_c w_c) / N · gap    →  factor_senal = (Σ_c w_c) / N
```

(`a_c` = LONGs del ciclo, `b_c` = SHORTs, `n_c` = señales del ciclo.)

**`factor_senal` medido en producción: 0,2372.** Consecuencias:
- Break-even operativo 0,05 %/señal ⇔ **gap mínimo de 0,2108 %/ciclo**.
- Un gap uniforme de `g` produce un alpha por señal de `g × 0,2372`.

### 3. La nula correcta

**La nula de signos i.i.d. NO sirve para este estimando**, y usarla produce un falso positivo beträ:

| Nula | Qué destruye | Resultado observado |
|---|---|---|
| Signos i.i.d. por señal | destruye **también la exposición de mercado** | bot 680,73 pp > p95 355,93 pp → "¡supera el 95 %!" |
| **Permutación dentro del ciclo** (conserva el mix LONG/SHORT) | destruye **solo el timing transversal** | bot 680,73 vs E[nula] 600,20 ± 103,63 → **z = 0,777, p = 0,184** |

La primera compara beta contra alpha: un portfolio de signos aleatorios no puede capturar el 87 % del P&L que proviene de la exposición de mercado del bot, así que "ganarle al coin flip" no dice nada sobre el timing. La segunda nula tiene `E[total] = exposición de mercado del bot` por construcción, de modo que `bot − E[nula]` es **exactamente** el alpha transversal.

Implementación: 200 semillas, `seed` fija 20261130, permutación dentro del ciclo de qué activo recibe cada signo, preservando el número de LONG y SHORT de ese ciclo.

### 4. Gates de decisión (pre-registrados, con el orden corregido)

Se aplican **en este orden**, y los umbrales se comparan **siempre en las mismas unidades**:

1. Si `p < 0,05` **y** `gap ≥ 0,2108 %/ciclo` → **PODER_PREDICTIVO_CONFIRMADO**.
2. Si `p < 0,05` **y** `0 < gap < 0,2108 %/ciclo` → **SIGNIFICATIVO_PERO_ABAJO_BREAKEVEN** (hay señal, no hay edge negocio).
3. Si `p < 0,05` **y** `gap ≤ 0` → **SIN_PODER_PREDICTIVO**.
4. Si `p ≥ 0,05` y el MDE al 80 % **en unidades por señal** es menor que 0,05 % → **SIN_PODER_PREDICTIVO** (la muestra alcanza y no encuentra nada).
5. Si `p ≥ 0,05` y el MDE al 80 % **no** alcanza → **INCONCLUSIVO_POR_MUESTRA**, con la proyección de muestra y fecha obligatorias en el informe.

> **Corrección de un defecto propio** (ver §"Correcciones"): el gate de potencia **retornaba antes de evaluar la significancia**, de modo que un resultado significativo podía ser anulado por un cálculo de potencia. Consecuencia medida en validación: con alpha plantado de 0,08 %/señal (6× el break-even, p < 0,000001) el gate devolvía "INCONCLUSIVO POR MUESTRA". El orden corregido **no altera el veredicto de producción** (p = 0,7305), porque en producción la significancia no resuelve la pregunta.

## Resultados (corte 2026-11-30, reproducible solo contra este corte)

| Métrica | Valor |
|---|---|
| `mean(gap)` | **+0,0648 %/ciclo** (= 0,0154 %/señal) |
| SE (Newey-West, lag 26) | 0,1880 % · t = 0,3445 · **p = 0,7305** |
| n ciclos | 613 |
| Bootstrap por bloques (27, 5000 reps, seed 20261130) | IC95 % **[−0,2813, +0,4684]** · P(≤0) = 0,3301 |
| Sensibilidad al lag (13 / 26 / 52 / 95) | p = 0,725 / 0,730 / 0,650 / 0,540 → **robusto** |
| Sensibilidad al drift (≤ 30 min / ≤ 60 min) | gap = +0,0626 / +0,0545 % · p = 0,742 / 0,775 → **robusto** |
| Nula correcta (permutación intra-ciclo) | z = 0,777 · **p = 0,184** |
| MDE al 80 % | 0,5267 %/ciclo = **0,1249 %/señal** (break-even 0,05 %/señal) |

**Descomposición contable del P&L:**

| Componente | Valor | % del bruto |
|---|---|---|
| PnL bruto del bot | +680,73 pp | 100 % |
| **Exposición de mercado (beta del ciclo)** | **+595,48 pp** | **87 %** |
| **Alpha transversal (residuo)** | **+85,25 pp** = 0,0157 %/señal | 13 % |

**Estabilidad temporal** (gap medio por ventana de 14 días): −0,0823 % (189 ciclos) → −0,0316 % (230) → **+0,3223 %** (194). El estimando **cambió de signo dos veces** y la totalidad del punto estimado positivo proviene de la última ventana.

**Timing time-series**: `mkt_c = a + b·stance_c` → b = −0,2031 (SE 0,3104, t = −0,654, **p = 0,513**); Spearman(stance, mkt) = −0,0407. La accuracy direccional es 52,62 % sobre 5.418 señales, pero **las señales no son independientes** (ventanas 24 h solapadas, factor de mercado común): el n efectivo es el de ciclos, no el de señales.

**Costos** (sobre P&L bruto, que es 87 % exposición):

| Escenario (costo RT) | PnL neto | Por señal |
|---|---|---|
| 0,040 % (optimista) | +442,81 pp | 0,0816 % |
| 0,090 % (central) | +171,46 pp | 0,0316 % |
| 0,120 % (pesimista) | +8,65 pp | 0,0016 % |

## Potencia y horizonte (el número que decide el freeze)

Cadencia real medida, en cascada: **26,9 ciclos/día** (pipeline) → **24,8 ciclos/día** con resolución a 24h → **15,02 ciclos/día** con gap definido (el ritmo al que crece el estimando).

| Objetivo | Ciclos necesarios | vs. actual | Días adicionales | Fecha estimada |
|---|---|---|---|---|
| **Confirmar** un edge del tamaño del break-even (potencia 80 %) | 3.827 | ×6,2 | ~214 | **2027-07-05** |
| **Descartar** el break-even por intervalo de confianza | 1.873 | ×3,1 | ~84 | **2027-02-25** |

**Consecuencia**: la Opción 1 **no puede validarse dentro del freeze**. El freeze sí produce —y ya produjo— la evidencia de que el P&L observado no se explica por timing direccional. Eso es un resultado defendible y publicable; lo que no puede hacer es *confirmar* un edge que la muestra presente no puede resolver.

## Lo que sí queda establecido (hechos medidos) y lo que no

**Establecido:**
- El 87 % del P&L bruto del bot es exposición de mercado; el componente de timing transversal es 0,0157 %/señal.
- El timing transversal **no** es detectable en este corte: p = 0,73, robustez a lag y a drift, y p = 0,18 contra la nula correcta.
- El sesgo agregado del bot **no** predice el mercado (p = 0,51): el beta capturado no es timing de mercado.
- El régimen está **degenerado**: RANGE 97,6 % / UNKNOWN 2,4 % en 13.512 estados post-T_0, confianza media 38,1, **cero** TREND_UP/TREND_DOWN/CHAOS. No hay régimen que habilite ni que pueda explicar el resultado.
- El estimando **cambió de signo** entre ventanas de 14 días.
- El componente de skill medido (0,0157 %/señal) está **2,5× por debajo del mejor escenario de costos** (0,040 % RT).

**No establecido (y no establecerable con esta muestra):**
- Que el score **no** tenga poder predictivo direccional. El punto estimado no lo muestra, pero su IC95 % [−0,2813, +0,4684] %/ciclo **no excluye** un efecto del tamaño del break-even (0,2108 %/ciclo).
- Nada por activo: HYPE (+215,22 pp = 0,443 %/señal) es el único por encima del break-even por señal, pero elegir activos por sus resultados medidos es post-selección, y la inferencia por activo no tiene potencia.
- Nada sobre ejecución real: el P&L es de señales validadas; el pipeline no tiene capa de ejecución.

## Correcciones a material previo (autocrítica)

Defectos **propios** del script de medición, detectados al ejecutar el P0 y validados con mocks antes de escribir este ADR:

1. **Unidades mezcladas en el gate de potencia**: el MDE por ciclo se comparaba contra un break-even por señal (factor ~2). Corregido con la conversión medida (§2). No cambia el veredicto.
2. **El gate de potencia anulaba resultados significativos** (retorno temprano). Corregido el orden (§4). No cambia el veredicto de producción.
3. **La nula de signos i.i.d. no era la nula del estimando** (§3). Agregada la permutación intra-ciclo; con ella, el resultado es coherente con el test principal (p = 0,18 vs p = 0,73).
4. **La sensibilidad al drift se calculaba pero no se imprimía**: el control pre-registrado era invisible en el informe. Ahora se imprime y el estimando no se mueve (gap +0,0648 % → +0,0626 % con drift ≤ 30 min).
5. **Estimación propia de horizonte, corregida por medición**: la estimación a mano previa ("~3 años / 2029") asumía `factor_senal ≈ 0,46`; el valor medido es **0,2372**, y el horizonte real es **~214 días / 2027-07-05**. La estimación manual era ~4× pesimista; el número del script es el que vale.

Correcciones al **ADR 002 v1.0** (que nunca fue aceptado): cadencia real, lag de Newey-West, piso de datos y MDE. Ver `decisiones/002-reconciliacion-n-muestra.md` v2.0.

## Consecuencias

### Positivas
- El freeze tiene un **objeto de medición propio**, con estimando, nula, inferencia, unidad y veredicto pre-registrado: no depende de la lectura post-hoc de un P&L bruto.
- La separación alpha/beta queda cuantificada: **87 % / 13 %**, y el 13 % está medido en unidades comparables con el costo operativo.
- La nula correcta elimina el único resultado que podía leerse como "edge" (el p95 del coin flip).
- El horizonte real queda acotado con fecha, lo que permite **elegir** entre Opción 3/4 y Opción 1 con un argumento cuantitativo en vez de una intuición.

### Limitaciones / riesgos (aceptados)
- El estimando cubre ~45 % de las señales (ciclos con ambos lados); los 403 ciclos de un solo lado no aportan.
- El estimando no es invariante a un cambio del mix LONG/SHORT por activo dentro del ciclo: un cambio de política de sizing alteraría la conversión `factor_senal` y, por lo tanto, el umbral.
- La proyección de muestra asume que el SE escala como 1/√n y que la cadencia (15,02 ciclos/día con gap) se mantiene; si el régimen engine falla y más ciclos quedan en UNKNOWN, la cadencia baja y el horizonte se alarga.
- Cualquier medición posterior sobre un restore más nuevo **no es comparable** con esta sin recalcular el corte: la DB de producción crece.
- Este ADR **no modifica** `docs/spec-ms-v2-MACRO2.md`: el spec sigue congelado. Este documento fija el objeto de medición del freeze; cualquier cambio al texto del spec requiere un ADR posterior al cierre.

## Alternativas consideradas
- **Usar el P&L bruto y el benchmark always-SHORT como medida de alpha**: descartado — no separa el timing del factor de mercado; fue exactamente el error que motivó este ADR.
- **Usar el IC transversal por ciclo (spec §4.1)**: descartado como estimando *principal* — mide ranking de scores dentro del ciclo (dirección del score), no el P&L directionado; el P0 lo complementó como test de que `ms_v2` no supera al legacy, pero no responde la pregunta de alpha/beta.
- **Usar la nula de signos i.i.d.**: descartado — destruye la exposición y convierte beta en alpha (ver §3).
- **Ajustar el umbral de significancia o el lag de Newey-West para obtener p < 0,05**: descartado — el lag y el drift ya se reportan como sensibilidad, y el resultado es robusto en todos los valores probados (p entre 0,54 y 0,78).
- **Declarar "no hay edge" y cerrar el freeze**: descartado — la muestra no alcanza para esa afirmación (MDE 2,5× el break-even). La afirmación defendible es "el timing transversal no es detectable en este corte y el componente medido está bajo el break-even".

## Referencias
- Medición: `analisis_gap_direccional.py` (read-only; v2 con conversión de unidades, nula correcta y proyección de potencia), `cobertura_auditoria.py`
- Resolución de precio equivalente: `C4_SENIAL_VALIDATOR.py` `_get_price_at_time` (líneas 366-381)
- Break-even operativo: `C4_SENIAL_VALIDATOR.py` `BREAKEVEN_THRESHOLD_PCT = 0.05`
- Dirección como función del score: `C3_MACRO_local.py` (`STRONG_BIAS_THRESHOLD = 2`)
- Régimen: `C3_5_REGIME_ENGINE.py` (`LOOKBACK_DAYS_CRYPTO = 30`, `LOOKBACK_DAYS_TRADFI = 60`)
- Estado del proyecto y freeze: `ESTADO.md`
- Tamaño de muestra y puerta de `ms_v2`: `decisiones/002-reconciliacion-n-muestra.md` (v2.0)
- Drawdown de referencia: `evaluar_nube.py` → `drawdown(pnls_ordenados)`
