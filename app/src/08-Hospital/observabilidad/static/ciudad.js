import * as THREE from "./vendor/three.module.js";

const sitios = {
  hospital: {nombre:"Hospital · P06", x:0, z:0, color:0x167660},
  identidad: {nombre:"Identidad", x:-9, z:5.5, color:0x6889a1},
  aseguradora: {nombre:"Aseguradora", x:-8, z:-6, color:0xc2a16b},
  notificaciones: {nombre:"Notificaciones", x:8.5, z:5.5, color:0xa88272},
  emergencias: {nombre:"Emergencias 112", x:8, z:-6, color:0x9b6c71},
  clientes: {nombre:"Peticiones entrantes", x:0, z:10, color:0x879a91}
};
let renderer, scene, camera, container, rotation=.72, elevation=.68, distance=31;
let pausado=matchMedia("(prefers-reduced-motion: reduce)").matches;
const pulsos=[], etiquetas=[], edificios={};
const colorRespuesta=c=>c===0||c>=500?0xb6383b:c>=400?0xb07825:0x168365;
const material=(color)=>new THREE.MeshStandardMaterial({color,roughness:.8});
function caja(w,h,d,x,y,z,color,parent=scene){
 const m=new THREE.Mesh(new THREE.BoxGeometry(w,h,d),material(color));
 m.position.set(x,y+h/2,z);m.castShadow=true;m.receiveShadow=true;parent.add(m);return m;
}
function edificio(id,s){
 const g=new THREE.Group();g.position.set(s.x,0,s.z);scene.add(g);edificios[id]=g;
 caja(4.2,.22,3.8,0,0,0,0xd5e0dc,g);
 if(id==="hospital"){
  caja(3.2,3.6,2.4,0,.22,0,0xfafbf7,g);
  caja(3.35,.2,2.55,0,3.82,0,s.color,g);
  caja(1.7,1.9,2.6,-2.05,.22,.35,0xf0f4ee,g);
  caja(1.7,1.9,2.6,2.05,.22,.35,0xf0f4ee,g);
  caja(1.85,.15,2.75,-2.05,2.12,.35,0x557c9c,g);
  caja(1.85,.15,2.75,2.05,2.12,.35,0x167660,g);
  // Marca hospitalaria geometrica; no es el emblema de la Cruz Roja.
  caja(.23,1,.08,0,2.35,1.24,s.color,g);
  caja(.9,.23,.08,0,2.73,1.25,s.color,g);
  for(const x of [-2.05,2.05]) caja(.55,.9,.09,x,.23,1.69,0x738b97,g);
 }else{
  const alto=id==="identidad"?3.4:id==="clientes"?1.1:2.4;
  caja(2.7,alto,2.3,0,.22,0,0xf6f7f1,g);
  caja(2.86,.18,2.46,0,.22+alto,0,s.color,g);
  for(let y=.8;y<alto;y+=.8)for(const x of [-.8,0,.8])
   caja(.38,.4,.06,x,y,1.17,0x6d8790,g);
  caja(.6,.9,.07,0,.22,1.19,s.color,g);
  if(id==="notificaciones")caja(.2,1.4,.2,.7,2.8,0,s.color,g);
 }
 // Un arbol fijo por parcela da escala; no representa actividad.
 const tronco=new THREE.Mesh(new THREE.CylinderGeometry(.07,.1,.6,6),material(0x9a8b76));
 tronco.position.set(1.8,.5,-1.7);g.add(tronco);
 const copa=new THREE.Mesh(new THREE.IcosahedronGeometry(.48,1),material(0x8aa790));
 copa.position.set(1.8,1,-1.7);copa.castShadow=true;g.add(copa);
}
function actualizarCamara(){
 camera.position.set(Math.sin(rotation)*Math.cos(elevation)*distance,Math.sin(elevation)*distance,Math.cos(rotation)*Math.cos(elevation)*distance);
 camera.lookAt(0,0,1.3);
}
export function iniciar(alSeleccionar){
 container=document.querySelector("#escena");
 renderer=new THREE.WebGLRenderer({antialias:true,alpha:false});
 renderer.setPixelRatio(Math.min(devicePixelRatio,1.75));
 renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;
 renderer.setClearColor(0xe9f0ee);
 container.append(renderer.domElement);
 scene=new THREE.Scene();
 camera=new THREE.PerspectiveCamera(43,1,.1,120);
 scene.add(new THREE.HemisphereLight(0xffffff,0x9bafa2,2.4));
 const luz=new THREE.DirectionalLight(0xfffaf0,3);
 luz.position.set(-12,22,10);luz.castShadow=true;luz.shadow.mapSize.set(2048,2048);
 Object.assign(luz.shadow.camera,{left:-20,right:20,top:20,bottom:-20,near:.5,far:65});
 luz.shadow.bias=-.0005;scene.add(luz);
 caja(26,.25,23,0,-.3,1,0xdce7df);
 // Avenidas que conectan las parcelas.
 caja(23,.025,1.5,0,-.02,0,0xb6c8c0);
 caja(1.5,.025,21,0,-.01,1,0xb6c8c0);
 for(const z of [-6,5.5])caja(19,.025,.75,0,0,z,0xc0d0c8);
 for(const [id,s] of Object.entries(sitios)){
  edificio(id,s);
  const b=document.createElement("button");b.className="nodo";b.textContent=s.nombre;
  b.setAttribute("aria-pressed",String(id==="hospital"));
  b.addEventListener("click",()=>alSeleccionar(id));
  document.querySelector("#etiquetas").append(b);
  etiquetas.push({id,b,p:new THREE.Vector3(s.x,id==="hospital"?4.8:4.1,s.z)});
  if(id!=="hospital"){
   const curva=new THREE.QuadraticBezierCurve3(new THREE.Vector3(s.x,.5,s.z),new THREE.Vector3(s.x/2,4.4,s.z/2),new THREE.Vector3(0,2,0));
   const linea=new THREE.Line(new THREE.BufferGeometry().setFromPoints(curva.getPoints(35)),new THREE.LineBasicMaterial({color:0x9baea6,transparent:true,opacity:.5}));
   scene.add(linea);
  }
 }
 actualizarCamara();
 new ResizeObserver(()=>{
  const {clientWidth:w,clientHeight:h}=container;
  if(!w||!h)return;
  renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();
 }).observe(container);
 let inicio=null;
 renderer.domElement.addEventListener("pointerdown",e=>{inicio={x:e.clientX,y:e.clientY,r:rotation,v:elevation};renderer.domElement.setPointerCapture(e.pointerId)});
 renderer.domElement.addEventListener("pointermove",e=>{
  if(!inicio)return;rotation=inicio.r-(e.clientX-inicio.x)*.006;elevation=Math.max(.35,Math.min(1.25,inicio.v+(e.clientY-inicio.y)*.004));actualizarCamara();
 });
 renderer.domElement.addEventListener("pointerup",()=>inicio=null);
 renderer.domElement.addEventListener("pointercancel",()=>inicio=null);
 renderer.domElement.addEventListener("wheel",e=>{e.preventDefault();distance=Math.max(22,Math.min(45,distance+e.deltaY*.015));actualizarCamara()},{passive:false});
 document.querySelector("#acercar").onclick=()=>{distance=Math.max(22,distance-3);actualizarCamara()};
 document.querySelector("#alejar").onclick=()=>{distance=Math.min(45,distance+3);actualizarCamara()};
 document.querySelector("#centrar").onclick=()=>{rotation=.72;elevation=.68;distance=31;actualizarCamara()};
 function frame(t){
  requestAnimationFrame(frame);
  if(document.hidden)return;
  for(let i=pulsos.length-1;i>=0;i--){
   const p=pulsos[i],av=(t-p.inicio)/2000;
   if(av>=1||pausado){scene.remove(p.m);p.m.geometry.dispose();p.m.material.dispose();pulsos.splice(i,1);continue}
   p.m.position.copy(p.curva.getPoint(av));
  }
  for(const {b,p} of etiquetas){
   const v=p.clone().project(camera);
   b.style.left=((v.x*.5+.5)*container.clientWidth)+"px";
   b.style.top=((-v.y*.5+.5)*container.clientHeight)+"px";
  }
  renderer.render(scene,camera);
 }
 requestAnimationFrame(frame);
}
export function seleccionar(id){
 for(const e of etiquetas)e.b.setAttribute("aria-pressed",String(e.id===id));
}
export function pausar(valor){pausado=valor}
export function pulso(p){
 if(!scene||pausado||pulsos.length>=24)return;
 const a=sitios[p.origen],b=sitios[p.destino];if(!a||!b)return;
 const curva=new THREE.QuadraticBezierCurve3(new THREE.Vector3(a.x,1.6,a.z),new THREE.Vector3((a.x+b.x)/2,5,(a.z+b.z)/2),new THREE.Vector3(b.x,1.6,b.z));
 const m=new THREE.Mesh(new THREE.SphereGeometry(.18,10,8),new THREE.MeshBasicMaterial({color:colorRespuesta(p.codigo)}));
 scene.add(m);pulsos.push({m,curva,inicio:performance.now()});
}
