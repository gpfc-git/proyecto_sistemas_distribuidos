# Control de entrega · P08 · 16 de diciembre

La revisión verificada en Azure es `7fce239`. La revisión de `main` incorpora además la PR #101 en `043f00c`. **Cumplido** significa evidencia suficiente para la condición indicada, en el entorno de la columna de prueba. **Parcial** indica cobertura incompleta y **pendiente**, que falta acreditar el resultado. Riesgo cualitativo de perder puntos, sin asignar penalizaciones que el profesor no ha publicado. J = Jorge, M = Miguel, P = profesor, C = responsables del repositorio común.

**Fuentes.** E = PE3_Enunciado.docx, R = PE3_Reglas_de_juego.docx, T = PE3_Plantilla_Defensa_20x20.pptx, D = PE3_Presentacion_Diapositivas.pdf, F = [ficha P08](../../../docs/fichas/P08_emergencias.md), también en PE3_Fichas_8_grupos.docx. O = [OpenAPI](../../../docs/contratos/P08_emergencias.openapi.yaml). G = [CONTRIBUTING](../../../CONTRIBUTING.md). Los originales de Blackboard corresponden a la convocatoria del 18 de diciembre. Las pruebas abreviadas llevan el prefijo `test_` y están en [tests](../../../tests). [Registro de ejecución y trazabilidad](EVIDENCIAS.md).

## Obligaciones del servicio

| Exigencia y fuente | Implementación | Prueba o registro | Estado | Riesgo | Acción y responsable |
|---|---|---|---|---|---|
| F · misión y reto. Priorizar lo grave ante un pico | cola.py, reservar | critico_pasa_delante_de_500_leves, antiguedad_y_desempate_por_orden_de_insercion | Cumplido | Bajo | J enseña la primera y segunda reservas |
| F · endpoints, O POST /v1/incidentes. Ciudadano o servicio, ubicación y descripción de 1–200, gravedad entera 1–5, 201 con id y estado | modelos.py, http_incidentes.py, dominio.py | autenticacion_y_rol_del_alta, cuerpo_invalido, creacion_persiste_incidente_y_cola | Cumplido | Bajo | J contrasta con conformidad oficial |
| F y O GET /v1/incidentes/{id}. Creador o inspector, cuatro estados | dominio.py y repositorio.py | consulta_por_propietario_o_inspector, auditoria_clasifica_los_cuatro_estados | Cumplido | Medio | J explica que lectura admite cuatro estados, el flujo real aún no completa asignaciones |
| F y O GET /v1/panel. Inspector, abiertos por gravedad y media | panel.py | acceso_panel, panel, ciclo_real_panel_outbox_y_auditoria | Cumplido | Bajo | M prepara vista autorizada para defensa |
| E §3. Vivo sin dependencias, listo 200 o 503 con base inaccesible, info con versión, métricas RED | app/main.py, proteccion.py | salud_y_metricas_comunes y cuatro 200 vía nginx en Azure | Cumplido | Bajo | M distingue lectura por proceso y panel externo |
| E §3. Bearer RS256 en /v1, claves públicas en caché | web.py, autenticacion.py | jwks_rotacion_solapada_caida_y_caducidad, panel_jwks_durante_caida, P01 real | Cumplido | Medio | M muestra límite de caché fría y rotación local |
| E §3. Idempotency-Key en altas, replay, 409 al variar entrada | dominio.py, app/comun/idempotencia.py | idempotencia_y_conflicto, idempotencia_concurrente, rollback_del_alta_y_reintento | Cumplido | Bajo | J conserva clave, cuerpo y sujeto |
| E §3, O errores. JSON, 400, 401, 403, 404, 409, 429 y 503 con espera en los dos últimos | RutaIncidentes, app/main.py, nginx.p08.conf | base_ocupada_devuelve_503_y_permite_reintentar, 429_y_registro_json_comunes. La PR #101 acredita [JSON y Retry-After en los 429 locales del proxy](EVIDENCIAS.md#respuesta-429-con-nginx-real) | Parcial | Medio | J verifica conformidad en la revisión que se evalúe y consulta a C sobre los errores comunes |
| E §3. 20 peticiones/s por sub por defecto | app/comun/proteccion.py y nginx por IP | 429_no_acepta_el_alta_y_permite_reintentar_la_misma_clave. Cubeta por proceso con ráfaga 40 | Parcial | Alto | M y C acuerdan cuota global y tolerancia de ráfagas |
| E §3. Plazo 2 s, reintento exponencial de operaciones idempotentes, circuito por dependencia | transporte.py, integraciones.py, worker.py, outbox.py | hospital_circuito_y_recuperacion, renovacion_token_por_plazo_caida_y_401. Timeout HTTPX por operación de E/S, circuitos P06 y P02 locales, P01 usa caché | Parcial | Medio | M acuerda plazo total y tratamiento de P01 |
| E §3 y F eventos. Sobre con id, tipo, origen, fecha, datos. Acuse y deduplicación | eventos.py, outbox.py, app/main.py | outbox_recupera_identificador_y_destino_descarta_repetidos. El receptor común omite exigir fecha | Parcial | Medio | C corrige validación. M acredita buzón real |
| F · eventos. Consumir eventos de negocio | al_recibir_evento | F declara ninguno. Se conserva POST común | No aplicable | Bajo | J muestra contrato |
| E §3. JSON a stdout y propagación X-Request-Id | registro.py, proteccion.py, transporte.py, nginx | 429_y_registro_json_comunes y log upstream. El trabajo asíncrono genera otro ID cuando carece de contexto | Parcial | Medio | M correlaciona incidente y evento, acuerda traza extremo a extremo |
| F · integridad. Cada gravedad 5 asignada o escalada en menos de 5 s | cola.py, vigilante.py | contencion_sqlite_impide_escalar_a_tiempo y dos series de candidata con 4 de 32 a partir de 5 s desde POST | Parcial | Alto | J y P fijan origen y acuse. M conecta el canal autorizado |
| F · integridad, E §6. Ningún incidente perdido y auditoría de inspector | repositorio.auditoria, /v1/auditoria | demo local 501 = 1 + 500 + 0, restauración con 3, Azure vacío. Falta contraste de IDs y totales de rondas | Parcial | Alto | J y P concilian altas únicas y auditoría tras cada ronda |
| F · degradado frente a O POST. Persistir y reintentar sin rechazar por caída de Hospital, ficha 202 | worker.py y dominio.py | demo con tres timeouts, mismo id y 201. OpenAPI publica 201 | Parcial | Alto | J plantea decisión escrita a P antes de modificar la respuesta |
| F · dependencias. Consultar camas y asignar P06 | integraciones.asignar y outbox | Camas y aviso posterior verificados en local. Hospital se encarga de los ingresos | Parcial | Alto | M y P06 verifican recepción real, confirmación correlacionada de asignación y alcance con el profesor |
| F · dependencias. Aviso prioritario incidente.asignado a P02 | integraciones.py, outbox.py | asignacion_y_outbox_en_la_misma_transaccion y receptor simulado | Parcial | Alto | M y P02 prueban dos envíos y una entrega |
| F · dependencias. P01 emite token de servicio | transporte.py | 16/12 Azure, emisión y JWKS 200, firma, vigencia y rol | Cumplido | Bajo | M conserva evidencia agregada |
| E §5, README · cargador. Dos API tras nginx :80, Compose, catálogo ciudad.json | compose.yaml + compose.p08.yaml, web.py | despliegue confirmado, cinco contenedores, dos healthy. La orden requiere override de equipo y entorno privado | Cumplido | Medio | M deja al profesor la orden de DESPLIEGUE.md |
| E §5. Máquina asignada en la cuenta del profesor, 2 vCPU y 4 GB | VM Azure P08 | Ubicación y dirección verificadas. Falta acreditar adscripción y recursos | Parcial | Medio | M confirma máquina admitida y visibilidad desde la ciudad |
| E §§5–6, R8–9, F sonda. Servicio activo desde el 14 a las 09:00 hasta fin de defensas, GET listo cada 2 s | nginx y salud | capturas puntuales y despliegue. F repite la misma ruta dos veces | Parcial | Alto | M pide series al profesor, evita cambios durante las rondas |
| R1–7,10–13. Solo profesor prueba la ciudad, datos sintéticos, secretos fuera de Git, incidencias graves comunicadas | ensayos en red aislada, archivo privado y scripts P08 | ensayo HA y revisión acotada del historial. Comunicaciones y custodia requieren control humano | Parcial | Alto | Ambos preservan aislamiento, P recibe incidencias graves |
| R14–15. Evidencia propia, saber explicar todo uso de IA | DEFENSA.md y ESTUDIO.md | guion y preguntas preparados | Parcial | Alto | Ambos ensayan sin asistente y validan cada cifra |

## Diez hitos obligatorios · E §4 y D página 11

El estado incluye la prueba del hito. Falta reunir las capturas auténticas que exige E §4 incluso donde la función está probada. Las referencias siguientes permiten obtenerlas. Una transcripción en Markdown y una captura son evidencias distintas.

| Requisito | Componente y revisión | Evidencia verificable | Estado | Riesgo | Cierre y responsable |
|---|---|---|---|---|---|
| H1 S2/S7 · plazos, espera, repetición | dominio.py, transporte.py `4c33b21` | replay_y_conflicto_con_escritor_activo, 0,0085 s histórico | Parcial | Medio | J captura replay y M documenta plazo |
| H2 S3/S4/S7 · conformidad sin sesión en memoria | dominio.py, web.py `916beff` | openapi_publica_seguridad_y_codigos_del_contrato | Parcial | Alto | J añade salida del conformidad.py del profesor |
| H3 S5/S6 · concurrencia sin carreras | cola.py `5f14612`, inicializacion.py `4bc7a73` | reservas_simultaneas_son_exclusivas, 60/60 arranques | Parcial | Bajo | J adjunta captura de las pruebas |
| H4 S8 · entrega tras caída sin efecto duplicado | outbox.py `4c33b21` | acuse perdido en simulación y mismo ID | Parcial | Alto | M captura entrega P02 |
| H5 S9 · copia, réplica o justificación CAP | pruebas/copia_sqlite.py `34ad1c5` | restauración 3 incidentes, copia Azure íntegra | Parcial | Medio | M captura restauración y documenta acceso ante pérdida de host |
| H6 S10 · dos API, 429, circuito y degradación | nginx.p08.conf `7fb02eb` y `043f00c`, worker.py | Dos series de 10/10 ensayos de continuidad, caída simulada y 341 respuestas 429 locales con 16/16 sondas 200 en nginx real | Parcial | Alto | Ambos documentan carga oficial y cuota agregada por sujeto |
| H7 S11 · arranque con una orden, salud, reinicio | compose.p08.yaml `7fce239` | cinco activos, dos healthy, recuperación local y reinicio completo | Parcial | Bajo | M captura compose ps sin secretos |
| H8 S12 · analítica **o** lotes | panel.py `916beff` | panel y ciclo_real_panel_outbox_y_auditoria | Parcial | Bajo | M captura abiertos y media. El panel satisface la alternativa analítica |
| H9 R4 · RED, registros, una alerta | vigilante.py, registro.py `7fce239` | log critico_escalado. Falta evidencia del panel durante ataque y recepción de alerta | Parcial | Alto | M acredita aviso y captura durante ronda |
| H10 R5 · CI y prueba de caos propia | pruebas/ensayar_replicas.sh `8dfc51b` | dos checks de PR 92 y HA local | Parcial | Medio | J adjunta insignia y captura de CI de entrega |

## Entrega obligatoria y coordinación

| Requisito y procedencia | Soporte | Evidencia | Estado | Riesgo | Acción y responsable |
|---|---|---|---|---|---|
| E §10, F inicio, R cabecera. Claves antes del 7, aceptación y preparación antes del 11 | acceso SSH, historial | Hay acceso e histórico local, falta constancia de las fechas exigidas | Parcial | Medio | Ambos recuperan justificante si existe |
| E §§6–7. Ensayo del 11 con cambios e informe | EVIDENCIAS.md | registro local del día y cambios posteriores, informe oficial ausente | Pendiente | Alto | J solicita informe, hora y captura |
| E §§6 y 9. Ventana de una hora 14–17 entre 09 y 21 y final del 18 | sonda externa e integridad.py | faltan informes de ciudad. El muestreo local del despliegue observó 16 fallos consecutivos y 10,229 s hasta el siguiente HTTP 200 | Pendiente | Alto | P facilita datos, M incorpora resultados y J concilia |
| E §7, G §§5–7. Privado, profesor invitado, aprobación independiente, CI y etiqueta pe3-final | repositorio compartido | PR #92 y #101 fusionadas. PR #100 abierta | Parcial | Alto | Ambos verifican acceso, revisión y tag coordinado con C |
| E §§2,7. Actualizar contrato si se amplía | OpenAPI P08 | Se usan rutas oficiales. Sin ampliaciones a publicar en este cierre | No aplicable | Bajo | J consulta a C y P si se aprueba 202 |
| E §§7–8, T 1–20. PDF en Blackboard antes del viernes 18 a las 09:00 | DEFENSA.md y presentación | estructura 20 × 20, QR y guion. Faltan datos de ronda y justificante | Parcial | Alto | Ambos revisan, exportan y comprueban subida |
| E §8. Informe en directo, diez cada uno, preguntas tres minutos | guion y ESTUDIO.md | pendiente de ejecución individual | Pendiente | Alto | Ambos cronometran y defienden |

**Acuerdos**. El buzón concreto, la referencia de ingreso y el mecanismo de acuse se negocian en [INTERFACES.md](INTERFACES.md). **Mejoras opcionales**. PostgreSQL, redundancia de host, réplica de datos adicional, cronometraje de una restauración y cómputo por lotes adicional son opciones técnicas. E §4 admite copia en H5 y panel en H8. Un canal operativo de alerta sí requiere evidencia por R4.
