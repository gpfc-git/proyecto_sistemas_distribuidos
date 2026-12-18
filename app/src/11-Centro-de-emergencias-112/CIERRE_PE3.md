# Cierre PE3 · Equipo 12 · P08 Centro de Emergencias 112

Jorge Tort Soler y Miguel Tort Soler. Plazo ampliado comunicado al equipo: viernes 18 de diciembre de 2026 a las **16:00 CET**. La ficha y el enunciado originales conservan sus fechas históricas.

## Revisión y fuentes

| Referencia | Evidencia |
| --- | --- |
| Aplicación desplegada | `297e6950abfc8fcc0a0b6b0d435c016e533bec5e`, dos API saludables, cinco contenedores activos y HTTP 200 en vivo, listo, información y métricas. [Lectura de Azure y eventos](evidencias-cierre/azure-despliegue-297e695.log) |
| Verificación final | El operador registró SQLite íntegra, Identidad HTTPS con firma RS256 y rol `servicio`, 23 sondas propias sin rachas de fallo, cero críticos y cero 5xx. Hospital y Notificaciones desactivados. [Acta en PR #129](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/129) |
| Rollback anterior | `7fce239` recuperada, cuatro HTTP 200 y 44 sondas propias sin rachas de fallo. El diagnóstico del operador confirmó tres reintentos de nginx hacia otro peer con secuencias `502, 200`, `504, 200` y `502, 200`. El 200 final de la misma petición recuperada deja de activar la regla de error crítico. Los 5xx finales siguen bloqueando. [Eventos y lectura posterior](evidencias-cierre/azure-rollback-7fce239.log) · [Pruebas del clasificador local](evidencias-cierre/nginx-clasificador-local.txt) |
| Suites | 448 generales, con 167 de P08, en `297e695`. Las 455 corresponden a una ejecución local sobre `7acb5b2`, cabeza de #129. Los checks de #129 están en verde. [Log 455](evidencias-cierre/pytest-PR129-local.log) · [GitHub Actions](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/129/checks) |

Los archivos de evidencia de esta carpeta son salidas de prueba, registros saneados y trazabilidad. Los extractos renderizados y las capturas de pantalla se conservan por separado en el paquete de defensa. Los originales privados del respaldo y su verificación permanecen en la VM. Las sondas de despliegue no son las de evaluación del profesor.

## Diez hitos

| Hito | Revisión y evidencia acreditada | Captura o verificación pendiente |
| --- | --- | --- |
| H1 · S2/S7 | `4c33b21`; replay conserva ID y respuesta, cambio de cuerpo devuelve 409 y no duplica el efecto. [Prueba local](evidencias-cierre/verificacion-local-hitos-297e695.log) | Captura literal de la sesión de prueba y de la espera si se muestra backoff. |
| H2 · S3/S4/S7 | `be0c71a`, `916beff`; contrato de rutas de dominio y roles. [Prueba local](evidencias-cierre/verificacion-local-hitos-297e695.log) | Salida del `conformidad.py` de la PE3 y resultado oficial. |
| H3 · S5/S6 | `5f14612`, `4bc7a73`; cola persistente y reservas simultáneas exclusivas. [Prueba local](evidencias-cierre/verificacion-local-hitos-297e695.log) | Captura literal de la prueba de concurrencia. |
| H4 · S8 | `4c33b21`; reentrega con el mismo ID ante acuse perdido en un receptor simulado. [Prueba local](evidencias-cierre/verificacion-local-hitos-297e695.log) | Captura local y, si se autoriza el ensayo conjunto, acuse y entrega única P02. |
| H5 · S9 | `34ad1c5`; copia WAL, restauración con tres incidentes y replay 201. Respaldo verificado en Azure. [Salida local](evidencias-cierre/restauracion-local-297e695.txt) | Captura del acta privada de backup con huella e integridad saneadas. |
| H6 · S10 | `7fb02eb`, `043f00c`; dos réplicas, 429 y vuelta a 200 en Docker local. Recuperación histórica en Azure. [Muestras 429 Docker](evidencias-cierre/nginx-429-docker-local.json) · [Eventos del rollback](evidencias-cierre/azure-rollback-7fce239.log) | Captura del JSON original de reintentos y resultados oficiales de ciudad. |
| H7 · S11 | `297e695`; cinco contenedores y dos API saludables. [Inventario y arranques Azure](evidencias-cierre/azure-despliegue-297e695.log) | Captura literal de los cinco contenedores y cuatro endpoints. |
| H8 · S12 | `916beff`; panel de inspector y agregados. [Panel local con datos sintéticos](evidencias-cierre/panel-local-297e695.txt) | Si se usa Azure, lectura con inspector autorizado sin mostrar su token. |
| H9 · R4 | `084a3bf`; RED, registros JSON y marca local de crítico. [RED en Azure tras el despliegue](evidencias-cierre/azure-despliegue-297e695.log) | Captura del panel durante el ataque oficial y evidencia del acuse de alerta, si existe. |
| H10 · R5 | `8dfc51b`; caos propio aislado y CI de cierre. [Checks de #129](https://github.com/gpfc-git/proyecto_sistemas_distribuidos/pull/129/checks) | Captura literal de Actions y del ensayo Docker propio. |

## Contrato y límites

- El [OpenAPI docente](../../../docs/contratos/P08_emergencias.openapi.yaml) coincide con la copia original y conserva los nueve pares método/ruta. El panel implementa también `pendientes` y `criticos_pendientes`; su documentación opcional está propuesta en el paquete. El contrato de alta publica 201 y la ficha menciona 202 en degradación. El profesor debe resolver la discrepancia. El receptor común de eventos aún valida `id`, `tipo`, `origen` y `datos` sin exigir `fecha`, aunque el sobre oficial la requiere y P08 la emite.
- El vigilante deja una marca persistente de escalado. Bajo contención SQLite se observaron críticos que alcanzaron o superaron cinco segundos desde el POST. El profesor debe acordar el inicio del plazo, la acción operativa y el acuse exigido. [Mediciones](EVIDENCIAS.md#mediciones-de-entrega-bajo-contención-sqlite)
- La cubeta común aplica el límite por sujeto dentro de cada proceso y nginx limita por IP. Falta acreditar una cuota agregada por sujeto al distribuir solicitudes entre réplicas. [Contexto y acuerdos](INTERFACES.md)
- P01 se verificó en Azure. El envío P08 a P06 y P02 y sus reintentos se probaron localmente. P06 ha fusionado el receptor del aviso y gestiona el ingreso. P02 confirmó el acuerdo de evento y su deduplicación. Ambos destinos permanecen desactivados en el P08 desplegado. Falta acordar y comprobar destino HTTPS, autorización, versión servida, acuses y efecto real con el equipo receptor. [Interfaces](INTERFACES.md)

## Entrega formal

- **Jorge y Miguel** incorporan las capturas disponibles, revisan el PDF de 20 diapositivas y conservan el justificante de Blackboard. La defensa dura 6:40 con diez intervenciones cada uno.
- **Profesor** facilita el informe oficial del ensayo del 11 y la serie de la ventana sin aviso. Los resultados de clase y las correcciones locales quedan separados. [Trazabilidad del día 11](evidencias-cierre/ensayo-11-trazabilidad.md)
- **Gonzalo y equipos** verifican repositorio privado, acceso del profesor y coordinación del SHA compartido para `pe3-final`, incluyendo el acta de #129 o su equivalente aprobado. El SHA de la etiqueta y el SHA de Azure son referencias distintas.
