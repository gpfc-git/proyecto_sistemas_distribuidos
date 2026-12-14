"""Documentación de la API con el diseño del panel: GET /api (sin token). Dueño: Alejandro.

Lee /openapi.json (que ya es público) y lo pinta agrupado por quién lo usa. Para probar las rutas
sigue estando /docs (Swagger). Mismo blindaje que el panel: CSP por huellas y todo con textContent.
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from . import panel

router = APIRouter()

ESTILO_API = """
a.marca{color:var(--texto);text-decoration:none}
.grupo{margin-top:34px}.grupo h3{margin:0 0 4px;font-size:20px}.grupo>p{margin:0 0 14px;color:var(--suave)}
.ruta{background:var(--panel);border:1px solid var(--borde);border-radius:14px;margin-bottom:12px;overflow:hidden}
.ruta summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:12px;padding:14px 18px;flex-wrap:wrap}
.ruta summary::-webkit-details-marker{display:none}.ruta summary:hover{background:#13203a}
.ruta summary code{font-family:var(--mono);font-size:14px;overflow-wrap:anywhere}
.ruta summary .res{color:var(--suave);font-size:13.5px;margin-left:auto}
.ruta[open] summary{border-bottom:1px solid var(--borde)}
.cuerpo{padding:16px 18px;display:grid;gap:14px}.cuerpo p{margin:0;color:#c9d4e4}
.cuerpo h4{margin:0 0 6px;font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:var(--suave)}
.cuerpo pre{margin:0;background:#0a1120;border:1px solid var(--borde);border-radius:10px;padding:12px 14px;
font-family:var(--mono);font-size:12.5px;color:#cfe;overflow-x:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.params td,.params th{padding:6px 10px;font-size:13px}.params code{font-family:var(--mono)}
.codigos{display:flex;flex-wrap:wrap;gap:8px}
.cod{font-family:var(--mono);font-size:12px;padding:3px 8px;border-radius:6px;border:1px solid var(--borde);background:#0f1a2c}
.cod.b{color:var(--verde)}.cod.e{color:var(--ambar)}
.m.put,.m.delete,.m.patch{color:var(--rojo)}
.candado{font-size:12px;color:var(--suave);border:1px solid var(--borde);border-radius:999px;padding:2px 9px}
.intro{display:grid;grid-template-columns:2fr 1fr;gap:14px}
.intro .tarjeta p{margin:6px 0 0;color:var(--suave);font-size:14px}
@media (max-width:860px){.intro{grid-template-columns:1fr}.ruta summary .res{margin-left:0;flex-basis:100%}}
"""

SCRIPT_API = """
(function(){
  var $=function(id){return document.getElementById(id)};
  function el(tag,clase,texto){var e=document.createElement(tag);if(clase)e.className=clase;if(texto!==undefined)e.textContent=texto;return e}
  var GRUPOS=[['Hospital','Lo que usa el Hospital en cada ingreso: cobertura antes de ingresar y el siniestro al dar el alta.'],
    ['Pólizas','Alta de pólizas de los ciudadanos.'],
    ['Inspector','Solo para el inspector: lo que tiene que cuadrar, analítica, seguridad y alertas.'],
    ['Contrato común','Lo que tienen todos los servicios de la ciudad: salud, información, métricas, auditoría y eventos.']];
  var COMUN={'/salud/vivo':'¿Responde el proceso? No mira dependencias.','/salud/listo':'¿Puede atender? Con el estado del cortacircuitos de cada dependencia.',
    '/info':'Servicio, pareja, versión y dependencias.','/metricas':'Métricas RED: peticiones, errores 5xx, p50, p99 y eventos en cola.',
    '/v1/auditoria':'Contadores para comprobar los invariantes (rol inspector).','/v1/eventos':'Recibe eventos {id, tipo, origen, fecha, datos}; un id repetido se ignora.'};
  var PUBLICAS=['/salud/vivo','/salud/listo','/info','/metricas'];
  function ejemplo(spec,op){
    var c=op.requestBody&&op.requestBody.content&&op.requestBody.content['application/json'];if(!c)return null;
    var s=c.schema||{};if(s.$ref){var n=s.$ref.split('/').pop();s=(spec.components.schemas||{})[n]||{}}
    if(s.examples&&s.examples.length)return s.examples[0];
    var o={};Object.keys(s.properties||{}).forEach(function(k){var t=s.properties[k].type;o[k]=t==='integer'?0:(t==='boolean'?true:'…')});
    return Object.keys(o).length?o:null}
  function tarjeta(spec,ruta,metodo,op){
    var d=el('details','ruta'),s=el('summary');
    s.appendChild(el('span','m '+metodo,metodo.toUpperCase()));s.appendChild(el('code','',ruta));
    if(PUBLICAS.indexOf(ruta)<0)s.appendChild(el('span','candado','con token'));
    s.appendChild(el('span','res',op.summary||COMUN[ruta]||''));d.appendChild(s);
    var b=el('div','cuerpo');
    var texto=op.description||COMUN[ruta];if(texto)b.appendChild(el('p','',texto));
    var ps=(op.parameters||[]).filter(function(p){return p.in!=='header'||p.name==='idempotency-key'});
    if(ps.length){var w=el('div');w.appendChild(el('h4','','Parámetros'));var t=el('table','params'),tb=el('tbody');
      ps.forEach(function(p){var tr=el('tr');var td=el('td');td.appendChild(el('code','',p.name));tr.appendChild(td);
        tr.appendChild(el('td','',p.in));tr.appendChild(el('td','',p.required?'obligatorio':'opcional'));tb.appendChild(tr)});
      t.appendChild(tb);w.appendChild(t);b.appendChild(w)}
    var ej=ejemplo(spec,op);
    var curl='curl'+(metodo==='get'?'':' -X '+metodo.toUpperCase())+' http://'+location.host+ruta.replace('{poliza_id}','pol-…').replace('{sid}','…')+
      (ruta.indexOf('cobertura')>=0?'?acto=ingreso':'')+(PUBLICAS.indexOf(ruta)<0?' \\\\\\n  -H "Authorization: Bearer $TOKEN"':'')+
      (ej?' \\\\\\n  -H "Content-Type: application/json" \\\\\\n  -d \\''+JSON.stringify(ej)+'\\'':'');
    var w2=el('div');w2.appendChild(el('h4','','Ejemplo'));w2.appendChild(el('pre','',curl));b.appendChild(w2);
    var cods=Object.keys(op.responses||{}).filter(function(k){return k!=='422'});if(cods.length){var w3=el('div');w3.appendChild(el('h4','','Respuestas'));var cs=el('div','codigos');
      cods.forEach(function(k){var r=op.responses[k];var x=el('span','cod '+(k[0]==='2'?'b':'e'),k+' · '+(r.description==='Successful Response'?'Correcto':(r.description||'')));cs.appendChild(x)});
      w3.appendChild(cs);b.appendChild(w3)}
    d.appendChild(b);return d}
  fetch('/openapi.json',{cache:'no-store',credentials:'omit'}).then(function(r){return r.json()}).then(function(spec){
    var porGrupo={};GRUPOS.forEach(function(g){porGrupo[g[0]]=[]});
    Object.keys(spec.paths).sort().forEach(function(ruta){var ms=spec.paths[ruta];Object.keys(ms).forEach(function(m){
      var op=ms[m];var g=(op.tags&&op.tags[0])||'Contrato común';if(!porGrupo[g])porGrupo[g]=[];porGrupo[g].push([ruta,m,op])})});
    var cont=$('grupos');cont.textContent='';var total=0;
    GRUPOS.forEach(function(g){var lista=porGrupo[g[0]];if(!lista.length)return;var sec=el('section','grupo');
      sec.appendChild(el('h3','',g[0]));sec.appendChild(el('p','',g[1]));
      lista.forEach(function(x){sec.appendChild(tarjeta(spec,x[0],x[1],x[2]));total++});cont.appendChild(sec)});
    $('version').textContent=(spec.info&&spec.info.title||'')+' · '+(spec.info&&spec.info.version||'');
    $('total').textContent=total+' rutas';
  }).catch(function(){$('grupos').textContent='No se pudo leer /openapi.json.'});
})();
"""

HUELLA_SCRIPT_API = panel._huella(SCRIPT_API)
HUELLA_ESTILO_API = panel._huella(ESTILO_API)

PAGINA_API = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>API · Aseguradora de salud · P07</title>
<style>{panel.ESTILO}</style><style>{ESTILO_API}</style></head>
<body>
<header><div class="marco barra">
  <a class="marca" href="/">{panel.ESCUDO}<div><b>Aseguradora de salud</b><small id="version">Documentación de la API</small></div></a>
  <div class="estado ok"><span class="punto"></span><span class="t" id="total">Cargando…</span></div>
</div></header>
<main class="marco">
  <section class="portada">
    <p class="sobre">Documentación de la API · P07</p>
    <h1>Cómo hablar con la Aseguradora.</h1>
    <p class="lead">Todas las rutas, agrupadas por quién las usa, con un ejemplo listo para copiar. Para probarlas desde el navegador, abre <a href="/docs">/docs</a>.</p>
  </section>
  <div class="intro">
    <div class="tarjeta"><b>Autenticación</b><p>Token de Identidad (P01) en la cabecera <code>Authorization: Bearer …</code>. Firma RS256 y caducidad obligatorias. Sin token o con uno falso, 401; con un rol que no toca, 403.</p></div>
    <div class="tarjeta"><b>Reintentos seguros</b><p>Manda <code>Idempotency-Key</code> en los POST: repetir con la misma clave devuelve la misma respuesta y nunca duplica.</p></div>
  </div>
  <div id="grupos"><p class="lead">Cargando la especificación…</p></div>
</main>
<footer><div class="marco pie">
  <div class="firma">Hecho por <a href="https://github.com/{panel.AUTORES[0]}" rel="noopener noreferrer" target="_blank"><b>@{panel.AUTORES[0]}</b></a> y <a href="https://github.com/{panel.AUTORES[1]}" rel="noopener noreferrer" target="_blank"><b>@{panel.AUTORES[1]}</b></a></div>
  <div><a href="/">Panel en directo</a> · <a href="/docs">Probar en Swagger</a> · <a href="/openapi.json">openapi.json</a></div>
</div></footer>
<script>{SCRIPT_API}</script>
</body></html>"""

CABECERAS_API = {**panel.CABECERAS, "Content-Security-Policy": (
    f"default-src 'none'; script-src {HUELLA_SCRIPT_API}; style-src {panel.HUELLA_ESTILO} {HUELLA_ESTILO_API}; "
    "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")}


@router.get("/api", response_class=HTMLResponse, include_in_schema=False)
def documentacion_api() -> HTMLResponse:
    return HTMLResponse(PAGINA_API, headers=CABECERAS_API)
