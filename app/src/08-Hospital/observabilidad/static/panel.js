const $ = selector => document.querySelector(selector);
const nombres={hospital:"Hospital",clientes:"Clientes",aseguradora:"Aseguradora",identidad:"Identidad",notificaciones:"Notificaciones",emergencias:"Emergencias 112"};
const hora=ts=>new Date(ts*1000).toLocaleTimeString("es-MX",{hour12:false});
const clase=c=>c===0||c>=500?"error":c>=400?"rechazo":"bien";
const etiqueta=c=>c===0?"Sin respuesta":c>=500?"Error":c>=400?"Rechazada":"Correcta";
const numero=n=>n===null||n===undefined?"Sin dato":Number(n).toLocaleString("es-MX",{maximumFractionDigits:1});
let ciudad=null,datos=null,seleccion="hospital",soloProblemas=false,ultimo=0;
let devolverFoco=null,peticionSeleccionada=null;
let pausado=matchMedia("(prefers-reduced-motion: reduce)").matches;
const inicio=Date.now()/1000;

function elemento(tag,texto,claseCSS){
 const e=document.createElement(tag);if(texto!==undefined)e.textContent=texto;if(claseCSS)e.className=claseCSS;return e;
}
function relato(p){
 const destino=nombres[p.destino]||"El servicio";
 let titulo;
 if(p.codigo===0)titulo="No se obtuvo una respuesta de "+destino+".";
 else if(p.codigo>=500)titulo=destino+" respondió con un error.";
 else if(p.codigo===401)titulo=destino+" pidió una credencial válida.";
 else if(p.codigo===403)titulo=destino+" rechazó la operación.";
 else if(p.codigo===429)titulo="La petición superó el límite permitido.";
 else if(p.codigo===409)titulo="La operación encontró un conflicto.";
 else if(p.codigo===404)titulo="No se encontró la ruta o el recurso solicitado.";
 else if(p.codigo>=400)titulo="La petición no fue aceptada.";
 else if(p.ruta==="/v1/ingresos"&&p.metodo==="POST"&&p.codigo===201)titulo="Hospital confirmó un ingreso.";
 else if(p.ruta.endsWith("/alta")&&p.metodo==="POST")titulo="Hospital confirmó el alta.";
 else if(p.ruta==="/v1/pacientes"&&p.codigo===201)titulo="Hospital registró un paciente.";
 else if(p.ruta==="/v1/eventos")titulo=destino+" recibió un evento.";
 else if(p.destino==="aseguradora")titulo="Aseguradora respondió a la consulta.";
 else if(p.ruta==="/v1/camas")titulo="Hospital respondió la consulta de camas.";
 else titulo=destino+" atendió una petición.";
 let detalle=p.codigo?"Respuesta HTTP "+p.codigo+" en "+numero(p.ms)+" ms.":"La llamada terminó sin una respuesta HTTP.";
 if(!p.completa)detalle+=" La operación no se registró como completa.";
 return {titulo,detalle};
}
function consecuencia(p){
 if(p.codigo===0)return "No llegó una respuesta HTTP. Este registro no permite saber si el otro servicio alcanzó a completar la operación.";
 if(p.codigo>=500)return "El servicio respondió con un error. Este registro por sí solo no confirma qué cambios llegaron a guardarse.";
 if(p.codigo===401)return "La petición no fue aceptada con esa credencial. Revisa la autenticación antes de repetirla.";
 if(p.codigo===403)return "La petición fue rechazada. El código HTTP no identifica por sí solo qué permiso o regla causó el rechazo.";
 if(p.codigo===409)return "Hay un conflicto con el estado del recurso. Revisa el ingreso y la clave de idempotencia antes de repetir.";
 if(p.codigo===429)return "El límite de peticiones rechazó esta operación. Espera antes de volver a intentarlo.";
 if(p.codigo>=400)return "La petición no fue aceptada. Los datos técnicos muestran la ruta y el código, sin guardar el contenido del paciente.";
 if(p.ruta==="/v1/ingresos"&&p.metodo==="POST"&&p.codigo===201)return "Hospital confirmó la creación del ingreso. El registro no muestra datos del paciente ni prueba que otros servicios ya recibieron sus eventos.";
 if(p.ruta.endsWith("/alta")&&p.metodo==="POST"&&p.codigo===201)return "Hospital confirmó el alta. Esto no confirma que Aseguradora haya pagado ni que una notificación haya llegado.";
 if(p.ruta==="/v1/eventos")return "El receptor respondió correctamente al envío. Aquí no se guarda el cuerpo: no distingue evento nuevo de repetido ni prueba el resultado de procesos posteriores.";
 if(p.destino==="aseguradora")return "La consulta obtuvo una respuesta HTTP correcta. Como no guardamos el cuerpo, esta vista no permite afirmar si la póliza tiene cobertura.";
 return "El servicio respondió correctamente. El estado actual y el contenido de la respuesta no se deducen únicamente de este registro.";
}
function elegirPeticion(p){
 peticionSeleccionada=p;
 const r=relato(p);
 $("#recorrido").hidden=false;
 $("#recorrido").className="recorrido "+clase(p.codigo);
 $("#recorrido-titulo").textContent=r.titulo;
 $("#recorrido-ruta").textContent=(nombres[p.origen]||p.origen)+" → "+(nombres[p.destino]||p.destino);
 $("#recorrido-explicacion").textContent=r.detalle;
 $("#recorrido-efecto").textContent=consecuencia(p);
 $("#recorrido-hora").textContent=hora(p.ts)+" · "+p.metodo+" "+p.ruta;
 $("#recorrido-mapa").textContent="Recorrido de la petición de las "+hora(p.ts)+". La línea señala una operación ya terminada, no tráfico en curso.";
 const visible=ciudad?.mostrarRecorrido(p);
 if(!visible)$("#recorrido-mapa").textContent=ciudad?"No hay un trayecto dibujable para los servicios de este registro. Consulta sus datos técnicos.":"Vista sin 3D: el origen, destino y resultado están en la ficha.";
 for(const b of $("#eventos").querySelectorAll(".evento"))b.setAttribute("aria-pressed",String(b.dataset.peticion===p.id));
 $("#recorrido-titulo").setAttribute("tabindex","-1");$("#recorrido-titulo").focus();
}
function quitarPeticion(){
 peticionSeleccionada=null;ciudad?.limpiarRecorrido();
 $("#recorrido").hidden=true;
 $("#recorrido-mapa").textContent="Selecciona una petición para seguir su recorrido.";
 for(const b of $("#eventos").querySelectorAll(".evento"))b.setAttribute("aria-pressed","false");
}
function abrirDetalle(p){
 devolverFoco=p.id;
 const r=relato(p);$("#detalle-explicacion").textContent=r.titulo+" "+r.detalle;
 const campos={"Hora":hora(p.ts),"Origen":nombres[p.origen]||p.origen,"Destino":nombres[p.destino]||p.destino,
 "Operación":p.metodo+" "+p.ruta,"HTTP":p.codigo||"Sin respuesta","Duración":numero(p.ms)+" ms",
 "Réplica":p.replica,"Bytes leídos de la petición":p.bytes_entrada===null?"No medidos":p.bytes_entrada,
 "Bytes del cuerpo de respuesta":p.bytes_salida===null?"No medidos":p.bytes_salida,
 "Traza":p.traza||"Tarea en segundo plano","Observación":p.id};
 const dl=$("#detalle-campos");dl.replaceChildren();
 for(const [k,v]of Object.entries(campos)){dl.append(elemento("dt",k),elemento("dd",String(v)))}
 $("#detalle").showModal();
}
function mostrarEventos(){
 if(!datos)return;
 const lista=datos.peticiones.filter(p=>(seleccion==="hospital"||p.origen===seleccion||p.destino===seleccion)&&(!soloProblemas||p.codigo===0||p.codigo>=400));
 const ol=$("#eventos");
 const foco=document.activeElement?.dataset.peticion, scroll=ol.scrollTop;
 ol.replaceChildren();
 if(!lista.length)ol.append(elemento("li","No hay operaciones registradas para esta selección. Las conexiones sin observaciones permanecen quietas.","vacio"));
 const visibles=lista.slice(0,30);
 if(foco&&!visibles.some(p=>p.id===foco)){const anterior=lista.find(p=>p.id===foco);if(anterior)visibles.push(anterior)}
 for(const p of visibles){
  const li=elemento("li"),b=elemento("button",undefined,"evento"),cab=elemento("span",undefined,"evento-hora"),r=relato(p);
  cab.append(elemento("span",hora(p.ts)),elemento("span",etiqueta(p.codigo),"estado-peticion "+clase(p.codigo)));
  b.append(cab,elemento("strong",r.titulo),elemento("p",r.detalle),
    elemento("code",p.metodo+" "+p.ruta+" · "+p.replica));
  b.dataset.peticion=p.id;
  b.setAttribute("aria-pressed",String(peticionSeleccionada?.id===p.id));
  b.onclick=()=>elegirPeticion(p);li.append(b);ol.append(li);
 }
 if(foco){
  const destino=[...ol.querySelectorAll("button")].find(b=>b.dataset.peticion===foco);
  (destino||$("#todas")).focus({preventScroll:true});
 }
 ol.scrollTop=scroll;
 const tb=$("#filas");tb.replaceChildren();
 for(const p of lista){
  const tr=elemento("tr");
  const valores=[hora(p.ts),(nombres[p.origen]||p.origen)+" → "+(nombres[p.destino]||p.destino),
   p.metodo+" "+p.ruta,p.codigo||"Sin respuesta",numero(p.ms)+" ms",
   (p.bytes_entrada===null?"—":p.bytes_entrada)+" / "+(p.bytes_salida===null?"—":p.bytes_salida)+" B",p.replica];
  for(const v of valores)tr.append(elemento("td",String(v)));tb.append(tr);
 }
}
function seleccionar(id){
 quitarPeticion();seleccion=id;ciudad?.seleccionar(id);
 $("#seleccion").textContent=(nombres[id]||id)+" / detalle";
 $("#relato-contexto").textContent=id==="hospital"?"Actividad observada de Hospital y sus dependencias.":"Operaciones registradas con "+nombres[id]+". Sin registro no implica que esté caído.";
 mostrarEventos();
}
function mostrarHospital(){
 const raiz=$("#replicas");raiz.replaceChildren();
 for(const r of datos.replicas){
  const div=elemento("div",undefined,"replica");
  div.append(elemento("strong",r.replica),elemento("span",r.estado==="listo"?"Lista para atender":r.estado==="degradado"?"Modo degradado":"Sin conexión","estado "+r.estado));
  div.append(elemento("div",numero(r.p99_ms)+(r.p99_ms===null?"":" ms"),"medida"),
    elemento("p","p99 · tiempo de respuesta"),
    elemento("p",numero(r.rps)+" peticiones/s · "+numero(r.errores_5xx)+" errores 5xx"));
  raiz.append(div);
 }
 const h=datos.hospital,camas=$("#camas");camas.replaceChildren();
 if(!h){$("#camas-resumen").textContent="Sin datos de camas";$("#coberturas").textContent="No se pudo leer la base de Hospital.";return}
 const libres=h.camas.filter(c=>!c.ocupada).length;
 $("#camas-resumen").textContent=libres+" de "+h.camas.length+" camas libres";
 for(const planta of [...new Set(h.camas.map(c=>c.planta))]){
  const fila=elemento("div",undefined,"planta");fila.append(elemento("span","Planta "+planta));
  for(const c of h.camas.filter(c=>c.planta===planta))fila.append(elemento("span",c.cama+" · "+(c.ocupada?"Ocupada":"Libre"),"cama"+(c.ocupada?" ocupada":"")));
  camas.append(fila);
 }
 $("#coberturas").textContent=h.coberturas_pendientes+" coberturas pendientes de comprobar.";
}
function grafica(){
 const svg=$("#grafica");svg.replaceChildren();
 const crear=(tag,attrs,text)=>{const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const[k,v]of Object.entries(attrs))e.setAttribute(k,v);if(text)e.textContent=text;svg.append(e);return e};
 const filas=datos.historial,validas=filas.filter(f=>f.p99_ms!==null);
 if(!validas.length){crear("text",{x:20,y:75,fill:"#56616d","font-size":13},"Esperando mediciones reales de las réplicas…");return}
 const max=Math.max(10,...validas.map(f=>f.p99_ms))*1.15;
 const fin=Date.now()/1000,desde=Math.min(fin-30,filas[0].ts),colores=["#346ba0","#25796b"];
 crear("line",{x1:42,y1:108,x2:745,y2:108,stroke:"#d6dce1"});
 crear("text",{x:8,y:25,fill:"#56616d","font-size":12},Math.round(max)+" ms");
 crear("text",{x:18,y:110,fill:"#56616d","font-size":12},"0");
 for(const [i,replica]of Object.keys(Object.fromEntries(filas.map(f=>[f.replica,true]))).entries()){
  let puntos=[];
  const dibujar=()=>{if(puntos.length)crear("polyline",{points:puntos.join(" "),fill:"none",stroke:colores[i%2],"stroke-width":2});puntos=[]};
  for(const f of filas.filter(f=>f.replica===replica)){
   if(f.p99_ms===null){dibujar();continue}
   puntos.push((42+(f.ts-desde)/(fin-desde)*695).toFixed(1)+","+(108-f.p99_ms/max*88).toFixed(1));
  }dibujar();
  crear("text",{x:510+i*100,y:22,fill:colores[i%2],"font-size":12},replica);
 }
 crear("text",{x:42,y:130,fill:"#56616d","font-size":12},hora(desde));
 crear("text",{x:695,y:130,fill:"#56616d","font-size":12},hora(fin));
}
async function actualizar(){
 try{
  const respuesta=await fetch("/api/estado",{signal:AbortSignal.timeout(6000)});
  if(!respuesta.ok)throw Error("Lectura no disponible");
  datos=await respuesta.json();
  $("#demostrar").hidden=!datos.demo_disponible;
  $("#demostrar").disabled=!datos.demo_disponible||datos.demo?.estado==="ejecutando";
  $("#paso-demo").textContent=datos.demo_disponible?datos.demo.paso:"Vista de observación. No se generan operaciones desde este entorno.";
  $("#ambiente").textContent=datos.simulado?"Laboratorio · datos de prueba":"Hospital · entorno real";
  $("#ambiente").classList.toggle("aviso",datos.simulado);
  const vieja=!datos.ts||Date.now()/1000-datos.ts>12;
  $("#conexion").textContent=vieja?"Sin lectura reciente":"Actualizado a las "+hora(datos.ts);
  $("#avisos").textContent=!datos.registro_ok?"El registro no se puede leer. Revisa el almacenamiento.":vieja?"Las lecturas están desactualizadas; los datos anteriores no prueban el estado actual.":datos.replicas.some(r=>r.estado==="sin_conexion")?"Una réplica no respondió a la sonda. Consulta su estado en el detalle.":"";
  for(const p of [...datos.peticiones].reverse()){
   if(p.sec>ultimo&&p.ts>=inicio-2)ciudad?.pulso(p);
  }
  if(datos.peticiones.length)ultimo=Math.max(ultimo,...datos.peticiones.map(p=>p.sec));
  mostrarEventos();mostrarHospital();grafica();
  $("#resumen-peticiones").textContent=String(datos.peticiones.length);
  $("#resumen-errores").textContent=String(datos.peticiones.filter(p=>p.codigo===0||p.codigo>=500).length);
  $("#resumen-camas").textContent=datos.hospital?datos.hospital.camas.filter(c=>!c.ocupada).length+" / "+datos.hospital.camas.length:"Sin dato";
  $("#resumen-replicas").textContent=datos.replicas.filter(r=>r.estado==="listo").length+" / "+datos.replicas.length;
 }catch{
  $("#conexion").textContent="Sin conexión con el observador";
  $("#avisos").textContent="No se pudo actualizar. Lo que ves es la última lectura, no el estado actual.";
 }finally{setTimeout(actualizar,2000)}
}
$("#recorrido-tecnico").onclick=()=>{if(peticionSeleccionada)abrirDetalle(peticionSeleccionada)};
$("#recorrido-cerrar").onclick=()=>{
 const id=peticionSeleccionada?.id;quitarPeticion();
 const activador=[...$("#eventos").querySelectorAll(".evento")].find(b=>b.dataset.peticion===id);
 (activador||$("#todas")).focus();
};
$("#detalle").addEventListener("close",()=>{
 const boton=[...$("#eventos").querySelectorAll("button")].find(b=>b.dataset.peticion===devolverFoco);
 (boton||$("#todas")).focus({preventScroll:true});
});
$("#todas").onclick=()=>{soloProblemas=false;$("#todas").setAttribute("aria-pressed","true");$("#problemas").setAttribute("aria-pressed","false");mostrarEventos()};
$("#problemas").onclick=()=>{soloProblemas=true;$("#todas").setAttribute("aria-pressed","false");$("#problemas").setAttribute("aria-pressed","true");mostrarEventos()};
let vistaActiva="ciudad";
function ver(vista){
 vistaActiva=vista;
 for(const v of ["ciudad","datos","hospital"]){
  $("#vista-"+v).hidden=v!==vista;
  $("#ver-"+v).setAttribute("aria-pressed",String(v===vista));
 }

}
for(const v of ["ciudad","datos","hospital"])$("#ver-"+v).onclick=()=>ver(v);
$("#presentar").onclick=async()=>{
 const activo=!document.body.classList.contains("presentacion");
 document.body.classList.toggle("presentacion",activo);
 $("#presentar").setAttribute("aria-pressed",String(activo));
 $("#presentar").textContent=activo?"Salir de presentación":"Modo presentación";
 ver(vistaActiva);
 try{
  if(activo&&!document.fullscreenElement)await document.documentElement.requestFullscreen();
  else if(!activo&&document.fullscreenElement)await document.exitFullscreen();
 }catch{/* El modo de lectura grande funciona aunque el navegador no permita pantalla completa. */}
};
$("#demostrar").onclick=async()=>{
 $("#demostrar").disabled=true;
 try{
  const r=await fetch("/api/demostracion",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
  if(!r.ok)throw Error();
  $("#paso-demo").textContent="Iniciando recorrido con datos ficticios…";
 }catch{$("#paso-demo").textContent="No se pudo iniciar. Solo está disponible en el laboratorio."}
};
function botonPausa(){ $("#pausar").textContent=pausado?"Reanudar animación":"Pausar animación";$("#pausar").setAttribute("aria-pressed",String(pausado)) }
$("#pausar").onclick=()=>{pausado=!pausado;ciudad?.pausar(pausado);botonPausa()};
botonPausa();
try{ciudad=await import("./ciudad.js");ciudad.iniciar(seleccionar);ciudad.pausar(pausado)}
catch{$("#sin-webgl").hidden=false;$("#pausar").disabled=true;$("#centrar").disabled=true}
actualizar();
