"""patch_map.py in.html out.html: repairs the map logic. Every text is replaced exactly once, otherwise nothing is written.
1. A train that changes between the simple running of Phases 1 and 2 and the planner of Phase 3 keeps a whole turnout group, or gives the whole group back.
2. The new way of that train runs over the turnouts it keeps.
3. Phases 1 and 2: never three trains on the wellness loop: not by putting one on the track there, and not by a train that
   sets the turnout into the loop aside from further back than the section next to it."""
import io, sys
R = [
 # the rule itself
 ("const near1=(c,t)=>own1(c,t)&&c.a<=headAt(t)+(t.sp||0)**2/(2*DNS(t))+15;",
  "const near1=(c,t)=>own1(c,t)&&c.a<=headAt(t)+(t.sp||0)**2/(2*DNS(t))+15;\n"
  "// what a train keeps when the phase changes: the track under it, and each turnout group up to the next plain track of which it can no longer stop clear. A group is kept whole: half a group would put the signal in front of a moving train back to red and could move a turnout in front of it\n"
  "const kept=(t,cs)=>{const K=[];for(let i=0;i<cs.length;i++){if(cs[i].body){K.push(cs[i]);continue}let j=i;while(cs[j]&&cs[j].t)j++;const g=cs.slice(i,j+1);if(g.some(c=>near1(c,t)))K.push(...g.filter(c=>own1(c,t)));i=j}return K},onWay=(K,cs)=>K.every(c=>c.body||cs.some(x=>x.r===c.r));"),
 # into the planner
 ("return out.sort((a,b)=>a.q.length-b.q.length).slice(0,7)});", "return out.sort((a,b)=>a.q.length-b.q.length)});"),
 ("const cs=(t,q)=>{t.q=q;const c=ahead(t,1e9,true);t.q=[];return c};",
  "const cs=(t,q)=>{t.q=q;const c=ahead(t,1e9,true);t.q=[];return c};R.forEach((t,k)=>{const K=kept(t,ahead(t,110));opts[k]=opts[k].filter(o=>onWay(K,cs(t,o.q))).slice(0,7)});"),
 ("body=need.map((c,k)=>c.filter(x=>x.body||near1(x,R[k])).flatMap(x=>x.r));", "body=need.map((c,k)=>kept(R[k],c).flatMap(x=>x.r));"),
 ("const kp=ahead(t,1e9).filter(c=>c.body||near1(c,t));drop(t);", "const kp=kept(t,ahead(t,1e9));drop(t);"),
 # out of the planner
 ("if(!ok||was&&!latch(t,n)){off(t);move.push(t)}else if(was){t.q=[];t.st='';const kp=ahead(t,110).filter(c=>c.body||near1(c,t));drop(t);",
  "const K=was?kept(t,ahead(t,1e9,true)):[];if(!ok||was&&!latch(t,n)){off(t);move.push(t)}else if(was){t.q=[];t.st='';const A=ahead(t,110);if(!onWay(K,A)){off(t);move.push(t);continue}const kp=kept(t,A);drop(t);"),
 # at most two trains on the wellness loop: also when a train is put on the track there
 ("if(!w)return false;\n t.path=[[w,t.dir!==false]];", "if(!w||tooMany(t,[[w]]))return false;\n t.path=[[w,t.dir!==false]];"),
 # a train whose line is the loop is then put on the way through the kitchen, where it waits for its turn like any other
 ("if(mix)return berth(t);const q=seqOf(t,2),tot=", "if(mix)return berth(t);const lw=t.loop;if(phase>1&&lw==='w'&&ring(t)>1)t.loop='kitchen';const q=seqOf(t,2);t.loop=lw;const tot="),
 ("t.path=p.map(e=>e[0]);t.h=d-p[p.length-1][1];const c=ahead(t,5).filter(c=>c.body);if(c.every(c=>free(c,t))){", "t.path=p.map(e=>e[0]);if(tooMany(t,t.path))continue;t.h=d-p[p.length-1][1];const c=ahead(t,5).filter(c=>c.body);if(c.every(c=>free(c,t))){"),
 ("own.TE===q.id&&q.path.some(e=>e[0]==='E1'))).length;", "own.TE===q.id&&q.path.some(e=>e[0]==='E1'))).length,tooMany=(t,p)=>!mix&&p.some(e=>/^(L[12]|N[2X]|W[WATQXE])$/.test(e[0]))&&ring(t)>1;"),
 # and when a train sets the turnout into the loop aside before it is in the section next to it
 ("return (e==='N1'&&own.TW!==t.id&&g.some(c=>c.r.includes('TW'))||e==='E1'&&t.dir===false&&own.TE!==t.id&&g.some(c=>c.r.includes('TE')))&&ring(t)>1};",
  "if(/^(L[12]|N[2X]|W[WATQXE])$/.test(e))return false;const T=t.dir!==false?'TW':'TE';return own[T]!==t.id&&g.some(c=>c.r.includes(T))&&ring(t)>1};"),
]

def main(a, b):
    t = io.open(a, encoding='utf-8', newline='').read()
    for x, y in R:
        if t.count(x) != 1: sys.exit('text found %d times in place of once: %s' % (t.count(x), x[:90]))
        t = t.replace(x, y)
    io.open(b, 'w', encoding='utf-8', newline='').write(t); print('%d replacements' % len(R))

if __name__ == '__main__': main(*sys.argv[1:3])
