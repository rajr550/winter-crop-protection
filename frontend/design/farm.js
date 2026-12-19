// Original miniature farm, in metres relative to the field. Positive Z faces the viewer.
import * as T from 'three'
import {RoundedBoxGeometry} from 'three/examples/jsm/geometries/RoundedBoxGeometry.js'

const canvas=document.querySelector('#farm3d')
function buildFarm(){
 const renderer=new T.WebGLRenderer({canvas,alpha:true,antialias:true,powerPreference:'low-power',preserveDrawingBuffer:true})
 renderer.shadowMap.enabled=true
 renderer.shadowMap.type=T.PCFSoftShadowMap
 renderer.shadowMap.autoUpdate=false
 const scene=new T.Scene(),camera=new T.OrthographicCamera(-7,7,5.25,-5.25,.1,90)
 const world=new T.Group(),rotor=new T.Group()
 scene.add(world);world.add(rotor)
 const sun=new T.DirectionalLight(0xffe4bc,2.6)
 sun.position.set(-7,12,6);sun.castShadow=true
 Object.assign(sun.shadow.camera,{left:-8,right:8,top:8,bottom:-8,near:1,far:33})
 sun.shadow.mapSize.set(2048,2048);sun.shadow.normalBias=.023;sun.shadow.bias=-.00023
 const ambient=new T.HemisphereLight(0xfff6ff,0xffbdca,1.74)
 const rim=new T.DirectionalLight(0xffbc82,2)
 rim.position.set(2,4,-6)
 scene.add(sun,ambient,rim)
 let seed=27
 const rand=()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296)
 const pi=Math.PI,white='#fff5d9',wood='#894033',dark='#362942',gold='#ffa528',red='#ed3c23',teal='#086762'
 const geos={},groups=new Map(),temp=new T.Object3D()
 const ball=new T.SphereGeometry(.5,16,11),bud=new T.SphereGeometry(.5,8,6),cyl=new T.CylinderGeometry(.5,.5,1,14)
 function put(g,x,y,z,w,h,d,color,rx=0,ry=0,rz=0,parent=world){
   const id=g.uuid+parent.id
   if(!groups.has(id))groups.set(id,{g,parent,items:[]})
   temp.position.set(x,y,z);temp.rotation.set(rx,ry,rz);temp.scale.set(w,h,d);temp.updateMatrix()
   groups.get(id).items.push([temp.matrix.clone(),new T.Color(color)])
 }
 function box(x,y,z,w,h,d,color,r=.04,...rot){
   r=Math.min(r,w*.46,h*.46,d*.46)
   const id=[w,h,d,r].join()
   geos[id]??=r?new RoundedBoxGeometry(w,h,d,1,r):new T.BoxGeometry(w,h,d)
   put(geos[id],x,y,z,1,1,1,color,...rot)
 }
 const egg=(x,y,z,w,h,d,c,...rot)=>put(Math.max(w,h,d)<.33?bud:ball,x,y,z,w,h,d,c,...rot)
 const pole=(x,y,z,w,h,c,...rot)=>put(cyl,x,y,z,w,h,w,c,...rot)
 // Earth, sod, path and stepping stones
 box(0,-.71,0,10.62,1.22,8.12,'#9f503d',.56)
 box(0,-.46,0,10.73,.75,8.2,'#cf7244',.36)
 box(0,-.23,0,10.76,.49,8.27,'#77ab2f',.23)
 box(0,-.13,0,10.66,.32,8.18,'#a4cd3d',.16)
 for(let i=0;i<50;i++){
   const x=rand()*9.8-4.9
   egg(x,-.57-rand()*.42,4.031,.05+rand()*.15,.07+rand()*.06,.08,i%3?'#e79154':'#8c4136')
 }
 box(-.18,.038,.09,9.92,.09,1.15,'#f3bb6c')
 box(-1.69,.042,1.76,.91,.085,4.6,'#f3bb6c')
 for(let i=0;i<8;i++)egg(-1.69+.075*Math.sin(i*4),.095,-.16+i*.51,.64,.086,.39,i%2?'#ffe2a5':'#ffce8b',0,rand()*.52)
 // Terracotta farmhouse
 const X=-1.85,Z=-1.86
 box(X,.94,Z,3.02,1.86,2.42,'#ffdf99',.09)
 box(X,.2,Z,3.14,.28,2.55,'#c1663f')
 for(let i=0;i<23;i++)box(X,1.85+i*.05,Z,3.04-i*.127,.066,2.4,'#fff0c6',0)
 for(let s of [-1,1]){
   box(X+s*.9,2.36,Z,2.28,.17,3.03,'#9e2a25',.065,0,0,-s*.66)
   for(let k=0;k<15;k++)pole(X+s*.9,2.45,Z-1.42+k*.202,.205,2.32,k%3?'#f1441b':'#ff6022',0,0,s*(pi/2-.66))
   box(X+s*.9,2.42,Z+1.532,2.38,.15,.14,white,.03,0,0,-s*.66)
 }
 pole(X,3.165,Z,.24,3.18,'#ef431d',pi/2)
 box(X+.84,2.89,Z-.64,.47,1.16,.52,'#a13d2e');box(X+.84,3.48,Z-.64,.59,.2,.61,'#e85b2e')
 pole(X,2.37,Z+1.22,.56,.1,wood,pi/2);pole(X,2.37,Z+1.29,.41,.08,'#60d7ea',pi/2)
 for(let a of [0,pi/2])box(X,2.37,Z+1.34,.04,.46,.05,white,0,0,0,a)
 box(X,.79,-.637,.85,1.56,.14,wood);box(X,.75,-.54,.65,1.4,.1,teal)
 for(let i=0;i<4;i++)box(X-.235+i*.155,.75,-.48,.12,1.28,.03,'#118c80',.009)
 egg(X+.2,.77,-.413,.105,.105,.105,gold)
 box(X,.17,-.33,1.19,.26,.47,'#faad63');box(X,.29,-.33,1.26,.1,.5,white)
 function windowAt(x,z,side){
   function panel(dx,dy,dz,w,h,d,c){box(x+(side?dz:dx),1+dy,z+(side?dx:dz),side?d:w,h,side?w:d,c,.018)}
   panel(0,0,0,.69,.84,.12,wood);panel(0,0,.07,.54,.69,.07,'#58c2e1')
   panel(0,0,.12,.056,.73,.06,white);panel(0,.04,.12,.55,.054,.06,white)
   panel(0,-.45,.06,.81,.11,.24,white)
   for(let s of [-1,1])panel(s*.4,0,0,.12,.78,.12,teal)
 }
 windowAt(X-1,-.62);windowAt(X+1,-.62);windowAt(-.33,Z+.39,true);windowAt(-.33,Z-.63,true)
 // Orchard
 function tree(x,z,h,i){
   pole(x,h*.24,z,.22*h/3,h*.47,wood)
   const colors=[['#167250','#30983f','#62bf36','#91cc32'],['#0b634f','#17874b','#33ab52','#67c040'],['#cf3656','#f45858','#ff8054','#ffac50']]
   for(let j=0;j<11;j++){
     let a=j*2.4,r=j===10?0:h*(j>5?.105:.152),w=h*(.315+rand()*.112)
     egg(x+r*Math.cos(a),h*(.56+j*.029),z+r*Math.sin(a),w,w*1.15,w,colors[i][Math.floor(j/3.1)])
   }
   if(!i)for(let j=0;j<13;j++)egg(x+.204*h*Math.cos(j*2.29),h*(.54+rand()*.26),z+.204*h*Math.sin(j*2.29),.17,.19,.17,'#ff6825')
 }
 ;[[-4.4,-1.44,3.23,0],[-3.87,-3.19,3.95,1],[.27,-3.21,2.03,0],[4.07,-2.86,3.73,1],[4.63,-1.51,2.48,2],[3.21,-3.15,2.37,0],[-4.82,-.52,1.44,1]].forEach(a=>tree(...a))
 // Irrigation windmill
 const mx=1.8,mz=-2.45
 put(new T.CylinderGeometry(.44,.74,2.8,24),mx,1.45,mz,1,1,1,white)
 pole(mx,.34,mz,1.45,.43,'#ee6935');pole(mx,2.78,mz,1.13,.16,teal)
 put(new T.ConeGeometry(.74,.92,24),mx,3.28,mz,1,1,1,'#e43b23')
 egg(mx,3.75,mz,.19,.19,.19,gold)
 box(mx,1.02,mz+.61,.37,.73,.11,teal)
 rotor.position.set(mx,2.8,mz+.85)
 for(let i=0;i<4;i++){
   let a=i*pi/2+.52
   const blade=(y,w,h,c,d=.088,offset=0)=>box(-y*Math.sin(a)+offset*Math.cos(a),y*Math.cos(a)+offset*Math.sin(a),0,w,h,d,c,.016,0,0,a,rotor)
   blade(.85,.1,1.7,wood);blade(1.12,.34,1.06,white,.074,.136);blade(1.54,.35,.17,'#f14027',.082,.136)
 }
 pole(mx,2.8,mz+.87,.36,.28,'#bd3523',pi/2);egg(mx,2.8,mz+1.045,.24,.24,.17,gold)
 // Tomato vines
 for(let j=0;j<3;j++){
   let x=-4.49+j*.88
   box(x,.135,2.37,.8,.22,2.93,'#914331',.105)
   for(let k=0;k<5;k++){
     let z=1.2+k*.56
     pole(x,.64,z,.055,.95,'#c37542')
     for(let n=0;n<9;n++){
       const a=n*2.4
       egg(x+.196*Math.cos(a),.35+.071*n,z+.164*Math.sin(a),.44,.26,.29,['#16833b','#58af24','#94c722'][Math.floor(n/3)],0,-a,.28)
     }
     for(let n=0;n<4;n++){
       const a=n*1.61+.52,tx=x+.27*Math.cos(a),ty=.53+rand()*.36,tz=z+.26*Math.sin(a)
       egg(tx,ty,tz,.235,.212,.235,n===3?'#ff6415':'#ff2312')
       egg(tx,ty+.1,tz,.105,.045,.11,'#397c1e')
     }
   }
 }
 // Gold grain, each row has its own seed heads
 for(let j=0;j<5;j++){
   let x=-.874+j*.625
   box(x,.125,2.37,.56,.17,2.93,'#af5b23')
   for(let k=0;k<41;k++){
     const z=1.03+k*.065,xx=x+(rand()-.5)*.41,h=.39+rand()*.29
     pole(xx,.17+h/2,z,.043,h,'#ffac15')
     egg(xx,.21+h,z,.137,.34,.15,['#ffbe0a','#ffdd1e','#ffa614','#ffe545'][k%4],.15,0,-.23)
     egg(xx+.075,.15+h*.67,z,.09,.41,.084,'#f38a0b',0,0,-.54)
   }
 }
 // Pond
 box(3.68,.086,2.37,2.79,.126,2.85,'#fff290',.063)
 box(3.68,.158,2.37,2.58,.08,2.62,'#27cbd9')
 for(let i=0;i<21;i++){
   let x=2.49+2.27*rand(),z=1.21+2.24*rand()
   egg(x,.207,z,.12+rand()*.34,.017,.055,i%2?'#92ffef':'#1ab5cb')
 }
 for(let i=0;i<12;i++){
   egg(2.38+i*.234,.193,3.68,.31,.22+rand()*.14,.31,i%3?'#dba87b':'#f5ce90')
   egg(5.002,.19,1.02+i*.231,.29,.16+rand()*.23,.33,'#ffcb85')
 }
 for(let [x,z] of [[4.6,1.55],[4.34,1.36],[2.8,3.2],[2.72,2.9]])pole(x,.215,z,.39,.03,'#3fba46')
 function duck(x,z,s){
   egg(x,.2+.107*s,z,.53*s,.35*s,.36*s,white)
   egg(x-.16*s,.2+.32*s,z,.33*s,.33*s,.33*s,white)
   egg(x-.349*s,.2+.3*s,z,.2*s,.086*s,.15*s,gold)
   egg(x-.22*s,.2+.36*s,z+.15*s,.05,.05,.05,dark)
 }
 duck(3.34,1.97,1);duck(4.12,2.48,.71)
 // Red tractor with visible tread, cabin, headlights and exhaust
 const tx=2.39,tz=-.44
 box(tx,.48,tz,2.13,.32,.96,'#982222')
 box(tx+.48,.87,tz,1.24,.72,.92,red,.12)
 box(tx-.45,1.26,tz,.83,.94,.91,'#225668')
 box(tx-.46,1.39,tz,.86,.6,.93,'#69c6db')
 for(let s of [-1,1]){
   for(let u of [-1,1])box(tx-.46+s*.4,1.37,tz+u*.46,.074,.8,.078,red)
   box(tx-.52,1.122,tz+s*.56,1.19,.14,.36,red)
   for(let i=0;i<2;i++){
     const x=tx+(i?.79:-.59),z=tz+s*.568,r=i?.339:.51
     pole(x,r+.089,z,r*2,.318,dark,pi/2)
     pole(x,r+.089,z+s*.17,r*1.21,.08,white,pi/2)
     pole(x,r+.089,z+s*.22,r*.75,.035,red,pi/2)
     for(let n=0;n<14;n++)box(x+r*Math.sin(n*pi/7),r+.09+r*Math.cos(n*pi/7),z,.104,.082,.32,'#3d3243',.022,0,.14,-n*pi/7)
   }
   egg(tx+1.10,.994,tz+s*.32,.124,.174,.174,'#ffe785')
 }
 box(tx-.47,1.79,tz,1.19,.15,1.26,red,.074)
 box(tx+1.113,.779,tz,.07,.44,.45,dark);box(tx+1.16,.466,tz,.21,.14,1.13,'#514053')
 pole(tx+.594,1.54,tz-.2,.093,.71,dark);pole(tx+.594,1.92,tz-.2,.16,.109,dark)
 // Fences and wildflowers
 function fence(x,z,n){
   for(let i=0;i<n;i++)box(x+i*.633,.39,z,.14,.74,.146,white)
   for(let y of [.29,.57])box(x+(n-1)*.3165,y,z+.067,(n-1)*.65,.105,.08,'#ffd492')
 }
 fence(-4.9,.69,5);fence(-1.12,.72,5);fence(2.8,-1.48,4)
 for(let i=0;i<72;i++){
   let x=-5+rand()*9.97,z=i%2?-3.68+rand()*.88:-.42-rand()*.32
   if(z>-2&&x>-3.5&&x<3.83)continue
   egg(x,.18,z,.46,.42,.42,i%2?'#66b52d':'#42a147')
   egg(x+.1,.36,z,.114,.127,.124,[white,'#ff537c',gold][i%3])
 }
 const mat=new T.MeshStandardMaterial({roughness:.84})
 for(const {g,parent,items} of groups.values()){
   const mesh=new T.InstancedMesh(g,mat,items.length)
   items.forEach(([m,c],i)=>{mesh.setMatrixAt(i,m);mesh.setColorAt(i,c)})
   mesh.castShadow=true;mesh.receiveShadow=true;parent.add(mesh)
 }
 const still=matchMedia('(prefers-reduced-motion: reduce)')
 let theta=.47,target=.47,last=0,dirty=true,frame=0,drag=null
 const area=canvas.parentNode
 function resize(){
   const w=Math.min(1650,Math.round(area.clientWidth*Math.min(2,devicePixelRatio)))
   if(w>0){renderer.setSize(w,Math.round(w*.75),false);dirty=true;run()}
 }
 function draw(now){
   frame=0
   if(document.hidden||area.clientWidth===0)return
   const moving=Math.abs(target-theta)>.0001
   if(dirty||moving||(!still.matches&&now-last>82)){
     theta=still.matches?target:theta+(target-theta)*.19
     camera.position.set(Math.sin(theta)*18,12,Math.cos(theta)*18)
     camera.zoom=.955-Math.max(0,theta-.52)*.07
     camera.updateProjectionMatrix()
     camera.lookAt(0,1.31,0);camera.updateMatrixWorld()
     if(!still.matches)rotor.rotation.z=-now*.00022
     renderer.shadowMap.needsUpdate=dirty
     renderer.render(scene,camera)
     let edge=1
     for(const [i,x,y,z] of [[0,-3.56,1.18,2.21],[1,.42,1.06,2.38],[2,3.82,.52,2.33]]){
       const p=new T.Vector3(x,y,z).project(camera)
       const pin=area.querySelector('[data-field="'+i+'"]')
       if(pin){
         const w=pin.offsetWidth
         const left=Math.min(area.clientWidth-w-1,Math.max(edge,(.5+p.x*.5)*area.clientWidth-w/2))
         pin.style.left=left+w/2+'px';pin.style.top=(50-p.y*50)+'%'
         edge=left+w+3
       }
     }
     dirty=false;last=now
   }
   if(!still.matches||moving)run()
 }
 function run(){if(!frame)frame=requestAnimationFrame(draw)}
 function rotate(delta){target=Math.max(-.18,Math.min(.86,target+delta));run()}
 canvas.onpointerdown=e=>{drag=e.clientX;canvas.setPointerCapture(e.pointerId)}
 canvas.onpointermove=e=>{if(drag!==null){rotate((drag-e.clientX)*.006);drag=e.clientX}}
 canvas.onlostpointercapture=()=>{drag=null}
 canvas.onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();rotate(e.key==='ArrowLeft'?-.23:.23)}}
 document.addEventListener('visibilitychange',run)
 still.addEventListener('change',run)
 new ResizeObserver(resize).observe(area)
 window.reframe=(reset=false)=>{if(reset)target=.47;dirty=true;resize()}
 resize()
}
try{buildFarm()}catch(err){canvas.hidden=true;document.body.classList.add('staticFarm');console.warn('3D unavailable, using still view.',err.message)}
