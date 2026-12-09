# ADR 004 — Gate de dispersión ex-ante: regla pre-registrada para el freeze OOS

**Estado**: **ACEPTADO** (2026-12-08, owner). No aplicado al bot: el freeze sigue siendo read-only sobre C0–C4.
**Fecha**: 2026-12-08
**Relacionado**: ADR 001 (umbral dinámico de volatilidad), ADR 002 (cadencia y piso de datos), ADR 003 v1.2 (gap transversal: alpha vs beta), `REPLICACION-CORTE-2026-12-08.md` §6.7–§6.9, `RESUMEN-MACRO2.txt` §4.4/§4.7.
**Contexto**: se redacta fuera del repo; el owner decide si lo copia a `decisiones\`.

> **Numeración**: este documento es el **004**. El archivo pendiente `decisiones/001-umbral-dinamico-volatilidad-PENDIENTE.md` (que colisiona con `001-filtro-regimen-long.md`) se renombra a **005-umbral-dinamico-volatilidad-PENDIENTE.md**.

---

## Contexto

La re-medición del estimando transversal sobre el corte 2026-12-08 (ADR 003 v1.2) dejó cuatro hechos medidos que este ADR ordena:

1. **El alpha transversal no es beta de mercado ni timing direccional agregado**: exposición de mercado −13,39 pp, `b = −0,372453` (p 0,338787), accuracy direccional 50,93 %. El componente medido es **condicional a la dispersión transversal del mercado**, y su versión **operable** (dispersión *ex-ante*: desviación estándar de los retornos de 24 h **previos al inicio del ciclo**, calculable en vivo sin look-ahead) separa los regímenes de forma monótona.
2. **El gate pre-registrado `DISPERSION_CONCENTRADO` no dispara** en ningún corte, y en dos de los tres lo único que bloquea el disparo es su criterio de R² ≥ 0,25, que exige una **proporcionalidad** (`gap = κ × dispersión`) que la forma observada contradice (monótona **con intercepto**). **Este ADR no modifica ese gate ni ningún otro pre-registrado**: los gates no se tocan retroactivamente.
3. **El contraste se replica en tres cortes anidados de la misma serie** (391 ⊂ 604 ⊂ 715 ciclos), y **no se explica por recencia**: en el corte intermedio —cuyo alpha total es **negativo** (−90,75 pp)— el tercil medio es significativamente negativo (−0,4903, p 0,0035) y el alto significativamente positivo (+0,4881, p 0,0075).
4. **El bot pierde frente a su propio benchmark en los regímenes calmados**: α por operación de −0,12049 % y −0,18413 % en los dos terciles bajos del corte intermedio; −0,05369 % en el corte nuevo.

Lo que **no** está establecido: el valor *out-of-sample* de la regla. La serie es una sola, con tres ventanas positivas distintas (la del corte intermedio, la del 16→30-11 y la del 30-11→08-12), y la lectura consistente es que **el alpha aparece en ráfagas de alta dispersión**: la dispersión funciona como **marcador de la ráfaga**, no como motor del alpha.

## Decisión

Se **pre-registra**, antes de que entren datos nuevos, una regla de dos partes sobre la dispersión ex-ante, con umbrales fijados con la muestra disponible hasta 2026-12-08 13:09 UTC (epoch `1796735342`) y con criterio de éxito y kill-switch escritos de antemano. El freeze deja de ser pasivo: pasa a ser **un test con hipótesis nula y alternativa fijadas**.

### R1 — Activación (regla de operación propuesta)

Se opera **solo** cuando la dispersión ex-ante del ciclo (sd de los retornos de 24 h de los 12 activos, con precios **previos** al inicio del ciclo) cumple:

> **dispersión ex-ante ≥ 2,20 %**

Ese umbral es el que separa el tercil alto del mediano en **los tres cortes** medidos (medianas T2/T3: 1,50/2,85 % · 1,56/2,96 % · 1,74/3,30 %) y equivale aproximadamente al **percentil 67** de la muestra completa. Se fija **absoluto** y no como percentil de la muestra: es implementable en vivo sin ventana rolling y no se re-deriva con datos nuevos.

### R2 — No activación (criterio de no hacer daño)

Por debajo del umbral, el bot **pierde frente a su propio benchmark** en los tres cortes (−0,05 % a −0,18 % por operación). La hipótesis de la regla es que **no operar** en regímenes calmados es correcto, y que esa mitad de la regla vale tanto como la otra: es lo que convierte al producto en auditoría y no en promesa de alpha.

### Criterio de éxito (pre-registrado)

Se evalúa **solo** sobre los datos que entren a partir de `1796735342`, con los mismos tests que P0/P2 (Newey-West lag 26 + bootstrap de bloques de 27 ciclos), sin tocar el pipeline. `α/operación` es el α transversal del subconjunto dividido por sus señales (misma definición que P2: `alpha_pp / señales_del_subconjunto`), **neto** de 0,09 % taker round-trip y del funding por intervalo.

- **E1 (subconjunto activado)** — el resultado que decide:
  - **Límite superior del IC95 del α/operación < 0**, es decir, el efecto es **> 0 con confianza al 95 %** (neto de costos).
  - Condiciones de lectura: **≥ 30 ciclos activados** *y* **≥ 60 días calendario** desde `1796735342`. Si no se cumplen ambas, el veredicto es `INCONCLUSIVO_POR_MUESTRA`, **no** un fallo.
  - Con 30 ciclos el intervalo será ancho: el criterio es un umbral de lectura, no una garantía de significación. Si el IC95 no excluye 0, se reporta el MDE y sigue `INCONCLUSIVO`.
- **E2 (subconjunto no activado)** — criterio de no hacer daño:
  - **Punto estimado del α/operación ≤ 0** (no se afirma significación: se comprueba que la regla no está recomendando un régimen donde el bot sangra), con **≥ 50 ciclos no activados**.
  - Si el punto estimado sale **> 0**, E2 **falla** y la regla queda invalidada.
- **E3 — El umbral no se ajusta** durante la ventana de evaluación. Ajustarlo exige un ADR nuevo (v1.1) y **reinicia el conteo** de ciclos activados y de días.
- **E4 — Diagnóstico de activación**: se registra la **tasa de activación** observada (ciclos activados / ciclos totales). Si difiere mucho de la implícita en el corte de referencia (~1/3 de los ciclos), se reporta como observación **sin cambiar la regla**: sería la señal de que el umbral absoluto 2,20 % no porta bien a otro régimen.

### Kill-switch (pre-registrado)

- **Día 60** de operación con P&L neto acumulado ≤ 0 → revisar el modelo y **apagar Render** si no se explica.
- **Día 120** sin cliente tras 20 prospectos → **apagar Render y archivar el repo** (se conserva la evidencia: scripts, JSON y ADRs).

### Lo que este ADR NO hace

- **No modifica** el bot ni el pipeline durante el freeze (C0–C4 siguen read-only) ni toca `main`.
- **No reencuadra** el freeze ni el veredicto del ADR 003, que sigue siendo `INCONCLUSIVO_POR_MUESTRA`.
- **No implementa** capa de ejecución, sizing, ni fricción real: el P&L medido sigue siendo hipotético.
- **No sustituye** al test por rango (Spearman/trend) como **descriptivo** post-hoc: ese no es un gate.
- **No fija ningún objetivo de retorno ni multiplicador del alpha**: no hay base para eso.

### Nota de honestidad sobre el umbral

El 2,20 % está **derivado de los mismos 50 días** que se usarán para la primera lectura: es el mejor punto de corte **in-sample** y, por tanto, **optimista**. Precisamente por eso (a) el umbral se declara y se congela, (b) el veredicto sale **solo** de datos nuevos, (c) E3 prohíbe reajustarlo, y (d) la decisión de producto (overlay, índice o solo auditoría) se toma con **E1/E2 sobre datos nuevos**, no con estos números.

## Alternativas consideradas

| Alternativa | Veredicto | Motivo |
|---|---|---|
| Seguir midiendo con más cortes de la misma serie | **Rechazada** | Los tres cortes son prefijos anidados: no aportan información nueva y cada corte adicional multiplica el riesgo de **p-hacking** sobre el mismo dato |
| Modificar el gate pre-registrado (bajar el criterio de R² o cambiarlo por rango) | **Rechazada** | Los gates no se modifican retroactivamente. El test por rango se registra como **descriptivo** y, si se quiere como gate, nace pre-registrado y con datos no vistos |
| Aplicar el gate al bot ya (no operar en calmado) | **Fuera de este ADR** | Requiere evidencia out-of-sample (E1/E2) y un ADR post-freeze. Con el estado actual solo es una hipótesis |
| Pre-registrar la regla y dejar que el freeze la juzgue | **Elegida** | Es lo único que convierte "no concluyente" en un test en marcha, y cuesta un documento, no código |
| Usar un percentil rolling de 30 d en vez del umbral absoluto | **Descartada por ahora** | El umbral absoluto es implementable sin maquinaria nueva; si el rolling resulta más operativo, se declara en un ADR v1.1 **antes** de la evaluación |

## Consecuencias

- El freeze deja de ser una espera pasiva y se convierte en la **evaluación out-of-sample de una regla con hipótesis nula fijada**.
- Aparece el **primer producto vendible** con evidencia propia: el *mapa de regímenes* (dónde paga la selección transversal y dónde sangra), que es exactamente el producto de auditoría (N1) y la base del índice de dispersión como dato (N3-dato).
- **Riesgo asumido y declarado**: si el umbral de 2,20 % se alcanza en ráfagas que no producen alpha, la regla no sirve. Eso lo dirán E1/E2, no este ADR.
- **Coste de implementación pendiente**: la evaluación requiere un modo de evaluación en `analisis_dispersion_tilt.py` (v1.3.0) que filtre las señales por el umbral, arranque en el epoch `1796735342` y reporte el α por operación con IC95, el conteo de ciclos activados y la tasa de activación. Ese cambio **no altera** los cortes ya medidos, pero **cambia el hash** de P2 y obliga a actualizar la tabla de trazabilidad de la nota.

## Verificación

- Reproducción de la evidencia que sostiene la decisión: `python analisis_dispersion_tilt.py --db data/vault_v2_check.db --drift-max 60` y con `--corte 1796048025` y `--corte 1794744000` (corte 2026-11-15 12:00 UTC), los tres con consistencia ciclo a ciclo contra P0 (`max|dif gap| = 0,00e+00`).
- Cifras exactas y atribución: `REPLICACION-CORTE-2026-12-08.md` §6.7, §6.8 y §6.9.
- Trazabilidad: hash blob de git de cada script en la tabla de `REPLICACION-CORTE-2026-12-08.md` §10.

## Registro de versiones

| Versión | Fecha | Cambio | Estado |
|---|---|---|---|
| v1.0 | 2026-12-08 | Creación y aceptación: regla de dos partes (dispersión ex-ante ≥ 2,20 %), criterios E1–E4 (con los mínimos de 30 ciclos activados, 60 días y 50 ciclos no activados) y kill-switch, todo pre-registrado antes de los datos nuevos | ACEPTADO |

> Cualquier cambio posterior de umbrales, criterio de éxito o kill-switch exige **v1.1** con su propio registro de versiones y **reinicio del conteo** de ciclos activados y de días. No se edita v1.0 en el sitio.
