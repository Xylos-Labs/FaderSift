let live=null,generation=0;
function liveStop(reason='Stopped · No recording or speaker output.'){
 generation++;
 const previous=live;live=null;
 if(previous){
  previous.stream?.getTracks().forEach(t=>t.stop());
  if(previous.meter)previous.meter.port.close();
  previous.source?.disconnect();previous.ctx.close();
 }
 $('mic').disabled=$('demo').disabled=false;
 $('meters').textContent='Waiting for input';$('health').textContent=reason;
 $('channel').replaceChildren();$('frequency').textContent='';
 const c=$('livefft');c.width=c.clientWidth
}
function readings(s,values){
 if(live!==s)return;
 s.last=performance.now();s.stale=false;$('health').textContent=s.label;
 if(s.rows.length!==values.length){
  s.rows=[];$('meters').replaceChildren();$('channel').replaceChildren();
  values.forEach((_,i)=>{
   $('channel').add(new Option('Channel '+(i+1),i));
   let article=el('article',$('meters'),'');
   s.rows.push({label:el('b',article,''),bar:el('div',el('div',article,'','bar'),''),history:[],clips:0})
  })
 }
 const format=v=>v?(20*Math.log10(v)).toFixed(1):'−∞';
 values.forEach(({rms,peak,events},i)=>{
  const row=s.rows[i];row.history.push(peak);if(row.history.length>15)row.history.shift();row.clips+=events;
  row.label.textContent='CH '+(i+1)+'　 RMS '+format(rms)+'　 Peak '+format(peak)+'　 Hold '+format(Math.max(...row.history))+' dBFS　'+(row.clips?'Possible clips: '+row.clips:peak>.708?'Near full scale':'');
  row.bar.style.width=Math.min(100,Math.max(0,(60+20*Math.log10(rms))*100/60))+'%'
 })
}
async function input(demo){
 liveStop();const id=generation;
 $('mic').disabled=$('demo').disabled=true;
 try{
  const ctx=new AudioContext(),s=live={ctx,rows:[],analysers:[]};
  $('health').textContent=demo?'Starting demo…':'Waiting for microphone permission…';
  await ctx.resume();if(id!==generation)return;
  await ctx.audioWorklet.addModule('/meter.js?token='+encodeURIComponent(token));if(id!==generation)return;
  if(demo){
   const osc=ctx.createOscillator();osc.frequency.value=220;
   const amp=ctx.createGain();amp.gain.value=.1;osc.connect(amp);osc.start();
   s.source=amp;s.label='Synthetic demo · 220 Hz · Silent';
  }else{
   const deviceId=$('device').value;
   const stream=await navigator.mediaDevices.getUserMedia({audio:{...(deviceId?{deviceId:{exact:deviceId}}:{}),channelCount:{ideal:2},echoCancellation:{ideal:false},noiseSuppression:{ideal:false},autoGainControl:{ideal:false}},video:false});
   if(id!==generation){stream.getTracks().forEach(t=>t.stop());return}
   s.stream=stream;const track=stream.getAudioTracks()[0];
   track.onended=()=>{if(live===s)liveStop('Device disconnected. Choose an input and restart.')};
   track.onmute=()=>{if(live===s)liveStop('Input interrupted. Press Start to retry.')};
   s.source=ctx.createMediaStreamSource(stream);s.label='Microphone active · '+(track.label||'Default input');
   const devices=await navigator.mediaDevices.enumerateDevices();if(id!==generation)return;
   $('device').replaceChildren(new Option('Default input',''));
   devices.filter(d=>d.kind==='audioinput').forEach(d=>$('device').add(new Option(d.label||'Input',d.deviceId)));
   $('device').value=deviceId
  }
  s.label+=' · '+ctx.sampleRate+' Hz';s.last=performance.now();
  s.meter=new AudioWorkletNode(ctx,'input-meter',{numberOfOutputs:0,channelCountMode:'max'});
  s.meter.port.onmessage=e=>readings(s,e.data);s.source.connect(s.meter);
  const split=ctx.createChannelSplitter(2);s.source.connect(split);
  for(let i=0;i<2;i++){let a=ctx.createAnalyser();a.fftSize=4096;split.connect(a,i);s.analysers.push(a)}
 }catch(e){if(id===generation)liveStop('Input unavailable · '+e.message)}
}
function liveFrame(ms){
 if(!live?.last)return;
 const age=ms-live.last;
 if(age>2000)return liveStop('Input interrupted. Start again to recover.');
 if(age>500){$('health').textContent='Signal updates delayed';if(age>1000&&!live.stale){live.stale=true;live.rows=[];$('meters').textContent='Stale readings cleared';$('frequency').textContent='';$('livefft').width=$('livefft').clientWidth}return}
 $('frequency').textContent=spectrum($('livefft'),live.analysers[+$('channel').value],live.ctx.sampleRate)
}
document.addEventListener('DOMContentLoaded',()=>{
 $('end').onclick=()=>liveStop();$('demo').onclick=()=>input(true);$('mic').onclick=()=>input(false);
 $('device').onchange=()=>liveStop('Device selected. Press Start microphone.');
 $('hold').onclick=()=>live?.rows.forEach(r=>{r.history=[];r.clips=0});
 document.addEventListener('visibilitychange',()=>{if(document.hidden&&live)liveStop('Monitoring stopped while hidden.')});
 window.addEventListener('pagehide',()=>liveStop())
})
