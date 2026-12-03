# decisiones/001-filtro-regimen-long.md — Rentabilizar el lado LONG: diagnóstico en freeze + filtro de régimen post-freeze

**ADR** — Architecture Decision Record. Documenta una decisión técnica de MACRO2 y sus consecuencias. NO se modifica retroactivamente. Si la decisión cambia, se crea un nuevo ADR que apunte a este.

**Estado**: Aceptado para la **Fase A** (diagnóstico read-only, sección 10 de `report_validator.py`) el 2026-11-30, por OK explícito del dueño. La **Fase B** (gate de régimen que bloquea LONG) **NO** está aprobada y queda condicionada al veredicto de la Fase A y al cierre del freeze.
**Fecha**: 2026-11-30 (v1.1 — endurecimiento a priori de la regla H2; v1.0 — redacción original)
**Relacionado**: `decisiones/000-render-litestream-r2.md` (stack vigente), `decisiones/002-reconciliacion-n-muestra.md` (tamaño de muestra y puerta de decisión), `ESTADO.md` (Fase 2+ / DATA FREEZE desde T_0 = 2026-10-19 18:00 UTC), `docs/spec-ms-v2-MACRO2.md` (§4, §6).

## Contexto

> **Nota de fuente (v1.1)**: las cifras de abajo provienen del informe de Telegram del 2026-11-30. La **fuente autoritativa** para el diagnóstico es la DB de producción restaurada desde R2 (`data/vault_v2_cloud.db`, 5.603 señales registradas / 5.427 resueltas a 24h, 41,8 días). Hay una discrepancia de ~740 señales entre ambas fuentes que queda **pendiente de reconciliación** y no altera ninguna de las conclusiones de este ADR (la asimetría LONG/SHORT se reproduce en las dos).

El informe matutino del 2026-11-30 (día 42 del freeze, 6.340 señales registradas) muestra:

| Métrica (24h) | LONG | SHORT | Global |
|---|---|---|---|
| HR | 43.4% | 55.8% | 49.5% |
| PF | **0.60** | **1.82** | 1.07 |
| Señales | 3.147 | 3.016 | 6.340 |

- El PF global (1.07) es producto de un SHORT rentable que compensa un LONG que destruye valor. El bot NO es rentable "en general": es rentable en SHORT y deficitario en LONG.
- La validación v2 OOS reproduce el patrón: FUERTE LONG PF 0.41 / MODERADA LONG PF 0.71 vs SHORT PF 1.46–1.65. El sesgo no es un artefacto del legacy.
- Ambos filtros de magnitud empeoran el conjunto: legacy ALTA/BAJA da PF 0.94 y v2 FUERTE PF 0.80, contra PF 1.07 de la población completa. La "convicción" medida por cualquiera de los dos scores no ordena por rentabilidad.
- `ESTADO.md` ya documentaba esta investigación abierta desde el inicio del freeze ("Sesgo estructural del legacy en LONG"). Los datos actuales (~3.100 señales LONG resueltas) son estadísticamente suficientes para **diagnosticar** el problema, aunque NO para re-validar un cambio.
- **Decisión del dueño**: se omite deliberadamente la exigencia de 3.134 muestras efectivas como condición para DECIDIR LA DIRECCIÓN DE TRABAJO. Se mantiene como referencia para la futura adopción de `ms_v2` (ver `decisiones/002-reconciliacion-n-muestra.md`). El estándar estadístico que sí se exige para la Fase A está definido en §"Estándar estadístico" más abajo y es autocontenido.

Hipótesis a contrastar (mutuamente excluyentes):
- **H1 (filtrable)**: las LONG pierden concentradas en regímenes adversos (`TREND_DOWN`, posiblemente `CHAOS`). Un filtro de régimen recupera PF ≥ 1.1 sin tocar el score.
- **H2 (estructural)**: las LONG pierden en TODOS los regímenes. El problema está en componentes del score asimétricos por dirección (p. ej. funding tratado N/A→0, sesgo de momentum) y requiere rediseño del score, no un filtro.

## Estándar estadístico de la Fase A (pre-registrado)

Este estándar reemplaza a la referencia a "3.134 muestras" para los fines del diagnóstico. Se fija ANTES de ver el resultado y se aplica por intervalos de confianza, no por valores puntuales, para que el veredicto no dependa de que una celda cruce un umbral por azar.

| Parámetro | Valor | Motivo |
|---|---|---|
| `MIN_N_CELL` | 150 señales resueltas por celda (tipo × régimen) | Por debajo de este n el IC de un PF es demasiado ancho para sostener una conclusión |
| IC del HR direccional | Wilson 95% (excluye breakevens) | Aproximación normal sesgada con n pequeño |
| IC del Profit Factor | Bootstrap percentile 95%, 2.000 resampling, **semilla fija 20261130** | El PF es un ratio de sumas: su distribución es asimétrica y no admite aproximación normal. Semilla fija → mismo resultado sobre la misma DB |
| Ventana | 24h (la de los criterios de adopción del spec §6) | Comparabilidad con §6 |
| Muestra | Post-T_0 exclusivamente (el pre-T_0 es IS) | Aislamiento muestral |

**Reglas de decisión (se aplican en este orden):**

1. Si **ninguna** celda LONG alcanza `n ≥ MIN_N_CELL` → veredicto **INCONCLUSIVO** (potencia insuficiente). No se implementa nada.
2. **H2_ESTRUCTURAL** si **todas** las celdas LONG con `n ≥ MIN_N_CELL` tienen IC superior del PF `< 1.0` (pérdida significativa en todos los regímenes evaluables), **y además**:
   - (2.a) se observaron **≥ 2 regímenes elegibles** (`MIN_REGIMENES_PARA_H2 = 2`), y
   - (2.b) al menos uno de esos regímenes elegibles es **adverso** (`TREND_DOWN`/`CHAOS`) con IC superior del PF `< 1.0`.

   *Motivo del endurecimiento (añadido a priori el 2026-11-30, antes de ejecutar el diagnóstico sobre producción):* H2 afirma que LONG pierde en **TODOS** los regímenes. Con un solo régimen observado esa afirmación no es verificable — no hay forma de distinguir "LONG es estructuralmente perdedor" de "el régimen adverso, que es donde un filtro tendría más chances de morder, es justamente donde LONG funciona". Sin (2.a) y (2.b), H1 y H2 no son distinguibles y el veredicto debe ser INCONCLUSIVO.
3. **H1_FILTRABLE** si existe (a) una celda LONG en régimen favorable (`TREND_UP`, `RANGE`) con IC inferior del PF `≥ 1.0` **y** (b) una celda LONG en régimen adverso (`TREND_DOWN`, `CHAOS`) con IC superior del PF `< 1.0`, ambas con `n ≥ MIN_N_CELL`.
4. En cualquier otro caso → **INCONCLUSIVO**. Cuando el veredicto sea INCONCLUSIVO, el informe debe indicar **la causa concreta**: potencia insuficiente, observación insuficiente (regímenes elegibles < 2), o ausencia de régimen adverso elegible.

**Salidas obligatorias del diagnóstico** (para poder auditar el veredicto):
- Distribución de regímenes de la muestra (n y % por régimen, desglosado en LONG/SHORT): si la muestra está muy desbalanceada, la celdas favorables pueden tener n insuficiente y el veredicto será INCONCLUSIVO, no H1.
- n, HR direccional con IC, PF con IC y PnL promedio por celda.
- El informe debe indicar explícitamente cuántas celdas quedaron por debajo de `MIN_N_CELL` y por tanto no contaron.
- **Cobertura**: % de las señales LONG resueltas que cae en regímenes elegibles, y lista de regímenes observados vs. elegibles. Con un solo régimen elegible, "pierde en todos los regímenes" es una afirmación sin respaldo y el informe debe hacerlo visible.

**Limitación asumida del gate (H1)**: si se confirma H1, el gate se diseñó sobre el mismo periodo observado. Se mitiga con validación out-of-sample de 30 días post-implementación (ver Fase B) y con parámetros centralizados para poder revertir rápido. Un gate que solo se valida post-hoc NO se considera aprobado.

## Decisión

Plan en dos fases, respetando el freeze.

### Fase A — Ahora, dentro del freeze (permitido: solo análisis read-only)

Extender **`report_validator.py`** con una nueva sección **"10. CRUCE TIPO × RÉGIMEN"**:

- `report_validator.py` **no está en la lista de archivos congelados** de `ESTADO.md` (que congela C0–C4 y `main.py`). Tampoco es el único archivo editable, pero sí es el que corresponde: es la herramienta de análisis de métricas ya existente, y no toca el pipeline.
- Consultas SQL **read-only** sobre `senales_validadas`, agrupando por `(tipo_senal, regime_state)` en ventana 24h, reutilizando `calcular_metricas_ventana()` con filtros compuestos (`tipo_senal = ? AND regime_state = ? AND timestamp_emision >= ?`).
- **Aislamiento muestral (implementado en v1.1.0)**: la sección 10 aplica el filtro `timestamp_emision >= 1792432800` (T_0 = 2026-10-19 18:00 UTC) en **todas** sus queries —distribución de regímenes, rango temporal y las 10 celdas— para que el diagnóstico use exclusivamente la muestra OOS. El informe indica cuántas señales pre-T_0 (IS) quedaron excluidas. Las secciones 1–9 del reporte conservan su semántica original y no se filtran.
- **Chequeo de integridad de etiquetas (v1.1.0)**: la sección 10 lista los valores distintos de `tipo_senal` y `regime_state` presentes en la DB y advierte si alguno trae espacios alrededor. Motivo: si la DB guardara `'LONG '` con espacio final, la comparación SQL no coincidiría y todas las celdas darían `n=0` **sin ningún aviso**, produciendo un INCONCLUSIVO por la causa equivocada. Con el chequeo, ese fallo es visible.
- La DB se abre en **modo solo lectura** (`mode=ro`): el validador nunca escribe, y así se garantiza que ni la cabecera del archivo pueda ser modificada — relevante cuando la DB es una copia de producción restaurada desde R2.
- Salida: tabla 2×5 (LONG/SHORT × TREND_UP/TREND_DOWN/RANGE/CHAOS/UNKNOWN) con n, Total, HR direccional + IC, PF + IC, Avg PnL y veredicto por celda; más la distribución de regímenes de la muestra; exportable también a HTML/JSON como las secciones existentes.
- Veredicto pre-registrado (H1_FILTRABLE / H2_ESTRUCTURAL / INCONCLUSIVO) con su razón explícita.
- No se añade lógica predictiva ni contrafactual de bloqueo: es puramente descriptivo sobre datos ya resueltos. Por tanto NO viola "no cambiar la lógica del score".
- **Restricción de integración**: `validar_gem_macro.py` valida `report_validator.py` por marcadores (`def imprimir_evolucion_macro`, `EVOLUCIÓN DEL CONTEXTO MACRO`, `imprimir_evolucion_macro(conn)`). La sección 10 debe preservar esos tres marcadores o el validador reportará FALTA.
- **Visibilidad por Telegram NO forma parte de la Fase A**: el resumen diario lo genera `scheduler.py`, que el prompt maestro (`docs/chats_ant/prompt_inicial.md`) congela explícitamente. La sección 10 queda disponible en `report_validator.py --html` / `--json` y en consola. La integración con Telegram se difiere a la Fase B o a un ADR posterior.

Durante el resto del freeze, `C4_SENIAL_VALIDATOR.py`, `C3_5_REGIME_ENGINE.py`, `C1_5_PARAM_local.py` y demás pipeline **permanecen intactos**; las señales siguen capturándose sin filtro para no contaminar la serie OOS.

**Complemento read-only (paralelo, no bloqueante)**: `analisis_ic_icir.py` mide el IC de Spearman transversal y el ICIR de `macro_score` vs `macro_score_v2` sobre los 12 activos, tal como los define `docs/spec-ms-v2-MACRO2.md` §4 y §4.3. Es la métrica que el spec declara principal y que hasta ahora no estaba medida. No sustituye al cruce por régimen: responde "¿el score predice sobre la población completa?" mientras que el cruce responde "¿dónde se pierde el dinero?".

### Fase B — Post-freeze (requiere aprobación explícita + deploy)

Si Fase A confirma H1:

1. **`C4_SENIAL_VALIDATOR.py`**: en la fase de clasificación, añadir gate asimétrico de régimen:
   - Suprimir señales LONG cuando `regime_state ∈ {TREND_DOWN}` (y opcionalmente `CHAOS`, según datos de Fase A).
   - En `RANGE`, exigir umbral de convicción superior para LONG (banda asimétrica: LONG más estricto que SHORT).
   - Registrar en cada señal suprimida el flag `blocked_by_regime=1` + motivo, para auditoría contrafactual (¿cuánto perdió/ganó lo bloqueado?).
2. **`C1_5_PARAM_local.py`**: centralizar los parámetros del gate (`REGIME_GATE_LONG_BLOCKED = ["TREND_DOWN"]`, `LONG_RANGE_EXTRA_THRESHOLD`) para poder ajustarlos sin tocar lógica.
3. **`report_validator.py` / `reporter.py`**: añadir métricas de señales LONG bloqueadas y su PnL contrafactual (evaluado sobre las señales que SÍ se registran con el flag), además de la sección 10 permanente.

Criterios de éxito de la Fase B (medidos 30 días tras la implementación del filtro):
- PF(LONG, 24h) ≥ 1.15 con n ≥ 400 señales LONG emitidas.
- PF global ≥ 1.25 manteniendo PF(SHORT) ≥ 1.4.
- **Max Drawdown calculado sobre la serie de retornos ORDENADA por `timestamp_emision`** y expresado en la misma unidad. No se usa el "Max Drawdown" del reporte de Telegram como baseline: esa cifra (815%) es un artefacto de sumar `pnl_pct` en orden de fila de SQLite (sin `ORDER BY`), es decir puntos porcentuales acumulados, no una serie de retornos. La construcción de referencia ya existe en `evaluar_nube.py` (`drawdown(pnls_ordenados)` sobre `ORDER BY timestamp_emision`).
- Reducción esperada de volumen LONG ≈ 30–50% (trade-off aceptado: menos señales, mayor calidad).
- **Nota de alcance**: el pipeline actual (C0→C4) es de captura y validación, sin capa de ejecución (nada inserta en `historial_trades` con `fill_status='FILLED'`). Por tanto el "PF global" de estos criterios es el de la **población de señales validadas** (métrica de investigación), no P&L realizado.

Si Fase A confirma H2: no se implementa el filtro; se abre un ADR nuevo de rediseño del score (componentes funding/momentum asimétricos) antes de tocar producción.

Si Fase A devuelve INCONCLUSIVO: no se implementa nada. Se documenta el resultado y se reevalúa al cierre del freeze.

## Consecuencias

### Positivas
- Diagnóstico definitivo del sesgo LONG usando ~42 días de datos ya acumulados, sin esperar los ~155 días teóricos.
- El freeze permanece íntegro: cero cambios en lógica de score/señales hasta tener evidencia.
- Ruta clara y medible hacia PF LONG > 1 con criterios de éxito numéricos predefinidos (evita mover los umbrales a posteriori).
- Veredicto con tres salidas (incluido INCONCLUSIVO) en lugar de una decisión forzada sobre evidencia insuficiente.

### Limitaciones / Riesgos (aceptados)
- **Overfitting de régimen**: el gate se diseña sobre el mismo periodo observado. Mitigación: validación out-of-sample de 30 días post-implementación ANTES de dar el filtro por bueno; parámetros centralizados para poder revertir rápido.
- **Potencia por celda**: con una muestra desbalanceada por régimen, las celdas favorables pueden quedar por debajo de `MIN_N_CELL` y el veredicto será INCONCLUSIVO. Es un resultado válido, no un fallo del diagnóstico.
- **Menor throughput**: bloquear LONGs reduce ~1/3 las señales totales; la acumulación de muestra se ralentiza.
- **Regime engine como dependencia**: si `C3_5_REGIME_ENGINE.py` clasifica mal, el filtro amplifica el error. La sección 10 incluye UNKNOWN como categoría visible precisamente para detectar esto, y el reporte de Telegram ya expone "Régimen desconocido: N / M".
- Omitir la regla de 3.134 muestras es decisión del dueño para el DIAGNÓSTICO; no aplica a la adopción de `ms_v2` (ver ADR 002).

## Alternativas consideradas
- **Esperar al fin del freeze y luego decidir**: descartado — 113 días extra operando con un lado perdedor conocido no aportan información nueva sobre el sesgo. (Nota: sí aportarían n por celda y una muestra menos sesgada por régimen; por eso el diagnóstico declara su potencia en lugar de asumirla.)
- **Bloquear LONG en producción ya (romper el freeze)**: descartado — invalida la serie OOS de `ms_v2` y viola la regla dura del proyecto.
- **Invertir señales LONG → SHORT**: descartado — es data mining sobre ruido; el PF SHORT viene de otra fuente de edge.
- **Eliminar el score legacy y adoptar ms_v2 ya**: descartado — v2 también pierde en LONG (PF 0.41–0.70); el problema es direccional, no de versión del score.
- **Adoptar ms_v2 por ser "más limpio metodológicamente"**: descartado — su clase FUERTE (la más fuerte por diseño) da PF 0.80, muy por debajo del >1.2 que exige el spec §6.

## Referencias
- Reglas del freeze y objetivos: `ESTADO.md`
- Stack y arquitectura: `decisiones/000-render-litestream-r2.md`
- Tamaño de muestra y puerta de decisión: `decisiones/002-reconciliacion-n-muestra.md`
- Metodología del score v2: `docs/spec-ms-v2-MACRO2.md`
- Linaje de datos (`senales_validadas`, `regime_state`): `docs/data-lineage.md`
- Implementación Fase A: `report_validator.py` → sección 10 (`imprimir_cruce_tipo_regimen`)
- Medición de IC/ICIR: `analisis_ic_icir.py`
