# Cómo trabajamos en este repositorio

Estamos **8 equipos en el mismo repositorio**. Para no pisarnos hay dos reglas de oro:

> 1. **Cada equipo solo toca su carpeta de `app/src/` (y sus propias pruebas).**
> 2. **Nadie sube nada a `main` directamente: todo entra por Pull Request.**

Si seguís esta página, no vais a tener conflictos con nadie.

---

## 1. Cómo está organizado

```
proyecto_sistemas_distribuidos/
├── app/
│   ├── main.py, config.py, dominio.py      ← COMÚN (no se toca)
│   ├── comun/                              ← COMÚN (no se toca)
│   └── src/
│       ├── 01-Identidad-digital/
│       ├── 02-Notificaciones/
│       ├── 03-Pasarela-de-pagos/
│       ├── 04-Banco/
│       ├── 07-Agencia-tributaria/
│       ├── 08-Hospital/
│       ├── 10-Aseguradore-de-salud/
│       └── 11-Centro-de-emergencias-112/   ← cada equipo, SU carpeta
├── tests/                                  ← cada equipo, SOLO sus ficheros test_eXX_*.py
├── docs/fichas/, docs/contratos/           ← del profesor (no se tocan)
├── Dockerfile, compose.yaml, nginx.conf    ← COMÚN (no se toca)
└── .github/                                ← CI (solo Gonzalo)
```

| Equipo | Servicio | Vuestra carpeta | Prefijo de ramas y etiquetas |
|---|---|---|---|
| 01 | Identidad digital | `app/src/01-Identidad-digital/` | `e01` |
| 02 | Notificaciones | `app/src/02-Notificaciones/` | `e02` |
| 03 | Pasarela de pagos | `app/src/03-Pasarela-de-pagos/` | `e03` |
| 04 | Banco | `app/src/04-Banco/` | `e04` |
| 07 | Agencia tributaria | `app/src/07-Agencia-tributaria/` | `e07` |
| 08 | Hospital | `app/src/08-Hospital/` | `e08` |
| 10 | Aseguradora de salud | `app/src/10-Aseguradore-de-salud/` | `e10` |
| 11 | Centro de emergencias 112 | `app/src/11-Centro-de-emergencias-112/` | `e11` |

Los números son los de las carpetas. En los ejemplos de esta guía usamos el equipo 10: cambiadlo por el vuestro.

---

## 2. Quién puede tocar qué

| Qué | Quién lo toca |
|---|---|
| `app/src/<vuestra carpeta>/` | **Solo vuestro equipo** |
| `tests/test_e10_*.py` (con vuestro prefijo) | **Solo vuestro equipo** |
| La carpeta o las pruebas de otro equipo | **Nadie más.** Si veis un fallo, abrid una *issue* y avisad a ese equipo |
| `app/main.py`, `app/config.py`, `app/dominio.py`, `app/comun/` | Nadie, salvo PR aprobada por Gonzalo |
| `Dockerfile`, `compose.yaml`, `nginx.conf`, `requirements.txt` | Solo por PR aprobada por Gonzalo |
| `docs/fichas/` y `docs/contratos/` | Nadie (son del profesor) |
| `.github/`, `README.md`, `.gitignore`, `CONTRIBUTING.md` | Solo por PR aprobada por Gonzalo |

**¿Necesitáis algo de lo común** (una librería en `requirements.txt`, un cambio en `app/comun/`)? Abrid una *issue* explicándolo o una PR solo con ese cambio, y que la apruebe Gonzalo. Nunca lo metáis mezclado en una PR de vuestro equipo.

Si en la pestaña *Files changed* de vuestra PR sale algún fichero que no es vuestro, **algo está mal**: revisadlo antes de pedir revisión.

---

## 3. Lo que va en vuestra carpeta

```
app/src/10-Aseguradore-de-salud/
├── __init__.py          ← vacío
├── dominio.py           ← vuestros endpoints, tabla ESQUEMA, auditoria() y DEPENDENCIAS
├── ...                  ← lo que necesitéis (modelos, lógica, llamadas a otros servicios)
└── EVIDENCIAS.md        ← vuestra copia de la tabla de hitos (copiad la de la raíz)
```

Y vuestras pruebas, en `tests/`, **con vuestro prefijo**: `tests/test_e10_polizas.py`, `tests/test_e10_eventos.py`.
El prefijo evita que dos equipos creen el mismo fichero (`test_dominio.py`) y se pisen.

El `.env` es de cada uno y **nunca se sube** (ya está en `.gitignore`). Usad `.env.example` como modelo.

---

## 4. Empezar (una sola vez)

```bash
git clone https://github.com/gpfc-git/proyecto_sistemas_distribuidos.git
cd proyecto_sistemas_distribuidos
pip install -r requirements.txt
python -m pytest -q          # tiene que salir en verde antes de tocar nada
```

---

## 5. El día a día: una tarea = una rama = una PR

### 5.1 Antes de empezar algo nuevo

```bash
git switch main
git pull                                 # traer lo último
git switch -c e10/endpoint-polizas       # rama nueva desde main actualizado
```

**Nombre de la rama:** `eXX/lo-que-haces`, en minúsculas y con guiones.

| Bien | Mal |
|---|---|
| `e10/endpoint-polizas` | `rama-alejandro` |
| `e10/outbox-eventos` | `cambios` |
| `e03/cortacircuitos-banco` | `prueba2` |

### 5.2 Mientras trabajáis

```bash
git status                                         # ¿solo vuestra carpeta y vuestras pruebas?
git add app/src/10-Aseguradore-de-salud tests/test_e10_*.py
git commit -m "E10: POST /v1/polizas con idempotencia"
git push -u origin e10/endpoint-polizas           # la primera vez; luego basta con git push
```

- **Nunca `git add .`** sin mirar antes `git status`: es como se cuelan ficheros de otros.
- Commits pequeños, con un mensaje que diga **qué** habéis hecho y empiece por vuestro número: `E10: ...`.
- Pasad las pruebas antes de subir: `python -m pytest -q`.
- Subid a menudo. Un portátil que se rompe no tiene copia.

### 5.3 Si `main` ha cambiado mientras trabajabais

```bash
git fetch origin
git merge origin/main        # trae lo nuevo de main a vuestra rama
python -m pytest -q          # volved a probar
git push
```

Si cada uno toca solo lo suyo, **este merge no debería dar conflicto nunca**. Si lo da en algo que no es vuestro, alguien ha tocado lo que no debía: avisad antes de resolver nada.

---

## 6. Pull Request

1. En GitHub: **Compare & pull request** → base `main`, compare vuestra rama.
2. Título: `E10: qué hace` (por ejemplo: `E10: alta de pólizas e idempotencia`).
3. En la descripción:
   - **Qué** cambia y **por qué** (qué endpoint, qué hito de `EVIDENCIAS.md`).
   - **Cómo probarlo** (comando o `curl`).
   - Pestaña *Files changed*: comprobad que **solo** sale lo vuestro.
4. **Revisa vuestro compañero de pareja.** Nadie aprueba su propia PR.
5. Solo se fusiona con **la CI en verde** y **una aprobación**.
6. Fusionad con **Squash and merge** y borrad la rama (botón *Delete branch*).

PRs pequeñas: mejor 5 PRs de 100 líneas que una de 500. Se revisan antes y se rompen menos.

---

## 7. Etiquetas para EVIDENCIAS.md

Las etiquetas (`git tag`) son de todo el repositorio, así que **llevan vuestro prefijo delante**:

```bash
git switch main && git pull
git tag e10-hito-idempotencia
git push origin e10-hito-idempotencia
```

En vuestro `EVIDENCIAS.md` poned `e10-hito-idempotencia`, no `hito-idempotencia`: si no, los 8 equipos querríamos la misma.

---

## 8. Desplegar en vuestra máquina

```bash
git clone https://github.com/gpfc-git/proyecto_sistemas_distribuidos.git
cd proyecto_sistemas_distribuidos
# copiad aquí vuestro .env (SERVICIO, PAREJA...) y el ciudad.json del profesor: ninguno de los dos va a Git
docker compose up -d --build
```

Para actualizar: `git pull` y otra vez `docker compose up -d --build`.

---

## 9. Lo que sí y lo que no

| Sí | No |
|---|---|
| Trabajar en una rama `eXX/...` | Hacer commit o push a `main` |
| Tocar solo vuestra carpeta de `app/src/` y vuestros `tests/test_eXX_*.py` | Tocar la carpeta de otro equipo, `app/comun/`, `app/main.py`, `docs/` o `.github/` |
| `git add` de vuestras rutas, mirando antes `git status` | `git add .` sin mirar |
| Pasar las pruebas antes de subir | Subir con la CI en rojo «ya lo arreglo luego» |
| `git pull` y `git merge origin/main` | `git push --force` en `main` o en ramas de otros |
| PR pequeña revisada por vuestra pareja | Aprobar vuestra propia PR o fusionar sin revisión |
| `.env.example` con valores de ejemplo | Subir `.env`, `ciudad.json`, claves, IP de las máquinas o `*.db` |
| Pedir los cambios en lo común con una *issue* o una PR aparte | Meter cambios en lo común dentro de la PR de vuestro equipo |
| Avisar al equipo afectado con una *issue* | Arreglar vosotros el código de otro equipo «porque era rápido» |
| Acordar los datos de prueba con vuestras dependencias | Cambiar un contrato OpenAPI (son fijos) |
| Etiquetas con prefijo: `e10-hito-...` | Etiquetas sin prefijo: `hito-...` |

---

## 10. Si algo sale mal

**He hecho commits en `main` sin querer (sin subirlos):**
```bash
git switch -c e10/lo-que-era      # os lleváis los commits a una rama nueva
git switch main
git reset --hard origin/main      # main vuelve a estar como en GitHub
git switch e10/lo-que-era
```

**He cambiado un fichero que no es mío (sin commit):**
```bash
git restore ruta/del/fichero
```

**Ya lo he subido en mi rama:** dejadlo como en `main` con otro commit:
```bash
git restore --source=origin/main ruta/del/fichero
git commit -m "E10: deshago el cambio en ruta/del/fichero"
git push
```

**He subido `.env` o una clave:** avisad a Gonzalo enseguida. Borrarlo con otro commit no basta: la clave queda en el historial y hay que cambiarla.

**Conflicto al hacer merge de `main`:** si es en lo vuestro, resolvedlo entre los dos de la pareja. Si es fuera, parad y avisad.

**La CI falla en mi PR:** abrid el detalle en la pestaña *Checks*, arreglad en la misma rama y haced push. La PR se actualiza sola.

---

## 11. Chuleta

```bash
git switch main && git pull                              # empezar el día
git switch -c e10/tarea                                  # tarea nueva
git status                                               # ¿solo lo mío?
git add app/src/10-Aseguradore-de-salud tests/test_e10_*.py
git commit -m "E10: ..."
git push -u origin e10/tarea                             # y abrir la PR
git fetch origin && git merge origin/main                # ponerse al día con main
```

---

## 12. Para Gonzalo: configuración del repositorio (una sola vez)

**Proteger `main`** (*Settings → Rules → Rulesets → New branch ruleset* sobre `main`):
- Requerir Pull Request antes de fusionar, con **1 aprobación**.
- Requerir que pase la comprobación `pruebas` de la CI.
- Bloquear *force push* y el borrado de `main`.
- Opcional: *Settings → General →* **Automatically delete head branches**.

**Responsables por carpeta** (`.github/CODEOWNERS`): GitHub pedirá la revisión del equipo dueño si alguien toca su carpeta. Rellenad los usuarios de GitHub de cada pareja:
```
/app/src/01-Identidad-digital/            @usuario1 @usuario2
/app/src/02-Notificaciones/               @usuario1 @usuario2
/app/src/03-Pasarela-de-pagos/            @usuario1 @usuario2
/app/src/04-Banco/                        @usuario1 @usuario2
/app/src/07-Agencia-tributaria/           @usuario1 @usuario2 @usuario3
/app/src/08-Hospital/                     @usuario1 @usuario2
/app/src/10-Aseguradore-de-salud/         @usuario1 @usuario2
/app/src/11-Centro-de-emergencias-112/    @usuario1 @usuario2
/app/comun/                               @gpfc-git
/app/main.py                              @gpfc-git
/.github/                                 @gpfc-git
/docs/                                    @gpfc-git
```

**`.gitignore`**: añadir `ciudad.json`, que lleva las IP de las máquinas.

**Pendiente de decidir:** cómo carga `app/main.py` el dominio de cada equipo. Ahora importa `app/dominio.py`, que es uno solo. Una opción es que lea la variable `SERVICIO` del `.env` y cargue el `dominio.py` de la carpeta que toque. Ojo: los nombres de las carpetas empiezan por número y llevan guiones (`10-Aseguradore-de-salud`), así que Python no puede hacer `import app.src.10-...`; hay que cargarlas por ruta con `importlib.util.spec_from_file_location` o renombrarlas a algo como `e10_aseguradora`. Conviene dejarlo hecho antes de que los equipos empiecen a programar.
