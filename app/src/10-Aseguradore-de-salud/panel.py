"""Panel público de la Aseguradora: GET / (sin token). Dueño: Alejandro.

Solo enseña lo que ya es público por contrato (/salud/listo, /info y /metricas): nada de pólizas,
siniestros, IBAN ni configuración. Es una página fija; los datos los pide el navegador cada 5 s.

Blindaje de la propia página:
  · CSP estricta: nada de fuera, sin 'unsafe-inline' (el script y el estilo van por su huella sha256);
  · los datos se pintan con textContent, nunca como HTML;
  · no se deja meter en un iframe (frame-ancestors 'none' + X-Frame-Options), sin caché ni referer.
"""

import base64
import hashlib
import os
import socket
import threading
import time

import httpx
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from app.comun import eventos
from app.comun.proteccion import METRICAS

router = APIRouter()

# --- Métricas de cada réplica por separado ---------------------------------------------------------
# nginx reparte /metricas entre las réplicas y cada una tiene sus contadores: leídas por el balanceador,
# las cifras bailan. Aquí se pregunta a cada réplica directamente (en Docker «api» resuelve a todas).
HOST_REPLICAS = os.environ.get("PANEL_HOST_REPLICAS", "api")
PUERTO_REPLICAS = 8000
REPLICAS_ESPERADAS = int(os.environ.get("PANEL_REPLICAS", "2"))   # las del compose: si DNS pierde una, sale caída
CACHE_S = 2.5                                                     # el panel no multiplica las peticiones
CAMPOS = ("peticiones", "errores_5xx", "en_curso", "p50_ms", "p99_ms", "segundos_activo", "eventos_pendientes")
_cache = {"hasta": 0.0, "datos": None}
_cerrojo = threading.Lock()


def _ips() -> list[str]:
    try:
        return sorted({a[4][0] for a in socket.getaddrinfo(HOST_REPLICAS, PUERTO_REPLICAS, socket.AF_INET,
                                                           socket.SOCK_STREAM)})
    except OSError:
        return []                                      # sin red de Docker (pruebas, local)


def _limpias(m: dict) -> dict:
    return {k: m[k] for k in CAMPOS if k in m}         # solo lo que ya es público en /metricas


def _medir() -> dict:
    ips = _ips()
    if not ips:
        propias = METRICAS.foto() | {"eventos_pendientes": eventos.pendientes()}
        lista = [{"nombre": "réplica 1", "viva": True, **_limpias(propias)}]
    else:
        lista = []
        for i, ip in enumerate(ips, 1):
            try:
                r = httpx.get(f"http://{ip}:{PUERTO_REPLICAS}/metricas", timeout=1.0)
                r.raise_for_status()
                lista.append({"nombre": f"réplica {i}", "viva": True, **_limpias(r.json())})
            except (httpx.HTTPError, OSError, ValueError):
                lista.append({"nombre": f"réplica {i}", "viva": False})
        for i in range(len(lista) + 1, REPLICAS_ESPERADAS + 1):
            lista.append({"nombre": f"réplica {i}", "viva": False})
    return {"replicas": lista, "vivas": sum(r["viva"] for r in lista), "total": len(lista)}


@router.get("/panel/replicas", include_in_schema=False)
def replicas() -> dict:
    with _cerrojo:
        ahora = time.monotonic()
        if _cache["datos"] is None or ahora >= _cache["hasta"]:
            _cache.update(datos=_medir(), hasta=ahora + CACHE_S)
        return _cache["datos"]

AUTORES = ("alexxblaro16", "Gonsiii11")


def _huella(texto: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(texto.encode()).digest()).decode() + "'"


ESTILO = """
:root{--fondo:#0b1220;--panel:#111b2e;--borde:#1f2c45;--texto:#e7edf6;--suave:#93a3bb;--turquesa:#2fd5c8;
--verde:#3ddc84;--ambar:#f5b74a;--rojo:#ff6b6b;--mono:ui-monospace,"Cascadia Code",Consolas,monospace}
*{box-sizing:border-box}html{color-scheme:dark}
body{margin:0;background:var(--fondo);color:var(--texto);font:15px/1.55 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif}
a{color:var(--turquesa);text-decoration:none}a:hover{text-decoration:underline}
.marco{max-width:1120px;margin:0 auto;padding:0 24px}
header{border-bottom:1px solid var(--borde);background:#0d1627}
.barra{display:flex;align-items:center;justify-content:space-between;gap:16px;height:68px}
.marca{display:flex;align-items:center;gap:12px}.marca svg{flex:none}
.marca b{display:block;font-size:16px;letter-spacing:.2px}.marca small{color:var(--suave);font-size:12.5px}
.estado{display:inline-flex;align-items:center;gap:8px;padding:6px 14px;border-radius:999px;font-weight:600;font-size:13px;
border:1px solid var(--borde);background:#0f1a2c}
.punto{width:9px;height:9px;border-radius:50%;background:var(--suave)}
.ok .punto{background:var(--verde);box-shadow:0 0 0 4px #3ddc8422}.ok{color:var(--verde)}
.aviso .punto{background:var(--ambar);box-shadow:0 0 0 4px #f5b74a22}.aviso{color:var(--ambar)}
.mal .punto{background:var(--rojo);box-shadow:0 0 0 4px #ff6b6b22}.mal{color:var(--rojo)}
.portada{padding:48px 0 28px}
.portada p.sobre{margin:0 0 10px;color:var(--turquesa);font-weight:600;font-size:12.5px;letter-spacing:1.4px;text-transform:uppercase}
h1{margin:0;font-size:38px;line-height:1.15;letter-spacing:-.5px;max-width:760px}
.portada p.lead{margin:14px 0 0;color:var(--suave);font-size:17px;max-width:720px}
.actualizado{margin-top:18px;color:var(--suave);font-size:12.5px;font-family:var(--mono)}
h2{font-size:13px;letter-spacing:1.3px;text-transform:uppercase;color:var(--suave);margin:40px 0 14px;font-weight:600}
.rejilla{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.tarjeta{background:var(--panel);border:1px solid var(--borde);border-radius:14px;padding:18px 18px 16px}
.tarjeta .et{color:var(--suave);font-size:12.5px}.tarjeta .val{font-size:30px;font-weight:650;margin-top:6px;font-variant-numeric:tabular-nums}
.tarjeta .val small{font-size:14px;color:var(--suave);font-weight:500;margin-left:3px}
.tarjeta .nota{color:var(--suave);font-size:12px;margin-top:4px}
.ancha{grid-column:span 2}
.replicas{display:grid;gap:8px;margin-top:8px}.replica{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.replica .det{color:var(--suave);font-size:12.5px;font-variant-numeric:tabular-nums}.replica.caida b{color:var(--rojo)}.grafica{margin-top:10px;height:46px;width:100%}
.grafica path.linea{fill:none;stroke:var(--turquesa);stroke-width:2}.grafica path.area{fill:#2fd5c81f;stroke:none}
.deps{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.dep{display:flex;justify-content:space-between;align-items:center}
.chip{font-size:12.5px;font-weight:600;padding:4px 10px;border-radius:999px;background:#0f1a2c;border:1px solid var(--borde)}
.chip.ok{color:var(--verde)}.chip.mal{color:var(--rojo)}.chip.aviso{color:var(--ambar)}
.flujo{display:flex;align-items:center;gap:0;justify-content:space-between;padding:26px}
.nodo{flex:1;text-align:center;padding:16px 10px;border-radius:12px;border:1px solid var(--borde);background:#0f1a2c}
.nodo b{display:block}.nodo span{color:var(--suave);font-size:12.5px}
.nodo.yo{background:#2fd5c814;border-color:#2fd5c855}.nodo.yo b{color:var(--turquesa)}
.flecha{flex:0 0 120px;text-align:center;color:var(--suave);font-size:11.5px;line-height:1.3}
.flecha:before{content:"";display:block;height:2px;margin:0 10px 6px;background:linear-gradient(90deg,var(--borde),var(--turquesa))}
.tabla{overflow-x:auto}.rejilla>*,.deps>*,.blindaje>*{min-width:0}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;color:var(--suave);font-weight:600;font-size:12.5px;padding:10px 14px;border-bottom:1px solid var(--borde)}
td{padding:11px 14px;border-bottom:1px solid #182337}tr:last-child td{border-bottom:0}
td code{font-family:var(--mono);font-size:13px}
.m{font-family:var(--mono);font-size:11.5px;font-weight:700;padding:2px 7px;border-radius:6px;background:#0f1a2c;border:1px solid var(--borde)}
.m.get{color:var(--verde)}.m.post{color:var(--ambar)}
.blindaje{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}
.blindaje .tarjeta b{display:block;margin-bottom:4px}.blindaje .tarjeta p{margin:0;color:var(--suave);font-size:13.5px}
footer{margin-top:56px;border-top:1px solid var(--borde);padding:22px 0 40px;color:var(--suave);font-size:13.5px}
footer .pie{display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
footer .firma b{color:var(--texto)}
@media (max-width:860px){.rejilla{grid-template-columns:repeat(2,1fr)}.deps,.blindaje{grid-template-columns:1fr}
.flujo{flex-direction:column;gap:6px}.flecha{flex:none;padding:6px 0}.flecha:before{display:none}h1{font-size:30px}
.oculta-movil{display:none}table,tbody,tr,td{display:block}thead{display:none}tr{padding:12px 4px;border-bottom:1px solid #182337}tr:last-child{border-bottom:0}td{border:0;padding:2px 0}td:first-child{display:inline-block;margin-right:8px}td:nth-child(2){display:inline}td code{overflow-wrap:anywhere}td:last-child{color:var(--suave);font-size:13.5px;margin-top:4px}.barra{height:auto;padding:12px 0;flex-wrap:wrap}}
"""

SCRIPT = """
(function(){
  var $=function(id){return document.getElementById(id)};
  var historia=[],intentos=0,aciertos=0;
  function pon(id,texto){$(id).textContent=texto}
  function ms(v){return (v===null||v===undefined)?'—':(v<10?v.toFixed(1):Math.round(v))}
  function duracion(s){s=Math.floor(s||0);var d=Math.floor(s/86400),h=Math.floor(s%86400/3600),m=Math.floor(s%3600/60);
    return d?d+' d '+h+' h':(h?h+' h '+m+' min':m+' min')}
  function estado(el,clase,texto){el.className=el.className.replace(/\\b(ok|aviso|mal)\\b/g,'').trim()+' '+clase;
    el.querySelector('.t').textContent=texto}
  function chip(id,valor){var el=$(id);el.className='chip '+(valor==='cerrado'?'ok':(valor==='abierto'?'mal':'aviso'));
    el.textContent=valor==='cerrado'?'Conectado':(valor==='abierto'?'Cortacircuitos abierto':'Sin datos')}
  function grafica(){var w=300,h=46,n=historia.length;if(n<2)return;var max=Math.max.apply(null,historia.concat([5]));
    var pts=historia.map(function(v,i){return [i*(w/(n-1)),h-4-(v/max)*(h-10)]});
    var d=pts.map(function(p,i){return (i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)}).join(' ');
    $('linea').setAttribute('d',d);$('area').setAttribute('d',d+' L'+w+' '+h+' L0 '+h+' Z')}
  function replicasPanel(R){
    var c=$('dep-replicas');c.className='chip '+(R.vivas===R.total?'ok':(R.vivas?'aviso':'mal'));c.textContent=R.vivas+' de '+R.total+' vivas';
    var cont=$('replicas');cont.textContent='';
    R.replicas.forEach(function(r){var f=document.createElement('div');f.className='replica'+(r.viva?'':' caida');
      var n=document.createElement('b');n.textContent=r.nombre;f.appendChild(n);
      var e=document.createElement('span');e.className='chip '+(r.viva?'ok':'mal');e.textContent=r.viva?'Viva':'Caída';f.appendChild(e);
      var d=document.createElement('span');d.className='det';
      d.textContent=r.viva?('p99 '+ms(r.p99_ms)+' ms · '+(r.peticiones||0).toLocaleString('es-ES')+' peticiones · en marcha '+duracion(r.segundos_activo)):'No contesta';
      f.appendChild(d);cont.appendChild(f)})}
  function leer(url){return fetch(url,{cache:'no-store',credentials:'omit'}).then(function(r){
    if(!r.ok)throw new Error(r.status);return r.json()})}
  function refrescar(){
    intentos++;
    Promise.all([leer('/salud/listo'),leer('/panel/replicas')]).then(function(res){
      var s=res[0],R=res[1],vivas=R.replicas.filter(function(r){return r.viva});aciertos++;
      function suma(k){return vivas.reduce(function(a,r){return a+(r[k]||0)},0)}
      function peor(k){return vivas.length?Math.max.apply(null,vivas.map(function(r){return r[k]||0})):null}
      var m={p50_ms:peor('p50_ms'),p99_ms:peor('p99_ms'),peticiones:suma('peticiones'),errores_5xx:suma('errores_5xx'),
             en_curso:suma('en_curso'),eventos_pendientes:peor('eventos_pendientes')};
      replicasPanel(R);
      var deps=s.dependencias||{},abiertas=Object.keys(deps).filter(function(k){return deps[k]==='abierto'});
      if(s.estado!=='listo')estado($('estado'),'mal','Fuera de servicio');
      else if(abiertas.length||R.vivas<R.total)estado($('estado'),'aviso','Operativo · modo degradado');
      else estado($('estado'),'ok','Operativo');
      chip('dep-pagos',deps.pagos);chip('dep-identidad',deps.identidad);
      pon('k-p50',ms(m.p50_ms));pon('k-p99',ms(m.p99_ms));
      pon('k-pet',(m.peticiones||0).toLocaleString('es-ES'));pon('k-5xx',(m.errores_5xx||0).toLocaleString('es-ES'));
      pon('k-cola',m.eventos_pendientes||0);
      pon('k-curso',m.en_curso||0);
      historia.push(m.p99_ms||0);if(historia.length>60)historia.shift();grafica();
    }).catch(function(e){
      estado($('estado'),String(e.message)==='429'?'aviso':'mal',String(e.message)==='429'?'Muchas consultas, reintentando':'Sin respuesta');
    }).then(function(){
      pon('k-disp',intentos?(100*aciertos/intentos).toFixed(aciertos===intentos?0:1)+' %':'—');
      pon('actualizado','Actualizado '+new Date().toLocaleTimeString('es-ES')+' · cada 5 s');
    });
  }
  leer('/info').then(function(i){pon('version',(i.servicio||'')+' · '+(i.pareja||'')+' · '+(i.version||''))}).catch(function(){});
  refrescar();setInterval(refrescar,5000);
})();
"""

HUELLA_SCRIPT = _huella(SCRIPT)
HUELLA_ESTILO = _huella(ESTILO)

ESCUDO = (
    '<svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">'
    '<path d="M17 2 30 7v9c0 8-5.6 13.6-13 16C9.6 29.6 4 24 4 16V7z" fill="#2fd5c8" fill-opacity=".14" stroke="#2fd5c8" stroke-width="1.6"/>'
    '<path d="M14.5 10h5v4.5H24v5h-4.5V24h-5v-4.5H10v-5h4.5z" fill="#2fd5c8"/></svg>'
)

RUTAS = [
    ("get", "/v1/polizas/{id}/cobertura?acto=ingreso", "Hospital", "¿Está cubierto? Y cuánto copago. En menos de 300 ms."),
    ("post", "/v1/eventos · alta.medica", "Hospital", "Crea el siniestro del ingreso: uno por ingreso, aunque llegue dos veces."),
    ("post", "/v1/siniestros", "Hospital", "Alta directa de un siniestro, con Idempotency-Key."),
    ("get", "/v1/siniestros/{id}", "Hospital, titular", "Estado del siniestro: pendiente, en pago, pagado o retenido."),
    ("post", "/v1/polizas", "Aseguradora", "Alta de pólizas (básico, completo, urgencias)."),
    ("get", "/v1/auditoria · /v1/analitica", "Inspector", "Lo que tiene que cuadrar y la siniestralidad por plan."),
]

BLINDAJE = [
    ("Quién eres, no solo tu rol", "Tokens RS256 de Identidad con caducidad. Solo el Hospital crea siniestros: otro servicio recibe 403."),
    ("El dinero no se desvía", "Solo pagamos a IBAN autorizados del Hospital, con topes por siniestro, por día y por póliza."),
    ("Nunca dos veces", "Idempotency-Key, un siniestro por ingreso y la clave siniestro-&lt;id&gt; en cada pago."),
    ("Aguanta caídas", "Dos réplicas tras nginx, reinicio automático y cortacircuitos: si Pagos cae, la cobertura sigue."),
    ("Frena abusos", "429 por IP, cupo propio para la salud y entradas malas con 400, nunca 500."),
    ("Todo queda escrito", "Registro de seguridad, métricas RED y alertas: pagos atascados, circuito abierto o p99 alto."),
]


def _pagina() -> str:
    filas = "".join(
        f'<tr><td><span class="m {m}">{m.upper()}</span></td><td><code>{r}</code></td>'
        f'<td class="oculta-movil">{q}</td><td>{d}</td></tr>' for m, r, q, d in RUTAS)
    blindaje = "".join(f'<div class="tarjeta"><b>{t}</b><p>{d}</p></div>' for t, d in BLINDAJE)
    a, b = AUTORES
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aseguradora de salud · P07 · Ciudad crítica</title>
<meta name="description" content="Estado en directo de la Aseguradora de salud de la ciudad (P07).">
<style>{ESTILO}</style></head>
<body>
<header><div class="marco barra">
  <div class="marca">{ESCUDO}<div><b>Aseguradora de salud</b><small id="version">P07 · Ciudad crítica</small></div></div>
  <div id="estado" class="estado" role="status" aria-live="polite"><span class="punto"></span><span class="t">Comprobando…</span></div>
</div></header>
<main class="marco">
  <section class="portada">
    <p class="sobre">Ciudad crítica · Sistemas Distribuidos · UDIT</p>
    <h1>Cobertura al instante y cada ingreso, pagado una sola vez.</h1>
    <p class="lead">El Hospital nos pregunta si un paciente está cubierto antes de ingresarlo. Con el alta, pagamos el siniestro a través de Pagos. Esto es lo que está pasando ahora mismo.</p>
    <div class="actualizado" id="actualizado">Conectando…</div>
  </section>

  <h2>En directo</h2>
  <div class="rejilla">
    <div class="tarjeta ancha"><div class="et">Latencia p99</div><div class="val"><span id="k-p99">—</span><small>ms</small></div>
      <svg class="grafica" viewBox="0 0 300 46" preserveAspectRatio="none" aria-hidden="true"><path id="area" class="area"/><path id="linea" class="linea"/></svg>
      <div class="nota">Gráfica: últimos 5 min · cada punto, p99 de las últimas 2.000 peticiones de la réplica más lenta · p50 <span id="k-p50">—</span> ms</div></div>
    <div class="tarjeta"><div class="et">Disponibilidad</div><div class="val" id="k-disp">—</div><div class="nota">desde que abriste esta página</div></div>
    <div class="tarjeta"><div class="et">Errores 5xx</div><div class="val" id="k-5xx">—</div><div class="nota">suma de las réplicas, desde su arranque</div></div>
    <div class="tarjeta"><div class="et">Peticiones atendidas</div><div class="val" id="k-pet">—</div><div class="nota"><span id="k-curso">0</span> en curso</div></div>
    <div class="tarjeta"><div class="et">Eventos en cola</div><div class="val" id="k-cola">—</div><div class="nota">outbox: se reintentan hasta llegar</div></div>
    <div class="tarjeta ancha"><div class="et">Réplicas</div><div id="replicas" class="replicas"><span class="nota">Comprobando…</span></div></div>
  </div>

  <h2>Dependencias</h2>
  <div class="deps">
    <div class="tarjeta dep"><div><b>Pagos</b><div class="nota">P03 · paga los siniestros</div></div><span class="chip" id="dep-pagos">—</span></div>
    <div class="tarjeta dep"><div><b>Identidad</b><div class="nota">P01 · firma los tokens</div></div><span class="chip" id="dep-identidad">—</span></div>
    <div class="tarjeta dep"><div><b>Réplicas</b><div class="nota">tras nginx · least_conn</div></div><span class="chip" id="dep-replicas">—</span></div>
  </div>

  <h2>Cómo encajamos en la ciudad</h2>
  <div class="tarjeta flujo">
    <div class="nodo"><b>Hospital</b><span>P06 · pregunta y da altas</span></div>
    <div class="flecha">cobertura<br>alta.medica</div>
    <div class="nodo yo"><b>Aseguradora</b><span>P07 · decide y paga</span></div>
    <div class="flecha">siniestro-&lt;id&gt;<br>una sola vez</div>
    <div class="nodo"><b>Pagos</b><span>P03 · mueve el dinero</span></div>
  </div>

  <h2>Rutas principales</h2>
  <div class="tarjeta tabla"><table>
    <thead><tr><th>Método</th><th>Ruta</th><th class="oculta-movil">Quién</th><th>Qué hace</th></tr></thead>
    <tbody>{filas}</tbody></table></div>

  <h2>Blindaje</h2>
  <div class="blindaje">{blindaje}</div>
</main>
<footer><div class="marco pie">
  <div class="firma">Hecho por <a href="https://github.com/{a}" rel="noopener noreferrer" target="_blank"><b>@{a}</b></a> y <a href="https://github.com/{b}" rel="noopener noreferrer" target="_blank"><b>@{b}</b></a></div>
  <div><a href="/api">Documentación de la API</a> · <a href="/docs">Swagger</a> · <a href="/info">/info</a> · <a href="/salud/listo">/salud/listo</a> · <a href="/metricas">/metricas</a></div>
</div></footer>
<script>{SCRIPT}</script>
</body></html>"""


PAGINA = _pagina()

CABECERAS = {
    "Content-Security-Policy": (
        f"default-src 'none'; script-src {HUELLA_SCRIPT}; style-src {HUELLA_ESTILO}; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


@router.get("/favicon.ico", include_in_schema=False)
def icono() -> Response:
    return Response(ESCUDO.replace(' aria-hidden="true"', ' xmlns="http://www.w3.org/2000/svg"'),
                    media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400",
                                                         "X-Content-Type-Options": "nosniff"})


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
def panel() -> HTMLResponse:
    return HTMLResponse(PAGINA, headers=CABECERAS)
