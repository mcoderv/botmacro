# REPLICACION-CORTE-2026-12-08.md — Re-medición del estimando transversal sobre el corte 2026-12-08: qué cambió, por qué, y qué queda abierto

**Estado**: Evidencia de la segunda medición del freeze OOS. **No es un ADR** y no decide nada: documenta una re-medición sobre un corte distinto, sus límites y la pregunta que abre.
**Fecha**: 2026-12-08
**Relacionado**: `decisiones/003-gap-direccional-alpha-vs-beta.md` (v1.2), `SEGUNDA-OPINION-2026-12-03.md`, `analisis_gap_direccional.py` (P0 v2.1.0), `analisis_segmentos.py` (P1 v1.0.1), `analisis_dispersion_tilt.py` (P2 v1.2.0), `verificar_p1.py` (v2).

> **Alcance y honestidad de esta nota.** Todo lo que sigue es **medido** salvo donde se dice explícitamente "hipótesis" o "lectura". Las cifras del ADR 003 v1.1 son las del corte 2026-11-30 (613 ciclos) y **no se modifican**: esta nota las re-mide, no las reescribe. Donde el resultado no alcanza para una afirmación, se dice que no alcanza.

---

## 0. Resumen en cinco líneas

1. La re-medición sobre el corte 2026-12-08 (**715 ciclos con gap** en la corrida de referencia, la que lleva `--drift-max 60`; **732** sin ese filtro; +119 y +7,96 días) **no cambia el veredicto** del ADR 003: sigue siendo `INCONCLUSIVO_POR_MUESTRA`.
2. Cambian las **magnitudes**: el componente medido pasa de 0,0157 a **0,0954 %/señal** y el P&L invisible al estimando del 98,3 % al **22,4 %**.
3. El **91–93 %** de ese componente está en una **única ventana de ~8 días**, y el leave-one-window-out **reproduce el nivel** del corte anterior (no es el mismo conjunto de ciclos): +0,0313 %/ciclo, sin señal.
4. La censura por la derecha **no existe dentro de la ventana evaluada** (`n_censurados_borde = 0`) y el episodio **sobrevive** a todos los filtros: **no es un artefacto de resolución**. Matiz que incorpora la revisión externa del 2026-12-08 (§9): el dataset está **truncado** por la derecha —las señales de las últimas 24 h no son evaluables— y el **filtro de drift no es neutral**.
5. P2 (nuevo) responde la pregunta abierta: el componente medido **no existe cuando el mercado no está disperso** (gap +0,0043 %/ciclo en el tercil de baja dispersión, p = 0,9251) y aparece cuando la dispersión se dispara. **No hay skill transversal residual detectable** (p = 0,3317 en el corte nuevo; p = 0,5725 en el golden). Los gates pre-registrados de P2 dan `INCONCLUSIVO`, pero la dirección es inequívoca.

---

## 1. Por qué se re-mide

El corte del 2026-11-30 (el "golden") era la única medición del estimando transversal. Dos hechos lo convertían en una base frágil:

- **El dataset era viejo.** El bot siguió corriendo y el restore del 2026-12-08 traía **+7,96 días** de datos OOS nuevos (119 ciclos con gap más).
- **La.right-edge estaba censurada.** En el golden, las señales de las últimas 24 h no tenían precio a 24 h y quedaban fuera, y esa censura deformaba la última ventana de estabilidad.

Además, el ADR 003 dejó explícitamente abierta la pregunta que estos 8 días podían responder: si el componente transversal medido es **skill** (el bot identifica bien los activos) o un **factor mecánico** (un tilt cross-seccional constante que cosecha dispersión).

La re-medición tenía, por tanto, dos objetivos: **(a)** actualizar las magnitudes con el dataset completo y sin censura; **(b)** discriminar skill vs factor mecánico. Para (b) se escribió P2 (§6).

---

## 2. El corte y el estado de los datos

| Dato | Valor |
|---|---|
| Última señal registrada | `1796735342` = 2026-12-08 13:09:02 UTC |
| Último snapshot de precio | `1796735342` (el mismo) |
| Último snapshot de macro | `1796735319` |
| Filas totales en `senales_validadas` | 7.527 = **943 pre-T_0** + 6.584 post-T_0 |
| Ciclos registrados en toda la DB | 1.501 = **287 pre-T_0** + 1.214 post-T_0 |
| Ciclos post-T_0 **con gap** (ambos lados) | 732 (**715** tras el filtro de drift ≤ 60 min) |
| Ciclos post-T_0 de **un solo lado** | 482 — fuera del estimando **por definición**, no por censura |
| Modo de lectura | `mode=ro&immutable=1` (sin sidecars, sin WAL) |
| Base | `data/vault_v2_check.db`, restaurada de R2 (generación `9ffc9b6f0539f591`) |

**El "corte estancado" era un artefacto local**, no del bot: la copia `vault_v2_cloud.db` del PC era un snapshot del 30-11. El bot estaba vivo y replicando; el restore lo confirmó (última señal 11,9 min antes del restore).

---

## 3. Control decisivo: la censura por la derecha no existe (dentro de la ventana evaluada)

Este era el riesgo que podía invalidar todo: si las señales de la cola tuvieran el objetivo 24 h más allá del último snapshot, su retorno sería de **ventana corta** y podría inflar los gaps del final — que es justo donde estaba el efecto.

Corrida: `python analisis_gap_direccional.py --db data/vault_v2_check.db --drift-max 60`

| Control | Resultado | Lectura |
|---|---|---|
| `n_censurados_borde` | **0** | ninguna señal usada tiene el objetivo más allá del último snapshot |
| Fin de la ventana con gap | 2026-12-07 12:49 | exactamente 24 h antes de la última señal (13:09): las señales de las últimas 24 h **no son evaluables** → el dataset está **truncado** por la derecha, no censurado dentro de la ventana usada |
| Drift `\|ts_snapshot − (emisión+24h)\|` | p50 4,42 min · p85 9,07 · p95 17,45 · máx 404,47 | el lookup resuelve a la resolución de C4 |
| Señales con drift > 30 min | 188 (2,9 %) | |
| Señales con drift > 60 min | 107 (1,6 %) | las que el filtro de la corrida descarta |
| `\|pnl recalculado − pnl almacenado\|` | p50 3,55e-15 % · p85 7,99e-15 · p95 1,04e-14 % | reproduce C4 a precisión de máquina |
| Ídem, máximo | **6,12 %** | **un** caso atípico (1 de 6.477); ver §8.3 |

**El filtro de drift no es neutral (advertencia de la revisión externa del 2026-12-08).** El filtro `drift ≤ 60 min` descarta **107 señales** (1,6 %). La revisión reporta que ese conjunto excluido vale **+26,09 pp** en total, es decir **0,2438 %/señal = 2,01×** el promedio de las señales incluidas: el filtro no solo quita ruido de resolución, **quite señales con más movimiento**. Esa cifra **no procede de un comando propio de esta nota** y queda **pendiente de re-medición** (§9.4). Lo que sí es propio: el gap apenas se mueve (0,409661 → 0,409284 %/ciclo), así que la **magnitud** del estimando casi no depende del filtro; lo que puede depender del filtro es la **composición** de la muestra.

**El episodio sobrevive al filtro**: `mean(gap)` 0,409661 → **0,409284** %/ciclo; la ventana 11-30 → 12-08 queda **idéntica** (n = 102, gap = +2,6808 %); `p` Newey-West 0,2315 → **0,241662**; `p_emp` bootstrap 0,0618 → **0,067187**. La sensibilidad a drift ≤ 30 min da +0,421563 (p 0,232524).

**Conclusión de este control: el efecto no es un artefacto de resolución de precios.**

---

## 4. La descomposición del P&L se dio vuelta

Corrida con `--drift-max 60` (P0 v2.1.0):

| Concepto | Corte 30-11 | Corte 08-12 | Lectura |
|---|---|---|---|
| P&L bruto del bot | +680,73 pp | **+784,47 pp** | +103,7 pp |
| Exposición de mercado (`bot_con_retorno_basket`) | +595,48 pp | **−13,39 pp** (−2 %) | la beta de mercado se evaporó |
| **Alpha transversal (residuo)** | +85,25 pp | **+797,86 pp** | ×9,4 |
| → por señal | 0,0157 % | **0,123184 %** | |
| Alpha vía estimando (ponderado) | 0,015708 % | **0,0954 %/señal** | ×6,1 |
| Beta de posición `E[dir]·E[r]·N` | −85,96 pp | **−213,41 pp** | |
| Alpha por covarianza | +766,69 pp | +997,88 pp | |
| `E[dir]` (sesgo direccional) | +0,0311 | **+0,0610** | |
| `E[r]` (retorno medio del mercado) | −0,5087 % | **−0,5589 %** | **el mercado cayó MÁS** |
| Siempre LONG | −2.760,46 pp | **−3.499,35 pp** | |
| Siempre SHORT | +2.760,46 pp | **+3.499,35 pp** | |
| Bot / rango always-SHORT | 24,7 % | **22,4 %** | el bot **no mejoró relativamente** frente al benchmark trivial |
| Nula de permutación: media | +600,20 pp | **−21,86 pp** | |
| Nula: exposición del bot | +595,48 pp | **−13,39 pp** | la nula reproduce la exposición con 1,1 % de error |
| Nula: sd / z / p | 103,63 / 0,777 / 0,1841 | 137,57 / **5,861** / **0,0050** | |

**La nula de permutación está bien calibrada**: su media reproduce la exposición de mercado del bot en los dos cortes (0,8 % y 1,1 % de desviación). No está mal calibrada; lo que no captura es el **agrupamiento temporal** de los ciclos.

**Esto descarta la beta disfrazada de timing en su forma simple**: el P&L no vino de la dirección del mercado (la exposición es ~0 y el retorno medio de mercado empeoró). Pero introduce una **tercera respuesta** que el ADR 003 no contemplaba (§6).

Timing agregado (P0, corte 08-12): regresión `mkt_c = a + b·stance_c` → b = **−0,372453**, SE 0,389366, t −0,9566, **p 0,338787** (n = 715); Spearman(stance, mkt) = **−0,077881**; accuracy direccional **50,93 %** (6.468 señales). El sesgo agregado del bot **no** predice el mercado.

**El lado SHORT no tiene skill medible (revisión externa del 2026-12-08; cifras atribuidas, pendientes de re-verificación).** Con `E[r]` = −0,5403 % por señal (sin filtro de drift; con filtro es −0,5589 %) y una desviación típica de 2–3 %, un sesgo LONG neutro daría una tasa de acierto de **39,4–42,9 %** y un SHORT neutro de **57,1–60,6 %**. Lo observado es LONG **42,0 %** y SHORT **54,2 %**: el lado SHORT **rinde por debajo de un short aleatorio**. No es prueba de que el motor esté roto —no hay muestra de mercado al alza para el LONG—, pero **el corto no aporta skill medible** y **no hay motivo para cortar el lado LONG**.

---

## 5. El hallazgo estructural: el estimando vive en 8 días

Las cuatro ventanas de 14 días de P0 **tilan exactamente los 715 ciclos con gap de la corrida con `--drift-max 60`** (172 + 230 + 211 + 102 = 715; sin ese filtro son 732 = 189 + 230 + 211 + 102). Sus sumas cuadran al centésimo con el total de gaps: +292,63 pp = 715 × 0,409273 %/ciclo ≈ el gap medio 0,409284 %/ciclo.

> **Corrección (revisión externa del 2026-12-08):** esta tabla es de la corrida **con** filtro de drift. La primera versión de esta nota mezcló el `n` de la ventana 1 sin filtro (189) con el resto con filtro (172), yособil+total **732** donde correspondía **715**. Además, **+292,63 pp es la suma de los gaps de ciclo** (un ciclo pesa igual sin importar cuántas señales emitió), **no** el P&L bruto de señales (+784,47 pp, que pesa cada ciclo por su `w_c`). Los dos números no son intercambiables.

| Ventana | n | gap %/ciclo | Suma | % del total |
|---|---|---|---|---|
| 10-19 → 11-02 | 172 | −0,1325 | −22,79 pp | −7,6 % |
| 11-02 → 11-16 | 230 | −0,0316 | −7,27 pp | −2,4 % |
| 11-16 → 11-30 | 211 | +0,2334 | +49,25 pp | +16,4 % |
| **11-30 → 12-08** | **102** | **+2,6808** | **+273,44 pp** | **+93,4 %** |

Tres cierres aritméticos que se verifican al centésimo:

1. **Sin la ventana final** quedan 613 ciclos y +19,19 pp → **+0,0313 %/ciclo**. Esto **reproduce el nivel** del corte golden (+0,0648 %/ciclo, +39,70 pp) pero **no es el mismo conjunto de ciclos**: las ventanas 1 y 3 intercambian 17 ciclos (189 + 194 = 172 + 211 = 383) por el filtro de drift y por la corrección de la censura, así que la suma difiere (19,19 pp frente a 39,70 pp del golden, y 25,49 pp en el golden reproducido con `--corte`). La conclusión de fondo no cambia: **fuera de la ventana final no hay señal**.
2. **El cambio en la historia compartida es −13,27 pp**, y la ventana 11-16 lo explica exactamente: 211 × 0,2334 − 194 × 0,3223 = **−13,28 pp**. Es la **censura por la derecha** del golden, no información nueva.
3. **La cobertura del P&L se cura sola**: el P&L invisible al estimando pasa del **98,3 %** al **22,4 %** (629,31 pp visibles de 810,56), porque el episodio ocurrió en ciclos con ambos lados — los únicos donde el gap transversal está definido.

Sobre el tamaño de la evidencia: la ventana final son ~8 días a ~12,7 ciclos/día, con ventanas de 24 h que se solapan ~12 veces → el **número efectivo de observaciones independientes del episodio es de ~3–4 días, no 102 ciclos**. Por eso el bootstrap por bloques de 27 ciclos (≈1 día) da `p_emp` 0,0618–0,0672: es la lectura correcta de "acertó 3–4 días seguidos".

**El bot no cambió de comportamiento**: `|S|` medio 2,906 → 2,917, tamaño medio 5,69 → 5,72, cadencia, `mkt_medio` de los ciclos con dos lados −0,7078 → −0,7186 %. Lo que cambió fue el mercado.

### 5.1 Reparto por activo (Control B)

Valores de la corrida **sin** filtro de drift (`gap_1208.json`). La corrida con `--drift-max 60` que se usa en §6 descarta 107 señales con drift > 60 min y da cifras algo menores (SILVER 251,41; CL −373,10).

| Activo | α total 30-11 | α total 08-12 | Δ |
|---|---|---|---|
| xyz:SILVER | 69,56 | 260,79 | **+191,2** |
| XRP | −15,24 | 107,29 | +122,5 |
| xyz:GOLD | 72,68 | 157,65 | +85,0 |
| xyz:SP500 | 80,83 | 164,02 | +83,2 |
| BTC | 54,55 | 130,00 | +75,5 |
| SOL | −75,86 | −5,78 | +70,1 |
| ETH | 5,23 | 61,74 | +56,5 |
| xyz:EUR | 7,71 | 59,97 | +52,3 |
| xyz:CL | −446,10 | −399,00 | +47,1 |
| xyz:XYZ100 | 102,64 | 144,93 | +42,3 |
| AVAX | 14,04 | 21,66 | +7,6 |
| HYPE | 215,22 | 112,22 | **−103,0** |
| **Total** | **85,25** | **815,50** | **+730,25** |

El α **crece** en **11 de 12** activos (solo HYPE retrocede: 215,22 → 112,22 pp) y su **nivel** es positivo en **10 de 12** — los dos negativos son SOL (−5,78 pp, prácticamente nulo) y CL (−399,00 pp). **No hay un factor dominante ni un activo dominante**: el episodio no es un activo roto, es un movimiento transversal. CL sigue siendo el mayor arrastre individual.

La tabla de P0 con `r LONG` / `r SHORT` (corrida con drift ≤ 60 min; no existía en el golden) muestra el mecanismo: en 11 de 12 activos **r LONG > r SHORT**, es decir, el bot asignó LONG a las señales donde el activo **cayó menos** y SHORT a las donde cayó más. La única excepción es CL (r SHORT = +0,1761: el bot estaba short de un activo que subió), y es también el peor resultado.

**Pero esto no descarta la hipótesis rival**: un tilt permanente del tipo "long sintéticos / short cripto" produce α positivo en todos los activos cuando la dispersión es grande. Es la firma tanto del skill como del tilt, y por eso hace falta P2.

---

## 6. P2 — ¿skill transversal o factor mecánico?

### 6.1 Diseño y por qué así

La hipótesis mecánica dice: el bot tiene un **tilt cross-seccional constante** (asigna siempre los mismos activos al mismo lado) y el gap transversal es el producto de ese tilt por la **dispersión transversal del mercado** en el ciclo. Si es así:

- el gap debe ser **~0 cuando la dispersión es baja** y grande cuando la dispersión es alta;
- la **relación** gap–dispersión debe ser aproximadamente proporcional;
- el **residuo** tras remover ese efecto no debe rechazar.

La hipótesis de skill dice: hay un componente del gap **independiente** de la dispersión.

**Discriminador principal: el gap por tercil de dispersión transversal del ciclo** (`disp_c` = desviación estándar de los retornos de los activos dentro del ciclo). Es el estadístico que separa las dos historias y no es vacuo.

**Gates pre-registrados de P2 v1.1.0** (fijados antes de mirar los datos reales, sobre los tres mocks):

| Gate | Condición | Veredicto |
|---|---|---|
| `DISPERSION_CONCENTRADO` | p(tercil bajo) ≥ 0,05 ∧ p(tercil alto) < 0,05 ∧ R² proporcional ≥ 0,25 | el alpha es un viento de dispersión |
| `SKILL_TRANSVERSAL` | p(tercil bajo) < 0,05 | hay alpha incluso con dispersión baja |
| `INCONCLUSIVO` | resto | |

P2 importa P0 (misma resolución de precio canónica) y verifica **ciclo a ciclo** que sus gaps coinciden con los de P0: `max|dif gap| = 0,00e+00` en las tres corridas.

> **Corrección (revisión externa del 2026-12-08) — la columna "α %/señal" de P2 v1.1.0 no es el alpha por operación.** Se calculaba como `alpha_pp / n_señales_totales`: es la **contribución** de ese tercil al alpha global, por señal total. El alpha **por operación** del tercil es `alpha_pp / señales_del_tercil`, y es entre 20 y 40 veces mayor: reconstruido a partir de los mismos datos, **T1 ≈ 0,005 %/operación · T2 ≈ 0,081–0,090 %/operación · T3 ≈ 0,500–0,521 %/operación**. P2 v1.2.0 publica ya esa columna (`alpha_por_operacion_del_tercil`) con el denominador correcto, junto con la dispersión **ex-ante**; falta re-correrlo sobre los datos reales.

### 6.2 Corte 2026-12-08 (`--drift-max 60`, 715 ciclos)

| Tercil | n (ciclos) | n (señales) | disp. mediana | gap %/ciclo | p NW | p boot | α contrib. %/señal (global) | **α %/operación** | share del α |
|---|---|---|---|---|---|---|---|---|---|
| **1 (baja dispersión)** | 238 | 1.282 | 0,8222 | **+0,0043** | **0,9251** | 0,4678 | **+0,001135** | **+0,00574** | **0,9 %** |
| 2 (mediana) | 238 | 1.402 | 1,6838 | +0,1799 | 0,0613 | 0,0025 | +0,017006 | **+0,07856** | 13,8 % |
| **3 (alta dispersión)** | 239 | 1.404 | 3,3801 | **+1,0410** | 0,1375 | 0,0660 | **+0,105043** | **+0,48459** | **85,3 %** |

> **Nota de escala — CORREGIDA Y CONFIRMADA POR MEDICIÓN (2026-12-08).** La columna de α de P2 v1.1.0 **no es α por operación**: era la **contribución del tercil al alpha global, por señal total** (`alpha_pp / n_señales_totales`). El α **por operación** del tercil es `alpha_pp / señales_del_tercil`, entre 20 y 40 veces mayor. La corrida de **P2 v1.2.0 del 2026-12-08** mide esa columna directamente (`alpha_por_operacion_del_tercil`): **T1 +0,00574 · T2 +0,07856 · T3 +0,48459 %/operación**. La reconstrucción que propuso la revisión externa (0,005 / 0,081–0,090 / 0,500–0,521) acertaba el diagnóstico y las cifras dentro de ~2–4 % (T1 dentro de ~12 %): **queda confirmada, y deja de ser una cifra atribuida**.

Modelos: proporcional (sin intercepto) κ = **+0,338933**, SE 0,233658, t 1,4506, **p 0,146904**, **R² 0,0565**; bootstrap IC95 [−0,0944, +0,7253], `p_emp` **0,0605**. Con intercepto: a = −0,874366, b = +0,608996, p 0,311459, R² 0,0809. Sensibilidad de lag (13/26/52/95): p 0,1207 / 0,1469 / 0,1446 / 0,1445.

Residuo (modelo proporcional): media **−0,305124** %/ciclo, SE 0,314366, t −0,9706, **p 0,331746**, IC95 [−0,7783, +0,3623], `p_emp` 0,7756.

Dispersión: media 2,1078 % (sd 1,5443, **CV 0,733**, p90/p10 7,11). En la ventana final de 14 días: mediana **2,2776** vs histórica 1,6846 (**ratio 1,35**), media 2,8191 vs 1,7979 previo, **p90 5,4348 vs 4,1472 (+31 %)**; gap medio 1,3652 vs **−0,0072** previo; la ventana final aporta el **107,1 %** del α (el resto del sample aporta −7,1 %).

Nulas sobre el gap: p permutación intra-ciclo **0,0000**, por activo **0,0000**.

Tilt: **pearson split-half 0,7188** (spearman 0,7343) → la postura cross-seccional **es estable** entre la primera y la segunda mitad del sample.

### 6.3 Corte 2026-11-30 reproducido (`--corte 1796048025 --drift-max 60`, 604 ciclos, sin censura)

Este corte es la **comparación limpia**: mismos scripts, mismo filtro, misma base de precios, solo cambia el corte de emisión — y **sin censura por la derecha** (`n_censurados_borde` = 0), cosa que el golden original no tenía.

| Tercil | n (ciclos) | disp. mediana | gap %/ciclo | p NW | p boot | α contrib. %/señal (global) | α %/operación | share del α |
|---|---|---|---|---|---|---|---|---|
| 1 | 201 | 0,7644 | −0,0039 | 0,9277 | 0,6082 | +0,001191 | n/d | 11,3 % |
| 2 | 201 | 1,5517 | +0,1235 | 0,2605 | 0,1704 | +0,010147 | n/d | 96,3 % |
| **3 (alta dispersión)** | 202 | 2,8399 | **+0,0071** | **0,9855** | 0,2349 | −0,000798 | n/d | **−7,6 %** |

> `n/d` = el factor de conversión del golden no está reconstruido. El α **por operación** del golden es estructuralmente **menor** que el del corte nuevo (alpha total 85,25 pp sobre 613 ciclos, frente a 815,50 pp sobre 732).

Proporcional: κ = **−0,036255**, p 0,782471, **R² 0,0007**; `p_emp` 0,5857. Residuo: media +0,107048, **p 0,572530**, IC95 [−0,2324, +0,5213]. Dispersión: media 1,7891 % (CV 0,631); ventana final: mediana 1,5876 vs 1,5534 (**ratio 1,02**, p90 3,2591 vs 3,3861 — **la dispersión no se movió**). Nulas: p perm intra **0,6900**, por activo **0,8100** (no rechazan). Tilt: pearson split-half **0,4130**.

### 6.4 La comparación, que es el resultado

| | Corte 30-11 | Corte 08-12 |
|---|---|---|
| gap medio | +0,0422 %/ciclo | +0,4093 %/ciclo |
| Dispersión media | 1,7891 % | 2,1078 % (+17,8 %) |
| **Dispersión en la ventana final (ratio a su historia)** | **1,02 (no se movió)** | **1,35 (se disparó)**, p90 +31 % |
| **Gap en el tercil de baja dispersión** | −0,0039 (p 0,9277) | **+0,0043 (p 0,9251)** |
| **Gap en el tercil de alta dispersión** | **+0,0071 (p 0,9855)** | **+1,0410 (p 0,1375)** |
| Share del α en el tercil alto | **−7,6 %** | **+85,3 %** |
| R² del modelo proporcional | 0,0007 | 0,0565 |
| Pendiente κ | −0,036 (p 0,78) | +0,339 (p 0,147, boot 0,0605) |
| **Residuo (¿queda skill?)** | p 0,5725 | **p 0,3317** |
| Nula de permutación sobre el gap | 0,6900 / 0,8100 | **0,0000 / 0,0000** |
| Tilt: pearson split-half | 0,4130 | **0,7188** |

**Lo que esto dice:**

1. **En el golden, la dispersión alta no producía gap.** El tercil de mayor dispersión del golden tenía gap +0,0071 %/ciclo (p 0,9855) y aportaba **−7,6 %** del α. La relación gap–dispersión era **inexistente** (R² 0,0007, κ = −0,036, p 0,78).
2. **En el corte nuevo, la dispersión se disparó en la ventana final (×1,35) y el gap la siguió.** Todo el α está en el tercil de alta dispersión (85,3 %) y el tercil de baja dispersión aporta **0,9 %**.
3. **No hay alpha a dispersión baja en ninguno de los dos cortes** (p 0,9251 y 0,9277). Ese es el dato central.
4. **No hay skill transversal residual** en ninguno de los dos cortes (p 0,3317 y 0,5725).
5. **El tilt es estable** (split-half 0,7188): la premisa de la hipótesis mecánica —postura cross-seccional constante— **se sostiene**.

**Los gates pre-registrados de P2 dan `INCONCLUSIVO`** en ambos cortes (p_low 0,9251 ✓ ≥ 0,05; p_high 0,1375 ✗ < 0,05; R² 0,0565 ✗ ≥ 0,25). No se puede afirmar "es un factor mecánico" con la significancia que el gate exigía. **Lo que sí es sólido es la dirección**: el componente medido es *condicional a un régimen de dispersión que no existía antes de la ventana final*.

### 6.5 El número que importa: ¿cuánto alpha esperar en régimen normal?

El contrafactual "si el mercado volviera a su dispersión mediana" se puede estimar de tres formas, y **no coinciden**:

| Estimación | Escala | Corte 08-12 | Lectura |
|---|---|---|---|
| Modelo proporcional, a dispersión mediana | %/ciclo | +0,5707 | — |
| Modelo proporcional, a dispersión mediana | %/señal (escala P0) | **+0,133103** | 2,7× el break-even de 0,05 %/señal **en esa escala** |
| Modelo con intercepto, a dispersión mediana | %/señal (escala P0) | +0,035326 | por debajo del break-even, en esa escala |
| **Empírico, tercil 2 (dispersión mediana)** | %/ciclo | **+0,1799** | — |
| **Empírico, tercil 2** | contrib. %/señal (global) | **+0,017006** | **contribución del tercil al alpha global: NO comparable con las filas de arriba** |
| **Empírico, tercil 2** | **% por operación** | **≈ +0,08** | **1,6× el break-even · 0,9× el costo taker** |

**Regla de escala (la que faltaba).** Los tres estimadores se publicaban en escalas distintas y esta nota los comparaba entre sí. Hay tres escalas y **solo se comparan números de la misma**: **%/ciclo** (el estimando), **% por señal total** (contribución al alpha global) y **% por operación** (por señal *del* tercil).

1. **Modelo vs empírico, like-for-like en %/ciclo**: 0,5707 vs 0,1799 → la sobreestimación es **3,17×**. Las versiones previas de esta nota decían 7,8×, que era una comparación **no like-for-like** (mezclaba 0,133103 %/señal con 0,017006 %/señal).
2. **La relación gap–dispersión es convexa**, no lineal: `gap/disp` por tercil = 0,0052 → 0,1068 → 0,3080. Un ajuste lineal forzado a través del origen queda dominado por los ciclos de alta dispersión; por eso el contrafactual del modelo **no es el valor defendible**.
3. **El valor defendible es el empírico**: a dispersión mediana, el alpha **por operación** del tercil 2 es **+0,07856 %** (tercil 3: **+0,48459 %**), medido directamente por P2 v1.2.0 el 2026-12-08. El break-even es **0,05 %/operación** y el costo taker **0,09 %/operación**: el componente medido a dispersión mediana **no está 3–44 veces por debajo del break-even** — está **1,57× por encima del break-even y 0,87× por debajo del costo taker**. La frase entre 3 y 44 veces por debajo del break-even que aparece en versiones previas **queda retirada**: mezclaba dos denominadores.

4. **Con la dispersión ex-ante (la operable) el cuadro cambia**: el tercil mediano da **+0,18333 %/operación** — **por encima del costo taker** — y el tercil bajo da **−0,05369 %/operación**, es decir, en dispersión previsible baja el bot **pierde** frente al benchmark. Es la primera regla del proyecto que sería filtrable en vivo. §6.7.

**Los umbrales del estimando, en %/ciclo.** Con el factor medido por P0 (`factor_senal` = Σw_c/n_used = **0,2331**, el mismo con el que P0 derivó `umbral_gap_ciclo`): break-even **0,05/0,2331 = 0,2145 %/ciclo**, taker **0,09/0,2331 = 0,3861 %/ciclo**, maker **0,04/0,2331 = 0,1716 %/ciclo**. El gap medio de la muestra (**0,4093 %/ciclo**) supera el break-even y también el umbral taker, pero ese gap **vive en el episodio de 8 días**: fuera de él (leave-one-window-out, **+0,0313 %/ciclo**) no llega ni al break-even. Una segunda revisión externa propuso un umbral de **0,314 %/ciclo** usando el factor *realizado* 0,301; ese factor no es el canónico y el umbral resultante es **más fácil de alcanzar** para el bot (§9.2).

### 6.6 Postura por activo: qué tilt es

| Activo | Postura (media de dir) | α total 08-12 | | Activo | Postura | α total |
|---|---|---|---|---|---|---|
| xyz:EUR | **+0,4978** | +43,24 | | BTC | −0,1478 | +140,49 |
| xyz:XYZ100 | +0,2283 | +162,82 | | XRP | −0,1263 | +140,46 |
| xyz:CL | +0,2278 | **−373,10** | | AVAX | −0,0986 | +83,67 |
| xyz:SP500 | +0,1391 | +130,08 | | HYPE | −0,0899 | +166,77 |
| xyz:GOLD | +0,1382 | +137,80 | | ETH | −0,0547 | +97,67 |
| xyz:SILVER | +0,1192 | +250,87 | | SOL | −0,0480 | −16,64 |

El bot tiene un **tilt de clase de activo estable**: netamente LONG sobre el grupo sintético/macro (EUR, índices, metales) y netamente SHORT sobre el grupo cripto. La correlación entre postura y α por activo es **−0,2635** (spearman −0,2727): los activos en los que el bot se inclina más a LONG son precisamente los de peor α, arrastrados por CL. El tilt no es "long los ganadores relativos" sino **una apuesta de clase de activo**, y su resultado depende de que ese spread se abra.

### 6.7 El resultado operable: dispersión EX-ANTE (corrida del 2026-12-08)

Es la primera medición del proyecto que **se puede filtrar en vivo**: la dispersión ex-ante se calcula con los retornos de las **24 h previas al inicio del ciclo**, sin mirar el resultado del ciclo. P2 v1.2.0 la publica y mueve los gates pre-registrados a esa versión.

Corrida: `python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60` → 6.477 señales, 715 ciclos con gap, 0 censurados, consistencia con P0 `max|dif gap| = 0,00e+00`.

| Tercil (ex-ante) | n ciclos | n señales | disp. mediana | gap %/ciclo | p NW | p boot | **α %/operación** | α contrib. | share del α |
|---|---|---|---|---|---|---|---|---|---|
| **1 (baja)** | 228 | 1.294 | 0,8439 | **−0,1627** | 0,3000 | 0,8986 | **−0,05369** | −0,010725 | **−8,7 %** |
| 2 (mediana) | 228 | 1.329 | 1,7364 | +0,4638 | 0,1245 | 0,0890 | **+0,18333** | 0,037617 | 30,5 % |
| **3 (alta)** | 228 | 1.403 | 3,3002 | **+0,8559** | **0,0569** | **0,0010** | **+0,42397** | 0,091838 | **74,6 %** |

Dispersión ex-ante: media 2,1144 %, mediana 1,7364 %, sd 1,5425; **684 ciclos con dato** de 715 (31 sin las 24 h previas necesarias). Contingencia ex-ante → ex-post: diagonal **40,2 %** (base 33,3 %); ex-ante alto → ex-post alto **102 de 228 (44,7 %)**.

**Tres lecturas, y la tercera es la que manda:**

1. **El contraste por terciles es más fuerte ex-ante que ex-post.** Con la dispersión *predecible*, el tercil bajo pasa de gap ≈ 0 (+0,0043) a gap **negativo** (−0,1627) y el alto baja de +1,0410 a **+0,8559 %/ciclo**, pero con **bootstrap p 0,0010** (ex-post: 0,0660) y p NW **0,0569** (ex-post: 0,1375). Los dos tests de dependencia discrepan: el bloque bootstrap dice "significativo", Newey-West dice "al borde".
2. **La proporcionalidad NO se sostiene en la versión operable.** El modelo proporcional ex-ante da b = +0,104581, p **0,564841**, **R² −0,0067** (negativo: el modelo sin intercepto es peor que la media). La relación dispersión → gap es **monótona pero no proporcional**: tiene un umbral/intercepto. Eso **debilita la hipótesis mecánica tal como estaba formulada** (gap = κ × dispersión) y obliga a reescribirla como "el alpha aparece por encima de un umbral de dispersión".
3. **El veredicto pre-registrado sigue siendo `INCONCLUSIVO_EXANTE`** (p_low 0,3000 ✓, p_high 0,0569 ✗ < 0,05, R² ex-ante −0,0067 ✗ ≥ 0,25). Falla por margen, no por nada. Y la línea que P2 v1.2.0 imprimía antes (R2 proporcional = 0,0565 junto al veredicto EX-ANTE) era engañosa: el gate usa el R² **ex-ante** (−0,0067); corregido en v1.2.1 (solo impresión, el veredicto no cambia).

**La advertencia decisiva: esto puede ser el mismo episodio.** La ventana final de 14 días aporta el **107,1 %** del α y la dispersión se disparó ×1,35 justo ahí; el tercil 3 ex-ante tiene 228 ciclos y una parte muy probablemente mayoritaria de ese α viene de la ventana final. Si es así, el resultado no es una regla nueva: es **el episodio de 8 días re-expresado en una variable filtrable**, y no habría nada que vender. **El test decisivo es correr los terciles ex-ante sobre el corte golden** (`--corte 1796048025`), que excluye la ventana final por completo. → **Resuelto en §6.8**: el contraste **no** se aplana en el golden; lo que queda abierto es si lo que se ve es **dispersión o recencia**.

**Lo que quedaría establecido si el gate se confirmara fuera del episodio:** una regla operable del tipo *operar solo cuando la dispersión de las 24 h previas esté en el tercil alto* (α **+0,42397 %/operación**, 4,7× el costo taker) y *no operar en el tercil bajo* (α **−0,05369 %/operación**: el bot pierde frente al benchmark). Eso sería una regla operable de producto (N3), no una auditoría. Con n = 1 episodio no es vendible: es exactamente el tipo de afirmación que el freeze sirve para filtrar.

### 6.8 El contraste EX-ANTE en el corte golden: el resultado NO se aplana

Corrida: `python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60 --corte 1796048025` → 5.496 señales (981 posteriores descartadas), 604 ciclos con gap, 0 censurados, consistencia con P0 `max|dif gap| = 0,00e+00`.

| Tercil (ex-ante) | n ciclos | n señales | disp. mediana | gap %/ciclo | p NW | p boot | **α %/operación** |
|---|---|---|---|---|---|---|---|
| **1 (baja)** | 192 | 1.091 | 0,7681 | **−0,2787** | **0,0824** | 0,9520 | **−0,09584** |
| 2 (mediana) | 192 | 1.122 | 1,5575 | −0,1102 | 0,5020 | 0,8161 | **−0,05151** |
| **3 (alta)** | 193 | 1.174 | 2,9595 | **+0,3954** | **0,0108** | **0,0010** | **+0,16732** |

Referencia, misma corrida en **ex-post**: T1 −0,0039 (p 0,9277; α/op +0,00618) · T2 +0,1235 (p 0,2605; +0,04549) · T3 **+0,0071** (p 0,9855; **−0,00380**) → **plano**.

Modelo proporcional ex-ante (golden): b +0,066014, p 0,468170, **R² 0,0035**. Dispersión ex-ante: media 1,7890 %, mediana 1,5584 %, sd 1,0561; **577 ciclos con dato** de 604. Contingencia ex-ante → ex-post: diagonal 35,7 % (base 33,3 %); ex-ante alto → ex-post alto 65 de 193 (33,7 %, o sea **azar**).

**Gates ex-ante (golden)**: p_low **0,0824 ✓** · p_high **0,0108 ✓** (< 0,05) · R² ex-ante **0,0035 ✗** → `INCONCLUSIVO_EXANTE`. **El gate falla únicamente por el criterio de R².**

**Cinco lecturas:**

1. **El contraste ex-ante no se aplana fuera de la ventana final del episodio: es más nítido.** En el golden la versión ex-post es **plana** (T3 +0,0071, p 0,9855) y la ex-ante es monótona con el tercil alto **significativo** (p NW 0,0108; bootstrap 0,0010) y el bajo claramente negativo (−0,2787). La señal la captura la dispersión **predecible**, no la del propio ciclo.

2. **La dispersión ex-post diluye la señal por construcción.** La ex-post se calcula sobre los retornos de 24 h **del propio ciclo**, que son justo la variable que el estimando intenta explicar: el clasificador está contaminado por el resultado (atenuación). La ex-ante no. Por eso los gates pre-registrados —diseñados sobre la versión ex-post— nunca dispararon, y por eso la versión ex-post del golden era plana. No es un hallazgo sobre el bot: es un defecto de diseño del test, evitado en v1.2.0 al pasar los gates a ex-ante.

3. **El gate pre-registrado es insatisfacible con la forma observada.** G1 exige R² ≥ 0,25 del modelo **proporcional**, pero la relación medida es monótona **con intercepto** (R² ex-ante 0,0035 en el golden, −0,0067 en el corte nuevo). Un gate que exige proporcionalidad no puede activarse con una relación monótona-no-proporcional. En el golden, p_low y p_high se cumplen y **lo único que impide el disparo es ese criterio**. **Esto no se corrige retroactivamente**: el gate queda como está (veredicto `INCONCLUSIVO_EXANTE`) y la hipótesis alternativa se registra como **test post-hoc nuevo**, que hay que pre-registrar antes de mirarlo y validar en datos no vistos (candidato a ADR 004).

4. **El golden tiene su propia ventana positiva**, así que el confuso no desaparece: su ventana final de 14 d (n = 207) tiene gap medio +0,2989 frente a −0,0916 previo y aporta el **290,1 %** del α del corte — que es pequeño (57,92 pp totales). El patrón α positivo en la ventana reciente aparece en **ambos** cortes. Y con un α total tan pequeño la columna share del α del golden es inestable (denominador casi nulo): hay que leer la columna **α %/operación** (−0,09584 / −0,05151 / **+0,16732**).

5. **El confuso alternativo sigue abierto: dispersión o recencia.** Si el tercil 3 ex-ante es simplemente los ciclos más recientes (la dispersión es autocorrelacionada y los regímenes altos se acumulan al final), el contraste no es una regla sino una forma de mirar el final de la muestra. **El test decisivo no requiere código nuevo**: correr P2 con un **corte intermedio**, donde la ventana final de esa muestra sea una de gap **negativo**. Con los cortes ya medidos: ventana 02→16-11 = −0,0316 %/ciclo → corte **1794744000** (2026-11-15 12:00 UTC) o **1793880000** (2026-11-05 12:00 UTC, ventana 22-10→05-11 = −0,1325). Si el tercil 3 ex-ante sigue siendo positivo, la **dispersión** explica y no la recencia; si sale plano o negativo, el contraste es un artefacto de final de la muestra. → **Resuelto en §6.9**: el corte intermedio 2026-11-15 (391 ciclos) replica el contraste **con más fuerza** (T3 +0,4881, p NW 0,0075) dentro de una muestra con α total **negativo** (−90,75 pp), y el tercil medio es significativamente **negativo**: el signo cambia dentro de la muestra y lo ordena la dispersión, no el tiempo.

**Qué queda, en una línea por corte:** en los dos cortes, operar solo en el tercil alto de dispersión ex-ante daría α por operación de **+0,42397 %** (corte nuevo) y **+0,16732 %** (golden) — ambos por encima del costo taker (0,09 %) — y el tercil bajo sería **negativo** en los dos (−0,05369 % y −0,09584 %): no operar con dispersión previsible baja. Pero con la recencia sin descartar, esto es **una hipótesis operativa de una línea**, no un edge.

### 6.9 Corte intermedio: el contraste se replica y no es recencia

Corrida: `python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60 --corte 1794744000` → 3.151 señales (3.326 posteriores descartadas), **391 ciclos con gap**, 0 censurados, consistencia con P0 `max|dif gap| = 0,00e+00`.

| Tercil (ex-ante) | n ciclos | n señales | disp. mediana | gap %/ciclo | p NW | p boot | α %/operación |
|---|---|---|---|---|---|---|---|
| **1 (baja)** | 123 | 696 | 0,6767 | **−0,3580** | **0,0647** | 0,9510 | **−0,12049** |
| 2 (mediana) | 123 | 727 | 1,5016 | **−0,4903** | **0,0035** | 0,9970 | **−0,18413** |
| **3 (alta)** | 125 | 720 | 2,8521 | **+0,4881** | **0,0075** | **0,0005** | **+0,14775** |

El corte completo **pierde dinero**: gap medio −0,0581 %/ciclo, α observado **−90,75 pp**. Su ventana final de 14 d aporta el **−2,0 %** del α y su tramo previo tiene gap −0,2357.

**Los tres cortes, en una tabla (todo ex-ante):**

| Corte | n ciclos | T1 gap (p NW) | T2 gap (p NW) | T3 gap (p NW) | T3 α %/op | α total | p_low | p_high | R² ex-ante |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-15 | 391 | −0,3580 (0,0647) | −0,4903 (**0,0035**) | **+0,4881 (0,0075)** | +0,14775 | **−90,75 pp** | ✓ | ✓ | ✗ |
| 2026-11-30 | 604 | −0,2787 (0,0824) | −0,1102 (0,5020) | **+0,3954 (0,0108)** | +0,16732 | +57,92 pp | ✓ | ✓ | ✗ |
| 2026-12-08 | 715 | −0,1627 (0,3000) | +0,4638 (0,1245) | **+0,8559 (0,0569)** | +0,42397 | +797,86 pp | ✓ | ✗ | ✗ |

**Cinco lecturas:**

1. **El contraste se replica por tercera vez, y ahora dentro de una muestra con α total NEGATIVO.** El tercil alto ex-ante da **+0,4881 %/ciclo (p NW 0,0075; bootstrap 0,0005)** y α por operación **+0,14775 %**, mientras el total del corte es −90,75 pp. La regla de dispersión **aísla una parte positiva dentro de una muestra que en conjunto pierde**.
2. **La explicación "recencia" no alcanza.** Si el tercil alto fuera solo "los ciclos más recientes", el signo del α sería el mismo en los tres terciles de un mismo corte. Aquí el tercil **medio es significativamente negativo** (−0,4903, p 0,0035) mientras el alto es significativamente positivo (+0,4881, p 0,0075): hay un **cambio de signo dentro de la muestra, ordenado por dispersión, no por tiempo**. (En este corte la monotonicidad es exacta en el lado positivo y **no** dentro de la mitad negativa: T1 −0,3580 > T2 −0,4903.)
3. **El gate pre-registrado vuelve a fallar solo por el R².** p_low 0,0647 ✓, p_high 0,0075 ✓, R² ex-ante −0,0007 ✗. **En dos de los tres cortes medidos (intermedio y golden) los dos criterios p del gate se cumplen**, y lo único que bloquea el disparo es el criterio de R², que exige una proporcionalidad que la forma observada (monótona con intercepto) contradice.
4. **Los tres cortes son prefijos anidados de la MISMA serie** (391 ⊂ 604 ⊂ 715): no es replicación independiente, es la misma historia medida tres veces, con **tres ventanas positivas distintas** (la del corte intermedio, la del 16→30-11 y la del 30-11→08-12). La lectura honesta que queda no es "la dispersión genera alpha" sino **"el alpha aparece en ráfagas de alta dispersión"**: la dispersión es un **marcador de la ráfaga**, no un motor del alpha.
5. **Consecuencia operativa, y es la que tiene valor hoy:** el bot **pierde frente a su propio benchmark en los regímenes calmados** (−0,12049 % y −0,18413 % por operación en los dos terciles bajos del corte intermedio; −0,05369 % en el corte nuevo). Eso **no necesita ninguna hipótesis de alpha futuro para ser útil**: es un resultado de auditoría accionable, y es exactamente el producto N1.

**Qué queda por decidir con esto:** el gate "dispersión ex-ante alta" ya tiene tres cortes a favor y ninguno en contra, pero su valor **out-of-sample es desconocido** — la serie es una sola y las tres ventanas positivas son eventos distintos de la misma historia. La forma rigurosa de cerrarlo es **pre-registrar la regla ahora** (ADR 004: umbrales fijados con la muestra hasta 2026-12-08, evaluación sobre los datos que sigan entrando en el freeze, criterio de éxito y kill-switch escritos de antemano) y dejar que sea el freeze el que la juzgue. Es la primera vez que el freeze tiene una regla pre-registrada que la propia evidencia sugiere.

---

## 7. Lo que queda establecido y lo que no

### 7.1 Establecido (medido)

1. El veredicto del ADR 003 **no cambia**: `INCONCLUSIVO_POR_MUESTRA`. El MDE al 80 % es 0,9793 %/ciclo = 0,2283 %/señal, muy por encima del break-even; hacen falta 14.907 ciclos (×20,8) → **2029-08-02**, o 7.296 ciclos (2028-03-01) para descartar el break-even por intervalo de confianza. **Caveat de la revisión externa del 2026-12-08:** esas fechas son una **extrapolación lineal bajo régimen constante**; si el régimen cambia (volatilidad, dispersión, mix de señales), la cuenta de ciclos **no es válida** y la fecha real de resolución es otra. La fecha hay que leerla como n si nada cambia.
2. El componente medido **no es beta de mercado** (exposición −13,39 pp) ni **timing direccional agregado** (b = −0,372, p 0,3388; accuracy 50,93 %).
3. El componente medido **es condicional a la dispersión transversal del mercado**: a dispersión baja el gap es +0,0043 %/ciclo (p 0,9251); a dispersión alta es +1,0410 %/ciclo; y el golden no tenía gap alguno en su tercil de alta dispersión.
4. El episodio de 8 días **es real en los datos** (no es censura, drift ni resolución) y **no es un edge estable**: fuera de él, +0,0313 %/ciclo.
5. En régimen de dispersión mediana el componente medido **no está lejos del break-even**: **+0,07856 % por operación** (medido por P2 v1.2.0 el 2026-12-08) frente a un break-even de 0,05 %/operación y un costo taker de 0,09 %/operación — **1,57× el break-even y 0,87× el costo taker**. La afirmación anterior de esta nota (3 a 44 veces por debajo) **queda retirada**: mezclaba dos denominadores.
6. La postura cross-seccional del bot es **estable** (split-half 0,7188): hay un tilt de clase de activo constante.
7. **El componente es condicional a la dispersión, y también a la dispersión *predecible***: con la dispersión **ex-ante** el tercil bajo da **−0,1627 %/ciclo** y α **−0,05369 %/operación**, el mediano **+0,4638 %/ciclo** (+0,18333 %/operación) y el alto **+0,8559 %/ciclo** (p NW 0,0569; bootstrap 0,0010) con **+0,42397 %/operación**. La dispersión ex-ante **no** predice el gap de forma **proporcional** (R² **−0,0067**, p 0,5648): la relación es monótona pero no proporcional, con intercepto. §6.7.

### 7.2 No establecido (y no establecerable con esta muestra)

1. **Que el componente medido sea puramente mecánico.** El gate `DISPERSION_CONCENTRADO` no dispara: el tercil de alta dispersión no alcanza p < 0,05 con Newey-West (0,1375; bootstrap 0,0660) y el R² del modelo proporcional es 0,0565.
2. **Que no haya skill transversal.** El residuo no rechaza, pero "no rechazo" no es "no hay": su IC95 es [−0,7783, +0,3623] %/ciclo, compatible con un efecto no trivial.
3. **Que el componente sea reproducible.** Sigue siendo 93 % un solo episodio de 8 días.
4. **Que el ritmo de señales post-30-11 sea el mismo.** El ADR 003 v1.1 lo declara como hipótesis; esta nota **no lo testeó** (P1 mide |S| por estrato, no por régimen temporal). El cambio de magnitud podría deberse en parte a un cambio del mix de señales, no solo al régimen de mercado. **Este es el hueco más grande de esta nota** (es el test 3 de §11.2).
5. **Si el contraste ex-ante mide dispersión o solo recencia.** **Resuelto en §6.9**: el corte intermedio (391 ciclos, α total −90,75 pp) replica el contraste con más fuerza (T3 +0,4881, p NW 0,0075) y **cambia el signo dentro de la muestra** (T2 −0,4903, p 0,0035; T3 +0,4881, p 0,0075): lo ordena la dispersión, no el tiempo. **Lo que queda abierto es el valor out-of-sample**: los tres cortes son prefijos anidados de la misma serie con tres ventanas positivas distintas, así que la lectura consistente es "el alpha aparece en **ráfagas de alta dispersión**" (marcador, no motor), y eso solo lo cierra un test pre-registrado evaluado sobre datos posteriores (§6.9).

### 7.3 La reformulación que abre la evidencia

La pregunta del ADR 003 era binaria: *¿el `macro_score` tiene poder predictivo direccional, o el P&L es beta de mercado?* La evidencia del corte 08-12 sugiere que **esa pregunta era demasiado binaria**. Hay una tercera respuesta, que la nota deja enunciada pero **no demuestra**:

> El estimando transversal mide la **cosecha de un tilt de clase de activo constante por la dispersión transversal del mercado**, no el poder predictivo de un score. Eso explicaría por qué no hay nada cuando la dispersión es baja, por qué aparece de golpe cuando se dispara, por qué no hay residuo de skill y por qué la postura es estable.

Que sea la explicación correcta o una coincidencia de esta ventana de 8 días **no se puede decidir con los datos actuales**, y esa es exactamente la pregunta que el freeze sigue midiendo.

---

## 8. Autocrítica y correcciones

### 8.1 Un defecto de diseño mío, detectado antes de mirar los datos reales

La primera versión de P2 (v1.0.0) usaba, como test central, la media del residuo de una regresión `gap ~ disp` **con intercepto**. Ese test es **vacuo**: el residuo de una OLS con intercepto suma cero por construcción, así que su media da `p = 1,000000` siempre —incluso con el alpha plantado en los mocks. Lo detecté al validar contra los mocks, **antes de correr P2 sobre datos reales**, y lo corregí en v1.1.0: el modelo proporcional **sin intercepto** tiene un residuo cuyo centro no está fijado, y los gates se movieron a los terciles de dispersión. Queda registrado porque es la clase de error que más fácilmente se cuela en un informe: un p de 1,000000 que "confirma" la nula.

### 8.2 Un fallo mío en un comando de extracción

El comando que extraía régimen y estratos del corte nuevo terminó en `TypeError: type NoneType doesn't define __round__`: el estrato `|S| <= 1` **no existe** (el score vive en {2,3,4,5}), y su `gap` es `None`. **No fue un fallo de los scripts**, sino del comando. Todo lo demás de esa salida es íntegro y se usó. Versión corregida, sin `round`:

```
python -c "import json;s=json.load(open('segmentos_1208.json'));print([(e['etiqueta'],e['n_ciclos'],e['gap'],e['p_iid']) for e in s['A_estratos_magnitud']['estratos']])"
```

### 8.3 Un caso atípico sin explicar

`\|pnl recalculado − pnl almacenado\|` tiene un máximo de **6,12 %** frente a un p95 de 1,04e-14 %. Es **una** señal de 6.477 y no puede mover el estimando, pero **no está investigada**: la hipótesis más probable es que sea la señal con drift de 404,5 min (un activo con snapshots escasos, donde el snapshot más cercano no es el que usó C4). Se declara en vez de dejarlo pasar.

### 8.4 La descomposición por régimen no discrimina (y hay que decirlo)

El corte nuevo queda **RANGE 1.212 ciclos (99,84 %) + UNKNOWN 2 ciclos**, con el α repartido 812,66 pp / 2,84 pp. Sobre el golden era RANGE 1.014 / UNKNOWN 2. **La partición no tiene varianza**: el bot está en RANGE casi todo el tiempo, así que "el α es todo RANGE" **no es un hallazgo** — es una consecuencia de que RANGE es el estado por defecto. Queda registrado para que nadie lo lea como evidencia de un edge condicional a régimen.

### 8.5 Otros límites de esta nota

- El modelo proporcional **está mal especificado** (relación convexa) y sus dos contrafactuales no coinciden con el valor empírico; se priorizó el empírico (§6.5).
- La corrida de P2 sobre el golden usa el **filtro `--drift-max 60`** y **reproduce el golden con 604 ciclos**, no los 613 de la corrida original: son 9 ciclos menos por el filtro de drift y la resolución sin censura. La comparación entre cortes es consistente (mismo filtro en los dos), pero **no** con la corrida golden publicada.
- `verificar_p1.py` **no puede validar el corte nuevo**: su regresión está anclada al golden `1796048025` y degrada a AVISO con otro corte. No se modificó (cambiar su hash rompería la trazabilidad ya commiteada). Los JSON del corte nuevo, si se commitean, **no** tienen verificador de regresión.
- La clasificación de régimen de `C3_5_REGIME_ENGINE.py` produce solo RANGE/UNKNOWN en esta muestra; el análisis por régimen real (tendencia, etc.) **no existe** en esta evidencia.

---

## 9. Revisión externa del 2026-12-08: qué se acepta, qué se corrige y qué se rechaza

Dos revisiones externas (una de modelo económico, una de segunda pasada) leyeron este paquete y el RESUMEN. Este es el registro de qué se acepta de cada una. **Regla de atribución**: cuando una cifra viene de la revisión y no de un comando propio de esta nota, se marca como **atribuida** y **pendiente de re-verificación** (§9.4).

### 9.1 Errores míos que se aceptan y se corrigen

| # | Lo que señalan | Veredicto | Dónde se corrige |
|---|---|---|---|
| 1 | Mezclé el `n` con y sin filtro de drift (172/230/211/102 = 715, no 732) | **Error mío, aceptado** | §5: la tabla de ventanas es de la corrida **con** filtro; los 732 son los de la corrida **sin** filtro |
| 2 | El 93,4 % es share de la **suma de gaps de ciclo**, no del P&L bruto | **Error mío, aceptado** | §5: +292,63 pp es la suma de gaps (un ciclo pesa igual); el P&L bruto es +784,47 pp y pesa cada ciclo por su `w_c` |
| 3 | La columna α %/señal de P2 es **contribución global**, no α por operación | **Error mío, aceptado y CONFIRMADO por medición** | §6.2–6.5: columna reetiquetada. La corrida de P2 v1.2.0 del 2026-12-08 mide **+0,00574 / +0,07856 / +0,48459 %/operación**: la reconstrucción de la revisión acertaba el diagnóstico y las cifras dentro de ~2–4 % |
| 4 | La comparación 7,8× era no like-for-like | **Error mío, aceptado** | §6.5: la comparación defendible es en **%/ciclo** (0,5707 vs 0,1799 → **3,17×**) y el α por operación a dispersión mediana es **+0,07856 %**, no 0,017 % |
| 5 | El leave-one-window-out **es** el corte anterior | **Error mío, aceptado** | §5: reproduce el **nivel** del golden, no el mismo conjunto (189+194 = 172+211 = 383; sumas 19,19 / 39,70 / 25,49 pp) |
| 6 | Cadencia: cada ~4-5 minutos es el **tick** del scheduler, no el ciclo | **Error mío, aceptado** | RESUMEN §2: se distinguen tick (~4-5 min), ciclo con gap (~14,3/día) y señal (~132/día) |
| 7 | El filtro de drift **no es neutral**: excluye 107 señales con +26,09 pp = 0,2438 %/señal = 2,01× el promedio | **Aceptado; cifra atribuida, pendiente de re-medición** | §3: advertencia explícita. La **magnitud** del estimando casi no se mueve (0,409661 → 0,409284); lo que puede cambiar es la **composición** |
| 8 | Último snapshot = última señal no es sin censura | **Parcialmente aceptado** | §3: no hay censura **dentro** de la ventana evaluada (`n_censurados_borde` = 0), pero las señales de las últimas 24 h **no son evaluables**: el dataset está **truncado** por la derecha |
| 9 | 943 filas y 287 ciclos sin declarar | **Aceptado y aclarado** | §2: son **pre-T_0** (7.527 = 943 + 6.584; 1.501 = 287 + 1.214), fuera del freeze por definición. Se declara además los 482 ciclos post-T_0 de un solo lado, estructuralmente fuera del estimando |
| 10 | Los 128 checks validan consistencia, no cobertura | **Aceptado** | §8.5: `verificar_p1.py` no puede validar el corte nuevo (degrada a AVISO) |
| 11 | La potencia (2028/2029) **asume estacionariedad** | **Aceptado como caveat** | §7.1 punto 1: las fechas son extrapolación lineal bajo régimen constante; si el régimen cambia, la cuenta de ciclos no es válida |
| 12 | Posible **look-ahead** en P2 | **Aceptado y mitigado** | La dispersión ex-post del ciclo **es** look-ahead por construcción (clasifica el ciclo con información del propio ciclo). P2 v1.2.0 añade dispersión **ex-ante** (retornos de las 24 h previas al inicio del ciclo, filtrable en vivo) y mueve los gates operativos a esa versión. Riesgo residual declarado: ex-ante y ex-post no son independientes, luego el poder del test ex-ante es menor que el del ex-post |
| 13 | El `macro_score` podría ser un **proxy de un pairs trade estático** (TradFi-long / cripto-short) | **Aceptado como hipótesis rival no descartada** | §6.6 describe el tilt como clase de activo; pasa a ser el **benchmark estático de clase** (test 2 de §11.2) |
| 14 | El SHORT no tiene skill (HR neutral 57,1–60,6 % vs observado 54,2 %) | **Aceptado; cifras atribuidas, pendientes de re-verificación** | §4: incorporado con atribución. Consecuencia: **no cortar el lado LONG**; el SHORT no aporta skill medible, lo que **no** prueba que el motor esté roto |

### 9.2 Lo que se rechaza, con fundamento

| Punto de la revisión externa | Veredicto | Fundamento |
|---|---|---|
| El umbral correcto es 0,314 %/ciclo | **Rechazado** | Usa el factor **realizado** 0,301 (= 0,123184/0,409284) donde el factor canónico medido por P0 es **0,2331** = Σw_c/n_used — el mismo con el que P0 derivó `umbral_gap_ciclo` = 0,05/0,2331 = **0,214480**. El error de la revisión es **favorable al bot** (umbral más fácil de alcanzar). Umbrales correctos en %/ciclo: **break-even 0,2145 · taker 0,3861 · maker 0,1716** |
| La potencia para 0,0313 %/ciclo serían 699.967 ciclos (134 años) | **Rechazado** | 0,0313 %/ciclo es el **leave-one-window-out** (fuera del episodio), no el estimando del freeze. La potencia relevante es la del estimando: 0,4093 %/ciclo → 14.907 / 7.296 ciclos (§7.1 punto 1) |
| N3 (índice / overlay de dispersión) es lo que mejor encaja | **Rechazado como overlay** | A dispersión mediana el α por operación es **≈ 0,08 %**: 1,6× el break-even pero **0,9× el costo taker**. Un overlay que gana menos que su fricción no es un producto. El **índice de dispersión como dato** sí sobrevive (test 1 de §11.2) |
| N2 (feed de señales con contexto y riesgo) es el camino | **Rechazado** | Con α por operación ≈ 0,08 % frente a un costo taker de 0,09 %, el producto vendería una ventaja que no cubre su fricción |

### 9.3 Lo que se acepta como plan

Las dos revisiones coinciden en tres tests (libro sombra con fricción real, benchmark estático de clase, causalidad ex-ante de la dispersión) y en un **kill-switch**. Quedan adoptados en §11.2 y §11.3.

### 9.4 Lo que queda pendiente de re-medición (candidatos a comando, no ejecutados)

Estas cifras aparecen **atribuidas** a las revisiones y **no** proceden de un comando propio de esta nota. Requerirían un flag nuevo en P0 —que cambia su hash y obliga a rehacer la tabla de trazabilidad de §10— o un script nuevo:

1. **Desglose de las 107 señales excluidas por el filtro de drift**: su P&L y su retorno de mercado, para medir el sesgo del filtro (cifra atribuida: +26,09 pp = 0,2438 %/señal).
2. **Benchmark de HR neutral por lado** (LONG/SHORT) recalculado sobre la corrida con `--drift-max 60` (la cifra atribuida usa `E[r]` sin filtro).
3. **α por operación** de los terciles, directo de P2 v1.2.0: **HECHO el 2026-12-08** → +0,00574 / +0,07856 / +0,48459 %/operación. Ya no es una cifra atribuida.

---

## 10. Verificación y trazabilidad

| Artefacto | Versión | Hash (blob de git) |
|---|---|---|
| `analisis_gap_direccional.py` (P0) | 2.1.0 | `ea2d136e691e27041c5e5ecf914e1f80f3827627` |
| `analisis_segmentos.py` (P1) | 1.0.1 | `59a9a6c841e1bb4d216b7b555f937daddd8d9019` |
| `analisis_dispersion_tilt.py` (P2) | 1.2.1 | `6429b9910fce31bec92bc6331b2d1552b2da7499` |
| `decisiones/003-gap-direccional-alpha-vs-beta.md` (v1.2) | v1.2 | `ddc03d533733ba76c19a03b98ca90ab61fbd4cad` |
| `verificar_p1.py` | v2 | `dff4f7b160704d6187a3abcfcd1310aabe93a26a` |

Comandos que reproducen todo (read-only, sobre la DB restaurada):

```
python analisis_gap_direccional.py --db data/vault_v2_check.db --drift-max 60
python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60
python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60 --corte 1796048025
```
python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60 --corte 1794744000
```

Con P2 **v1.2.0** las dos corridas de P2 imprimen, además de la tabla ex-post, la **dispersión ex-ante** (operable en vivo) y la **contingencia ex-ante → ex-post**. El veredicto que se lee es el **EX-ANTE** (`veredicto`), no el ex-post (`veredicto_EXPOST_descriptivo`).

**Validación de P2 v1.2.0 contra los tres mocks con alpha plantado** (revalidada el 2026-12-08; `_test/db_val_noalpha`, `_test/db_val_alpha008`, `_test/db_val_alpha030`):

| Mock | Resultado esperado | Resultado obtenido (ex-post) | Resultado obtenido (**ex-ante, operable**) |
|---|---|---|---|
| sin alpha | nada que encontrar | `INCONCLUSIVO` ✔ | `INCONCLUSIVO_EXANTE` ✔ |
| alpha 0,08 %/señal | detectar skill | `SKILL_TRANSVERSAL` ✔ | `SKILL_TRANSVERSAL_EXANTE` ✔ |
| alpha 0,30 %/señal | detectar skill | `SKILL_TRANSVERSAL` ✔ | `SKILL_TRANSVERSAL_EXANTE` ✔ |

En los tres, la **consistencia ciclo a ciclo contra P0** da `max|dif gap| = 0,00e+00`.

---

## 11. Consecuencias: lo que le toca decidir al dueño

Esta nota **no decide**. Deja cuatro asuntos abiertos, en orden de urgencia:

1. **El hueco de §7.2.4** (ritmo de señales post-30-11): es la amenaza más directa a la lectura "episodio de mercado" y **no está testeado**. Es el siguiente análisis natural.
2. **Qué significa el resultado para la Opción 1** (encuadrar el freeze como validación del timing direccional). Con esta evidencia, el encuadre sigue sin sostenerse: el estimando no mide timing, sino cosecha de dispersión. La Opción 1 **no se reencuadra** — se **acota**.
3. **Exclusión de CL** (p 0,0004 post-hoc en el golden; −373,10 pp de α en el corte nuevo, el mayor arrastre individual). Requiere un ADR post-freeze con regla de validación post-implementación. **No se aplica al bot durante el freeze.**
4. **Extensión del freeze vs. reencuadre como infraestructura de datos** (Opción 3/4 del auditor externo).

Y una de higiene pendiente: `gap_1208.json`, `segmentos_1208.json` y la salida de P2 son **temporales hasta que el dueño decida** si se commitean como evidencia de esta nota.

### 11.2 Los tres tests que las dos revisiones piden

| # | Test | Qué decide | Qué falta |
|---|---|---|---|
| 1 | **Libro sombra neteado con fricción real**: replay de las señales a 24 h con costo 0,09 % RT + funding por intervalo, ejecución al snapshot siguiente | ¿el componente medido sobrevive a la fricción? | un script; datos ya disponibles |
| 2 | **Benchmark estático de clase**: 100 % long `xyz:` / 100 % short cripto, con el mismo timing, contra el bot | ¿el `macro_score` aporta algo o el tilt estático hace lo mismo? Si el bot captura ≥ 80 % del α del benchmark, el score no aporta nada | un script |
| 3 | **Causalidad ex-ante de la dispersión** + **ritmo de señales post-30-11** | ¿el gap de un ciclo se predice por la dispersión **ex-ante** (previa al ciclo)? ¿cambió el mix de señales? | Las tres corridas ex-ante están **hechas**: corte nuevo, golden e intermedio (§6.7–6.9). La pregunta "¿dispersión o recencia?" está resuelta (§6.9). Falta el **test out-of-sample pre-registrado** (ADR 004) y el test de ritmo de señales |

### 11.3 Kill-switch y horizonte

De la segunda revisión externa, con reservas: **día 60** con P&L neto ≤ 0 → revisar el modelo; **día 120** sin cliente tras 20 prospectos → apagar Render y archivar el repo. De la primera revisión, un horizonte de **6 meses**: mes 1, tests + ADR 004; mes 2, framework a repo público; meses 3-6, N1.

---

## 12. Lo que esta nota no es



- **No es un ADR**: no decide, no reencuadra, no cierra nada.
- **No cierra la pregunta del ADR 003**: la re-mide y la acota.
- **No declara que no hay edge**: los p de los tests dependientes del tiempo no rechazan, y el intervalo del residuo es compatible con efectos no triviales.
- **No declara que hay edge**: el 93 % del componente viene de una ventana de 8 días.
- **No dice que el overlay de dispersión sea viable**: a dispersión mediana el α por operación es ≈ 0,08 %, del orden del costo taker (0,09 %).
- **No dice que el lado SHORT esté roto**: dice que no aporta skill medible, en un mercado que cayó.
