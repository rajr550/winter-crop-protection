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
let l=Math.max(0,codes.indexOf(localStorage.getItem('language'))), page=0, data, install, request=0, busy=false, answer='', offline=false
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
 if(frost&&!w?.stale)heading=t('Frost <span>warning</span>','पाले की चेतावनी','दव गोठण्याचा इशारा')
 const risk=frost?.risk==='HIGH'?t('High risk','बड़ा खतरा','मोठा धोका'):esc(frost?.risk)
 return '<div class="eyebrow">'+icon('alert')+risk+' · '+esc(w?.temperature_c)+' °C</div><h1>'+heading+'</h1>'+riskWindow()+button('p1',t('View my plan','मेरी योजना देखें','माझी योजना पहा')+icon('right'),'go')+'<small>'+sim()+' · '+stamp(w?.updated_at)+' IST</small>'
}
function plan(){
 const p=data.plan
 if(!p)return t('No active plan','कोई योजना नहीं','सक्रिय योजना नाही')
 return '<small>'+sim()+' · v'+esc(p.version)+'</small>'+p.tasks.map(task=>{
 const title=task.action==='Review local advisory'?t('Review local advisory','स्थानीय सलाह पढ़ें','स्थानिक सूचना वाचा'):esc(task.action)
 const reason=task.reason==='Pump unavailable'?t('Pump unavailable','पंप उपलब्ध नहीं','पंप उपलब्ध नाही'):esc(task.reason)
 const plot=data.farm.plots.find(x=>x.plot_id===task.plot_id)
 return row(crop(plot?.crop),task.status==='PENDING'?t('Pending','बाकी','बाकी'):esc(task.status))+'<p><b>'+title+'</b><br>'+reason+'</p><small>'+stamp(task.deadline)+' IST</small>'
 }).join('')+button('reload',icon('reset')+retry())
}
function farm(){
 const r=data.resources.resources
 return data.farm.plots.map(x=>row(crop(x.crop),esc(x.area_acres)+t(' acres',' एकड़',' एकर'))).join('')+
 row(names()[2],Number(r.water_litres).toLocaleString('en-IN')+' L')+
 row(t('Pump','पंप','पंप'),r.pump_available?t('Working','चालू','चालू'):t('Unavailable','बंद','बंद'))+
 row(t('Workers','मज़दूर','कामगार'),esc(r.workers))+button('reload',icon('reset')+retry())
}
function ask(){
 return '<small>'+t('Agent test · Separate clock and sample advice. Your saved plan stays unchanged.','एजेंट परीक्षण · अलग समय और नमूना सलाह। आपकी योजना नहीं बदलेगी।','एजंट चाचणी · वेगळी वेळ आणि नमुना सल्ला. तुमची योजना बदलणार नाही.')+'</small>'+
 button('resources',t('Resources','संसाधन','साधने'))+button('weather',t('Weather','मौसम','हवामान'))+button('guidance',t('Test advice','नमूना सलाह','नमुना सल्ला'))+
 '<p role="status">'+esc(answer)+'</p>'
}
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
 window.reframe?.()
}
function modal(body){
 $('modal').innerHTML=body+'<br>'+button('close',closeText())
 $('modal').showModal()
}
async function refresh(){
 if(busy)return
 busy=true
 try{
  const res=await fetch('/snapshot',{signal:AbortSignal.timeout(9000)})
  if(!res.ok)throw Error()
  data=await res.json(); offline=false
 }catch{data=null;offline=true;answer='';request++}
 finally{busy=false;render()}
}
document.addEventListener('click',async event=>{
 const id=event.target.closest('button')?.dataset.action
 if(!id)return
 $('modal').close()
 if(id==='close')return
 if(id==='lang')return modal(languages.map((x,i)=>button('l'+i,x)).join(''))
 if(id==='info')return modal((data?'<h2>'+esc(data.dash.frost?.risk)+'</h2>'+riskWindow():'')+'<p>'+sim()+' · '+t('Read only. No real alerts.','केवल परीक्षण। वास्तविक चेतावनी नहीं।','फक्त चाचणी. प्रत्यक्ष सूचना नाहीत.')+'</p>'+button('reload',retry())+(install?button('install',t('Install app','ऐप इंस्टॉल करें','ॲप इन्स्टॉल करा')):''))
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
 if(/^l[0-2]$/.test(id)){l=+id[1];localStorage.setItem('language',codes[l]);answer='';request++}
 if(/^p[0-3]$/.test(id)){page=+id[1];scrollTo(0,0)}
 if(['resources','weather','guidance'].includes(id)){
  const seq=++request
  answer=t('Checking…','जाँच जारी…','तपासत आहे…');render()
  try{
   const res=await fetch('/ask/'+codes[l]+'/'+id,{signal:AbortSignal.timeout(15000)})
   if(!res.ok)throw Error()
   const reply=await res.json()
   if(seq===request)answer=reply.answer
  }catch{if(seq===request)answer=t('Agent unavailable','एजेंट उपलब्ध नहीं','एजंट उपलब्ध नाही')}
 }
 render()
})
window.addEventListener('beforeinstallprompt',e=>{install=e})
window.addEventListener('appinstalled',()=>{install=null})
window.addEventListener('online',refresh)
window.addEventListener('offline',refresh)
setInterval(()=>{if(!document.hidden&&!$('modal').open)refresh()},60000)
render();refresh()
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js')
