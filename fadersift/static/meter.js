// Zero outputs. Only aggregate measurements leave the processor.
class Meter extends AudioWorkletProcessor {
 constructor(){
  super();this.n=0;this.period=Math.round(sampleRate/10);
  this.channels=Array.from({length:2},()=>({sum:0,peak:0,run:0,events:0}));
 }
 process(inputs){
  const channels=inputs[0],count=Math.min(2,channels.length);
  if(!count)return true;
  for(let j=0;j<channels[0].length;j++){
   for(let i=0;i<count;i++){
    const c=this.channels[i],v=Math.abs(channels[i][j])||0;
    c.sum+=v*v;c.peak=Math.max(c.peak,v);
    c.run=v>=.999?c.run+1:0;if(c.run===3)c.events++;
   }
   if(++this.n===this.period){
    this.port.postMessage(this.channels.slice(0,count).map(c=>{
     const result={rms:Math.sqrt(c.sum/this.n),peak:c.peak,events:c.events};
     c.sum=c.peak=c.events=0;return result
    }));this.n=0
   }
  }
  return true
 }
}
registerProcessor('input-meter',Meter)
