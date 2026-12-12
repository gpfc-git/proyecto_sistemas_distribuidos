// Prueba de carga «último día del plazo» · e07 · Hacienda P05 (S10)
// Uso (desde tu PC, con el túnel a la identidad falsa abierto; ver operacion/README.md):
//   docker run --rm -i --network host -e BASE=http://$EC2 grafana/k6 run - < plazo.js
// Variables: BASE (servicio), IDENT (identidad falsa), USUARIOS (contribuyentes distintos), MAX (pet/s del último escalón)
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const BASE = __ENV.BASE;   // obligatoria: la IP de la máquina no se sube a Git
if (!BASE) throw new Error('falta -e BASE=http://<ip de la máquina>');
const IDENT = __ENV.IDENT || 'http://127.0.0.1:9000';
const USUARIOS = parseInt(__ENV.USUARIOS || '300');
const MAX = parseInt(__ENV.MAX || '150');
const esc = (f) => Math.max(1, Math.round(MAX * f));
// cada contribuyente tiene SU iban: así coincide con el movimiento que le manda el «Banco» en setup()
const usuarioDe = (i) => (i === USUARIOS ? 'contribuyente-abuson' : `contribuyente-${String(i).padStart(4, '0')}`);
const ibanDe = (i) => `ES00CARGA${String(i).padStart(6, '0')}`;

const nuevas = new Counter('declaraciones_nuevas_202');      // las que tienen que aparecer en /v1/auditoria
const repetidas = new Counter('repeticiones_misma_clave');   // misma Idempotency-Key: no deben crear otra
const repeticionMal = new Counter('repeticiones_con_otro_id'); // ¡fallo de idempotencia!
const r429 = new Counter('respuestas_429');
const r429sinRA = new Counter('respuestas_429_sin_retry_after');
const r5xx = new Counter('respuestas_5xx');
const otros = new Counter('respuestas_otras');
const t202 = new Trend('ms_presentar_202', true);

export const options = {
  discardResponseBodies: false,
  setupTimeout: '3m',   // setup() manda ~300 movimientos a 16 pet/s: no cabe en el minuto por defecto
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    // escalones de 1 min: 10 % → 25 % → 50 % → 75 % → 100 % de MAX y bajada (el pico del último día)
    plazo: {
      executor: 'ramping-arrival-rate', exec: 'plazo', startRate: esc(0.1), timeUnit: '1s',
      preAllocatedVUs: 50, maxVUs: 400,
      stages: [
        { target: esc(0.1), duration: '1m' },
        { target: esc(0.25), duration: '10s' }, { target: esc(0.25), duration: '1m' },
        { target: esc(0.5), duration: '10s' }, { target: esc(0.5), duration: '1m' },
        { target: esc(0.75), duration: '10s' }, { target: esc(0.75), duration: '1m' },
        { target: esc(1), duration: '10s' }, { target: esc(1), duration: '2m' },
        { target: esc(0.1), duration: '20s' }, { target: esc(0.1), duration: '40s' },
      ],
    },
    // un solo contribuyente a 40 pet/s durante 30 s: tiene que llevarse 429 (límite de 20 pet/s por cliente)
    abuson: {
      executor: 'constant-arrival-rate', exec: 'abuson', rate: 40, timeUnit: '1s', duration: '30s',
      startTime: '1m30s', preAllocatedVUs: 20, maxVUs: 60,
    },
  },
  thresholds: {
    respuestas_5xx: ['count==0'],
    repeticiones_con_otro_id: ['count==0'],
    respuestas_429_sin_retry_after: ['count==0'],
    ms_presentar_202: ['p(99)<1000'],
  },
};

export function setup() {
  const tokens = [];
  for (let i = 0; i <= USUARIOS; i++) {
    const usuario = usuarioDe(i);
    const r = http.post(`${IDENT}/v1/tokens`, JSON.stringify({ usuario, clave: 'dev' }),
      { headers: { 'Content-Type': 'application/json' } });
    if (r.status !== 200) throw new Error(`no hay token de ${IDENT} (${r.status}): ¿está abierto el túnel?`);
    tokens.push(r.json('token'));
  }
  // Hacienda solo cobra a un iban que el Banco le ha mandado a nombre del contribuyente:
  // hacemos de Banco y mandamos un movimiento.registrado por contribuyente (su iban fijo) antes de declarar
  const banco = http.post(`${IDENT}/v1/tokens`, JSON.stringify({ usuario: 'servicio-banco', clave: 'dev' }),
    { headers: { 'Content-Type': 'application/json' } }).json('token');
  for (let i = 0; i <= USUARIOS; i++) {
    const evento = { id: `carga-mov-${Date.now()}-${i}`, tipo: 'movimiento.registrado', origen: 'banco',
      fecha: new Date().toISOString(),
      datos: { iban: ibanDe(i), titular: usuarioDe(i), importe_cent: 100000, tipo: 'deposito',
        fecha: new Date().toISOString() } };
    let r;
    do {   // el límite es de 20 pet/s por token: si salta el 429, esperamos y repetimos
      r = http.post(`${BASE}/v1/eventos`, JSON.stringify(evento),
        { headers: { Authorization: `Bearer ${banco}`, 'Content-Type': 'application/json' } });
      if (r.status === 429) sleep(1);
    } while (r.status === 429);
    if (r.status !== 200) throw new Error(`movimiento de ${usuarioDe(i)}: ${r.status} ${r.body}`);
    sleep(0.06);
  }
  const ins = http.post(`${IDENT}/v1/tokens`, JSON.stringify({ usuario: 'inspector-carga', clave: 'dev' }),
    { headers: { 'Content-Type': 'application/json' } });
  const antes = http.get(`${BASE}/v1/auditoria`, { headers: { Authorization: `Bearer ${ins.json('token')}` } });
  console.log(`auditoria ANTES: ${antes.body}`);
  return { tokens, inspector: ins.json('token') };
}

const previas = [];   // por VU: [clave, cuerpo, token, id] para repetir alguna

function anotar(r, repetida, previa) {
  if (r.status === 202) {
    if (repetida) {
      repetidas.add(1);
      if (r.json('id') !== previa[3]) repeticionMal.add(1);
    } else {
      nuevas.add(1);
      t202.add(r.timings.duration);
    }
  } else if (r.status === 429) {
    r429.add(1);
    if (!r.headers['Retry-After']) r429sinRA.add(1);
  } else if (r.status >= 500) {
    r5xx.add(1);
  } else {
    otros.add(1, { codigo: String(r.status) });
  }
}

function presentar(token, iban, repetir) {
  if (repetir && previas.length) {
    const p = previas[Math.floor(Math.random() * previas.length)];
    const r = http.post(`${BASE}/v1/declaraciones`, p[1], { headers: cabeceras(p[2], p[0]), tags: { op: 'repetir' } });
    anotar(r, true, p);
    return;
  }
  const clave = `carga-${__VU}-${__ITER}-${Date.now()}`;
  const cuerpo = JSON.stringify({ ejercicio: 2026, ingresos_cent: 1000000 + Math.floor(Math.random() * 5000000),
    iban });
  const r = http.post(`${BASE}/v1/declaraciones`, cuerpo, { headers: cabeceras(token, clave), tags: { op: 'presentar' } });
  anotar(r, false);
  if (r.status === 202) {
    previas.push([clave, cuerpo, token, r.json('id')]);
    if (previas.length > 20) previas.shift();
  }
  check(r, { '202 o 429': (x) => x.status === 202 || x.status === 429 });
}

const cabeceras = (token, clave) => ({ Authorization: `Bearer ${token}`, 'Idempotency-Key': clave,
  'Content-Type': 'application/json' });

export function plazo(d) {
  const i = Math.floor(Math.random() * USUARIOS);
  presentar(d.tokens[i], ibanDe(i), Math.random() < 0.1);        // 10 %: el ciudadano pulsa dos veces (misma clave)
}

export function abuson(d) {
  presentar(d.tokens[USUARIOS], ibanDe(USUARIOS), false);
}

export function teardown(d) {
  const r = http.get(`${BASE}/v1/auditoria`, { headers: { Authorization: `Bearer ${d.inspector}` } });
  console.log(`auditoria DESPUÉS (justo al acabar; repítela en 1 min para ver la cola vacía): ${r.body}`);
}

export function handleSummary(data) {
  const v = (m, k = 'count') => (data.metrics[m] ? data.metrics[m].values[k] : 0);
  const txt = [
    '', '══════ Resumen · último día del plazo ══════',
    `Declaraciones nuevas aceptadas (202): ${v('declaraciones_nuevas_202')}   ← tiene que cuadrar con /v1/auditoria`,
    `Repeticiones con la misma clave:      ${v('repeticiones_misma_clave')} (con otro id: ${v('repeticiones_con_otro_id')} → debe ser 0)`,
    `429 (límite):                         ${v('respuestas_429')} (sin Retry-After: ${v('respuestas_429_sin_retry_after')})`,
    `5xx:                                  ${v('respuestas_5xx')}   ← debe ser 0`,
    `Otras respuestas:                     ${v('respuestas_otras')}`,
    `Latencia de los 202: p50 ${Math.round(v('ms_presentar_202', 'med'))} ms · p99 ${Math.round(v('ms_presentar_202', 'p(99)') || 0)} ms`,
    '',
  ].join('\n');
  return { stdout: txt };
}
