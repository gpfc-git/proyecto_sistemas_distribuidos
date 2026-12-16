# Informe de incidente · Centro de emergencias 112

20 diapositivas de 20 segundos con avance automático. Duración total de 6 min 40 s y tres minutos de preguntas. Usad [PowerPoint](P08-20x20.pptx) para presentar y [PDF](P08-20x20.pdf) para Blackboard. Cada nota oral va también en el PPTX.

**Antes de presentar**. Sustituir en 16–19 los pendientes por las capturas auténticas y cifras del profesor disponibles a la hora de entrega. Conservar explícitamente lo que se conocerá durante la ronda final. Añadir a 3–12 las capturas de hito que se obtengan. Actualizar notas, exportar y comprobar de nuevo el PDF. En 14–15 abrir la sonda real en una segunda pantalla y comentar lo que ocurra, sin simular una caída. El QR solo consulta /info.

## 01 · 0:00 · Jorge Tort · Centro de emergencias 112

**Pantalla** · De la llamada al aviso confirmado · Jorge Tort  ·  Miguel Tort · Sistemas Distribuidos  ·  UDIT  ·  18 diciembre 2026

Somos Jorge y Miguel. Imaginad que llamáis al 112, el móvil pierde cobertura y volvéis a enviar el aviso. Queremos que quede registrado una sola vez y que, si es urgente, pase delante de cientos de llamadas leves.

## 02 · 0:20 · Miguel Tort · ¿Quién confirma cada paso?

**Pantalla** · Ciudadano / 112 / Hospital · P01 autentica / P06 admite / P02 avisa · Azure · Identidad verificada · P06 y P02 pendientes

Identidad acredita quién llama. Nosotros guardamos el incidente y decidimos el orden de atención. Hospital debe confirmar la admisión y Notificaciones avisa a quien llamó. En Azure comprobamos Identidad. Las otras dos conexiones las hemos probado con simuladores.

## 03 · 0:40 · Jorge Tort · Si se pierde la respuesta

**Pantalla** · Misma clave y cuerpo / Mismo ID y código / Otro cuerpo devuelve 409 · 0,0085 s · Replay confirmado con el escritor ocupado · dominio.py · Retención de escritura de 5,2 s · 4c33b21

Guardamos la respuesta junto con el incidente. Si el móvil repite la petición, podemos leer el resultado aunque haya otro escritor. En un ensayo local, la repetición tardó ocho milisegundos y medio. Un alta nueva tuvo que esperar más de cinco segundos.

## 04 · 1:00 · Jorge Tort · El aviso ya existe al responder

**Pantalla** · Ciudadano o servicio / Gravedad de 1 a 5 / Consulta protegida · 201 · Alta persistida · Asignación pendiente · POST /v1/incidentes · OpenAPI P08 · be0c71a

Comprobamos firma, caducidad y rol antes de aceptar el aviso. Un 201 significa que ya hemos creado el incidente. El contrato publica ese código. La ficha pide 202 cuando Hospital falla y queda por acordar cómo detectarlo al responder.

## 05 · 1:20 · Jorge Tort · Una reserva para el siguiente turno

**Pantalla** · Gravedad descendente / Antigüedad entre iguales / Token con vencimiento · 1.º de 501 · El crítico precedió a 500 leves · cola.py · Reserva en SQLite · 5f14612

Cuando dos procesos ven la misma cola, solo uno puede escribir. Dentro de la transacción volvemos a elegir el caso y lo reservamos. En nuestra prueba, el crítico fue primero. Después salió el aviso leve que llevaba más tiempo esperando.

## 06 · 1:40 · Miguel Tort · El aviso viaja con el mismo ID

**Pantalla** · Asignación y evento juntos / Reintento con espera / P02 deduplica por ID · 2 envíos · Un efecto en el receptor simulado · outbox.py · Acuse perdido · 4c33b21

Si confirmamos una asignación y el proceso cae antes de avisar, necesitamos recuperar ese trabajo. Por eso guardamos el evento en la misma transacción. Simulamos la pérdida del acuse y repetimos el envío. El receptor reconoció el identificador y evitó duplicarlo.

## 07 · 2:00 · Miguel Tort · ¿Qué se recupera de la copia?

**Pantalla** · SQLite en modo WAL / Copia coherente / Restauración aislada · 3 = 1 + 2 + 0 · Asignado · Pendientes · Cerrados · ensayar_restauracion.py · SQLite local · 34ad1c5

En la restauración local recuperamos tres incidentes. Uno estaba asignado y dos seguían pendientes. También repetimos un alta y recuperamos un aviso de salida. Si falla solo el software, volvemos a la imagen anterior conservando las escrituras posteriores a la copia.

## 08 · 2:20 · Jorge Tort · Cuando cambia la IP de una réplica

**Pantalla** · DNS interno de Docker / Dos intentos de conexión / Nueva selección para lecturas · 495 de 495 · HTTP 200 · Diez ensayos de Jorge · nginx.p08.conf · Cambio de IP en Docker · 7fb02eb

Al retirar una réplica, nginx podía seguir intentando su dirección antigua. Actualizamos el DNS y acotamos la conexión. Una lectura que falla pronto puede volver a elegir destino. Las cuatrocientas noventa y cinco sondas locales de la versión fusionada respondieron correctamente.

## 09 · 2:40 · Jorge Tort · Arrancar todos a la vez

**Pantalla** · Dos API con dos procesos / Worker y vigilante / Esquema en una transacción · 60 de 60 · Antes completaban el arranque 39 de 60 · inicializacion.py · Diez bases nuevas · 4bc7a73

Al arrancar juntos, varios procesos intentaban activar WAL en una base nueva. Antes fallaron veintiún arranques de sesenta. Ahora cerramos la conexión y reintentamos solo los bloqueos transitorios durante un tiempo limitado. Los sesenta arranques de la nueva serie terminaron correctamente.

## 10 · 3:00 · Miguel Tort · ¿Cuántos críticos siguen esperando?

**Pantalla** · Panel de inspector / Abiertos por gravedad / Media de asignación · 5 niveles · La media queda vacía si falta muestra · GET /v1/panel · Prueba local · 916beff

Un promedio bajo puede ocultar un crítico pendiente. Por eso el panel separa las cinco gravedades y muestra cuántos casos urgentes siguen esperando. Calculamos todo en una consulta. Si aún no tenemos asignaciones, dejamos la media vacía en vez de mostrar cero.

## 11 · 3:20 · Miguel Tort · Qué puede detectar el vigilante

**Pantalla** · Peticiones y errores / Duración por proceso / Registro de críticos · 0,1 s · Pausa habitual entre revisiones · vigilante.py · critico_escalado · 084a3bf

Mientras el worker consulta Hospital, el vigilante revisa los plazos desde otro proceso. Registra una marca y genera un aviso en el log. Podemos demostrar cuándo ocurrió localmente. Para acreditar una escalada operativa nos falta confirmar quién recibe la alerta y cómo responde.

## 12 · 3:40 · Miguel Tort · Una segunda prueba de recuperación

**Pantalla** · 398 pruebas generales / 163 de ellas son E11 / Dos checks de CI correctos · 509 HTTP 200 · Miguel · 10 ensayos · 0 errores 502 o 504 · ensayar_replicas.sh · Serie independiente · 8dfc51b

Repetí la validación en diez proyectos aislados. Sumaron quinientas nueve respuestas correctas, sin errores 502 ni 504. La prueba también comprueba persistencia y recuperación. Esta serie independiente permite comparar el comportamiento entre entornos, aunque la disponibilidad de la ciudad la mide el profesor.

## 13 · 4:00 · Jorge Tort · Comprobad qué versión responde

**Pantalla** · http://74.148.49.226/info · 7fce239 · Lectura pública · Sin crear incidentes

Podéis abrir el código con el móvil. La respuesta muestra el servicio, la pareja, las dependencias y la revisión. Buscad el comienzo del identificador que veis en pantalla. Esta consulta es pública y nos permite comprobar la versión sin introducir incidentes de prueba.

## 14 · 4:20 · Miguel Tort · ¿Sigue aceptando peticiones?

**Pantalla** · Sonda de la ciudad / Estado HTTP / Latencia observada · GET /salud/listo · Seguid la línea del profesor en directo

Durante la prueba del profesor miramos la línea de la sonda. Si se detiene una réplica, la otra debería seguir atendiendo. Si cae Hospital, todavía podemos guardar incidentes. Vamos a distinguir una respuesta lenta de una petición que realmente ha fallado.

## 15 · 4:40 · Miguel Tort · ¿Volvió también el trabajo pendiente?

**Pantalla** · Estado de las API / Pendientes y reintentos / Auditoría al estabilizar · GET /metricas · Contrastar con el panel autorizado

Una respuesta correcta indica que alguien contestó. Para saber si nos hemos recuperado también miramos las dos réplicas y los pendientes. Si la sonda registra errores, anotamos cuándo vuelven los éxitos. Después contrastamos las altas aceptadas con el recuento final.

## 16 · 5:00 · Jorge Tort · Qué pudimos reconstruir

**Pantalla** · Informe oficial / Evidencia del día / Fallo local posterior / Corrección · Pendiente de recuperar / Pruebas de cola e idempotencia / Bloqueo al iniciar WAL / 4bc7a73 · Reintento acotado · Evidencia local separada del ensayo de ciudad

Del día once conservamos pruebas locales de prioridad e idempotencia. Nos falta el informe oficial para atribuir un fallo al ensayo de clase. Lo que sí pudimos reproducir después fue el bloqueo al arrancar SQLite y comprobamos la corrección con seis procesos simultáneos.

## 17 · 5:20 · Miguel Tort · Qué acredita el registro de Azure

**Pantalla** · Ventana evaluada / Sustitución del 16 / Sondas fallidas / Recuperación observada · Informe de la sonda pendiente / 02:42:19 a 02:42:34 UTC / 16 consecutivas / 10,229 s del primer fallo al siguiente HTTP 200 · Muestreo desde la VM · Duración exacta del corte indeterminada

El informe del profesor sigue pendiente. Durante el despliegue, dieciséis sondas seguidas fallaron desde la máquina virtual. Pasaron 10,229 segundos entre el primer fallo observado y el siguiente HTTP 200. Entre sondas queda indeterminada la duración exacta del corte.

## 18 · 5:40 · Miguel Tort · Qué puntuará la sonda

**Pantalla** · Disponibilidad / p99 / Peor caída / Conformidad · Pendiente por ronda / Pendiente en milisegundos / Pendiente en segundos / Pendiente de informe oficial · Ventana sin aviso y ronda final

La sonda externa mide lo que percibe el usuario. Necesitamos la disponibilidad, el tiempo que deja por debajo al noventa y nueve por ciento de las peticiones y la peor caída. Las muestras de nuestro proceso y las pruebas Docker cubren recorridos diferentes.

## 19 · 6:00 · Jorge Tort · Cuadrar los datos y cumplir el plazo

**Pantalla** · Prioridad local / Auditoría de Azure / Contención local / Resultado de ciudad · 501 = 1 + 500 + 0 / 0 incidentes durante el despliegue / 4 de 32 marcas desde los 5 s / Pendiente de integridad.py · El reloj de la prueba arranca con el POST

En el ensayo de prioridad cuadraron los quinientos un incidentes. El plazo es otra cuestión. Con el escritor retenido, cuatro de treinta y dos críticos alcanzaron o superaron cinco segundos desde la petición. El vigilante solo ve un alta cuando ya es visible en SQLite.

## 20 · 6:20 · Jorge Tort · Qué cambiaríamos primero

**Pantalla** · Mantener / Completar / Medir / Equipo 12 · Alta y cola en la misma transacción / Ingreso confirmado y aviso único / Del POST al acuse de escalado / Jorge Tort y Miguel Tort · P08 · Centro de emergencias 112

Mantendríamos el alta y la cola en una sola transacción. Lo siguiente sería acordar con Hospital una referencia de ingreso y comprobar con Notificaciones que llega un único aviso. Para los críticos mediríamos todo el recorrido hasta que alguien confirme la escalada.

## Preparación individual

**Jorge · 1, 3, 4, 5, 8, 9, 13, 16, 19, 20.** Dibujar el alta y sus dos consultas de clave. Justificar la exclusión, los fallos de WAL, los intentos del proxy y los dos relojes. Explicar por qué no basta contar filas.

**Miguel · 2, 6, 7, 10, 11, 12, 14, 15, 17, 18.** Reconstruir un acuse perdido, la recuperación de una copia y la ruta hasta el panel. Distinguir p99 por proceso, sonda y ventana de despliegue. Explicar el permiso de ingreso.

**Ambos**. Practicar los relevos con cronómetro y resolver en voz alta las [50 preguntas](ESTUDIO.md). Cada uno debe poder repetir el recorrido completo y explicar qué falta en P06 y P02.
