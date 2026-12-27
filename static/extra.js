const el=(t,x)=>{const e=document.createElement(t);if(x)e.textContent=x;return e};
function box(parent){const b=el('div');b.className='box';b.style.margin='12px 0';parent.appendChild(b);return b}
// 1. auto-fill from the clicked land
const info=box(document.getElementById('go').parentNode);info.textContent='Tap your field on the map to load land details.';
let seq=0,blockedSite=false;
map.on('click',async e=>{if(measuring)return;const n=++seq,go=document.getElementById('go');go.disabled=true;info.textContent='Checking this land…';
 const set=(id,v)=>{document.getElementById(id).value=v};
 ['soil','N','P','K'].forEach(i=>set(i,'Unknown'));set('water','unknown');
 try{const r=await fetch('/api/land?lat='+e.latlng.lat+'&lng='+e.latlng.lng),d=await r.json();if(n!==seq)return;if(!r.ok)throw Error(d.error);
  blockedSite=!!d.blocked;
  if(blockedSite){info.textContent='This spot is '+d.blocked+', not farmland. No crop data is shown.';return}
  if(d.soil){if(!scol.value)set('soil',d.soil.texture);set('N',d.soil.N)}set('water',d.water);
  info.textContent=(d.soil?`Estimated soil: ${d.soil.texture}, pH ${d.soil.ph}, organic carbon ${d.soil.oc}%. `:'')+(d.rain_mm!=null?`Average rain ${d.rain_mm} mm/year (does not include irrigation). `:'')+d.notes.join(' ')+' Please correct anything you know better, and choose previous crop and farm size yourself.';
 }catch(x){info.textContent='Land details could not be loaded. Fill the fields yourself.'}
 if(n===seq)go.disabled=blockedSite});
// 2. intercropping by typing or voice
const ib=box(document.getElementById('inter-p'));
ib.innerHTML='<b>Type or speak one crop</b><br><input id="cq" list="cl" placeholder="e.g. maize, ragi, tur"><datalist id="cl"></datalist> <button type="button" id="mic">🎤 Speak</button> <button type="button" id="cgo">Check</button><div id="cres"></div>';
const ALIAS={ragi:'Finger millet',jowar:'Sorghum',tur:'Pigeon pea',arhar:'Pigeon pea',paddy:'Rice',gehu:'Wheat',makka:'Maize',chana:'Chickpea',sarson:'Mustard',kapas:'Cotton',moongphali:'Groundnut'};
let names=[];fetch('/api/crops').then(r=>r.json()).then(c=>{names=Object.keys(c);names.forEach(n=>cl.appendChild(el('option',n)))});
async function companions(){const t=cq.value.toLowerCase();const c=names.find(n=>t.includes(n.toLowerCase()))||ALIAS[Object.keys(ALIAS).find(a=>t.split(/\W+/).includes(a))];
 if(!c){cres.textContent='I did not recognise that crop.';return}
 const r=await fetch('/api/companions?crop='+encodeURIComponent(c));cres.textContent='';if(!r.ok){cres.textContent='Could not check.';return}
 const l=await r.json();cres.appendChild(el('p',l.length?'Companions for '+c+':':'No suitable companion found for '+c+'.'));l.forEach(x=>cres.appendChild(el('p',`${x.crop} (${x.rating}): ${x.reason}`)))}
cgo.onclick=companions;
const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
if(!SR)mic.style.display='none';else mic.onclick=()=>{const s=new SR();s.lang='en-IN';s.onresult=e=>{cq.value=e.results[0][0].transcript;companions()};s.onerror=()=>{cres.textContent='Could not hear you. Allow the microphone or type the crop.'};s.start();cres.textContent='Listening…'};
// 3. organic recovery for this land
const nb=box(document.getElementById('nut-p'));nb.innerHTML='<b>Organic recovery for this land</b><br><button type="button" id="ogo">Show plan</button><div id="ores"></div>';
ogo.onclick=async()=>{if(!pos||!data){ores.textContent='Get a recommendation first.';return}
 ores.textContent='Loading…';const r=await fetch(`/api/land?lat=${pos.lat}&lng=${pos.lng}&crop=${encodeURIComponent(data.nutrient.crop)}&size=${document.getElementById('size').value}`);
 const d=await r.json();ores.textContent='';if(!d.organic){ores.textContent='No plan for this spot.';return}
 ores.appendChild(el('p','For '+data.nutrient.crop+(d.soil?'':' (soil data unavailable, general advice)')+':'));d.organic.forEach(t=>ores.appendChild(el('p','• '+t)));ores.appendChild(el('p','General guide only. Confirm doses with a soil test or your Krishi Vigyan Kendra.'))};
// 4. black / red soil field check (farmer observation)
const sb=box(document.getElementById('go').parentNode);
sb.innerHTML='<b>Black or red soil? Check your field</b><br><label>Colour of moist soil</label><select id="scol"><option value="">Choose</option><option value="black">Black or very dark grey</option><option value="red">Red or reddish brown</option><option value="other">Other</option></select><label>Deep cracks in summer, very sticky when wet?</label><select id="scr"><option value="">Choose</option><option value="yes">Yes</option><option value="no">No</option></select><div id="sres"></div>';
function soilCheck(){const c=scol.value,k=scr.value;sres.textContent='';if(!c||(c==='black'&&!k))return;
 const t=c==='red'?'Red':(c==='black'&&k==='yes')?'Black':'';
 if(!t){sres.textContent='Not clearly black or red soil. Keep the estimate or get a soil test.';return}
 const s=document.getElementById('soil');if(![...s.options].some(o=>o.value===t))s.add(new Option(t,t));s.value=t;sres.textContent='Soil type set to '+t+'.'}
scol.onchange=scr.onchange=soilCheck;
map.on('click',()=>{scol.value=scr.value='';sres.textContent=''});
