const pilotSources=()=>t('Crop research','फसल अनुसंधान','पीक संशोधन')
const crops=['tomato','wheat','potato','mustard','grapes']
const cropTitles=()=>[names()[0],names()[1],t('Potato','आलू','बटाटा'),t('Mustard','सरसों','मोहरी'),t('Grapes','अंगूर','द्राक्षे')]
const sourceChoices=()=>'<h2>'+pilotSources()+'</h2><p>'+t('For review only. These sources do not authorize field work.','केवल समीक्षा के लिए। इन स्रोतों के आधार पर खेत में काम शुरू न करें।','फक्त अभ्यासासाठी. या स्रोतांवरून शेतीची कामे सुरू करू नका.')+'</p>'+cropTitles().map((n,i)=>button('research'+i,n+icon('right'))).join('')
async function showResearch(i){
 const {records,sources}=await (await fetch('/sources.json')).json()
 const list=records.filter(x=>x.crop===crops[i])
 const refs=[...new Set(list.map(x=>x.source))].map(k=>sources[k])
 modal('<h2>'+cropTitles()[i]+'</h2><p>'+t('Research only · English sources','केवल अध्ययन · अंग्रेज़ी स्रोत','फक्त अभ्यास · इंग्रजी स्रोत')+'</p>'+refs.map(s=>'<article><b>'+esc(s.issuer)+'</b><p lang="en">'+esc(s.title)+'</p><a target="_blank" rel="noopener noreferrer" style="color:inherit" href="'+encodeURI(s.url)+'">'+t('Open source','स्रोत खोलें','स्रोत उघडा')+' ↗</a></article>').join('')+button('sources',pilotSources()))
}
function pilotWeather(){
 const w=data.dash.weather
 return w?'<b>'+esc(w.temperature_c)+' °C</b> · '+stamp(w.updated_at)+' IST<br><a style="color:inherit" href="https://open-meteo.com/" rel="noopener" target="_blank">Open-Meteo</a>':t('Weather unavailable','मौसम उपलब्ध नहीं','हवामान उपलब्ध नाही')
}
function pilotHome(){
 return '<div class="eyebrow">'+sim()+'</div><h1>'+t('Jaipur','जयपुर','जयपूर')+'</h1><p>'+pilotWeather()+'</p>'+button('p2',titles()[2]+icon('right'),'go')+button('problems',report(),'report')+button('sources',pilotSources())
}
function pilotPlan(){
 const stock=data.resources.resources
 return '<p>'+t('No verified frost plan for this sample farm.','इस उदाहरण के लिए पाले की सत्यापित योजना नहीं है।','या नमुन्यासाठी दव गोठण्याची सत्यापित योजना नाही.')+'</p>'+row(pump(),available(stock.pump_available))+row(fieldName('water_litres'),value(stock.water_litres))+sourceChoices()
}
