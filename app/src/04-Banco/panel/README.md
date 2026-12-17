# Panel del Banco P04

[Abrir el panel público](https://banco-evo.tailc3d68f.ts.net/panel/) · [QR de la clase](../evidencias/QR-panel.svg) · [Prueba de relevo](../EVIDENCIAS.md#c5--copia-de-seguridad)

El panel está en el equipo de respaldo, fuera del equipo principal. Se consulta en la misma URL aunque cambie el servidor que lleva el libro. Cada cinco segundos pregunta a la pasarela por las cuatro rutas públicas. Los navegadores leen el último resultado, por lo que abrir la página en clase no multiplica esas consultas al Banco.

## Qué se puede comprobar

- El estado y el tiempo de respuesta de `/salud/listo` se miden desde la pasarela. El recorrido no incluye la conexión a internet de quien abre el panel.
- El historial conserva hasta 180 muestras en memoria, unos quince minutos. «Relevos observados» muestra el primer éxito identificado en el otro servidor. La hora puede retrasarse respecto al inicio de las réplicas.
- `/metricas` devuelve los contadores de un proceso. Una cifra menor tras actualizar puede deberse a que ha respondido otro proceso. Los errores HTTP observados por la pasarela se cuentan por separado.
- Un circuito cerrado permite llamadas. Su estado corresponde a las últimas operaciones del proceso, sin probar de nuevo cada dependencia.
- En la vista privada, los ponentes ven importes, fechas y tipos de movimiento, sin titulares, identificadores ni números de cuenta. Con EVO activo se identifica la última copia verificada y su antigüedad. Con el respaldo activo se intenta una lectura local de solo lectura. Si no es posible verificarla, se identifica el último corte disponible.

## Separación de acceso

`private_reader.py` se ejecuta sin red, con los datos del respaldo y las sesiones montados en modo de solo lectura. Escribe un resumen acotado en un directorio de intercambio. `host.py` solo recibe el resumen, sin acceso a las bases ni al socket de Docker. La respuesta pública se construye a partir de una lista de campos permitidos.

La vista de ponentes requiere una credencial independiente y una sesión de seis horas. El acceso se entrega por separado. El secreto nunca forma parte de la URL. El servidor solo guarda su huella. Reiniciar el proceso del panel invalida las sesiones. Para revocar el acceso del archivo de ponente hay que rotar la credencial y reiniciar el proceso.

## Reproducción en un entorno propio

Se necesita Python 3.11 o posterior. El directorio web contiene `host.py`, `index.html`, `private.html` y una huella SHA-256 generada por el operador en `access.sha256`. El lector necesita `/state`, `/sessions` y una salida de escritura en `/publish`. El servidor web monta esa salida en modo de lectura. `start.sh` documenta los dos contenedores del despliegue. Requiere la imagen local del Banco y la estructura de directorios del coordinador. No arranca ni detiene las réplicas.

El proceso HTTP escucha exclusivamente en el bucle local, puerto 18093. Tailscale Funnel publica la ruta `/panel`. La raíz de la API mantiene su proxy independiente al puerto 18082.

Desde esta carpeta, `python -m unittest -v test_host test_reader` ejecuta las pruebas aisladas de estado, integridad, acceso e historial. No requieren claves ni conexión al banco real. La captura de la ronda final corresponde a la intervención del profesor y se guarda aparte.
