const el=(t,x)=>{const e=document.createElement(t);if(x)e.textContent=x;return e};
function box(parent){const b=el('div');b.className='box';b.style.margin='12px 0';parent.appendChild(b);return b}
// 1. auto-fill from the clicked land
const info=box(document.getElementById('go').parentNode);info.textContent='Tap your field on the map to load land details.';
let seq=0,blockedSite=false,ctl;
map.on('click',async e=>{if(measuring)return;if(ctl)ctl.abort();ctl=new AbortController();const signal=ctl.signal,n=++seq,go=document.getElementById('go');go.disabled=true;info.textContent='Checking this land…';
 const set=(id,v)=>{document.getElementById(id).value=v};
 ['soil','N','P','K'].forEach(i=>set(i,'Unknown'));set('water','unknown');
 const warn=why=>{blockedSite=true;go.disabled=true;info.textContent='🚫 This is '+why+', not a crop area.';L.popup().setLatLng(e.latlng).setContent(info.textContent).openOn(map)};blockedSite=false;
 fetch('/api/check?lat='+e.latlng.lat+'&lng='+e.latlng.lng,{signal}).then(r=>r.json()).then(c=>{if(n===seq&&c.blocked)warn(c.blocked)}).catch(()=>{});
 try{const r=await fetch('/api/land?lat='+e.latlng.lat+'&lng='+e.latlng.lng,{signal}),d=await r.json();if(n!==seq)return;if(!r.ok)throw Error(d.error);
  if(d.blocked){warn(d.blocked);return}if(blockedSite)return;
  if(d.soil){if(!scol.value)set('soil',d.soil.texture);set('N',d.soil.N)}set('water',d.water);if(d.district)['soil','N','P','K'].forEach(k=>{if(d.district[k])set(k==='soil'?'soil':k,d.district[k])});if(d.typical)set('soil',d.typical);
  info.textContent=(d.soil?`Estimated soil: ${d.soil.texture}, pH ${d.soil.ph}, organic carbon ${d.soil.oc}%. `:'')+(d.rain_mm!=null?`Average rain ${d.rain_mm} mm/year (does not include irrigation). `:'')+(d.typical?`Soil set to ${d.typical}, the common type in this state (not measured here). `:'')+d.notes.join(' ')+' Please correct anything you know better, and choose previous crop and farm size yourself.';
 if(d.district)info.textContent='Filled from your district data file (district average, not this field).';
 }catch(x){if(n===seq)info.textContent='Land details could not be loaded. Fill the fields yourself.'}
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

/* extra Kannada text */
(()=>{const m={"Get a recommendation on the map page first.": "ಮೊದಲು ನಕ್ಷೆ ಪುಟದಲ್ಲಿ ಶಿಫಾರಸು ಪಡೆಯಿರಿ.", "The system suggests a seasonal rotation after your location-based recommendation. You can change any crop and check the plan.": "ನಿಮ್ಮ ಸ್ಥಳ ಆಧಾರಿತ ಶಿಫಾರಸಿನ ನಂತರ ವ್ಯವಸ್ಥೆಯು ಋತುಮಾನದ ಬೆಳೆ ಸರದಿಯನ್ನು ಸೂಚಿಸುತ್ತದೆ. ನೀವು ಯಾವುದೇ ಬೆಳೆಯನ್ನು ಬದಲಿಸಿ ಯೋಜನೆಯನ್ನು ಪರಿಶೀಲಿಸಬಹುದು.", "Previous crop (prefilled from your last farm profile when available)": "ಹಿಂದಿನ ಬೆಳೆ (ಲಭ್ಯವಿದ್ದರೆ ನಿಮ್ಮ ಕೊನೆಯ ವಿವರದಿಂದ ತುಂಬಲಾಗಿದೆ)", "Suggested for your land": "ನಿಮ್ಮ ಜಮೀನಿಗೆ ಸಲಹೆಗಳು", "Browse the full crop catalogue, choose crops, or review companion-crop suggestions for every recommended crop.": "ಬೆಳೆಗಳನ್ನು ಆಯ್ಕೆಮಾಡಿ ಅಥವಾ ಶಿಫಾರಸು ಮಾಡಿದ ಬೆಳೆಗಳಿಗೆ ಅಂತರ ಬೆಳೆ ಸಲಹೆಗಳನ್ನು ನೋಡಿ.", "Practical soil-care actions explained in farmer-friendly language.": "ರೈತರಿಗೆ ಸುಲಭವಾಗಿ ಅರ್ಥವಾಗುವ ಮಣ್ಣಿನ ಆರೈಕೆ ಕ್ರಮಗಳು.", "Click a place on the map to see its 7-day forecast.": "7 ದಿನಗಳ ಹವಾಮಾನ ಮುನ್ಸೂಚನೆ ನೋಡಲು ನಕ್ಷೆಯಲ್ಲಿ ಸ್ಥಳವನ್ನು ಒತ್ತಿ.", "Local station reading": "ಸ್ಥಳೀಯ ಹವಾಮಾನ ಕೇಂದ್ರದ ಮಾಹಿತಿ", "Pick a place on the map to see the nearest weather station.": "ಹತ್ತಿರದ ಹವಾಮಾನ ಕೇಂದ್ರ ನೋಡಲು ನಕ್ಷೆಯಲ್ಲಿ ಸ್ಥಳ ಆಯ್ಕೆಮಾಡಿ.", "No location selected yet.": "ಇನ್ನೂ ಸ್ಥಳ ಆಯ್ಕೆಮಾಡಿಲ್ಲ.", "One-year indicative yield estimate based on available historical records. Actual harvest depends on season, management and weather.": "ಹಳೆಯ ದಾಖಲೆಗಳ ಆಧಾರದ ಒಂದು ವರ್ಷದ ಅಂದಾಜು ಇಳುವರಿ. ನಿಜವಾದ ಇಳುವರಿ ಋತು, ನಿರ್ವಹಣೆ ಮತ್ತು ಹವಾಮಾನವನ್ನು ಅವಲಂಬಿಸಿದೆ.", "Your last recommendations": "ನಿಮ್ಮ ಇತ್ತೀಚಿನ ಶಿಫಾರಸುಗಳು", "Tap your field on the map to load land details.": "ಜಮೀನಿನ ವಿವರಗಳಿಗಾಗಿ ನಕ್ಷೆಯಲ್ಲಿ ನಿಮ್ಮ ಹೊಲವನ್ನು ಒತ್ತಿ.", "Checking this land…": "ಈ ಜಮೀನನ್ನು ಪರಿಶೀಲಿಸಲಾಗುತ್ತಿದೆ…", "Type or speak one crop": "ಒಂದು ಬೆಳೆಯನ್ನು ಟೈಪ್ ಮಾಡಿ ಅಥವಾ ಹೇಳಿ", "Check": "ಪರಿಶೀಲಿಸಿ", "🎤 Speak": "🎤 ಮಾತನಾಡಿ", "Organic recovery for this land": "ಈ ಜಮೀನಿಗೆ ಸಾವಯವ ಪೋಷಕಾಂಶ ಮರುಪೂರಣ", "Show plan": "ಯೋಜನೆ ತೋರಿಸಿ", "Safflower": "ಕುಸುಮೆ", "Jute": "ಸೆಣಬು", "Lentil": "ಮಸೂರ", "Mango": "ಮಾವು", "Onion": "ಈರುಳ್ಳಿ", "Pigeon pea": "ತೊಗರಿ", "Potato": "ಆಲೂಗಡ್ಡೆ", "Tomato": "ಟೊಮೆಟೊ", "Banana": "ಬಾಳೆ", "Sorghum": "ಜೋಳ", "Sugarcane": "ಕಬ್ಬು", "Sunflower": "ಸೂರ್ಯಕಾಂತಿ", "Sesame": "ಎಳ್ಳು", "Turmeric": "ಅರಿಶಿನ", "Chilli": "ಮೆಣಸಿನಕಾಯಿ", "Coconut": "ತೆಂಗು", "Barley": "ಬಾರ್ಲಿ", "Cowpea": "ಅಲಸಂದೆ", "Watermelon": "ಕಲ್ಲಂಗಡಿ"};for(const k in m){let i=KEYS.indexOf(k);if(i<0)i=KEYS.push(k)-1;if(!D.kn[i])D.kn[i]=m[k]}walkAll()})();
