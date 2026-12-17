import * as THREE from "./vendor/three.module.js";

const sitios = {
  hospital: {nombre:"Hospital · P06", x:0, z:0, color:0x41c7b0},
  identidad: {nombre:"Identidad", x:-9, z:5.5, color:0x7dacf2},
  aseguradora: {nombre:"Aseguradora", x:-8, z:-6, color:0xf2b65f},
  notificaciones: {nombre:"Notificaciones", x:8.5, z:5.5, color:0xc19af5},
  emergencias: {nombre:"Emergencias 112", x:8, z:-6, color:0xff9a73},
  clientes: {nombre:"Peticiones entrantes", x:0, z:10, color:0x90a7bf}
};
let renderer, scene, camera, container, rotation=.5, elevation=.72, distance=44;
let pausado=matchMedia("(prefers-reduced-motion: reduce)").matches;
const pulsos=[], etiquetas=[], edificios={};
let necesitaDibujo=true, recorrido=null, objetivoCamara=null, ultimoFrame=0;
const focoCamara=new THREE.Vector3(0,0,1.3);
const movimientoReducido=matchMedia("(prefers-reduced-motion: reduce)");
function detenerEnfoque(){objetivoCamara=null}
const colorRespuesta=c=>c===0||c>=500?0xff747f:c>=400?0xffcb70:0x54dfc2;
const material=(color)=>new THREE.MeshStandardMaterial({color,roughness:.8});
function caja(w,h,d,x,y,z,color,parent=scene){
 const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),material(color));
 m.position.set(x,y+h/2,z);m.castShadow=true;m.receiveShadow=true;parent.add(m);return m;
}

// Maqueta didáctica del campus; las formas no describen edificios reales.
function volumen(w,h,d,x,y,z,color,parent,r=.2){
 const shape=new THREE.Shape(),a=-w/2,b=-d/2;
 shape.moveTo(a+r,b);shape.lineTo(a+w-r,b);shape.quadraticCurveTo(a+w,b,a+w,b+r);
 shape.lineTo(a+w,b+d-r);shape.quadraticCurveTo(a+w,b+d,a+w-r,b+d);
 shape.lineTo(a+r,b+d);shape.quadraticCurveTo(a,b+d,a,b+d-r);
 shape.lineTo(a,b+r);shape.quadraticCurveTo(a,b,a+r,b);
 const geo=new THREE.ExtrudeGeometry(shape,{depth:h,bevelEnabled:false,curveSegments:5});
 geo.rotateX(-Math.PI/2);
 const m=new THREE.Mesh(geo,material(color));m.position.set(x,y,z);
 m.castShadow=true;m.receiveShadow=true;parent.add(m);return m;
}
function cilindro(r,h,x,y,z,color,parent){
 const m=new THREE.Mesh(new THREE.CylinderGeometry(r,r,h,40),material(color));
 m.position.set(x,y+h/2,z);m.castShadow=true;m.receiveShadow=true;parent.add(m);return m;
}
function arbol(x,z,parent){
 cilindro(.055,.5,x,.15,z,0x9b8b72,parent);
 const m=new THREE.Mesh(new THREE.SphereGeometry(.31,10,7),material(0x779786));
 m.scale.y=1.3;m.position.set(x,.85,z);m.castShadow=true;parent.add(m);
}
function ala(w,d,x,z,parent){
 volumen(w,2.4,d,x,.25,z,0xe6e9e7,parent,.3);
 // Bandas de vidrio continuas y losas voladas, no ventanas pegadas.
 for(const y of [.65,1.45]){
  caja(w-.3,.55,.035,x,y,z+d/2+.015,0x426b79,parent);
  caja(w-.3,.55,.035,x,y,z-d/2-.015,0x426b79,parent);
  for(let i=0;i<Math.floor(w/.6);i++){
   const px=x-w/2+.4+i*.6;
   caja(.035,.55,.055,px,y,z+d/2+.035,0xe4e9e7,parent);
  }
  volumen(w+.18,.1,d+.18,x,y+.6,z,0xf7f7f1,parent,.32);
 }
 volumen(w+.3,.16,d+.3,x,2.65,z,0xf9faf6,parent,.35);
}
function edificio(id,s){
 const g=new THREE.Group();g.position.set(s.x,0,s.z);scene.add(g);edificios[id]=g;
 if(id==="hospital"){
  volumen(9,.2,7,0,0,0,0xe3e5de,g,.8);
  ala(7,1.8,0,-1.9,g);
  const izquierda=new THREE.Group();izquierda.position.set(-2.7,0,.7);izquierda.rotation.y=Math.PI/2;g.add(izquierda);ala(3.4,1.8,0,0,izquierda);
  const derecha=izquierda.clone();derecha.position.x=2.7;g.add(derecha);
  volumen(3.2,.1,3.3,0,.22,.35,0xb9cbb9,g,.5);
  for(const x of [-.9,.9])for(const z of [-.3,1])arbol(x,z,g);
  // Vestíbulo acristalado y marquesina que abre el patio hacia la entrada.
  volumen(2.7,1.1,1.05,0,.23,2.45,0x658d95,g,.15);
  volumen(3.5,.12,1.8,0,1.4,2.65,0xf8faf5,g,.3);
  for(const x of [-1.4,1.4])cilindro(.045,1.2,x,.22,3.1,0xa0aaa6,g);
  volumen(2.3,.08,1.6,0,.12,3.55,0xd4d8d1,g,.15);
  // H en la marquesina: señal hospitalaria, sin emblema de Cruz Roja.
  for(const x of [-.15,.15])caja(.07,.38,.04,x,1.02,3.2,0x216c5c,g);
  caja(.3,.07,.04,0,1.17,3.2,0x216c5c,g);
  volumen(.65,.025,2.9,0,.33,.7,0xdedbcf,g,.08);
 }else if(id==="identidad"){
  cilindro(1.25,2.5,0,.15,0,0x7d9ba4,g);
  for(const y of [.18,1,1.8,2.65])cilindro(1.4,.1,0,y,0,0xf4f5ef,g);
  for(let i=0;i<12;i++){
   const a=i*Math.PI/6;cilindro(.035,2.4,Math.cos(a)*1.26,.2,Math.sin(a)*1.26,0xe6eae4,g);
  }
 }else if(id==="aseguradora"){
  volumen(3.3,1.5,2.2,0,.15,0,0xe5e4d8,g,.45);
  volumen(3.5,.18,2.4,0,1.65,0,0xfaf9ee,g,.5);
  caja(2.7,.85,.04,0,.45,1.11,0x88a49f,g);
  for(const x of [-1.1,-.55,0,.55,1.1])caja(.07,1.3,.18,x,.25,1.2,0xc0ad8e,g);
 }else if(id==="emergencias"){
  volumen(3.5,1.4,2.5,0,.15,0,0xe9e5e0,g,.2);
  volumen(3.8,.15,2.8,0,1.55,0,0xfaf7ef,g,.2);
  for(const x of [-.85,.85])caja(1.1,1,.05,x,.2,1.27,0x9eadae,g);
  caja(3.4,.1,.07,0,1.32,1.28,0xca866c,g);
  cilindro(.65,.04,0,1.72,0,0xd5d9d3,g);
 }else if(id==="notificaciones"){
  volumen(2.9,1,2.4,0,.15,0,0xe6e8ed,g,.6);
  cilindro(.75,1.3,0,1.15,0,0xb6b9cb,g);
  cilindro(.85,.12,0,2.45,0,0xf1f1f3,g);
  const disco=new THREE.Mesh(new THREE.SphereGeometry(.6,20,10,0,Math.PI*2,0,Math.PI/2),material(0xd8dbe5));
  disco.position.set(0,2.65,0);disco.rotation.z=.45;g.add(disco);
  cilindro(.045,1.4,.15,2.45,0,0x697987,g);
  const antena=new THREE.Mesh(new THREE.SphereGeometry(.11,12,8),material(0x697987));
  antena.position.set(.15,3.9,0);g.add(antena);
 }else{
  volumen(3.8,.15,2,0,.1,0,0xe0e5df,g,.8);
  for(const x of [-1.2,0,1.2]){cilindro(.25,.65,x,.25,0,0xa7bab4,g);cilindro(.22,.28,x,.9,0,0xd4ded8,g)}
 }
}
function actualizarCamara(){
 necesitaDibujo=true;
 const ajuste=distance*Math.max(1,1/camera.aspect);
 camera.position.set(Math.sin(rotation)*Math.cos(elevation)*ajuste,Math.sin(elevation)*ajuste,Math.cos(rotation)*Math.cos(elevation)*ajuste);
 camera.position.add(focoCamara);
 camera.lookAt(focoCamara);
}
export function iniciar(alSeleccionar){
 container=document.querySelector("#escena");
 renderer=new THREE.WebGLRenderer({antialias:true,alpha:false});
 renderer.setPixelRatio(Math.min(devicePixelRatio,1.75));
 renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFShadowMap;
 renderer.setClearColor(0xf1f3ef);
 renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.05;
 container.append(renderer.domElement);
 scene=new THREE.Scene();
 camera=new THREE.PerspectiveCamera(43,1,.1,120);
 scene.add(new THREE.HemisphereLight(0xffffff,0xc3cbc2,1.8));
 const luz=new THREE.DirectionalLight(0xfff9ec,1.8);
 luz.position.set(-12,22,10);luz.castShadow=true;luz.shadow.mapSize.set(2048,2048);
 Object.assign(luz.shadow.camera,{left:-20,right:20,top:20,bottom:-20,near:.5,far:65});
 luz.shadow.bias=-.0005;luz.shadow.radius=4;scene.add(luz);
 volumen(25,.18,23,0,-.25,1,0xe9ece5,scene,2);
 // Senderos finos sobre una base de maqueta clara.
 for(const s of Object.values(sitios)){
  if(s.x===0&&s.z===0)continue;
  const path=new THREE.Line(new THREE.BufferGeometry().setFromPoints([
   new THREE.Vector3(s.x,.02,s.z),new THREE.Vector3(s.x,.02,0),new THREE.Vector3(0,.02,0)]),
   new THREE.LineBasicMaterial({color:0xc2cec6}));
  scene.add(path);
 }
 for(const [id,s] of Object.entries(sitios)){
  edificio(id,s);
  const b=document.createElement("button");b.className="nodo";b.textContent=s.nombre;
  b.setAttribute("aria-pressed",String(id==="hospital"));
  b.addEventListener("click",()=>alSeleccionar(id));
  document.querySelector("#etiquetas").append(b);
  etiquetas.push({id,b,p:new THREE.Vector3(s.x,id==="hospital"?5.1:3.3,s.z)});
  if(id!=="hospital"){
   const curva=new THREE.QuadraticBezierCurve3(new THREE.Vector3(s.x,.5,s.z),new THREE.Vector3(s.x/2,4.4,s.z/2),new THREE.Vector3(0,2,0));
   const linea=new THREE.Line(new THREE.BufferGeometry().setFromPoints(curva.getPoints(35)),new THREE.LineBasicMaterial({color:0x8aa59b,transparent:true,opacity:.3}));
   scene.add(linea);
  }
 }
 actualizarCamara();
 new ResizeObserver(()=>{
  const {clientWidth:w,clientHeight:h}=container;
  if(!w||!h)return;
  renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();actualizarCamara();
 }).observe(container);
 let inicio=null;
 renderer.domElement.addEventListener("pointerdown",e=>{detenerEnfoque();inicio={x:e.clientX,y:e.clientY,r:rotation,v:elevation};renderer.domElement.setPointerCapture(e.pointerId)});
 renderer.domElement.addEventListener("pointermove",e=>{
  if(!inicio)return;rotation=inicio.r-(e.clientX-inicio.x)*.006;elevation=Math.max(.35,Math.min(1.25,inicio.v+(e.clientY-inicio.y)*.004));actualizarCamara();
 });
 renderer.domElement.addEventListener("pointerup",()=>inicio=null);
 renderer.domElement.addEventListener("pointercancel",()=>inicio=null);
 renderer.domElement.addEventListener("wheel",e=>{e.preventDefault();detenerEnfoque();distance=Math.max(22,Math.min(52,distance+e.deltaY*.015));actualizarCamara()},{passive:false});
 document.querySelector("#acercar").onclick=()=>{detenerEnfoque();distance=Math.max(22,distance-3);actualizarCamara()};
 document.querySelector("#alejar").onclick=()=>{detenerEnfoque();distance=Math.min(52,distance+3);actualizarCamara()};
 document.querySelector("#centrar").onclick=()=>{detenerEnfoque();focoCamara.set(0,0,1.3);rotation=.5;elevation=.72;distance=44;actualizarCamara()};
 function frame(t){
  requestAnimationFrame(frame);
  const dt=Math.min(.05,Math.max(0,(t-ultimoFrame)/1000));ultimoFrame=t;
  if(document.hidden)return;
  if(objetivoCamara){
   const inmediato=movimientoReducido.matches||pausado;
   const paso=inmediato?1:1-Math.exp(-dt*12);
   focoCamara.lerp(objetivoCamara.foco,paso);
   distance+=(objetivoCamara.distancia-distance)*paso;
   if(inmediato||(focoCamara.distanceTo(objetivoCamara.foco)<.01&&Math.abs(distance-objetivoCamara.distancia)<.01)){
    focoCamara.copy(objetivoCamara.foco);distance=objetivoCamara.distancia;objetivoCamara=null;
   }
   actualizarCamara();
  }
  if(!necesitaDibujo&&!pulsos.length)return;
  for(let i=pulsos.length-1;i>=0;i--){
   const p=pulsos[i],av=(t-p.inicio)/2000;
   if(av>=1||pausado){scene.remove(p.m);p.m.geometry.dispose();p.m.material.dispose();pulsos.splice(i,1);continue}
   p.m.position.copy(p.curva.getPoint(av));
  }
  for(const {b,p} of etiquetas){
   const v=p.clone().project(camera);
   const x=Math.max(b.offsetWidth/2+8,Math.min(container.clientWidth-b.offsetWidth/2-8,(v.x*.5+.5)*container.clientWidth));
   const y=(-v.y*.5+.5)*container.clientHeight;
   b.style.left="0";b.style.top="0";
   b.style.transform="translate3d("+x+"px,"+y+"px,0) translate(-50%,-50%)";
  }
  renderer.render(scene,camera);necesitaDibujo=false;
 }
 requestAnimationFrame(frame);
}
export function seleccionar(id){
 necesitaDibujo=true;
 for(const e of etiquetas)e.b.setAttribute("aria-pressed",String(e.id===id));
}
export function pausar(valor){pausado=valor;necesitaDibujo=true}
export function pulso(p){
 if(!scene||pausado||pulsos.length>=24)return;
 const a=sitios[p.origen],b=sitios[p.destino];if(!a||!b)return;
 const curva=new THREE.QuadraticBezierCurve3(new THREE.Vector3(a.x,1.6,a.z),new THREE.Vector3((a.x+b.x)/2,5,(a.z+b.z)/2),new THREE.Vector3(b.x,1.6,b.z));
 const m=new THREE.Mesh(new THREE.SphereGeometry(.18,10,8),new THREE.MeshBasicMaterial({color:colorRespuesta(p.codigo)}));
 scene.add(m);pulsos.push({m,curva,inicio:performance.now()});
}


// Selección de una observación terminada. La línea fija no simula tráfico vivo.
export function limpiarRecorrido(){
 detenerEnfoque();
 if(recorrido){
  scene.remove(recorrido);
  recorrido.traverse(o=>{o.geometry?.dispose();if(o.material){const ms=Array.isArray(o.material)?o.material:[o.material];for(const m of ms)m.dispose()}});
  recorrido=null;
 }
 if(renderer)delete renderer.domElement.dataset.recorrido;
 necesitaDibujo=true;
}
export function mostrarRecorrido(p){
 limpiarRecorrido();
 if(!scene||!p)return false;
 const a=sitios[p.origen],b=sitios[p.destino];
 if(!a||!b||a===b)return false;
 const color=p.codigo===0||p.codigo>=500?0xac3345:p.codigo>=400?0x98621b:0x187564;
 const origen=new THREE.Vector3(a.x,2.9,a.z),destino=new THREE.Vector3(b.x,2.9,b.z);
 const curva=new THREE.QuadraticBezierCurve3(origen,
  new THREE.Vector3((a.x+b.x)/2,6,(a.z+b.z)/2),destino);
 recorrido=new THREE.Group();
 recorrido.add(new THREE.Mesh(new THREE.TubeGeometry(curva,48,.045,6,false),new THREE.MeshBasicMaterial({color})));
 for(const punto of [origen,destino]){
  const marca=new THREE.Mesh(new THREE.TorusGeometry(.35,.045,8,24),new THREE.MeshBasicMaterial({color}));
  marca.rotation.x=Math.PI/2;marca.position.copy(punto);recorrido.add(marca);
 }
 const flecha=new THREE.ArrowHelper(curva.getTangent(.72).normalize(),curva.getPoint(.72),.7,color,.38,.28);
 recorrido.add(flecha);scene.add(recorrido);
 renderer.domElement.dataset.recorrido=String(p.id??"");
 objetivoCamara={foco:origen.clone().add(destino).multiplyScalar(.5).setY(1),distancia:36};
 if(movimientoReducido.matches||pausado){
  focoCamara.copy(objetivoCamara.foco);distance=objetivoCamara.distancia;objetivoCamara=null;actualizarCamara();
 }
 necesitaDibujo=true;
 return true;
}
