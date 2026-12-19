const paths={
leaf:'M12 21V11M12 17C5 17 3 13 3 8C9 8 12 11 12 17ZM12 12C12 6 15 3 22 3C22 9 18 12 12 12Z',
home:'M3 10L12 3L21 10V21H15V14H9V21H3Z',plan:'M9 5H5V21H19V5H15M9 3H15V7H9ZM8 14L11 17L16 11',
chat:'M21 11C21 16 17 20 12 20L8 19L3 21L4 15C0 7 8 1 15 3Q21 5 21 11ZM8 10H16M8 14H13',
farm:'M2 12Q15 12 22 22M2 16Q9 16 15 22M2 20L7 22M13 14Q17 12 22 12M18 17L22 16M4 9A5 5 0 0 1 14 9M9 1V2M18 5L16 6',
globe:'M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M2 12H22M12 2Q4 12 12 22Q20 12 12 2',
bell:'M9 20Q12 24 15 20M4 17Q6 14 6 10Q6 4 12 4Q18 4 18 10Q18 14 20 17ZM12 4V2',
pin:'M12 22S4 14 4 10A8 8 0 1 1 20 10Q20 14 12 22ZM15 10A3 3 0 1 1 9 10A3 3 0 1 1 15 10',
time:'M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M12 6V12L16 14',
down:'M6 9L12 15L18 9',next:'M9 6L15 12L9 18',right:'M4 12H20M14 6L20 12L14 18',close:'M6 6L18 18M6 18L18 6',
alert:'M10 4Q12 1 14 4L22 18Q23 21 20 21H4Q1 21 2 18ZM12 9V13M12 17V17.2',
ok:'M4 12L10 18L20 6',water:'M12 2S5 11 5 15A7 7 0 0 0 19 15Q19 11 12 2ZM9 15Q9 17 11 18',
pump:'M4 21H20M6 21V10H15V21M4 10H17V6H6V10M10 6V3H18M15 12H21V16H19M9 14H12',
workers:'M13 8A4 4 0 1 1 5 8A4 4 0 1 1 13 8M2 21V19Q2 15 9 15Q16 15 16 19V21M17 5Q23 8 17 12M19 15Q22 16 22 21',
reset:'M4 11A8 8 0 1 1 6 18M4 4V11H11'}
const icon=k=>'<svg aria-hidden="true" class="ico" viewBox="0 0 24 24"><path d="'+paths[k]+'"/></svg>'
const $=id=>document.getElementById(id), codes=['en','hi','mr'], languages=['English','हिन्दी','मराठी']
let l=Math.max(0,codes.indexOf(localStorage.getItem('language'))), page=0, data, install,  busy=false,  offline=false
const t=(...words)=>words[l]
const esc=value=>String(value??'–').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const button=(id,body,cls='')=>'<button data-action="'+id+'" class="'+cls+'">'+body+'</button>'
const titles=()=>[t('Home','होम','मुख्यपृष्ठ'),t('My plan','मेरी योजना','माझी योजना'),t('Ask','पूछें','विचारा'),t('My farm','मेरा खेत','माझे शेत')]
const sim=()=>t('Local simulation','स्थानीय परीक्षण','स्थानिक चाचणी')
const retry=()=>t('Refresh','फिर से देखें','पुन्हा पहा')
const closeText=()=>t('Close','बंद करें','बंद करा')
const unavailable=()=>t('Central unavailable','सर्वर उपलब्ध नहीं है','सर्व्हर उपलब्ध नाही')
const names=()=>[t('Tomato','टमाटर','टोमॅटो'),t('Wheat','गेहूँ','गहू'),t('Water','पानी','पाणी')]
const crop=name=>({Tomato:names()[0],Wheat:names()[1]})[name]||esc(name)
function stamp(value,day=true){
 if(!value)return '–'
 return new Date(value).toLocaleString(codes[l]+'-IN',{timeZone:'Asia/Kolkata',...(day?{month:'short',day:'numeric'}:{}),hour:'numeric',minute:'2-digit',hour12:true})
}
const row=(key,value)=>'<div class="line"><b>'+key+'</b><strong>'+value+'</strong></div>'
function riskWindow(){
 const risk=data.risk
 if(!risk?.expected_start||!risk.expected_end)return ''
 const day=risk.expected_start.slice(0,10)!==risk.expected_end.slice(0,10)
 return '<div class="time">'+icon('time')+stamp(risk.expected_start)+' – '+stamp(risk.expected_end,day)+' IST</div>'
}
function home(){
 const {weather:w,frost}=data.dash
 let heading=t('Risk unavailable','जोखिम अज्ञात','धोका अज्ञात')
 if(frost&&w&&!w.stale)heading=t('Frost <span>warning</span>','पाले की चेतावनी','दव गोठण्याचा इशारा')
 const risk=frost?.risk==='HIGH'?t('High risk','बड़ा खतरा','मोठा धोका'):esc(frost?.risk)
 return '<div class="eyebrow">'+icon('alert')+risk+' · '+esc(w?.temperature_c)+' °C</div><h1>'+heading+'</h1>'+riskWindow()+button('p1',t('View my plan','मेरी योजना देखें','माझी योजना पहा')+icon('right'),'go')+'<small>'+sim()+' · '+stamp(w?.updated_at)+' IST</small>'
}
let notice=''
let draft='',sending=false,error='',generation=0
const pump=()=>t('Pump','पंप','पंप')
const statusText=s=>({PENDING:t('Pending','बाकी','बाकी'),COMPLETED:t('Done','पूरा हुआ','पूर्ण'),INFEASIBLE:t('Blocked','असंभव','अशक्य')})[s]||esc(s)
const available=b=>b?t('Working','चालू','चालू'):t('Unavailable','बंद','बंद')
const done=()=>t('Mark done','पूरा हुआ','पूर्ण झाले')
const blocked=()=>t('Can’t do this','नहीं कर सकता','करता येत नाही')
const yes=()=>t('Confirm','पुष्टि करें','पुष्टी करा')
const no=()=>t('Cancel','रद्द करें','रद्द करा')
const fieldName=k=>({pump_available:pump(),water_litres:names()[2]+' (L)',workers:t('Workers','मज़दूर','कामगार'),budget_inr:t('Budget','बजट','बजेट')+' (₹)',electricity_hours:t('Power','बिजली','वीज')+' (h)',protective_cover_acres:t('Covers','आवरण','आच्छादन')+' (ac)'})[k]||esc(k)
const value=v=>typeof v==='boolean'?available(v):typeof v==='number'?v.toLocaleString('en-IN'):esc(v)
const fields=obj=>Object.entries(obj||{}).map(([k,v])=>row(fieldName(k),value(v))).join('')
function plan(){
 const p=data.plan
 if(!p)return '<p>'+t('No active plan','कोई योजना नहीं','सक्रिय योजना नाही')+'</p>'+button('p2',titles()[2])
 return (p.status==='SUPERSEDED'&&p.tasks.some(task=>task.status==='INFEASIBLE')?button('replan',t('Find another option','दूसरा विकल्प खोजें','दुसरा पर्याय शोधा'),'go'):'')+'<small>'+sim()+' · v'+esc(p.version)+'</small>'+p.tasks.map((task,i)=>{
 const plot=data.farm.plots.find(x=>x.plot_id===task.plot_id)
 const actions=p.status==='ACTIVE'&&task.status==='PENDING'?button('done'+i,icon('ok')+done(),'go')+button('block'+i,blocked()):''
 return '<article>'+row(crop(plot?.crop),statusText(task.status))+'<p><b>'+esc(task.action)+'</b></p><small>'+stamp(task.deadline)+' IST</small><details><summary>'+t('Why and what you need','कारण और ज़रूरतें','कारण आणि गरजा')+'</summary><p>'+esc(task.reason)+'</p>'+fields(task.required_resources)+'</details>'+actions+'</article>'
 }).join('')+button('p2',icon('chat')+titles()[2])+button('reload',icon('reset')+retry())
}
function farm(){
 return data.farm.plots.map(x=>row(crop(x.crop),esc(x.area_acres)+t(' acres',' एकड़',' एकर'))).join('')+
 fields(data.resources.resources)+button('edit',t('Update resources','संसाधन बदलें','साधने बदला'),'go')
}
function ask(){
 const pending=data.pending
 const log=data.messages.filter(m=>m.content).map(m=>'<div class="msg '+(m.type==='USER_MESSAGE'?'mine':'')+'">'+esc(m.content)+'</div>').join('')
 const review=pending?'<article><b>'+t('Save this change?','बदलाव सहेजें?','बदल जतन करा?')+'</b>'+Object.entries(pending.change).map(([k,v])=>row(fieldName(k),value(data.resources.resources[k])+' → '+value(v))).join('')+button('accept',yes(),'go')+button('reject',no())+'</article>':''
 return '<small>'+t('Test farm · Local commands only','परीक्षण · केवल स्थानीय कमांड','चाचणी · फक्त स्थानिक कमांड')+'</small><div id="log" tabindex="0">'+log+'</div>'+review+
 (pending?'':'<div class="chips">'+button('pump',pump()+' · '+available(!data.resources.resources.pump_available))+button('weather',t('Weather','मौसम','हवामान'))+button('resources',t('Resources','संसाधन','साधने'))+button('replan',t('Replan','नई योजना','नवी योजना'))+'</div><form id="chat"><input id="draft" required maxlength="2000" autocomplete="off" aria-label="'+titles()[2]+'" placeholder="'+t('Try “water 1000 L”','जैसे “पानी 1000 लीटर”','उदा. “पाणी 1000 लिटर”')+'"><button aria-label="'+t('Send','भेजें','पाठवा')+'">'+icon('right')+'</button></form>')+button('p1',titles()[1]+icon('right'))
}
function inbox(){
 const items=data?.notices||[]
 return '<h2>'+t('Alerts','सूचनाएँ','सूचना')+'</h2>'+items.map((n,i)=>'<article><b>'+esc(n.title)+'</b><p>'+esc(n.body)+'</p><small>'+stamp(n.created_at)+' IST</small>'+(n.acknowledged_at?icon('ok'):button('ack'+i,t('Mark read','पढ़ लिया','वाचले')) )+'</article>').join('')+
 '<p>'+sim()+' · '+t('No live device alerts','लाइव अलर्ट नहीं','प्रत्यक्ष सूचना नाहीत')+'</p>'+button('reload',retry())+(install?button('install',t('Install app','ऐप इंस्टॉल करें','ॲप इन्स्टॉल करा')):'')
}
function editStock(){
 const options=Object.keys(data.resources.resources).filter(k=>k!=='pump_available')
 return '<h2>'+titles()[3]+'</h2>'+button('pump',pump()+' → '+available(!data.resources.resources.pump_available))+
 '<form id="stock"><select id="field" aria-label="'+titles()[3]+'">'+options.map(k=>'<option value="'+esc(k)+'">'+fieldName(k)+'</option>').join('')+'</select><input id="amount" type="number" min="0" max="99999999" step="1" required placeholder="'+t('New total','नई मात्रा','नवीन एकूण')+'"><button>'+t('Review','देखें','तपासा')+'</button></form>'
}
async function mutate(body){
 if(sending)return
 sending=true;generation++;error='';notice='';render()
 try{
  const res=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,key:crypto.randomUUID()}),signal:AbortSignal.timeout(60000)})
  if(!res.ok)throw Error()
  data=await res.json();offline=false
  if(body.action==='chat')draft=''
  if(body.action==='task')notice=t('Task updated','काम अपडेट हुआ','काम अद्ययावत झाले')+' · '+statusText(body.status)
  if(body.action==='ack')notice=t('Alert marked read','सूचना पढ़ी गई','सूचना वाचली')
 }catch{
  error=t('Could not verify the change. Refresh before retrying.','पुष्टि नहीं हुई। फिर से देखें।','पुष्टी झाली नाही. पुन्हा पहा.')
 }finally{sending=false;render()}
}
function send(text){
 if(!text.trim()||sending)return
 page=2;scrollTo(0,0)
 return mutate({action:'chat',text,lang:codes[l]})
}
document.addEventListener('input',e=>{if(e.target.id==='draft')draft=e.target.value})
document.addEventListener('submit',e=>{
 e.preventDefault()
 if(e.target.id==='chat')send(draft)
 if(e.target.id==='stock'){
  const k=$('field').value,v=$('amount').value
  $('modal').close()
  send(({water_litres:'water '+v+' L',workers:'workers '+v,budget_inr:'budget '+v+' inr',electricity_hours:'electricity '+v+' h',protective_cover_acres:'covers '+v+' acres'})[k])
 }
})
function render(){
 document.documentElement.lang=codes[l]
 document.body.classList.toggle('deep',page!==0)
 const place=data?.farm.location
 $('place').innerHTML=icon('pin')+'<div>'+(place?esc(place.district)+', '+esc(place.state):'FarmSaathi')+'<small>'+(offline?unavailable():sim())+'</small></div>'
 $('tools').innerHTML=button('lang',icon('globe')+languages[l])+button('info',icon('bell')).replace('<button','<button aria-label="'+t('Alerts and app','सूचनाएँ और ऐप','सूचना आणि ॲप')+'"')
 document.querySelector('nav').innerHTML=titles().map((name,i)=>button('p'+i,icon(['home','plan','chat','farm'][i])+name,i===page?'on':'').replace('<button',i===page?'<button aria-current="page"':'<button')).join('')
 $('content').innerHTML=!data?'<h2>'+(offline?unavailable():t('Loading farm…','लोड हो रहा है…','लोड होत आहे…'))+'</h2>'+button('reload',retry()):
 page?'<div class="list"><h2>'+titles()[page]+'</h2>'+[null,plan,ask,farm][page]()+'</div>':home()
 $('farm3d').ariaLabel=t('Drag or use arrow keys to turn farm','घुमाने के लिए खींचें','फिरवण्यासाठी ओढा')
 $('pins').innerHTML=data?names().map((n,i)=>button('field'+i,n).replace('<button','<button data-field="'+i+'"')).join(''):''
 $('tools').classList.toggle('unread',!!data?.notices?.some(n=>!n.acknowledged_at))
 if($('draft'))$('draft').value=draft
 if($('log'))$('log').scrollTop=$('log').scrollHeight
 if(notice&&!sending&&!error)$('content').insertAdjacentHTML('beforeend','<p class="success" role="status">'+notice+'</p>')
 if(sending||error)$('content').insertAdjacentHTML('beforeend','<p role="status">'+(sending?t('Checking…','जाँच जारी…','तपासत आहे…'):error+button('reload',retry()))+'</p>')
 if(sending)document.querySelectorAll('main button,nav button,#tools button,input').forEach(b=>b.disabled=true)
 if(data&&page===2&&!data.pending&&!sending)$('draft').addEventListener('focus',()=>{if(innerWidth<921)$('draft')?.scrollIntoView({block:'center'})})
 window.reframe?.()
}
function modal(body){
 $('modal').innerHTML=body+'<br>'+button('close',closeText())
 $('modal').showModal()
}
async function refresh(){
 if(busy||sending)return
 const token=++generation
 busy=true
 try{
  const res=await fetch('/snapshot',{signal:AbortSignal.timeout(9000)})
  if(!res.ok)throw Error()
  const next=await res.json();if(token!==generation)return;data=next;offline=false;error=''
 }catch{if(token===generation){data=null;offline=true}}
 finally{busy=false;if(token===generation)render()}
}
document.addEventListener('click',async event=>{
 const id=event.target.closest('button')?.dataset.action
 if(!id)return
 notice=''
 $('modal').close()
 if(id==='close')return
 if(id==='lang')return modal(languages.map((x,i)=>button('l'+i,x)).join(''))
 if(id==='info')return modal(inbox())
 if(id.startsWith('ack'))return mutate({action:'ack',id:data.notices[+id.slice(3)].notification_id})
 if(id==='edit')return data.pending?(page=2,render()):modal(editStock())
 if(id==='pump')return data.pending?(page=2,render()):send(data.resources.resources.pump_available?'pump failed':'pump restored')
 if(id==='accept'||id==='reject')return mutate({action:'confirm',id:data.pending.confirmation_id,accepted:id==='accept'})
 if(/^(done|block)/.test(id)){
  const task=data.plan.tasks[+id.replace(/\D/g,'')]
  const ok=id.startsWith('done')
  return modal('<h2>'+(ok?done():blocked())+'</h2><b>'+esc(task.action)+'</b>'+(ok?fields(task.required_resources):'')+button('apply:'+task.task_id+':'+data.plan.version+':'+(ok?'COMPLETED':'INFEASIBLE'),yes(),'go'))
 }
 if(id.startsWith('apply:')){
  const [,tid,version,status]=id.split(':')
  return mutate({action:'task',id:tid,version:Number(version),status})
 }
 if(id==='install'&&install){await install.prompt();install=null;return}
 if(id==='reload')return refresh()
 if(id.startsWith('field')&&data){
  const i=+id.at(-1)
  if(i===2)page=3
  else{
   const plot=data.farm.plots.find(x=>x.crop===['Tomato','Wheat'][i])
   if(!plot)return
   return modal('<h2>'+names()[i]+'</h2>'+row(t('Area','क्षेत्र','क्षेत्र'),esc(plot.area_acres)+t(' acres',' एकड़',' एकर'))+row(t('Stage','अवस्था','अवस्था'),esc(plot.growth_stage))+button('p1',titles()[1]))
  }
 }
 if(/^l[0-2]$/.test(id)){l=+id[1];localStorage.setItem('language',codes[l])}
 if(/^p[0-3]$/.test(id)){page=+id[1];scrollTo(0,0)}
 if(['resources','weather','replan'].includes(id))return send(id)
 render()
})
window.addEventListener('beforeinstallprompt',e=>{install=e})
window.addEventListener('appinstalled',()=>{install=null})
window.addEventListener('online',refresh)
window.addEventListener('offline',refresh)
setInterval(()=>{if(!document.hidden&&!$('modal').open&&page!==2)refresh()},60000)
render();refresh()
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js')
