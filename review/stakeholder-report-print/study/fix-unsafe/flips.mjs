// node flips.mjs <map folder> <first seed> <count> <out>: the checks of the stress test, but the phase changes 40 times per run, at any moment, with orders. A run goes on after a fault, so all faults are counted
import fs from 'fs';import os from 'os';import {pathToFileURL} from 'url';import path from 'path';os.setPriority(os.constants.priority.PRIORITY_LOW);
const [dir,a,n,out]=process.argv.slice(2),imp=f=>import(pathToFileURL(path.resolve(f)).href);
const {make,rng}=await imp('engine/stress_map.mjs'),{run}=await imp(dir+'/h.js'),core=(await imp(dir+'/core.js')).default,geom=JSON.parse(fs.readFileSync(dir+'/geom.json'));
const stress=({K,$,on,step,r,T,S,J,phase,SG})=>{const g=rng(J.seed*31+7),resig=()=>{for(const k in SG)delete SG[k];for(const s of K.sigs)SG[s.s+s.f]=SG[s.s+s.f]||s},run=s=>{const e=T()+s;while(T()<e)step()};let ch=0,off=0;
 for(let i=0;i<40;i++){if(g()<.7&&K.waiting().length<3){const p='bcdn'.split('').filter(k=>K.act[k]&&(K.phase()>2||k!=='d'));$('or-'+p[Math.floor(g()*p.length)]).click();K.setRun(false)}
  const x=g(),to=x<.6?(K.phase()===3?2:3):x<.8?1:2;$('ph'+to).click();K.setRun(false);resig();ch++;run(10+g()*150);off+=K.trains.filter(t=>!t.on&&!(t.id[0]==='b'&&+t.id[1]>S.beers)&&(K.phase()===3||t.id!=='pa'&&t.id!=='b3')&&(K.phase()>1||t.id!=='b2')).length;if(K.phase()===1){$('ph2').click();K.setRun(false);resig();run(5+g()*60)}}
 return{seed:J.seed,phase,lay:S.lay,changes:ch,red:r.red,touch:r.touch,own:r.own,off}};
for(let s=+a;s<+a+ +n;s++){const {S,J}=make(s,0);if(S.phase===1)continue;let q;try{q=run(S,J,{core,geom,SH:{},stress})}catch(e){q={seed:s,exc:String(e.stack).slice(0,300)}}fs.appendFileSync(out,JSON.stringify(q)+'\n')}
