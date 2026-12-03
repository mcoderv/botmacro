# decisiones/002-reconciliacion-n-muestra.md — Reconciliación de §4.2 y puerta de decisión de `ms_v2`

**ADR** — Architecture Decision Record. Documenta una decisión técnica de MACRO2 y sus consecuencias. NO se modifica retroactivamente. Si la decisión cambia, se crea un nuevo ADR que apunte a este.

**Estado**: Propuesto (pendiente de OK explícito del dueño del proyecto)
**Fecha**: 2026-12-03
**Versión**: **v2.0** — corrige la aritmética de cadencia, el lag de Newey-West, el piso de datos y la definición del MDE de la v1.0 (2026-11-30), que **nunca fue aceptada** y por lo tanto no se modifica retroactivamente: esta es la versión que se somete a aprobación.
**Relacionado**: `decisiones/000-render-litestream-r2.md`, `decisiones/001-filtro-regimen-long.md`, `decisiones/003-gap-direccional-alpha-vs-beta.md`, `ESTADO.md`, `docs/spec-ms-v2-MACRO2.md` (§4.2, §4.3, §6).

## Registro de versiones

| Versión | Fecha | Cambio |
|---|---|---|
| v1.0 | 2026-11-30 | Redacción original (Propuesto, nunca aceptado) |
| **v2.0** | **2026-12-03** | Correcciones: (a) cadencia real de ciclos y de señales; (b) lag de Newey-West 95 → 26; (c) piso de datos recalculado desde el SE medido, con fechas; (d) MDE como guardián explícito del veredicto; (e) el objeto de medición del freeze pasa a ADR 003; (f) la puerta de `ms_v2` queda declarada superada por medición |

## Contexto

`docs/spec-ms-v2-MACRO2.md` §4.2 fija el tamaño de muestra requerido para validar `ms_v2`, pero su aritmética **no reconcilia consigo misma** y admite lecturas que difieren en un factor ~96.

Texto relevante (§4.2, congelado desde T_0):

> Para IC = 0.05 con p<0.05 y potencia 80%: **3,134 muestras independientes requeridas**.
> Factor de traslape L = 24h / 15min = 96. **N_efectivo ≈ N_total / L**.
> Con ~80 señales/día y ρ_crypto ≈ 0.75: **~155 días operativos**.

El problema: "3,134" es el tamaño muestral de la fórmula estándar `n = (z_{α/2} + z_β)² / IC² = (1.96 + 0.84)² / 0.05² ≈ 3,136` para un **número de observaciones independientes**. Pero a continuación el texto aplica el factor de solapamiento `L = 96` — que es un factor entre observaciones de **15 minutos** — y luego razona en términos de **señales por día**. Son tres unidades de conteo mezcladas.

### Corrección de la v1.0: la cadencia real estaba mal

La v1.0 afirmaba "~30,8 ciclos/día" y "~151 señales/día". **Ambos números eran incorrectos**, y el error era el mismo: dividir un total que incluye el período *in-sample* por un denominador de días *out-of-sample*.

Cadencia real medida sobre el corte del 2026-11-30 (día 42 del freeze):

| Magnitud | Valor | Nota |
|---|---|---|
| Ciclos registrados en **toda** la DB | 1.294 | incluye 168 ciclos pre-T_0 (in-sample) |
| **Ciclos post-T_0** | **1.126** | 1.126 ÷ 41,8 días = **26,9 ciclos/día** ← cifra correcta |
| Ciclos con resolución a 24h | 1.016 | **24,8 ciclos/día** |
| Ciclos con gap definido (ambos lados) | 613 | **15,02 ciclos/día** ← ritmo real del estimando |
| Señales registradas en toda la DB | 6.369 | incluye 766 pre-T_0 |
| **Señales post-T_0** | **5.603** | 5.603 ÷ 41,8 días = **134,0 señales/día** ← cifra correcta |

La v1.0 llegaba a 30,8 dividiendo 1.294 (ciclos totales, con IS) por 41,8 días (solo OOS), y a 151 usando el total de señales del reporte de Telegram, que **mezcla IS + OOS**. Ambas cifras están corregidas arriba.

**La cascada importa**: cada etapa de filtrado baja el ritmo. 26,9 ciclos/día del pipeline → 24,8 que resuelven a 24h → 15,0 que tienen ambos lados y por lo tanto definen el estimando. Cualquier proyección de horizonte debe usar **15,02 ciclos/día** para el estimando transversal, no los 26,9 del pipeline.

### Consecuencia operativa

El criterio de tamaño de muestra es la **puerta** que decide qué se puede afirmar. Si esa puerta está mal definida, cualquier resultado puede justificarse en ambas direcciones a posteriori — que es exactamente el modo de fallo que destruye una validación OOS.

## Decisión

### 1. Lectura vigente

Se adopta la **Lectura C**: la unidad de observación es el **ciclo**, y el test de hipótesis es el **pareado sobre IC diarios con Newey-West** que ya prescribe §4.3 ("t pareado sobre IC diarios", H_0: `IC̄_v2 − IC̄_legacy ≤ 0`, rechazo si `t_NW > 1.96`).

Motivos:
- Es la única lectura **coherente con §4.3**, que es donde el spec define el test que se ejecutará.
- Newey-West ya corrige la autocorrelación por solapamiento, de modo que el factor `L = 96` **no debe aplicarse dos veces** (es lo que convierte el requisito en 23 años).
- La Lectura A aplica un factor de solapamiento de 15 minutos a una serie que ya es diaria.
- La Lectura B razona en unidades de señal cuando la unidad del IC es el ciclo.

### 2. Definiciones operativas

| Símbolo | Definición | Valor |
|---|---|---|
| `N_ciclos` | Ciclos post-T_0 con los dos lados presentes (para el estimando transversal) | se recalcula por corrida |
| `T_días` | Días con al menos un ciclo elegible | se recalcula por corrida |
| `IC_t` | ρ de Spearman transversal entre los scores del ciclo y el retorno a H | H ∈ {4h, 8h, 24h} |
| `IC̄` | Media de los IC **diarios** (media de los IC de ciclo del día) | §4.3 |
| `ICIR` | `IC̄ / σ(IC)` sobre la serie diaria | §4.1 |
| `lag` de Newey-West | **26**, no 95 (cadencia real ~53 min/ciclo ⇒ 24h ≈ 27 ciclos solapados) | §4.2 **corregido en v2.0** |
| Sensibilidad del lag | {13, 26, 52, 95} reportada en toda corrida | obligatoire |
| `MDE` | `(z_α + z_β) × SE_NW`, **en las unidades de la pregunta** | se reporta en cada corrida |

**Sobre el lag = 26**: la v1.0 heredó `L − 1 = 95` del spec, que asume ventanas de 15 minutos. La cadencia real medida es de ~53 minutos por ciclo, con lo que 24h abarcan ~27 ciclos solapados: el lag correcto es 26. La sensibilidad {13, 26, 52, 95} se reporta siempre, y en el P0 el resultado fue robusto en todo el rango (p entre 0,54 y 0,73).

### 3. Piso de datos: derivado del SE medido, no de un N nominal

La v1.0 fijaba "N ≥ 3.134 **y** T ≥ 102 días" como piso universal. **Eso era incorrecto**: 3.134 es el n requerido para un IC de 0,05 con observaciones independientes, y deja de ser el número correcto en cuanto la pregunta cambia o se usa Newey-West sobre la serie de ciclos.

**Regla vigente**: *el piso de datos de cada pregunta es el n que el SE medido en esa corrida necesita para alcanzar el MDE relevante.* En toda corrida se reporta, además del resultado:

- el **SE medido** del estimando,
- el **MDE** al 80 % de potencia **expresado en las unidades de la pregunta** (por ciclo / por señal — la conversión se mide, no se supone; ver ADR 003 §2),
- el **n de ciclos y la fecha** que harían falta para ese MDE,
- y, por separado, el n y la fecha que harían falta para **descartar** el umbral de negocio por intervalo de confianza.

**Horizontes medidos al 2026-12-03** (corte del 2026-11-30, estimando transversal):

| Objetivo | Ciclos | vs. actual | Fecha estimada |
|---|---|---|---|
| Confirmar un edge del tamaño del break-even (potencia 80 %) | 3.827 | ×6,2 | 2027-07-05 |
| Descartar el break-even por IC | 1.873 | ×3,1 | 2027-02-25 |
| Referencia: puerta de `ms_v2` (IC diario, NW) | 3.134 | ×4,4 | ~2027-01-29 |

Estos horizons se recalculan en cada corrida con la cadencia y el SE de esa corrida.

**Medición del poder**: si el MDE (en las unidades de la pregunta) **supera** el umbral de negocio, el resultado se reporta como **NO CONCLUYENTE POR MUESTRA** — nunca como "no hay edge". Si el MDE no lo supera y el efecto no aparece, el veredicto sí es "no hay edge", y es una afirmación con respaldo.

### 4. Puertas de decisión de `ms_v2` — superadas por medición

Las puertas que la v1.0 fijaba para adoptar `ms_v2`:

1. **§6.1** `ICIR(ms_v2) > ICIR(legacy)` sobre la serie diaria, con test pareado NW que rechace H_0.
2. **§6.2** `HR_direccional (FUERTE v2, 24h) > 55%`.
3. **§6.3** `Profit_Factor (FUERTE v2, 24h) > 1.2`.

**Se conservan como registro histórico**, pero la decisión que guardaban **ya está resuelta por medición**: `ms_v2` quedó descartado (HR 47,5–49,5 %, PF 0,81–0,89 en 24h; IC transversal superior al legacy pero bajo el umbral). El freeze ya no espera la apertura de esta puerta: la pregunta vigente es la de alpha/beta, que define **ADR 003**.

**Sobre el umbral de §6.2/§6.3**: el spec los define sobre la clase FUERTE con umbrales **empíricos por percentil rodante** (P_85 sobre los últimos 30 días, §5.1), pero `C4_SENIAL_VALIDATOR.py` clasifica con umbrales **absolutos fijos** (`|macro_score_v2| ≥ 4` → FUERTE, `≥ 2` → MODERADA). Para que la puerta sea medible sobre la serie ya capturada, la medición de §6.2/§6.3 debe hacerse **recalculando los estratos por percentil sobre la distribución observada**, no leyendo la etiqueta `calidad_senal_v2` tal como está. Esta divergencia entre spec y código queda registrada aquí; corregirla en `C4` sería un cambio de lógica **prohibido durante el freeze** y se difiere a un ADR posterior.

### 5. El objeto de medición del freeze vive en ADR 003

La pregunta que el freeze realmente responde —"¿el score tiene poder predictivo direccional o el P&L es beta?"— no es la del §4.2/§4.3 (que compara dos versiones del score entre sí). Su estimando, su nula, su conversión de unidades, sus gates y su horizonte están definidos en `decisiones/003-gap-direccional-alpha-vs-beta.md`. Este ADR sigue rigiendo **cómo se declara un resultado** (piso de datos, MDE como guardián, "no concluyente por muestra" ≠ "no hay edge"); el ADR 003 rige **qué se mide**.

### 6. Fechas

| Hito | Fecha |
|---|---|
| T_0 (inicio del freeze) | 2026-10-19 18:00 UTC |
| Hoy (día 45) | 2026-12-03 |
| Piso para **descartar** el break-even (1.873 ciclos) | ~2027-02-25 |
| Piso histórico de la puerta `ms_v2` (3.134 ciclos, superada) | ~2027-01-29 |
| Horizonte "ideal" del freeze (155 días) | 2027-03-23 |
| Piso para **confirmar** un edge (3.827 ciclos) | ~2027-07-05 |

### 7. Corrección documental asociada

`docs/data-lineage.md` §7 usa el literal `1729360800` como "Unix timestamp de T_0". Ese valor corresponde a **2024-10-19 18:00 UTC** — un año de desfase. El valor correcto es `1792432800` (el que ya usa `evaluar_nube.py` y el que usa `analisis_ic_icir.py`). La corrección del literal se difiere al cierre del freeze, porque `docs/data-lineage.md` está marcado como congelado junto al spec.

## Consecuencias

### Positivas
- La puerta de decisión queda operativa, auditable y verificable con las herramientas de solo lectura ya disponibles.
- Se cierra el principal riesgo de gobernanza del experimento: un criterio de muestra ambiguo permite racionalizar cualquier resultado a posteriori.
- El MDE reportado en cada corrida hace explícito qué tamaño de efecto la muestra actual puede y no puede detectar.
- El piso de datos deja de ser un número nominal heredado del spec y pasa a derivarse del SE medido: es re-derivable, auditable y no depende de una fórmula que el propio spec no reconcilia.
- La divergencia spec↔código sobre umbrales absolutos vs percentiles queda documentada antes de que afecte a una decisión.

### Limitaciones / Riesgos (aceptados)
- La cadencia observada puede variar con la disponibilidad de la API; el piso se recalcula con la cadencia real de cada corrida.
- Si el regime engine falla y `regime_state` queda en UNKNOWN, el ciclo se descarta para el IC transversal (queda registrado en el diagnóstico de cobertura). Hoy el régimen está degenerado (RANGE 97,6 % / UNKNOWN 2,4 %).
- La medición de §6.2/§6.3 por percentil recalculado no es la misma que la etiqueta persistida en `senales_validadas`; la comparación con reportes históricos exige recalcular, no leer la etiqueta.
- La proyección de horizonte asume que el SE escala como 1/√n y que la cadencia de ciclos elegibles se mantiene. Si la proporción de ciclos con ambos lados cae, el horizonte se alarga.
- Este ADR **no modifica** `docs/spec-ms-v2-MACRO2.md`: el spec está congelado. Este documento fija la interpretación operativa; cualquier cambio al texto del spec requiere un ADR posterior al cierre del freeze.

## Alternativas consideradas
- **Usar la lectura A (300.864 ciclos, ~23 años)**: descartado — hace la validación OOS terminablemente inalcanzable y desactiva el proyecto.
- **Usar la lectura B (129 efectivos)**: descartado — la puerta se cerraría antes de tener muestra, que es el error opuesto.
- **Esperar a que el freeze termine sin fijar la definición**: descartado — dejaría la puerta abierta a interpretación post-hoc.
- **Adoptar ms_v2 sin medir el IC/ICIR**: descartado — el criterio #1 de adopción es explícito y hoy no está medido.
- **Mantener el piso nominal de 3.134 ciclos como universal** (v1.0): descartado — es correcto para una pregunta concreta (IC diario con NW) y falso para las demás; la v2.0 lo conserva solo donde aplica y lo reemplaza por el SE medido en el resto.

## Referencias
- Metodología y criterios de adopción: `docs/spec-ms-v2-MACRO2.md` §4, §5, §6
- Estado del proyecto y freeze: `ESTADO.md`
- ADR del diagnóstico LONG: `decisiones/001-filtro-regimen-long.md`
- Objeto de medición del freeze: `decisiones/003-gap-direccional-alpha-vs-beta.md`
- Medición: `analisis_ic_icir.py` (read-only), `analisis_gap_direccional.py` (read-only), `report_validator.py` (read-only)
- Construcción de drawdown ordenada (referencia): `evaluar_nube.py` → `drawdown(pnls_ordenados)`
