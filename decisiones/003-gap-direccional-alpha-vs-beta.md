# decisiones/003-gap-direccional-alpha-vs-beta.md — El objeto de medición del freeze: gap transversal por ciclo (alpha vs beta)

**ADR** — Architecture Decision Record. Documenta una decisión técnica de MACRO2 y sus consecuencias. NO se modifica retroactivamente. Si la decisión cambia, se crea un nuevo ADR que apunte a este.

**Estado**: Propuesto (pendiente de OK explícito del dueño del proyecto)
**Fecha**: 2026-12-03 · **actualizado** 2026-12-08 (v1.2)
**Versión**: **v1.2** — enmienda de la v1.1 (2026-12-03), que **tampoco fue aceptada** (este ADR sigue en estado *Propuesto*) y por lo tanto no se modifica retroactivamente. La v1.2 **no cambia ninguna decisión ni ninguna cifra de la v1.1**: añade (i) una nota de actualización que apunta a la re-medición del corte 2026-12-08 y aclara que las cifras de este ADR son las del corte 2026-11-30, y (ii) la referencia al análisis `analisis_dispersion_tilt.py` (P2) que discrimina skill transversal de factor mecánico. El texto de la v1.1 —decisión, evidencia, correcciones y trazabilidad— se conserva **íntegro**. La v1.1 había incorporado las tres mediciones nuevas pedidas por el auditor externo (A: gap por magnitud del score; B: IC diario legacy; C: monotonicidad por deciles), la banda de MDE y las proyecciones por activo, las correcciones de forma (nulas canónicas, sensibilidad al drift visible, hash canónico, factor medido, p directo), y **corrige dos cifras de cobertura de la v1.0** que la medición nueva desmintió (sección "Correcciones", punto 6).
**Relacionado**: `decisiones/000-render-litestream-r2.md`, `decisiones/001-filtro-regimen-long.md`, `decisiones/002-reconciliacion-n-muestra.md` (v2.0), `ESTADO.md`, `docs/spec-ms-v2-MACRO2.md` (§4, §6), `REPLICACION-CORTE-2026-12-08.md` (nota de replicación, raíz del repo), `analisis_dispersion_tilt.py` (P2).

> **Nota de numeración**: el repositorio contiene además `decisiones/001-umbral-dinamico-volatilidad-PENDIENTE.md`, del dueño del proyecto, que **colisiona** con `001-filtro-regimen-long.md`. Recomendación: renombrar el PENDIENTE a `004-umbral-dinamico-volatilidad-PENDIENTE.md` (está en estado PENDIENTE, nunca aceptado, y no tiene referencias entrantes). La serie 001–003 de esta cadena queda contigua y es la que ya recibió el auditor externo.

> **Actualización de evidencia (2026-12-08)** — la evidencia completa está en `REPLICACION-CORTE-2026-12-08.md` (nota de replicación, raíz del repo) y en `analisis_dispersion_tilt.py` (P2).
>
> - **El veredicto de este ADR no cambia.** Sigue siendo `INCONCLUSIVO_POR_MUESTRA`: no se modifican el estimando, la nula canónica (permutación intra-ciclo), el lag de Newey-West (26) ni el umbral de 0,05 %/señal.
> - **Todas las cifras de las secciones siguientes son las del corte 2026-11-30** (613 ciclos con gap) y se conservan **sin modificar**. La re-medición sobre el corte 2026-12-08 (732 ciclos con gap: +119 y +7,96 días) actualiza las **magnitudes**, no el veredicto: el componente medido pasa de 0,0157 a **0,0954 %/señal**; la fracción del P&L invisible al estimando pasa del 98,3 % al **22,4 %**; y el **91–93 %** del estimando queda concentrado en una única ventana de ~8 días. Eso abre una pregunta que este ADR no había planteado: si ese componente es **skill transversal** o un **factor mecánico** (dispersión del mercado × tilt cross-seccional constante). El desglose, los límites y la verificación están en la nota de replicación.
> - Consecuencia práctica: **las fechas de proyección de la sección "Potencia" son las de la corrida del 30-11** y no deben leerse como vigencias; la proyección se recalcula en la nota de replicación (≈970 días adicionales en la corrida con filtro `--drift-max 60`).

## Registro de versiones

| Versión | Fecha | Cambio |
|---|---|---|
| v1.0 | 2026-12-03 | Redacción original (Propuesto, nunca aceptado) |
| **v1.1** | **2026-12-03** | (a) Se incorporan las tres mediciones del auditor externo (A/B/C) y la banda de MDE con proyección por activo; (b) se añade la nula por activo y el p directo (iid) global; (c) se añade la descomposición de exposición por régimen, ausente en la v1.0 por un join roto; (d) se añade la columna de gap por señal, que es la que permite comparar con costos y con el umbral de C4; (e) **corrección de la cobertura por señales**: la v1.0 declaraba ~45 % de las señales y ~55 % para los ciclos de un solo lado; los valores reales son **64,3 %** y **35,7 %** (denominador equivocado); (f) se explicita que el umbral de 0,05 %/señal de C4 es una banda de ruido/clasificación y **no** un costo, y se contrasta contra los tres escenarios de costo reales; (g) se documenta la verificación de trazabilidad (128 comprobaciones) |
| **v1.2** | **2026-12-08** | Enmienda **mínima, sin tocar ninguna cifra ni decisión de la v1.1**: (a) se añade la nota "Actualización de evidencia" que apunta a `REPLICACION-CORTE-2026-12-08.md` y aclara que las cifras de este ADR son las del corte 2026-11-30; (b) se registra que la re-medición del corte 2026-12-08 (+119 ciclos, +7,96 días) **no altera el veredicto pre-registrado** (`INCONCLUSIVO_POR_MUESTRA`) sino las magnitudes: el componente medido pasa de 0,0157 a 0,0954 %/señal y el P&L invisible al estimando del 98,3 % al 22,4 %; (c) se documenta la apertura de la pregunta skill transversal vs factor mecánico, que se mide con `analisis_dispersion_tilt.py` (P2) |

## Contexto

### Qué cambió en la pregunta

El freeze OOS (T_0 = 2026-10-19 18:00 UTC) se reencuadró durante su curso. La pregunta original del spec —"¿adoptamos `ms_v2`?"— ya no es la pregunta relevante, porque `ms_v2` está **descartado** por medición (HR 47,5–49,5 %, PF 0,81–0,89; IC transversal superior bajo umbral). La pregunta vigente es:

> **¿El `macro_score` tiene poder predictivo direccional, o el P&L observado es beta de mercado?**

El auditor externo validó ese diagnóstico como el hallazgo más importante del proyecto, y coincidió en que la decisión de adoptar `ms_v2` es subordinada a esta.

### Qué pidió el auditor externo

El auditor revisó el paquete de la v1.0 y devolvió **cinco puntos**: tres mediciones nuevas y cuatro ajustes de forma. Antes de aceptar el reencuadre como validación del timing direccional pidió:

| Punto | Qué pidió | Dónde está resuelto en esta v1.1 |
|---|---|---|
| **A** | Gap **condicionado a la magnitud del score** (percentiles P50/P85 del spec §5.1 y absolutos |S| ≤ 1 / = 2 / = 3 / ≥ 4) | §8 |
| **B** | **IC diario legacy** actualizado, con los cuatro p-valores: iid, Newey-West con el lag corregido, permutación intra-ciclo y permutación por activo | §9 |
| **C** | **Curva de monotonicidad por deciles** del score contra el retorno | §10 |
| **D** | **Banda de MDE** (nunca una fecha única) y proyección por activo | §11 |
| **E/F** | Formas: nulas canónicas, sensibilidad al drift visible, hash canónico, factor medido, p directo, descomposición por régimen | §3, §4, §6, §13 y "Verificación y trazabilidad" |

**Ninguno de los tres puntos de medición respalda un timing global detectable.** Pero tampoco la cierran: la pregunta sigue viva y el freeze sigue midiendo. Este ADR **no reencuadra** el freeze; acota lo que se puede afirmar con la evidencia actual.

### Por qué el P&L observado no podía leerse como alpha

Sobre el corte del 2026-11-30, el mercado cayó ~0,6–1,2 %/24h en 9 de 12 activos. Los benchmarks de nivel:

| Estrategia | PnL acumulado (post-T_0, 24h) |
|---|---|
| Siempre LONG | −2.760,46 pp |
| Siempre SHORT | +2.760,46 pp |
| **Bot (dirección del score)** | **+680,73 pp** |
| Anti-señal (invertir el score) | −680,73 pp |
| Bot con basket (exposición pura) | +595,48 pp |

El bot capturó el **24,7 %** del rango always-SHORT. Eso es consistente con una exposición de mercado, no con un edge. Excluyendo CL y EUR (los dos activos que pierden), el neto sube a +1.034 pp (+58 %) — pero el desequilibrio LONG/SHORT persiste (LONG −700,76 pp vs SHORT +1.735,26 pp).

El problema: **ninguna de esas cifras separa el timing del factor de mercado.** Un P&L bruto no distingue "acertó la dirección" de "estuvo en el lado correcto del mercado por construcción".

### El estimando que faltaba

Hace falta un estimando que **cancele la deriva del mercado dentro de cada ciclo**. Ese es el objeto que este ADR define, y es lo que faltaba en el spec.

## Decisión

### 1. Objeto y no-objeto del estimando

**Mide**: el timing **transversal** — si, dentro de un mismo ciclo y ventana de mercado, los activos que el bot marcó LONG rieron más que los que marcó SHORT.

**No mide**, y no debe leerse como si midiera:

- **La exposición direccional agregada** del bot (su sesgo LONG/SHORT sobre el mercado). Esa exposición es real y es el 87 % del P&L, pero es **beta**: se captura por estar posicionado, no por acertar la dirección de un activo frente a otro.
- **El P&L de los ciclos de un solo lado** (403 ciclos, 1.938 señales), que por construcción no definen gap: su contribución al residuo contable es algebraicamente cero.
- **Nada por activo con potencia**, y **nada sobre ejecución real**: el P&L es de señales validadas; el pipeline no tiene capa de ejecución.

La consecuencia metodológica es central y se desarrolla en §12: **el estimando transversal no ve el 98,3 % del P&L del bot**, de modo que "el estimando no encuentra edge" y "el bot no tiene edge" no son la misma frase.

### 2. El estimando principal — gap transversal por ciclo

Para cada ciclo `c` del bot:

```
gap_c = media(r_i | LONG, ciclo c) − media(r_i | SHORT, ciclo c)
```

donde `r_i` es el **retorno de mercado** (no el P&L) del activo `i` en las 24h posteriores a su emisión.

**Propiedades:**
- La deriva del beta **se cancela dentro del ciclo**: en un ciclo dado, todos los activos comparten la ventana de mercado, así que lo que sobrevive es la diferencia entre "los activos que el bot marcó LONG rieron más" y "los que marcó SHORT rieron más". Eso es exactamente el timing transversal.
- Es **invariante a la exposición**: un bot con sesgo de exposición a un lado tiene `gap_c = 0` si no distingue activos.
- Inferencia: media de la serie `gap_c` sobre ciclos, con **SE Newey-West (HAC, Bartlett)** por la autocorrelación por solapamiento de ventanas 24h, y **block bootstrap móvil** (bloque 27 ciclos ≈ 1 día) como cross-check.

**Identidad contable que lo respalda.** Con `a_c` = LONGs del ciclo, `b_c` = SHORTs, `n_c` = señales del ciclo y `w_c = 2·a_c·b_c / n_c`:

```
alpha_ciclo = a_c·(mL − mkt_c) − b_c·(mS − mkt_c) = w_c · gap_c
```

La identidad es exacta (no aproximada): el residuo transversal del ciclo, con retornos demeaneados por el retorno medio del ciclo, es exactamente `w_c` por el gap. Eso es lo que hace del gap un estimando del alpha y no un proxy.

**Resolución de precio**: idéntica a `C4_SENIAL_VALIDATOR._get_price_at_time` — `ORDER BY ABS(timestamp_unix − (emision+24h)) ASC LIMIT 1` (el snapshot **más cercano en valor absoluto**, no el primero posterior). Control de fidelidad: `|pnl recalculado − pnl_pct_24h almacenado|` con p50 = 3,55e-15 % y p95 = 1,04e-14 % sobre el corte.

**Población** (corte 2026-11-30 14:13:45 UTC):

| Concepto | Valor |
|---|---|
| Señales post-T_0 resueltas a 24h | 5.427 (de 5.603 registradas; 766 pre-T_0 son IS) |
| Ciclos totales con señales | 1.016 |
| **Ciclos con gap definido** (ambos lados presentes) | **613** |
| Ciclos descartados (un solo lado) | 403 |
| Ventana del estimando | 2026-10-19 18:07 → 2026-11-29 13:52 UTC |
| Sentencias censuradas por borde | 0 |

**Limitación estructural que hay que declarar** (corregida en esta v1.1): los 403 ciclos de un solo lado no aportan nada al estimando. La v1.0 declaraba que "concentran ~55 % de las señales" y que "el estimando se apoya en ~45 % de las señales". **Ambos números eran incorrectos** por un denominador equivocado: la medición nueva (§12) da **35,7 %** de las señales en ciclos de un solo lado (1.938 de 5.427) y **64,3 %** en ciclos con gap (3.489 de 5.427); por ciclos, **60,3 %** (613 de 1.016). La limitación real no es la cobertura por señales —es holgada—, sino la **cobertura del P&L**: el 98,3 % de la ganancia está en los ciclos que el estimando no puede ver.

### 3. Conversión de unidades (medida, no supuesta)

El estimando es **por ciclo**; el umbral de C4 (`BREAKEVEN_THRESHOLD_PCT = 0.05`) es **por señal**. La conversión no es 1:1 y no puede suponerse:

```
PnL_ciclo            = w_c · gap_c           con w_c = 2·a_c·b_c / n_c
alpha_por_señal      = (Σ_c w_c) / N · gap    →  factor_senal = (Σ_c w_c) / N
```

**`factor_senal` medido en producción (P0, corte completo): 0,2372.** Consecuencias:
- Umbral de 0,05 %/señal ⇔ **gap mínimo de 0,2108 %/ciclo**.
- Un gap uniforme de `g` produce un alpha por señal de `g × 0,2372`.

**Cuidado con una equivalencia que parece pero no es.** El alpha transversal **contable** (el residuo de la descomposición de §7) es 85,25 pp sobre 5.427 señales = **0,015708 %/señal**. El producto `gap × factor_senal` da **0,0154 %/señal**. Los dos no coinciden y no deben confundirse: el primero es el residuo exacto de la contabilidad por ciclo; el segundo es la aproximación de gap uniforme. Ambos se citan, con su definición.

**El factor por estrato es otro (y menor).** Cuando el estimando se restringe a un estrato de magnitud, cada ciclo se recalcula con las señales **de ese estrato** (`w_c` sobre el subconjunto), y por tanto los ciclos quedan **parcialmente cubiertos**: un ciclo con señales de magnitud mixta aparece en más de un estrato, con ciclos distintos en cada uno. De ahí que los factores por estrato sean 0,0883–0,1975 y no 0,2372. **Consecuencia metodológica: el gap %/señal de un estrato no es sumable entre estratos ni comparable 1:1 con el 0,0157 %/señal global.**

### 4. La nula correcta

**La nula de signos i.i.d. NO sirve para este estimando**, y usarla produce un falso positivo:

| Nula | Qué destruye | Resultado observado |
|---|---|---|
| Signos i.i.d. por señal | destruye **también la exposición de mercado** | bot 680,73 pp > p95 355,93 pp → "¡supera el 95 %!" |
| **Permutación dentro del ciclo** (conserva el mix LONG/SHORT) | destruye **solo el timing transversal** | bot 680,73 vs E[nula] 600,20 ± 103,63 → **z = 0,777, p = 0,184** |
| **Permutación por activo** (conserva la exposición neta de cada activo) | destruye el timing **y** redistribuye la exposición entre activos | **p = 0,960** |

La primera compara beta contra alpha: un portfolio de signos aleatorios no puede capturar el 87 % del P&L que proviene de la exposición de mercado del bot, así que "ganarle al coin flip" no dice nada sobre el timing. La segunda nula tiene `E[total] = exposición de mercado del bot` por construcción, de modo que `bot − E[nula]` es **exactamente** el alpha transversal. La tercera es la más exigente: preserva el valor de cada activo y solo reordena qué activo recibe qué lado; con p = 0,960 no queda rastro de timing.

Implementación: 200 semillas, `seed` fija 20261130 (permutación intra-ciclo) y 20261131 (por activo).

### 5. Gates de decisión (pre-registrados, con el orden corregido)

Se aplican **en este orden**, y los umbrales se comparan **siempre en las mismas unidades**:

1. Si `p < 0,05` **y** `gap ≥ 0,2108 %/ciclo` → **PODER_PREDICTIVO_CONFIRMADO**.
2. Si `p < 0,05` **y** `0 < gap < 0,2108 %/ciclo` → **SIGNIFICATIVO_PERO_ABAJO_BREAKEVEN** (hay señal, no hay edge negocio).
3. Si `p < 0,05` **y** `gap ≤ 0` → **SIN_PODER_PREDICTIVO**.
4. Si `p ≥ 0,05` y el MDE al 80 % **en unidades por señal** es menor que 0,05 % → **SIN_PODER_PREDICTIVO** (la muestra alcanza y no encuentra nada).
5. Si `p ≥ 0,05` y el MDE al 80 % **no** alcanza → **INCONCLUSIVO_POR_MUESTRA**, con la proyección de muestra y fecha obligatorias en el informe.

**Verificación de los gates contra nulos plantados** (mocks con alpha inyectado, no datos reales): con alpha plantado de 0,08 %/señal (6× el break-even) el gate devolvía "INCONCLUSIVO POR MUESTRA" — el gate de potencia retornaba antes de evaluar la significancia. Con el orden corregido: alpha 0,08 % → p < 0,001, IC̄ +0,057, ICIR +1,08, deciles Spearman +0,77; alpha 0,30 % → p < 0,0001, IC̄ +0,191, ICIR +3,55, deciles +0,83; sin alpha → gap ~0, p ≥ 0,8 y deciles no monótonos. Las dos descomposiciones contables (P0 y P1) coinciden **exactamente** en el mock sin alpha (exposición 490,94 / alpha −83,66).

> **Corrección de un defecto propio** (ver la sección "Correcciones a material previo"): el gate de potencia **retornaba antes de evaluar la significancia**, de modo que un resultado significativo podía ser anulado por un cálculo de potencia. El orden corregido **no altera el veredicto de producción** (p = 0,7305), porque en producción la significancia no resuelve la pregunta.

### 6. Marco de inferencia y el lag de Newey-West

**Lag = 26.** La cadencia real medida es de ~53 minutos por ciclo, con lo que 24h abarcan ~27 ciclos solapados: el lag correcto es 26. El lag 95 de la spec original asumía ventanas de 15 minutos y quedó obsoleto (ya corregido en el ADR 002 v2.0).

**Sensibilidad obligatoria** {13, 26, 52, 95} reportada en toda corrida. En el corte de producción: p = 0,7247 / 0,7305 / 0,6499 / 0,5400 → **robusto en todo el rango**.

**Sensibilidad al drift** (descarte de señales cuyo snapshot cae fuera de la ventana): ≤ 30 min → gap +0,0626 % (p 0,742) · ≤ 60 min → +0,0545 % (p 0,775) → **robusto**. En la v1.0 esta sensibilidad se calculaba pero **no se imprimía**: un control pre-registrado invisible en el informe. Corregido.

### 7. Descomposición contable del P&L

| Componente | Valor | % del bruto |
|---|---|---|
| PnL bruto del bot | +680,73 pp | 100 % |
| **Exposición de mercado (beta del ciclo)** | **+595,48 pp** | **87 %** |
| **Alpha transversal (residuo)** | **+85,25 pp** = 0,0157 %/señal | 13 % |

**Por qué el componente agregado no es identificable como timing.** Los 87 % son exposición: el bot estuvo en el lado correcto del mercado. Eso no es un error del estimando, es la naturaleza del P&L: el estimando transversal **no puede** atribuir esa parte a skill, y el agregado **no puede** atribuirla a beta de forma independiente. La separación solo es posible dentro del ciclo (gap) o por descomposición contable (esta tabla), y ambas señalan lo mismo: **el gross del P&L es mayoritariamente beta**.

### 8. Medición A — gap por magnitud del score

Estratos calculados sobre `|macro_score|`: percentiles P50 = 3,0 y P85 = 4,0 del propio spec §5.1, y absolutos. El score **no existe por debajo de 2** (el estrato |S| ≤ 1 tiene **cero señales**): vive en {2, 3, 4, 5}.

| Estrato | n señales | n ciclos | gap %/ciclo | gap %/señal | p NW(26) | p iid | PF | hit % |
|---|---|---|---|---|---|---|---|---|
| |S| = 2 | 1.766 | 262 | −0,1043 | −0,0206 | 0,6134 | 0,5598 | 1,05 | 52,0 |
| **|S| = 3** | 2.194 | 230 | **+0,2994** | **+0,0439** | 0,1293 | **0,0937** | **1,33** | **55,2** |
| |S| ≥ 4 | 1.467 | 102 | +0,4619 | +0,0408 | 0,3642 | 0,0818 | 1,00 | 49,1 |
| |S| ≤ 1 | 0 | 0 | n/d | n/d | n/d | n/d | n/d | n/d |

La monotonicidad Spearman(gap, magnitud) da **1,0000**, pero son **tres puntos**: describe un patrón, no lo demuestra. El estrato |S| = 3 es el único que se acerca a un umbral (p iid 0,0937, PF 1,33, hit 55,2 %), y aun así no lo cruza.

**El |S| = 3 es una hipótesis, no un hallazgo**, por tres razones: el p iid queda en 0,0937 (no significativo a 0,05) sobre una nula que es la correcta; son tres puntos de monotonicidad; y **contradice un finding previo** del proyecto ("la magnitud ordena al revés"), que se había medido con PF sin demeanear. Sólo un set de datos fresco puede decidirlo.

### 9. Medición B — IC diario legacy

Spearman transversal por ciclo (con ≥ 4 activos), agregado a serie diaria, con el lag corregido:

| Métrica | Valor |
|---|---|
| Ciclos con IC | 773 (de 1.016) |
| Días | 42 |
| IC̄ diario | −0,0045 |
| σ(IC) | 0,2493 |
| **ICIR** | **−0,0179** |
| p (test clásico iid) | 0,9078 |
| p (Newey-West lag 26) | 0,8113 |
| p (lag 13, sensibilidad) | 0,8178 |

**El IC transversal no tiene valor predictivo medible.** Un ICIR de −0,018 es indistinguible de cero y, además, **negativo**: el score ordena los activos del ciclo en la dirección contraria a la del retorno, de forma estadísticamente nula.

### 10. Medición C — monotonicidad por deciles

| Serie | Spearman(decil, r demeaned por ciclo) |
|---|---|
| Score con signo | **+0,1273** |
| |score| | **+0,1636** |

No hay monotonicidad que permita decir que el score ordena bien los activos. Y el detalle más incómodo: el **decil 6 —el de scores positivos, es decir, las señales LONG— tiene el peor retorno demeaned de los diez deciles (−0,2524 %)**. Los signos del score no ordenan al retorno ni en la dirección esperada.

### 11. Medición D — banda de MDE y proyección por activo

**Banda, no fecha única.** Para un rango de efectos plausibles, cuántos ciclos hacen falta y qué fecha implican (cadencia medida: 15,02 ciclos/día con gap):

| δ %/ciclo | Ciclos necesarios | vs. actual | Fecha estimada |
|---|---|---|---|
| 0,05 | 68.034 | ×111 | 2039-03-20 |
| 0,10 | 17.009 | ×27,7 | 2029-11-29 |
| **0,21 (umbral de C4)** | **3.857** | **×6,3** | **2027-07-08** |
| 0,50 | 680 | ×1,1 | **2026-12-08** |
| 1,00 | ya alcanzado | — | — |

La banda coincide con el ADR 002 v2.0, que proyectaba 3.827 ciclos para 2027-07-05: la diferencia (3.827 vs 3.857) es el redondeo de δ (0,2108 %/ciclo exacto frente a 0,21 % redondeado), no una discrepancia de método.

**Por activo, no hay potencia razonable.** Proyección a p < 0,05 con potencia 80 % por activo (fechas entre 2031 y 2055):

| activo | alpha %/señal | p NW(26) |
|---|---|---|
| **xyz:CL** | **−0,9553** | **0,0004** |
| HYPE | +0,4428 | 0,1226 |
| xyz:XYZ100 | +0,2184 | 0,0572 |
| xyz:SP500 | +0,1777 | 0,1873 |
| SOL | −0,1671 | 0,1876 |
| xyz:GOLD | +0,1656 | 0,1777 |
| xyz:SILVER | +0,1461 | 0,3925 |
| BTC | +0,1284 | 0,2513 |
| AVAX | +0,0316 | 0,8688 |
| XRP | −0,0308 | 0,8762 |
| xyz:EUR | +0,0201 | 0,9333 |
| ETH | +0,0121 | 0,9224 |

Sólo `xyz:CL` sobrevive a la corrección de Bonferroni (0,0042). Es coherente con el "alpha total −446,10 pp" de la medición P0. **No es una base para decidir**: CL aporta −345,79 pp, es decir, **la mitad del P&L neto del bot**, y excluirlo post-hoc por un p de 0,0004 sería seleccionar el resultado. Es una decisión del dueño y, si se toma, requiere regla de validación post-implementación (precedente: Fase B del ADR 001) y **no se aplica al bot durante el freeze**.

### 12. Cobertura sesgada — la limitación de primer orden

| grupo | n ciclos | n señales | PnL | |S| medio | mkt medio | tamaño medio |
|---|---|---|---|---|---|---|
| con gap (visibles al estimando) | 613 | 3.489 | **+11,72 pp** | 2,906 | −0,7078 % | 5,69 |
| un solo lado (invisibles) | 403 | 1.938 | **+669,01 pp** | 3,087 | −0,4370 % | 4,81 |

**El 98,3 % del P&L del bot está en los ciclos que el estimando transversal no puede ver.** Los ciclos invisibles son más grandes (4,81 vs 5,69 señales), con score medio mayor y con menos sesgo de mercado (−0,4370 % vs −0,7078 %). Este es el motivo por el que el estimando transversal, por bien construido que esté, **no puede** arbitrar la pregunta de fondo: la mayor parte de la ganancia observada es exposición en ciclos sin contraparte.

**Mix ponderado** (peso relativo de cada activo dentro del estimando transversal): 7,05 %–10,12 % por activo, suma 1,0; **cobertura del estimando** (señales de cada activo que caen en ciclos con gap) 58,6 %–73,2 %. Ningún activo domina el estimando, y ninguno está fuera de él: el estimando transversal es razonablemente representativo **en composición**, y sigue sin ser representativo **en P&L**.

### 13. Exposición por régimen

| régimen | n ciclos | alpha |
|---|---|---|
| RANGE | 1.014 | +82,41 pp |
| UNKNOWN | 2 | +2,84 pp |
| **Total** | **1.016** | **+85,25 pp** |

**Cross-check con P0**: 82,41 + 2,84 = **85,25 pp**, exactamente el alpha transversal de la descomposición contable del P0, calculado por un script independiente. Y 1.014 + 2 = 1.016 = 613 (con gap) + 403 (un solo lado). La contabilidad cierra en los dos scripts, a dos decimales y en el conteo de ciclos.

**El régimen está degenerado**: RANGE 97,6 % / UNKNOWN 2,4 % en 13.512 estados post-T_0, confianza media 38,14, **cero** TREND_UP/TREND_DOWN/CHAOS. No hay régimen que habilite ni que pueda explicar el resultado.

### 14. El umbral de 0,05 %/señal de C4 no es un costo

`BREAKEVEN_THRESHOLD_PCT = 0.05` aparece en `C4_SENIAL_VALIDATOR.py:398` como `if abs(pnl_pct) <= BREAKEEVEN_THRESHOLD_PCT`: es la **banda de ruido/clasificación** con la que una señal cuenta como win, loss o "nada". **No es un costo.** Los costos reales son los escenarios round-trip de la medición P0, aplicados **una vez por señal**:

| Escenario | Costo RT por señal | PnL neto | Neto por señal |
|---|---|---|---|
| Optimista | 0,040 % | +442,81 pp | 0,0816 % |
| Central (≈ taker 0,045 %/lado) | 0,090 % | +171,46 pp | 0,0316 % |
| Pesimista | 0,120 % | +8,65 pp | 0,0016 % |

Con esa lectura, y con la salvedad de §3 sobre la no sumabilidad de los estratos:

| Componente medido | %/señal | vs 0,040 % | vs 0,090 % | vs 0,120 % |
|---|---|---|---|---|
| **Alpha transversal total** | 0,0157 | 39 % | 17 % | 13 % |
| Mejor estrato (|S| = 3) | 0,0439 | 110 % | 49 % | 37 % |

Lectura: el componente de timing medido **no cubre** el costo en ningún escenario; el mejor estrato por magnitud apenas supera el escenario optimista, y sólo bajo la contabilidad de ciclos parciales de §3. El resto del P&L —el 87 % de exposición— es lo que financia el resultado, y la exposición no es un skill de timing.

**Funding** (por intervalo de liquidación, no por 24h): LONG 0,00060 %/intervalo, SHORT 0,00031 %/intervalo. **Impacto**: −20,84 pp con 24 liquidaciones/día.

## Resultados (corte 2026-11-30 14:13:45 UTC, reproducible solo contra este corte)

### P0 — estimando transversal

| Métrica | Valor |
|---|---|
| `mean(gap)` | **+0,064768 %/ciclo** (= 0,0154 %/señal por conversión uniforme; 0,0157 %/señal por residuo contable) |
| SE (Newey-West, lag 26) | 0,188018 % · t = 0,3445 · **p = 0,730488** |
| n ciclos | 613 |
| Bootstrap por bloques (27, 5000 reps, seed 20261130) | IC95 % **[−0,281334, +0,468445]** · P(≤0) = 0,330134 |
| Sensibilidad al lag (13 / 26 / 52 / 95) | p = 0,7247 / 0,7305 / 0,6499 / 0,5400 → **robusto** |
| Sensibilidad al drift (≤ 30 min / ≤ 60 min) | gap = +0,0626 / +0,0545 % · p = 0,742 / 0,775 → **robusto** |
| Nula correcta (permutación intra-ciclo) | z = 0,777 · **p = 0,184** |
| Nula por activo | **p = 0,960** |
| MDE al 80 % | 0,526749 %/ciclo = **0,124934 %/señal** |

**Estabilidad temporal** (gap medio por ventana de 14 días): −0,0823 % (189 ciclos) → −0,0316 % (230) → **+0,3223 %** (194). El estimando **cambió de signo dos veces** y la totalidad del punto estimado positivo proviene de la última ventana.

**Timing time-series**: `mkt_c = a + b·stance_c` → b = −0,203072 (SE 0,310372, **p = 0,512928**); Spearman(stance, mkt) = −0,040694. La accuracy direccional es 52,62 % sobre 5.418 señales, pero **las señales no son independientes** (ventanas 24 h solapadas, factor de mercado común): el n efectivo es el de ciclos, no el de señales.

### P1 — las tres mediciones del auditor

Ver §8 (A: gap por magnitud), §9 (B: IC diario), §10 (C: deciles), §11 (D: banda de MDE y por activo), §12 (cobertura sesgada), §13 (régimen).

**Nulas resumidas (P1)**: gap global +0,064768 % · **p directo iid 0,5100** · p permutación intra-ciclo **0,4400** · p permutación por activo **0,9600** · null intra p05/p50/p95 = −0,1379 / 0,0046 / 0,1271.

### Potencia y horizonte

Cadencia real medida, en cascada: **26,9 ciclos/día** (pipeline) → **24,8 ciclos/día** con resolución a 24h → **15,02 ciclos/día** con gap definido (el ritmo al que crece el estimando).

| Objetivo | Ciclos necesarios | vs. actual | Días adicionales | Fecha estimada |
|---|---|---|---|---|
| **Confirmar** un edge del tamaño del break-even (potencia 80 %) | 3.857 | ×6,3 | ~215 | **2027-07-08** |
| **Descartar** el break-even por intervalo de confianza | 1.873 | ×3,1 | ~84 | **2027-02-25** |
| Detectar un efecto de 0,50 %/ciclo | 680 | ×1,1 | ~4 | **2026-12-08** |

**Consecuencia**: la Opción 1 **no puede validarse dentro del freeze**. El freeze sí produce —y ya produjo— la evidencia de que el P&L observado no se explica por timing direccional. Eso es un resultado defendible y publicable; lo que no puede hacer es *confirmar* un edge que la muestra presente no puede resolver.

⚠️ **La banda asume que la cadencia se mantiene, y hoy no está verificada.** Al 2026-12-03 la última señal registrada en la DB de producción sigue siendo la del 2026-11-30 14:13:45 UTC: tres días sin emisión. Si el pipeline no está emitiendo, las fechas de la banda se desplazan en la misma proporción que el silencio. **La condición de liveness del pipeline es una precondición de estas proyecciones y debe verificarse antes de usarlas como argumento de decisión.**

## Lo que sí queda establecido (hechos medidos) y lo que no

**Establecido:**
- El 87 % del P&L bruto del bot es exposición de mercado; el componente de timing transversal es 0,0157 %/señal.
- El timing transversal **no** es detectable en este corte: p = 0,73, robustez a lag y a drift, p = 0,44 contra la nula de permutación intra-ciclo, p = 0,51 como test directo, y p = 0,96 contra la nula por activo.
- El sesgo agregado del bot **no** predice el mercado (p = 0,51): el beta capturado no es timing de mercado.
- El score **no ordena** los activos del ciclo: ICIR −0,018, y el decil de scores positivos (LONG) es el peor de los diez.
- El régimen está **degenerado**: RANGE 97,6 % / UNKNOWN 2,4 %, cero TREND_UP/TREND_DOWN/CHAOS. No hay régimen que habilite ni que pueda explicar el resultado.
- El estimando **cambió de signo** entre ventanas de 14 días.
- El componente de skill medido (0,0157 %/señal) está **2,5× por debajo del mejor escenario de costos** (0,040 % RT) y 3,2× por debajo de la banda de ruido de C4 (0,05 %).
- **El estimando transversal no ve el 98,3 % del P&L del bot**, que está en los 403 ciclos de un solo lado.

**No establecido (y no establecerable con esta muestra):**
- Que el score **no** tenga poder predictivo direccional. El punto estimado no lo muestra, pero su IC95 % [−0,2813, +0,4684] %/ciclo **no excluye** un efecto del tamaño del break-even (0,2108 %/ciclo).
- Que la magnitud del score ordene al retorno: los tres estratos dan una monotonicidad perfecta con tres puntos, y el único estrato con señal (|S| = 3) no alcanza significación con la nula correcta.
- Nada por activo con potencia. HYPE (+0,4428 %/señal) y XYZ100 (+0,2184 %) son los únicos por encima del umbral por señal, y elegir activos por sus resultados medidos es post-selección; CL es el único estadísticamente detectable, y detectarlo es una alerta, no una estrategia.
- Nada sobre ejecución real: el P&L es de señales validadas; el pipeline no tiene capa de ejecución.

## Correcciones a material previo (autocrítica)

Defectos **propios** del script de medición, detectados al ejecutar P0 y P1 y validados con mocks antes de escribir este ADR:

1. **Unidades mezcladas en el gate de potencia**: el MDE por ciclo se comparaba contra un break-even por señal (factor ~2). Corregido con la conversión medida (§3). No cambia el veredicto.
2. **El gate de potencia anulaba resultados significativos** (retorno temprano). Corregido el orden (§5). No cambia el veredicto de producción.
3. **La nula de signos i.i.d. no era la nula del estimando** (§4). Agregada la permutación intra-ciclo y la nula por activo; con ellas el resultado es coherente con el test principal (p = 0,18 / 0,44 contra p = 0,73).
4. **La sensibilidad al drift se calculaba pero no se imprimía**: el control pre-registrado era invisible en el informe. Ahora se imprime (§6) y el estimando no se mueve.
5. **Estimación propia de horizonte, corregida por medición**: la estimación a mano previa ("~3 años / 2029") asumía `factor_senal ≈ 0,46`; el valor medido es **0,2372**, y el horizonte real es **~215 días / 2027-07-08**. La estimación manual era ~4× pesimista.
6. **Cobertura por señales mal calculada** *(corrección de esta v1.1)*: la v1.0 declaraba "~55 % de las señales" en ciclos de un solo lado y "~45 % de las señales" para el estimando. El denominador estaba equivocado. Los valores reales son **35,7 %** y **64,3 %**; por ciclos, 39,7 % y 60,3 %. La limitación de primer orden no cambia de ubicación, pero sí de magnitud: es una limitación de **cobertura del P&L** (98,3 %), no de cobertura de señales.
7. **Join de régimen roto** *(corregido en P1 v1.0.1)*: `regime_state` tiene `cycle_id`, pero **no matchea** con el de `senales_validadas`, así que la unión devolvía `SIN_REGIMEN` para todos los ciclos. Corregido con unión por timestamp más cercano (±30 min). Efecto: la descomposición por régimen —y con ella el cross-check contra P0— no existía hasta esta versión.
8. **SHA-1 con semántica distinta entre los dos scripts**: uno reportaba el hash crudo del archivo y otro el del blob git. Unificado en el hash del blob git (ver "Referencias"), que es el único que permite comparar contra `git hash-object`.
9. **"Factor" del mix ponderado** que salía > 1: es un peso relativo (suma 1,0), y falta reportar la cobertura del estimando por activo. Corregido en P1.
10. **P0 sin columna de gap por señal**: sin ella no se puede comparar el estimando con un umbral por señal. Agregada en P1.

Correcciones al **ADR 002 v1.0** (que nunca fue aceptado): cadencia real, lag de Newey-West, piso de datos y MDE. Ver `decisiones/002-reconciliacion-n-muestra.md` v2.0.

## Verificación y trazabilidad

Todas las cifras de esta v1.1 son reproducibles contra **un único corte**: `ultima_senal = 1796048025` (2026-11-30 14:13:45 UTC), que es la constante contra la que `verificar_p1.py` ejecuta la regresión. Si el restore siguiente trae un `ultima_senal` distinto, la regresión se degrada a modo adaptativo y las cifras de esta tabla **deben sustituirse completas**, nunca mezclarse.

Toda la evidencia de esta v1.1 es reproducible y auto-verificable:

| Artefacto | Hash (blob git) | Contenido |
|---|---|---|
| `analisis_gap_direccional.py` v2.1.0 | `ea2d136e691e27041c5e5ecf914e1f80f3827627` | P0 |
| `analisis_segmentos.py` v1.0.1 | `59a9a6c841e1bb4d216b7b555f937daddd8d9019` | P1 |
| `gap_3011.json` | commiteado en la rama | salida JSON de P0, con bloque `_trazabilidad` |
| `segmentos_3011.json` | commiteado en la rama | salida JSON de P1, con `script`/`version`/`sha1` en la raíz |
| `verificar_p1.py` | `dff4f7b160704d6187a3abcfcd1310aabe93a26a` | checklist de aceptación de P1 |

El hash canónico es el **hash del blob de git** (`git hash-object`), no el SHA-1 crudo del archivo: el primero es el que permite verificar que el script commiteado es byte-idéntico al que produjo las cifras, y que no hay deriva de fin de línea ni ediciones sin commitear.

`verificar_p1.py` somete la salida de P1 a **128 comprobaciones** (metadatos y hash, estructura y correcciones de la v1.0.1, y regresión numérica completa contra la corrida golden): **128 OK, 0 FALLO, 0 AVISO**. El verificador fue validado en tres escenarios: fixture golden (128/0), mock con otro corte (modo adaptativo, 27 OK / 0 FALLO) y fixture manipulado, donde detecta los errores inyectados con mensaje "got vs esperado".

## Consecuencias

### Positivas
- El freeze tiene un **objeto de medición propio**, con estimando, nula, inferencia, unidad y veredicto pre-registrado: no depende de la lectura post-hoc de un P&L bruto.
- La separación alpha/beta queda cuantificada: **87 % / 13 %**, y el 13 % está medido en unidades comparables con el costo operativo.
- Las tres mediciones pedidas por el auditor están hechas, con nulas correctas, y **no respaldan un timing global detectable** —lo que se dice es "no detectable en este corte", no "no hay edge".
- La nula correcta elimina el único resultado que podía leerse como "edge" (el p95 del coin flip), y la nula por activo lo confirma desde una segunda dirección.
- La cobertura sesgada queda cuantificada y declarada: el 98,3 % del P&L es invisible al estimando, lo que impide que este ADR se lea como una refutación del bot.
- La evidencia es versionada, auto-verificable y re-derivable por terceros (128 comprobaciones, hashes en la raíz del JSON).

### Limitaciones / riesgos (aceptados)
- El estimando no ve el 98,3 % del P&L; el 13 % de alpha que sí mide es, por construcción, la parte del P&L que acompaña a los ciclos con ambos lados.
- El estimando no es invariante a un cambio del mix LONG/SHORT por activo dentro del ciclo: un cambio de política de sizing alteraría la conversión `factor_senal` y, por lo tanto, el umbral.
- El gap %/señal por estrato usa ciclos **parciales**: no es sumable entre estratos ni comparable 1:1 con el valor global (§3).
- El poder de la inferencia por activo es nulo en la práctica (fechas 2031–2055); sólo CL es detectable, y eso es una alerta, no un resultado accionable por sí solo.
- La proyección de muestra asume que el SE escala como 1/√n y que la cadencia (15,02 ciclos/día con gap) se mantiene. **Hoy esa cadencia no está verificada**: la última señal en la DB es del 2026-11-30 14:13:45 UTC.
- Cualquier medición posterior sobre un restore más nuevo **no es comparable** con esta sin recalcular el corte: la DB de producción crece. Si el corte cambia, P0 y P1 deben re-corrense **sobre la misma DB** y las cifras del ADR se sustituyen completas, nunca mezcladas.
- Este ADR **no modifica** `docs/spec-ms-v2-MACRO2.md`: el spec sigue congelado. Cualquier cambio al texto del spec requiere un ADR posterior al cierre.
- Este ADR **no modifica el bot**: no hay cambio de lógica en C0–C4 durante el freeze.

## Alternativas consideradas
- **Usar el P&L bruto y el benchmark always-SHORT como medida de alpha**: descartado — no separa el timing del factor de mercado; fue exactamente el error que motivó este ADR.
- **Usar el IC transversal por ciclo como estimando principal**: descartado — mide ranking de scores dentro del ciclo, no el P&L directionado. Se conserva como **medición B**, y su resultado (ICIR −0,018) es en sí mismo un hallazgo sobre el score.
- **Usar la nula de signos i.i.d.**: descartado — destruye la exposición y convierte beta en alpha (§4).
- **Ajustar el umbral de significancia, el lag de Newey-West o la sensibilidad al drift para obtener p < 0,05**: descartado — los tres se reportan como sensibilidad y el resultado es robusto en todo el rango probado (p entre 0,54 y 0,78).
- **Declarar "no hay edge" y cerrar el freeze**: descartado — la muestra no alcanza para esa afirmación (MDE 2,5× el break-even). La afirmación defendible es "el timing transversal no es detectable en este corte y el componente medido está bajo el break-even".
- **Excluir CL del universo de activos por su p = 0,0004**: descartado **dentro de este ADR** — es post-selección y CL aporta la mitad del P&L neto; si el dueño lo decide, requiere un ADR posterior con regla de validación post-implementación, y no se aplica al bot durante el freeze.
- **Tratar |S| = 3 como un filtro de banda de conviction**: descartado **dentro de este ADR** — es hipótesis (p iid 0,0937, tres puntos, contradice un finding previo). Se difiere a un ADR post-freeze con datos frescos.
- **Reencuadrar el freeze (Opción 3/4 del auditor)**: **no se hace en esta versión** — las mediciones no respaldan el reencuadre como validación del timing; el freeze sigue midiendo.

## Estado

**Vivo** (rigido por este ADR):
- el estimando transversal por ciclo, su nula canónica (permutación intra-ciclo), la nula por activo, el lag 26 con su sensibilidad, la conversión `factor_senal` medida, los gates pre-registrados y la prohibición de declarar "no hay edge" sin potencia.

**Diferido a decisión del dueño**:
1. Exclusión de CL bajo evidencia OOS (post-hoc; requiere regla de validación post-implementación; no se aplica al bot durante el freeze).
2. Si la pista |S| = 3 justifica un ADR post-freeze de recorte de banda de conviction.
3. Si el freeze se extiende o se reencuadra como infraestructura de datos (Opción 3/4 del auditor).

**Pendiente de verificación**:
4. Liveness del pipeline: la última señal en la DB de producción es del 2026-11-30 14:13:45 UTC y al 2026-12-03 el corte no ha avanzado. Si el pipeline no emite, las proyecciones de la banda de MDE se desplazan y el freeze no acumula evidencia.

## Referencias
- Medición: `analisis_gap_direccional.py` v2.1.0 (read-only), `analisis_segmentos.py` v1.0.1 (read-only), `cobertura_auditoria.py`, `verificar_p1.py`
- Evidencia: `gap_3011.json` (P0), `segmentos_3011.json` (P1) — ambos commiteados en la rama `adr/segunda-opinion-freeze`
- Resolución de precio equivalente: `C4_SENIAL_VALIDATOR.py` `_get_price_at_time` (líneas 366-381)
- Umbral de ruido/clasificación de C4 (no es un costo): `C4_SENIAL_VALIDATOR.py` `BREAKEVEN_THRESHOLD_PCT = 0.05` (líneas 57, 398, 545-546)
- Dirección como función del score: `C3_MACRO_local.py` (`STRONG_BIAS_THRESHOLD = 2`)
- Régimen: `C3_5_REGIME_ENGINE.py` (`LOOKBACK_DAYS_CRYPTO = 30`, `LOOKBACK_DAYS_TRADFI = 60`)
- Estado del proyecto y freeze: `ESTADO.md`
- Tamaño de muestra y puerta de `ms_v2`: `decisiones/002-reconciliacion-n-muestra.md` (v2.0)
- ADR del diagnóstico LONG: `decisiones/001-filtro-regimen-long.md`
- Drawdown de referencia: `evaluar_nube.py` → `drawdown(pnls_ordenados)`
