'use strict';
const $=id=>document.getElementById(id), token=new URLSearchParams(location.search).get('token');
const colors=['#35d3c5','#56b6f4','#b499fb','#ff836c','#ffc450','#9cdb67','#54dba4','#f88ab7'];
let state,pcm=[],mix=[],ctx,output,fft,sources=[],nodes=[],playing=false,base=0,pos=0,loop=false,side=0,busy=false,ready=false;
const message=s=>$('info').textContent=s;
function el(tag,parent,label,cls){let e=document.createElement(tag);e.textContent=label;e.className=cls||'';parent.append(e);return e}
async function api(path,body){
 const resp=await fetch(path+'?token='+encodeURIComponent(token),body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 if(!resp.ok)throw Error((await resp.json()).error);
 return path.startsWith('/api/buffers')?resp.arrayBuffer():resp.json()
}
function version(){return {project:state.project,revision:state.revision}}
async function sync(action='',args={}){
 if(busy||!$('live').hidden)return;
 busy=true;pause();$('offline').inert=true;message('Working…');
 try{
  if(action==='export'){let result=await api('/api/export',version());message('Saved '+result.folder+' in the Studio work directory · revision '+result.revision);return}
  ready=false;
  const next=action?await api('/api/'+action,{...version(),...args}):await api('/api/state');
  if(state?.project!==next.project){mix=next.channels.map(()=>({mute:false,solo:false,db:0}));pos=0}
  state=next;
  const resp=await fetch('/api/buffers?'+new URLSearchParams({...version(),token}));
  if(!resp.ok)throw Error((await resp.json()).error);
  let data=new Float32Array(await resp.arrayBuffer()),n=state.samples;
  if(data.length!==2*n*mix.length)throw Error('Incomplete audio. Reload Studio.');
  pcm=mix.map((_,i)=>[0,1].map(j=>data.subarray((2*i+j)*n,(2*i+j+1)*n)));
  side=Number(action==='approve');ready=true;render();
  message('Engine connected · '+state.duration_s+' s · Click a waveform to seek. Drop WAVs to import.');
 }catch(e){message(e.message+' · Reload to refresh.');if(action&&action!=='export'){busy=false;await sync();message(e.message)}}
 finally{busy=false;$('offline').inert=!ready}
}
const enabled=i=>!mix[i].mute&&(!mix.some(m=>m.solo)||mix[i].solo);
const level=i=>enabled(i)?10**(mix[i].db/20):0;
function time(){return playing?Math.max(0,ctx.currentTime-base)%state.duration_s:pos}
function pause(){pos=time();playing=false;sources.forEach(s=>{s.stop();s.disconnect()});nodes.forEach(n=>n.disconnect());sources=[];nodes=[];$('play').textContent='▶'}
function start(){
 if(!ready||busy||!$('live').hidden)return;
 if(!ctx){ctx=new AudioContext();fft=ctx.createAnalyser();fft.fftSize=4096;output=ctx.createGain();fft.connect(output).connect(ctx.destination)}
 ctx.resume();output.gain.value=$('volume').value/100;

 pcm.forEach((pair,i)=>pair.forEach((d,j)=>{
  let s=ctx.createBufferSource(),b=ctx.createBuffer(1,d.length,48000),g=ctx.createGain();
  b.copyToChannel(d,0);s.buffer=b;s.loop=loop;g.gain.value=j===side?level(i):0;
  s.connect(g).connect(fft);sources.push(s);nodes.push(g)
 }));
 base=ctx.currentTime+.02-pos;sources.forEach(s=>s.start(base+pos,pos));playing=true;$('play').textContent='Ⅱ'
}
function seek(v){let p=playing;pause();pos=Math.min(state.duration_s-.001,Math.max(0,v));if(p)start()}
function levels(){
 nodes.forEach((n,j)=>n.gain.setTargetAtTime(j%2===side?level(j>>1):0,ctx.currentTime,.004));
 mix.forEach((m,i)=>{for(let k of ['mute','solo'])$(k+i).classList.toggle('on',m[k]);$('row'+i).style.opacity=enabled(i)?1:.5;$('val'+i).textContent=m.db.toFixed(1);$('slider'+i).value=m.db});
 $('before').classList.toggle('on',!side);$('after').classList.toggle('on',!!side)
}
function render(){
 $('session').textContent=state.session;$('rev').textContent='Revision '+state.revision;
 $('count').textContent='TRACKS　/　'+mix.length;$('tracks').replaceChildren();$('strips').replaceChildren();
 mix.forEach((m,i)=>{
  let c=state.channels[i],color=colors[i%8],row=el('div',$('tracks'),'','channel');row.id='row'+i;row.style.setProperty('--c',color);
  el('span',row,String(i+1).padStart(2,'0'));let name=el('div',row,'');name.style.flex=1;el('b',name,c.id);el('span',name,(c.rms??'—')+' dBFS');row.title=c.id+' · file RMS';
  for(let k of ['mute','solo']){let b=el('button',row,k[0].toUpperCase());b.id=k+i;b.title=k+' '+c.id;b.onclick=()=>{m[k]=!m[k];levels()}}
  el('div',el('div',row,'','led'),'').id='led'+i;
  let f=el('div',$('strips'),'','fader');f.style.setProperty('--c',color);el('b',f,String(i+1).padStart(2,'0'));
  let slider=el('input',f,'');Object.assign(slider,{id:'slider'+i,type:'range',min:-24,max:6,step:.5,title:c.id+' audition dB'});slider.setAttribute('aria-label',slider.title);
  slider.oninput=()=>{m.db=+slider.value;levels()};el('div',f,'').id='val'+i
 });
 $('proposals').replaceChildren();
 if(!state.proposals.length)el('p',$('proposals'),'No gain recommendations. Check active levels and references.');
 for(let p of state.proposals){
  let card=el('div',$('proposals'),'');el('b',card,p.channel+' · '+p.start_s+'–'+p.end_s+' s　');el('i',card,(p.proposed_delta_db>0?'+':'')+p.proposed_delta_db+' dB · '+p.status);el('p',card,p.reason);
  if(p.status==='pending'&&!state.disabled)for(let action of ['approve','reject'])el('button',card,action==='approve'?'Approve':'Reject',action==='approve'?'on':'').onclick=()=>sync(action,{id:p.id})
  if(p.status==='approved')el('button',card,'Mixer preview (dry-run)').onclick=async()=>{try{let r=await api('/api/mixer-preview',{id:p.id,profile:'wing'});message('Dry-run OSC '+r.address+' target '+r.target_db+' dB - nothing sent')}catch(e){message(e.message)}}
 }
 for(let w of state.warnings||[])el('p',$('proposals'),w.reason||w.class);
 $('disable').textContent=state.disabled?'Enable approvals':'Disable approvals';levels();draw()
}
function draw(){
 if(!ready)return;
 const c=$('timeline'),W=c.width=$('plot').clientWidth,H=c.height=36+51*mix.length,x=c.getContext('2d'),k=W/state.duration_s;
 x.fillStyle='#202632';x.fillRect(0,0,W,H);x.font='11px Arial';
 for(let j=0;j<10;j++){let t=state.duration_s*j/10;x.fillStyle='#acbbce';x.fillText(+t.toFixed(2)+'s',k*t+6,21)}
 pcm.forEach((pair,i)=>{
  let d=pair[side],y=36+51*i;x.fillStyle=colors[i%8];x.beginPath();x.roundRect(2,y+2,W-4,47,4);x.fill();
  x.fillStyle='#1c2734';x.fillText(state.channels[i].id,9,y+13);
  for(let z=4;z<W-4;z++){let a=0;for(let q=Math.floor(z*d.length/W);q<(z+1)*d.length/W;q++)a=Math.max(a,Math.abs(d[q]));let h=Math.min(15,a*69);x.fillRect(z,y+31-h,1,Math.max(.5,h*2))}
  for(let p of state.proposals.filter(p=>p.channel===state.channels[i].id)){x.strokeStyle='white';x.lineWidth=2;x.strokeRect(p.start_s*k,y+3,(p.end_s-p.start_s)*k,45)}
 });
 for(let j=1;j<40;j++){x.fillStyle=j%4?'#0a17201c':'#0a17204a';x.fillRect(j*W/40,35,1,H)}
}
const bins=new Float32Array(2048);
function spectrum(c,a,rate){
 const W=c.width=c.clientWidth,H=c.height=c.clientHeight,x=c.getContext('2d'),end=Math.min(rate/2,20000),xx=f=>Math.log(f/25)/Math.log(end/25)*(W-44)+30;
 x.fillStyle='#131a22';x.fillRect(0,0,W,H);x.font='10px monospace';
 for(let f of [40,100,250,500,1000,2000,5000,10000]){x.fillStyle='#303847';x.fillRect(xx(f),8,1,H-30);x.fillStyle='#9baec5';x.fillText(f>=1000?f/1000+'k':f,xx(f)-6,H-7)}
 for(let y=0;y<=4;y++){x.fillStyle='#303847';x.fillRect(25,10+y*(H-33)/4,W-35,1);x.fillStyle='#9baec5';x.fillText(-20*y,3,14+y*(H-33)/4)}
 if(!a)return 'Idle';a.getFloatFrequencyData(bins);x.beginPath();let peak=-90,freq=0;
 for(let j=1;j<bins.length;j++){let f=j*rate/4096;if(f<25||f>end)continue;let v=Math.max(-80,bins[j]);if(v>peak){peak=v;freq=f}x.lineTo(xx(f),10-v*(H-33)/80)}
 x.strokeStyle='#63f3c1';x.lineWidth=1.5;x.stroke();x.lineTo(W-14,H-23);x.lineTo(30,H-23);x.fillStyle='#46dbbc29';x.fill();return peak<=-80?'—':Math.round(freq)+' Hz'
}
let last=0;
function tick(ms){
 requestAnimationFrame(tick);if(ms-last<40)return;last=ms;
 if(!$('live').hidden){liveFrame(ms);return}
 if(!ready)return;if(playing&&!loop&&ctx.currentTime-base>=state.duration_s){pause();pos=0}
 let t=Math.max(0,time());$('cursor').style.left=t/state.duration_s*100+'%';$('clock').textContent=String(Math.floor(t/60)).padStart(2,'0')+':'+(t%60).toFixed(2).padStart(5,'0');
 $('peak').textContent=spectrum($('fft'),playing?fft:null,ctx?.sampleRate||48000);
 pcm.forEach((pair,i)=>{let v=0,d=pair[side],end=Math.floor(t*48000);if(playing)for(let j=Math.max(0,end-2400);j<end;j++)v+=d[j]**2;
 $('led'+i).style.height=Math.max(0,Math.min(100,(60+20*Math.log10(Math.sqrt(v/2400)*level(i)))*100/60))+'%'})
}
$('timeline').onclick=e=>seek(e.offsetX/e.target.clientWidth*state.duration_s);
$('play').onclick=()=>playing?pause():start();$('stop').onclick=()=>{pause();pos=0};
$('loop').onclick=()=>{loop=!loop;$('loop').classList.toggle('on',loop);if(playing)seek(time())};
$('volume').oninput=e=>{if(output)output.gain.value=+e.target.value/100};
$('reset').onclick=()=>{mix.forEach(m=>Object.assign(m,{db:0,mute:false,solo:false}));levels()};
['before','after'].forEach((id,j)=>$(id).onclick=()=>{side=j;levels();draw()});
$('save').onclick=()=>sync('export');$('disable').onclick=()=>sync('disable',{disabled:!state.disabled});$('undo').onclick=()=>sync('undo');
let files=[];
function choose(list){
 files=[...list];if(!files.length||files.length>16||files.reduce((s,f)=>s+f.size,0)>32*1024**2){files=[];alert('Select up to 16 WAVs totalling 32 MiB or less.')}
 $('files').replaceChildren();$('aligned').checked=false;
 files.forEach((f,i)=>{let p=el('p',$('files'),f.name);Object.assign(el('input',p,''),{id:'ref'+i,type:'number',min:-90,max:0,placeholder:'dBFS'})})
}
$('import').onclick=()=>{if(busy)return;pause();choose([]);$('picker').value='';$('modal').showModal()};
$('picker').onchange=e=>choose(e.target.files);$('cancel').onclick=()=>$('modal').close();
ondragover=e=>e.preventDefault();ondrop=e=>{e.preventDefault();if(!$('live').hidden||busy)return;if(!$('modal').open)$('import').click();choose(e.dataTransfer.files)};
$('load').onclick=async()=>{
 if(!files.length||!$('aligned').checked)return alert('Select WAVs and confirm alignment.');
 const entries=await Promise.all(files.map((file,i)=>new Promise((resolve,reject)=>{
  const reader=new FileReader(),v=$('ref'+i).value;
  reader.onload=()=>resolve({name:file.name,data_b64:reader.result.split(',')[1],reference:v===''?null:+v});reader.onerror=reject;reader.readAsDataURL(file)
 })));$('modal').close();await sync('import',{files:entries,aligned:true})
};
function mode(live){
 if(busy)return;pause();liveStop();$('offline').hidden=live;$('live').hidden=!live;$('night').disabled=$('import').disabled=live;
 $('monitor').classList.toggle('on',live);$('arrange').classList.toggle('on',!live);message(live?'Visual monitoring only · Microphone audio stays in this tab.':'Audition controls do not affect export.');if(!live)draw()
}
$('monitor').onclick=()=>mode(true);$('arrange').onclick=()=>mode(false);
onkeydown=e=>{
 if(!$('live').hidden){if(e.key==='Escape')liveStop();return}
 if(busy||!ready||$('modal').open||(e.key===' '&&e.target.matches('button'))||e.target.matches('input,select,textarea,[contenteditable]')||e.ctrlKey||e.metaKey||e.repeat)return;
 const id={' ':'play',a:'after',b:'before',u:'undo'}[e.key.toLowerCase()];if(id){e.preventDefault();$(id).click()}
 if(['ArrowLeft','ArrowRight'].includes(e.key))seek(time()+(e.key==='ArrowRight'?1:-1))
};
$('night').onclick=()=>sync('night');
onresize=draw;sync();requestAnimationFrame(tick)
