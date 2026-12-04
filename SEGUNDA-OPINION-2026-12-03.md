# Segunda opinión — alpha vs beta (paquete de revisión, 2026-12-03)

> **Rama de revisión. NO mergear durante el freeze.**
> Un merge a `main` dispara el auto-deploy de Render (`litestream restore` + reinicio del contenedor) y contamina el dataset OOS. Los ADRs de esta rama se cierran al final del freeze.

---

## 1. Qué se está pidiendo

Opinión sobre **un método de medición y sobre el encuadre de un resultado**, no sobre código. Concretamente, cuatro preguntas:

1. **¿El estimando responde la pregunta?** `gap transversal por ciclo` mide "¿los activos que el bot marcó LONG rieron más que los que marcó SHORT, dentro del mismo ciclo?". ¿Falta algún término que se escape — exposición condicionada al régimen, mix LONG/SHORT por activo, o selección de activos?
2. **¿La nula es la correcta?** Se usa permutación *dentro* del ciclo que preserva el número de LONG/SHORT (destruye solo el timing transversal, conserva la exposición de mercado). ¿Corresponde otra nula — por activo, o un block bootstrap sobre señales?
3. **¿La proyección de muestra es defendible?** `SE ∝ 1/√n` y cadencia 15,02 ciclos/día → 3.827 ciclos (×6,2) para potencia del 80 %, 1.873 (×3,1) para descartar el break-even por IC. ¿La heterogeneidad por activo o la autocorrelación invalidan esa proyección?
4. **¿El encuadre es defendible con esta evidencia?** Si el freeze no puede confirmar un edge (el MDE queda 2,5× por encima del break-even y el horizonte es julio 2027), ¿corresponde reencuadrar el proyecto como infraestructura de datos (Opción 3/4 del auditor) en lugar de esperar?

Se agradece explícitamente el señalamiento de **qué habría que medir para que la respuesta fuera la contraria**.

## 2. Qué leer, en este orden

| # | Archivo | Qué aporta |
|---|---|---|
| 1 | `decisiones/003-gap-direccional-alpha-vs-beta.md` | **El objeto de medición**: estimando, propiedades, conversión de unidades, la nula correcta y por qué la anterior no servía, gates, resultados, horizonte, y la sección "lo que sí queda establecido" vs "lo que no". |
| 2 | `decisiones/002-reconciliacion-n-muestra.md` (v2.0) | Corrección de la aritmética de muestra: cadencia real, lag de Newey-West (95 → 26), y el piso de datos derivado del SE medido. La v1.0 nunca fue aceptada. |
| 3 | `analisis_gap_direccional.py` (v2) | **El script read-only que produjo todos los números.** No hay cifras en los ADRs que no salgan de acá. Se puede auditar el método, no solo leer afirmaciones. |
| 4 | `decisiones/001-filtro-regimen-long.md` | Contexto: el diagnóstico previo del sesgo LONG. |

Contexto opcional: `docs/spec-ms-v2-MACRO2.md` (§4, §5, §6), `ESTADO.md`, `decisiones/000-render-litestream-r2.md`.

**Scripts adicionales incluidos en la rama** (read-only; no son la fuente de ninguna cifra de ADR 003):

- `analisis_gap_direccional.py` — el de la medición central (v2).
- `cobertura_auditoria.py` — cobertura post-T_0 de las tablas de auditoría y distribución de régimen.
- `analisis_ic_icir.py` — **incluido solo por referencia** (ADR 002 §2): su lag de Newey-West sigue en **95**, desactualizado frente a la cadencia real de **26** que fija ADR 002 v2.0. Ninguna cifra de ADR 003 sale de ese script; no usarlo para el P0.
- `analisis_percentiles_v2.py` — estratificación por percentil (base del descarte de `ms_v2`).

## 3. Cómo reproducir

Read-only: el script abre la DB en modo `ro`/`immutable` y no escribe nada.

```
python analisis_gap_direccional.py --db data\vault_v2_cloud.db
python cobertura_auditoria.py --db data\vault_v2_cloud.db
```

**Corte de datos**: DB de producción restaurada de R2 (`data/vault_v2_cloud.db`), última señal **2026-11-30 14:13 UTC**. La DB **crece**: un restore posterior da otros números. Toda medición es reproducible solo contra este corte — por eso el script lo imprime.

La DB no está en el repo (`data/` está en `.gitignore`) y **no forma parte de este paquete**. Si hace falta reproducir los números en vez de solo auditar el método, solicitarla explícitamente.

## 4. Resultado central

| Métrica | Valor |
|---|---|
| gap transversal por ciclo | **+0,0648 %/ciclo** (= 0,0154 %/señal) |
| SE (Newey-West, lag 26) | 0,1880 % · t = 0,3445 · **p = 0,7305** · n = 613 ciclos |
| Bootstrap por bloques (27, 5000 reps, seed 20261130) | IC95 % **[−0,281, +0,468]** · P(≤0) = 0,330 |
| Sensibilidad al lag (13/26/52/95) | p = 0,725 / 0,730 / 0,650 / 0,540 |
| Sensibilidad al drift del lookup (≤30 / ≤60 min) | gap = +0,0626 / +0,0545 % · p = 0,742 / 0,775 |
| **Nula correcta** (permutación intra-ciclo, 200 semillas) | z = 0,777 · **p = 0,184** |
| MDE al 80 % | 0,5267 %/ciclo = **0,1249 %/señal** vs break-even 0,05 %/señal |
| Veredicto del gate | **INCONCLUSIVO_POR_MUESTRA** |

**Descomposición del P&L bruto (+680,73 pp):**

| Componente | Valor | % |
|---|---|---|
| Exposición de mercado (beta del ciclo) | +595,48 pp | **87 %** |
| Alpha transversal (residuo) | +85,25 pp = 0,0157 %/señal | 13 % |

Punto estimado del componente de skill: **2,5× por debajo del mejor escenario de costos** (0,040 % round-trip). El sesgo agregado **no** predice el mercado (`mkt_c = a + b·stance_c`: b = −0,203, p = 0,513; Spearman −0,041). El estimando **cambió de signo** entre ventanas de 14 días (−0,082 → −0,032 → +0,322).

**Horizontes medidos** (cadencia real en cascada: 26,9 ciclos/día pipeline → 24,8 con resolución 24h → **15,02 con gap definido**):

| Objetivo | Ciclos | Fecha estimada |
|---|---|---|
| Confirmar un edge del tamaño del break-even (potencia 80 %) | 3.827 (×6,2) | 2027-07-05 |
| Descartar el break-even por intervalo de confianza | 1.873 (×3,1) | 2027-02-25 |

## 5. Autocríticas del autor (ya incorporadas al script y a los ADRs)

Se documentan porque condicionan cómo leer los números:

1. **Unidades mezcladas en el gate de potencia**: el MDE *por ciclo* se comparaba contra un break-even *por señal* (factor ~2). Corregido con una conversión **medida** (`factor_senal = 0,2372`), no supuesta.
2. **El gate de potencia retornaba antes de evaluar la significancia** y podía anular un resultado significativo. Detectado con mocks: con alpha plantado de 0,08 %/señal (6× el break-even, p < 0,000001) devolvía "inconclusivo". Orden corregido; **no cambia el veredicto de producción** (p = 0,7305).
3. **La nula de signos i.i.d. no era la nula del estimando**: destruye la exposición de mercado, y hacía parecer edge lo que era beta ("bot 680,73 pp > p95 355,93 pp"). Reemplazada por permutación intra-ciclo.
4. **La sensibilidad al drift se calculaba pero no se imprimía**: el control pre-registrado era invisible. Ahora se imprime.
5. **Estimación propia de horizonte corregida por medición**: la estimación a mano ("~3 años / 2029") asumía `factor_senal ≈ 0,46`; el valor medido es 0,2372 y el horizonte real es **~214 días / 2027-07-05**.

**Validación**: el script fue validado contra tres DB sintéticas con alpha plantado (0,00 % / 0,08 % / 0,30 %): no inventa alpha cuando no hay, y lo detecta con p < 0,000001 cuando hay. Semilla fija (20261130) → mismo resultado sobre el mismo corte.

## 6. Lo que NO se está afirmando

- **No** se afirma que el score no tenga poder predictivo direccional. El punto estimado no lo muestra, pero el IC95 % [−0,281, +0,468] %/ciclo **no excluye** un efecto del tamaño del break-even (0,2108 %/ciclo).
- **No** se afirma nada por activo: HYPE (+215,22 pp = 0,443 %/señal) es el único por encima del break-even por señal, pero elegir activos por su resultado medido es post-selección y la inferencia por activo no tiene potencia.
- **No** hay nada sobre ejecución real: el P&L es de señales validadas; el pipeline no tiene capa de ejecución.
- El estimando cubre **~45 % de las señales**: los 403 ciclos de un solo lado (que concentran ~55 % de las señales) no aportan nada a él — su contribución al residuo es algebraicamente cero.

## 7. Advertencia operativa

Este paquete está en una **rama**, no en `main`. El merge a `main` dispara el auto-deploy de Render (`litestream restore` → `replicate` → scheduler) y reinicia el contenedor **en pleno DATA FREEZE** (T_0 = 2026-10-19 18:00 UTC). No mergear hasta el cierre del freeze.

## 8. Integridad de los archivos

| Archivo | Git blob SHA-1 |
|---|---|
| `decisiones/002-reconciliacion-n-muestra.md` | `259160ac20aa913fd76bc27f4143731ff1146e46` |
| `decisiones/003-gap-direccional-alpha-vs-beta.md` | `d26b3dd75505698763526b1b29e098201e3516c8` |
| `analisis_gap_direccional.py` | `f029d264e0a82bcce388b89e7d4248013783d1ff` |
