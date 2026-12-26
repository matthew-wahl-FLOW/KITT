// node replay.mjs <map folder> seed [seed...]: plays saved random-button cases on a map folder and prints one line each
import fs from 'fs';import {pathToFileURL} from 'url';import path from 'path';
const [dir,...seeds]=process.argv.slice(2),HERE=path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Z]:)/i,'$1')),imp=f=>import(pathToFileURL(path.resolve(f)).href);
const {make,stress}=await imp(HERE+'/engine/stress_map.mjs'),{run}=await imp(dir+'/h.js'),core=(await imp(dir+'/core.js')).default,geom=JSON.parse(fs.readFileSync(dir+'/geom.json'));
for(const s of seeds){const {S,J}=make(+s,0),a=Date.now();let r;try{r=run(S,J,{core,geom,SH:{},stress})}catch(e){r={cls:'EXC',first:[String(e.stack).slice(0,300)]}}
 console.log(s,r.cls||'ok','phase '+r.phase,r.lay,r.mix,'beers '+r.beers,'h '+r.hours,'red',r.red,'touch',r.touch,'own',r.own,((Date.now()-a)/1000).toFixed(0)+'s',(r.first||[]).join(' ## '));if(process.env.LOG&&r.log)console.log(r.log.join('\n'))}
