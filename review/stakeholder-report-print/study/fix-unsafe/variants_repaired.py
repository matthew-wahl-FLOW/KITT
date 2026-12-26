"""variants.py: makes a layout variant from a dispatcher page of map-dispatch (or a later page of the same family).

  python variants.py <page.html> <out.html> [--gone WQ,WB,NS,SS,CR,NL] [--add S2,TB,TS | S2,CO] [--lt 1] [--load A|Creston|both] [--unload b,c,d,n] [--phase 1|2|3]

or from Python:  patched(html)  -> page that reads window.KITT_VAR (patch once, use for every variant)
                 variant(html, var) -> page with one variant built in

Sidings that can be taken out:  WQ bypass at loading A (wellness room)   WB siding beside C (at the wye)
                                NS north siding, SS south siding (offices)
                                CR Creston siding, NL Nelson siding (kitchen; on the page only while that place is in use)
Track that can be added:        S2 kitchen south siding, beside the Nelson Line south of the kitchen, long enough for a full FREIGHT-01 or PASS-01
                                TB turn-back leg and short cut-off past the wellness room (1.71 m, 2 turnouts, from Phase 2)
                                TS turn-back leg at the arrival, arrival bend redrawn (1.50 m, 2 turnouts, Phase 3)
                                CO long cut-off past the wellness room (8.26 m, 2 turnouts, from Phase 2). It crosses TB as drawn: never both. It cannot turn a train
With TB or TS a counter-clockwise train can turn back to clockwise (Phase 3). VAR.lt=1 (--lt 1): long trains may use the new turns too; NEEDS THE TWO REVERSING DISTRICTS.
Out of the layout means: standing place, turnouts, signals and drawing go; the turnout stretches on the main shrink to plain block joints.
A lift place whose siding is gone (Creston, Nelson) stays, on the main track.
Every anchor must be found; when the page has changed too much the script stops with the anchor's text."""
import io,sys,re,json
SIDINGS=['WQ','WB','NS','SS','CR','NL']; ADD=['S2','TB','TS','CO']
# new kitchen south siding: outside of S1, 9 map units away (as other parallel tracks on this map are drawn), curve radius 20.2 units = 559 mm (22 in)
# with TB everything between Creston and the south corner starts 0.15 m (5.4 units) further south; with TS the turnout at the end of S1 stands 6 units further east
GEO=r'''const ADDS=VAR.add,HASS=k=>ADDS.includes(k),ONTB=HASS('TB'),ONTS=HASS('TS'),ONCO=HASS('CO'),HASCO=ONCO&&!P.CO,CCW=ONTB||ONTS,LTURN=VAR.lt?1:0,COMP={},OV={TC:'N2',WS:'WC'},KEYS={TB:1,L3:1,TSL:1};
if(ONTB&&ONCO)throw Error('TB and CO cross each other');
for(const k of ['CO','S3','A2','SC','WP','LS'])if(P[k]&&!HASS(k))GONE[k]=1;Object.assign(MAINOF,{CO:'N1',A2:'ARRS',S3:'CM',SC:'L1',WP:'L1',LS:'N1'});
if(ONTB){Object.assign(P,{N2:'M852 296 H796',E1:'M891.4 264 V335.4',CM:'M891.4 335.4 V389.4',CR:'M891.4 335.4 C891.4 345.4 871 348.4 871 358.4 V366.4 C871 376.4 891.4 379.4 891.4 389.4',E2:'M891.4 389.4 V391.4',NW:'M891.4 391.4 V445.4',NL:'M891.4 391.4 C891.4 401.4 871 404.4 871 414.4 V422.4 C871 432.4 891.4 435.4 891.4 445.4',S1:P.S1.replace('M891.4 440','M891.4 445.4')});if(P.S2)P.S2=P.S2.replace('M891.4 440','M891.4 445.4');P.NX='M891.4 264 Q891.4 296 862 296 H852';P.TB='M852 296 A39.4 39.4 0 0 1 891.4 335.4'}
if(HASCO)P.CO='M608 296 H612 C627 296 637 308 652 308 H869.4 A22 22 0 0 1 891.4 330';
if(ONTS){P.S1=P.S1.replace('H586','H592');if(P.S2)P.S2=P.S2.replace('H616 C603 478.8 599 469.8 586 469.8','H622 C609 478.8 605 469.8 592 469.8');P.WLOW='M592 469.8 A24 24 0 0 1 568 446';P.ARA='M592 469.8 A24 24 0 0 0 568 493.8 V500';P.ARRS='M568 500 A35.75 35.75 0 0 1 496.5 500 V414.8 Q496.5 386.2 468 386.2 H452';P.TSL='M568 446 V500'}
if(ONTB){P.TC='M725 296 H852 A39.4 39.4 0 0 1 891.4 335.4';COMP.TC=[['L3',true],['N2',false],['TB',true]]}
if(ONTS){P.WS='M568 352 V500';COMP.WS=[['WJ',false],['WC',false],['TSL',true]]}
'''
ENDS=r'''
if(ONTB){ends.N2=['T2',8,'TL',10];ends.NX=['TE',40,'T2',20];ends.E1=['TE',40,'K1',24];ends.TB=['T2',30,'K1',32];ends.TC=['TW',36,'K1',26];if(GONE.CR)ends.CM[1]=3}
if(HASCO){ends.N1[1]=28;ends.E1[3]=Math.max(ends.E1[3],20);ends.CO=['WY',28,'K1',24];if(GONE.CR)ends.CM[1]=3}
if(ONTS){ends.WLOW=['TS',20,'CS',20];if(GONE.WB)ends.WC[1]=3;ends.ARA=['TS',20,'T5',26];ends.ARRS=['T5',10,'P3',ends.ARRS[3]];ends.TSL=['CS',24,'T5',26];ends.WS=['WY',3,'T5',26]}'''
S2='M891.4 440 V458.6 A20.2 20.2 0 0 1 871.2 478.8 H616 C603 478.8 599 469.8 586 469.8'

def flat(h,show=''):
    """The final page of map-95 carries its proposals ('blocks', 'track') as text replacements that it applies to its own code when one is chosen. Here the chosen one is built in (none: the standard page) and the switching code goes, so that there is one plain page to patch."""
    m=re.search(r'const PROP=(\{.*?\}),TXT=',h,re.S)
    if not m: assert not show,'this page has no proposals'; return h
    P=json.loads(m.group(1).replace('<\\/','</')); a=h.rfind('<script>',0,m.start()); b=h.index('</script>',m.end())+9; h=h[:a]+h[b:]
    h=re.sub(r'<script>window\.KITT0=[^<]*</script>\s*','',h)
    if show:
        s=[(x.start(1),x.end(1)) for x in re.finditer(r'<script>(.*?)</script>',h,re.S)]; k=next(i for i,(p,q) in enumerate(s) if 'const KittDispatch=' in h[p:q]); T=[h[s[k][0]:s[k][1]],h[s[k+1][0]:s[k+1][1]]]
        nl=lambda x:x.replace('\r\n','\n').replace('\n','\r\n') if '\r\n' in h else x
        for i,x,y in P[show]:
            if x not in T[i]: x,y=nl(x),nl(y)
            assert x in T[i],('proposal does not fit',x[:100]); T[i]=T[i].replace(x,y)
        h=h[:s[k][0]]+T[0]+h[s[k][1]:s[k+1][0]]+T[1]+h[s[k+1][1]:]
    return h

def patched(h,show=''):
    h=flat(h,show)
    N='\r\n' if '\r\n' in h else '\n'; own2=re.search(r"[,{]S2:'M",h) is not None   # own2: the page already has the kitchen south siding; then it is taken out where a layout does not have it
    def sub(a,b,n=1,opt=False):
        nonlocal h
        c=h.count(a)
        if opt and c==0: return 0
        assert (c>=1 if n==0 else c==n),('anchor found %d times, wanted %s'%(c,n or 'at least 1'),a[:140]); h=h.replace(a,b); return c
    def rsub(p,b,n=1):
        nonlocal h
        h,c=re.subn(p,(lambda m:b),h,flags=re.S); assert c==n,('pattern found %d times, wanted %d'%(c,n),p[:140])
    # ---- the variant and its geometry
    sub("const KIT=/^(N1|L[13]|E[12]|C[MR]|NW|NL|S1|","""const VAR=Object.assign({gone:[],add:[],load:''},window.KITT_VAR||{}),GONE={},MAINOF={WQ:'WT',WB:'WC',SS:'SM',NS:'NM',CR:'CM',NL:'NW'};VAR.gone.forEach(k=>GONE[k]=1);MAINOF.S2='S1';const HAS2=VAR.add.includes('S2')&&!P.S2;if(P.S2&&!VAR.add.includes('S2'))GONE.S2=1;if(HAS2)P.S2='%s';const ON2=!!P.S2&&!GONE.S2;
"""%S2+GEO+"""const KIT=/^(N1|L[13]|E[12]|C[MR]|NW|NL|S1|S2|TB|TC|CO|""")
    # turnout stretches: a turnout that is not built leaves only a block joint of 2 units
    m=re.search(r"const ends=\{.*?\};",h,re.S); assert m
    h=h[:m.end()]+"""
{const E=(s,i,v)=>{if(ends[s])ends[s][i]=v};if(GONE.WQ){ends.WA=['JB',7,'FW',7];E('WT',1,2);E('WT',3,2);E('WX',1,2)}if(GONE.WB){E('WLOW',3,2);E('WC',1,2);E('WC',3,2);E('WJ',1,2)}if(GONE.SS){E('ARRS',3,2);E('SM',1,2);E('SM',3,2);E('UT',1,2)}if(GONE.NS){E('UT',3,2);E('NM',1,2);E('NM',3,2)}if(GONE.CR){E('E1',3,2);E('CM',1,2);E('CM',3,2)}if(GONE.NL){E('NW',1,2);E('NW',3,2)}if(GONE.S2)ends.S1=['JC',2,'TS',15];if(HAS2){ends.S2=['JC',36,'TS',27];ends.S1=['JC',28,'TS',27]}}"""+ENDS+h[m.end():]
    # ---- a through section is made of the real blocks and turnouts it runs over. A train takes it in one piece, up to the block after it (the planner knows no stopping point inside a section)
    sub("c.forEach(q=>{const u=Math.floor(q.a)","if(COMP[k]){c.length=0;let x=0;for(const [s,f] of COMP[k]){for(const q of f?chunks[s]:[...chunks[s]].reverse())c.push({a:x+(f?q.a:len[s]-q.b),b:x+(f?q.b:len[s]-q.a),r:[...q.r],t:1});x+=len[s]}c[c.length-1].b=L}c.forEach(q=>{const u=Math.floor(q.a)")
    sub("if(!q.t&&k!=='WX')","if(!q.t&&k!=='WX'&&!COMP[k])"); h,c=re.subn(r"OFF=/\^\(","OFF=/^(ARA|TSL|WS|",h); assert c==1,'OFF'
    sub("['h2','N2',13]","['h2',ONTB?'NX':'N2',13]"); sub("/^(N2|L2|W[ETWAQX])$/","/^(N2|NX|L2|W[ETWAQX])$/",n=0); sub("/^(L[12]|N2|W[WATQXE])$/","/^(L[12]|N[2X]|W[WATQXE])$/")
    # ---- turning: a link turns the train only while its turnout to the other direction is still ahead of it. w=2: one of the new turns, for a long train only with VAR.lt
    sub("w:g.some(e=>e[0]==='WYE')?1:0","w:l.w&&g.some(e=>e[0]==='WYE'||e[0]==='TB'||e[0]==='L3'||e[0]==='TSL')?l.w:0")
    GO="if(w&&n.w||(%s?via.filter(v=>v===n.b).length>(w||n.w?1:0):via.includes(n.b))||n.w===2&&%s>30&&!%s||%s>30&&n.b==='N2'&&!%s)continue"
    sub("if(w&&n.w||via.includes(n.b)||L>30&&n.b==='N2')continue",GO%("K.lt&&L>30","L","K.lt","L","K.lt")); sub("if(f)out.push({to:n.b,d:n.d,via,g:G,w:W,lv})","if(f&&!(L>30&&!W&&via.includes('N2')))out.push({to:n.b,d:n.d,via,g:G,w:W,lv})")
    sub("if(n.b!==s)go(n.b,n.d,[...via,n.b],G,W,lv+(f?1:0))","if(n.b!==s&&!(K.lt&&L>30&&W&&f))go(n.b,n.d,[...via,n.b],G,W,lv+(f?1:0))"); sub("speed:MPH*1000}","lt:LTURN,prune:CCW||ONCO?(VAR.prune===undefined?250:VAR.prune):0,speed:MPH*1000}")
    sub("gi:s.gi,c:s.c,lost:s.lost+dl","gi:s.gi,c:s.c+(K.prune&&m.w&&!s.td&&t.turn?t.turn*.25*(s.rdy+p.T+dl):0),lost:s.lost+dl")   # a turn costs more the later it comes, so it is not put off lap after lap
    sub("else if(m.w)v=-50;","else if(m.w)v=K.prune?-50+pr(t,m,s.h,s.s,s.d,G).T/10:-50;")   # of several ways to turn the shorter one first
    # faster, same answers: what a train may do next depends only on where it stands, so it is worked out once per plan instead of once per node of the search (proof: turn/speed.py, all runs identical)
    sub("const cand=(N,i)=>{const t=T[i],s=N.tr[i],G=t.goals[s.gi],M=","const CM=new Map,LM=new Map;const cand=(N,i)=>{const s=N.tr[i];if(s.rdy>H&&!T[i].goals[s.gi])return[];const k=i+s.s+(s.d?1:0)+(s.past?1:0)+(s.td?1:0)+(s.ok?1:0)+s.gi+'|'+s.h;let v=CM.get(k);if(!v)CM.set(k,v=cand0(N,i));return v},cand0=(N,i)=>{const t=T[i],s=N.tr[i],G=t.goals[s.gi],M=",opt=True)
    sub("const M=G?direct(t,s,G):moves(t.len,s.s,s.d).filter(m=>!m.lv&&!m.w&&!(t.avoid&&t.avoid[m.to]>50));","const lk=G?0:i+s.s+(s.d?1:0),M=G?direct(t,s,G):LM.get(lk)||(LM.set(lk,moves(t.len,s.s,s.d).filter(m=>!m.lv&&!m.w&&!(t.avoid&&t.avoid[m.to]>50))),LM.get(lk));",opt=True)
    # the list of blocks ahead of a train is asked for by every other train at every step; it only changes when that train moves or gets a new plan
    sub("function ahead(t,far,G=mix){","function ahead(t,far,G=mix){if(!G||far!==1e9)return ahead0(t,far,G);const p=t.path,q=t.q,m=t.mA;if(m&&m.h===t.h&&m.p===p&&m.a===p.length&&m.b===p[0]&&m.q===q&&m.c===q.length&&m.d===q[0]&&m.L===t.L)return m.o;const o=ahead0(t,far,G);t.mA={h:t.h,p,a:p.length,b:p[0],q,c:q.length,d:q[0],L:t.L,o};return o}\nfunction ahead0(t,far,G){",opt=True)
    sub("for(const c of ahead(q,1e9))for(const r of c.r)if(!(first[r]<=c.n))first[r]=c.n;","{const A=ahead(q,1e9);if(!A.F){const m=new Map;for(const c of A)for(const r of c.r)if(!(m.get(r)<=c.n))m.set(r,c.n);A.F=[...m]}for(const [r,n] of A.F)if(!(first[r]<=n))first[r]=n}",opt=True)
    # more track gives the planner thousands of ways from one place to another. Ways through three or more places that are longer than the shortest one by more than K.prune units (45 s) are left out, and of the ways through four or more places those that use more than two sidings; the planner still reaches the same places in steps
    sub("})(s,d,[],[],0,0);return q[k]=out}","})(s,d,[],[],0,0);if(K.prune){const B={},n=m=>m.g.reduce((a,e)=>a+K.len[e[0]],0);const zz=m=>m.to+m.d+(m.w?'w':'');for(const m of out){m.n=n(m);const z=zz(m);if(!(B[z]<=m.n))B[z]=m.n}const sd=m=>m.via.filter(v=>/^(WQ|WB|SS|NS|CR|NL|S2)$/.test(v)).length;return q[k]=out.filter(m=>m.lv<3&&!m.w||m.n<=B[zz(m)]+K.prune&&(m.lv<4||sd(m)<=2))}return q[k]=out}")
    sub("if(w&&n.w||via.includes(n.b)||t.L>30&&n.b==='N2')continue",GO%("LTURN&&t.L>30","t.L","LTURN","t.L","LTURN")); sub("if(fits(t,n.b))out.push({to:n.b,d:n.d,via,g:G,w:!!W});","if(fits(t,n.b)&&!(t.L>30&&!W&&via.includes('N2')))out.push({to:n.b,d:n.d,via,g:G,w:!!W});")
    sub("return r},HC={}","return[...r.filter(m=>!GONE[m.b]),...turns(s,d)]},HC={}")
    # nobody may stand on a place that lies under the way of another train (through sections run over N2 or over C)
    sub("okMove=(P,i,m)=>P.every((q,j)=>j===i||q!==m.to&&!m.via.includes(q))","okMove=(P,i,m)=>{const x=m.x||(m.x=CCW?[...m.via,...m.g.map(e=>OV[e[0]]).filter(Boolean)]:m.via);return P.every((q,j)=>j===i||q!==m.to&&!x.includes(q))}")
    sub("if(s==='WYE'&&t.turn===1)t.turn=2","if(t.turn===1&&(s==='WYE'?!(ONTS&&(e[1]?t.q[0]&&t.q[0][0]==='WS':t.path.length>1&&t.path[t.path.length-2][0]==='WS')):CCW&&KEYS[s]))t.turn=2")
    sub("if(t.turn===2&&!t.path.some(e=>e[0]==='WYE')&&![...t.path,...t.q].some(e=>e[0]==='WYE'))","if(t.turn===2&&(CCW?!t.path.some(e=>KEYS[e[0]])&&!t.path.concat(t.q).some((e,i,a)=>i&&e[1]!==a[i-1][1]):!t.path.some(e=>e[0]==='WYE')&&![...t.path,...t.q].some(e=>e[0]==='WYE')))")
    sub("has turned at Fort Langley and now runs counter-clockwise.","has turned and now runs ${t.dir!==false?'clockwise':'counter-clockwise'}.",opt=True); sub("if(!t.dir)return say(","if(!t.dir&&!CCW)return say("); sub("!!cur.turn||!cur.dir","!!cur.turn||!cur.dir&&!CCW",n=0)
    sub("function pair(){","""function pair(){if(CCW&&auto&&!noTurn&&phase===3&&!tour&&!orders()&&T0-turnT>=60000){const T=crew(),n=T.filter(t=>t.dir===false).length;if(T.length>1&&!want&&!T.some(t=>t.turn||t.cr||t.free)&&n>Math.ceil(T.length/2)){const t=T.filter(t=>beer(t)&&t.dir===false).sort((a,b)=>(idle(a)?1:0)-(idle(b)?1:0))[0];if(t){turnT=T0;t.turn=1;t.tr=T0;dirty=1;chg.push({at:T0,m:`${t.nm} turns back to clockwise so that trains run both ways.`});mark();return}}}""")
    sub("turn:t.turn===1?.06:0","turn:t.turn===1&&!(CCW&&fix.some((e,i)=>i&&e[1]!==fix[i-1][1]))?.06*(CCW?1+Math.min(20,(T0-(t.tr||T0))/1.2e5):1):0")   # the way over the turn is already set: no second turn
    # ---- old step-by-step logic and speeds on the new track; long trains keep out of the wellness room where there is another way
    sub("if(s==='WQ')c+=a.A","if((ONTB||ONCO)&&t.L>60&&(s==='WT'||s==='WQ'))c+=4;if(ONTS&&t.L<60&&(/^N[MS]$/.test(p)&&s==='ARRS'||p==='ARRS'&&/^N[MS]$/.test(s)))c+=4;if(s==='WQ')c+=a.A")
    sub("never:t.job||b||auto&&O?null:NV[L]","never:(ONTB||ONCO)&&t.L>60&&auto&&!t.opt.has('well')?(O?null:[...NV[L],'WT','WQ']):t.job||b||auto&&O?null:NV[L]",opt=True)
    h,c=re.subn(r"FASTS=\[(?='\w+')","FASTS=[...(ONTB?['NX','TB','TC']:[]),...(ONCO?['CO']:[]),",h); assert c==1,'FASTS'
    h=re.sub(r"FAST2=\[(?='\w+')","FAST2=[...(ONTB?['NX','TB','TC','L3']:[]),...(ONCO?['CO']:[]),...(ONTS?['ARA','TSL','WS']:[]),",h)
    h,c=re.subn(r"PL=\{(?=\w+:')","PL={CO:'on the long cut-off',",h); assert c==1,'PL'
    sub("function step(t,dt){","function step(t,dt){if((ONTB||ONCO)&&!mix){const s=t.path[t.path.length-1][0];if(!/^(N1|C[MR]|WTOP)$/.test(s))t.old=0;else if(!t.old&&t.stall>60000&&cutWay(t))t.old=1}"); sub("const full=(t,g)=>{const e=","const full=(t,g)=>{if(cutWay(t))return false;const e="); sub("const r=R[s];if(!r)continue;","const r=R[s]||s==='TC'&&R.N2;if(!r)continue;")
    sub("const home=t=>phase===1||","const home=t=>ONCO&&cut(t)?'CO':phase===1||"); sub("z=p===2&&phase!==1&&t.loop!=='w'?'N1':home(t)","z=p===2&&phase!==1&&t.loop!=='w'?(ONCO&&cut(t,2)?'CO':'N1'):home(t)")
    # ---- drawing: what is not built is not shown
    rsub(r"(?<=\n)const mkT=\(","for(const k in GONE)for(const e of [el[k],tie[k],...chunks[k].flatMap(c=>[c.e,c.l])])if(e)e.style.display='none';for(const k in COMP)tie[k].style.display='none';{const L=(x,y,s,a)=>{const g=mk('text',{x,y,'text-anchor':a||'start',style:'font-size:9.5px'},$('ties').parentNode);g.textContent=s};if(ONTB){L(858,322,'TB','end');for(const e of document.querySelectorAll('.ga2,.gne'))e.style.translate='0 5.4px'}if(ONTS)L(561,492,'TS','end');if(ONCO)L(745,321,'Cut-off','middle');if(LTURN&&CCW)L(120,540,'Long trains turn too: needs the two reversing districts')}if(HAS2){const g=mk('text',{x:735,y:490,'text-anchor':'end',style:'font-size:9.5px'},$('ties').parentNode);g.textContent='Kitchen south siding'}"+N+"for(const [k,c] of [['CR','.ga2'],['NL','.gne']])if(GONE[k])for(const e of document.querySelectorAll(c))e.style.display='none';"+N+"const mkT=(")
    # signals: the new siding has one at each end, S1 gets its second one
    sub("S1:'b',WQ:'b'","...(HAS2?{}:{S1:'b'}),WQ:'b'",opt=own2); h,c=re.subn(r"for\(const s of \[((?:'\w+',)*)'N1','N2','WE',",r"for(const s of [...(HAS2?['S2']:[]),...(HASCO?['CO']:[]),\1'N1','N2','WE',",h); assert c==1,'list of signals'
    if own2: sub("sig.push({s,f,r,o:","if(!(GONE.S2&&s==='S1'&&k==='a'))sig.push({s,f,r,o:",opt=True)
    sub("s==='ARRS'?16:s==='N2'?48:al+5","s==='ARRS'&&!ONTS?16:s==='N2'&&!ONTB?48:al+5")
    sub("const W=len.N1;for(const [s,a,b,c] of","if(ONTS)for(const [f,o,r] of [[true,len.WJ+len.WC-ends.WC[1]-5,'CS'],[false,len.TSL+len.WC-ends.WC[3]-5,'CN']])sig.push({s:'WS',f,r,o,e:mk('g',{},$('signals'))});for(let i=sig.length-1;i>=0;i--)if(GONE[sig[i].s]){sig[i].e.style.display='none';sig.splice(i,1)}const W=len.N1;for(const [s,a,b,c] of")
    sub("filter(k=>!/^(L3|CR|NL)$/.test(k)&&f(k))","filter(k=>!/^(L3|CR|NL)$/.test(k)&&!GONE[k]&&!COMP[k]&&f(k))",opt=True); sub("q=Object.keys(P).filter(k=>!/^(CR|NL)$/.test(k))","q=Object.keys(P).filter(k=>!/^(CR|NL)$/.test(k)&&!GONE[k]&&!COMP[k])",opt=True)
    # ---- the graph of standing places
    sub("function graph(){","""function graph(){graph0();const KX=Object.entries(LK.WE).filter(([b,p])=>b!=='N2'&&!GONE[b]);if(ONTB){for(const [b,p] of KX)LK.N1[b]=['TC',...p.slice(1)];LK.WE.N2=['NX','N2']}if(HASCO){for(const a of['NM','NS'])LK[a].CO=['NB','NA','CO'];for(const a of['WC','WB'])LK[a].CO=['WJ','WTOP','CO'];LK.CO=Object.fromEntries(KX.map(([b,p])=>[b,p.slice(1)]))}if(ONTS){LK.S1.ARRS=['ARA','ARRS'];for(const a of['NM','NS'])LK[a].ARRS=['NB','WYE','WS','ARRS']}if(HAS2){for(const a in LK)if(LK[a].S1)LK[a].S2=[...LK[a].S1.slice(0,-1),'S2'];LK.S2=Object.fromEntries(Object.entries(LK.S1).map(([b,g])=>[b,[...g]]))}for(const k in GONE){delete LK[k];for(const a in LK){delete LK[a][k];for(const b in LK[a])if(LK[a][b].includes(k))delete LK[a][b]}}SD=Object.keys(LK);RV={};for(const a of SD)for(const b in LK[a])(RV[b]=RV[b]||{})[a]=[...LK[a][b].slice(0,-1).reverse(),a]}
// the new turns, all forward: over TB and L3 at the wellness room, over TS at the arrival. s, d: where the train stands and which way it runs
function turns(s,d){const r=[],P2=(k,f)=>k.map(x=>[x,f]);if(ONTB){const KX=Object.entries(LK.WE).filter(([b])=>b!=='N2');if(s==='N2'&&d)r.push({b:'N1',d:false,w:2,g:[['L3',false],['N1',false]]});if(s==='N1'&&d)r.push({b:'N2',d:false,w:2,g:[['L3',true],['N2',false]]});if(!d)for(const [b,p] of KX){if(s==='N2')r.push({b,d:true,w:2,g:[['TB',true],...P2(p.slice(1),true)]});if(s===b)r.push({b:'N2',d:true,w:2,g:[...P2(p.slice(1,-1).reverse(),false),['TB',false],['N2',true]]})}}
 if(ONTS&&!d){if(s==='WC'||s==='WB')r.push({b:'ARRS',d:true,w:2,g:[['TSL',true],['ARRS',true]]});if(s==='ARRS')for(const b of['WC','WB'])if(!GONE[b])r.push({b,d:true,w:2,g:[['TSL',false],[b,true]]})}return r}
function graph0(){""")
    # the proof of safety for a beer train in the middle of the Creston turn: it runs against its own direction only for the short hop, so what must be safe is the place where the hop ends, in its own direction
    sub("function safeSet(T,Ds){","""function safeSet(T,Ds){const c=T.findIndex(t=>t.ct);if(c<0)return safeSet0(T,Ds);const E=[...Ds];E[c]=!E[c];const S=safeSet(T.map((t,i)=>i===c?Object.assign(Object.create(t),{ct:0}):t),E),G=Ds[c]?LN:LC,A=Ds[c]?LC:LN;return{size:S.size,has:k=>{const P=k.split(',');if(P[c]!==A)return P[c]===G&&S.has(k);if(P.includes(G))return false;P[c]=G;return S.has(P.join())},[Symbol.iterator]:()=>safeSet0(T,Ds)[Symbol.iterator]()}}
function safeSet0(T,Ds){""")
    # ---- the way through the turnouts for the block logic of Phases 1 and 2 and for distances
    m=re.search(r"function nxt\((?:E,t,plain)\)\{",h); assert m,'function nxt(E,t,plain){'
    h=h.replace(m.group(0),"""// a siding that is not built is never chosen; the kitchen south siding is taken while the main beside it is in use
// cut: this train has no business in the wellness room and takes the way past it (from Phase 2)
function cut(t,plain){if(!(ONTB||ONCO)||phase<2||!t||!t.opt||t.opt.has('well'))return false;if(t.old)return false;if(t.L>60)return t.loop!=='w';const J=plain!==2&&t.job,Y=plain===1,ld=J?Y||J.st===0?J.lp:'':plain?'':idle(t);return!(ld==='WT'||J&&(Y||J.st===2)&&J.to==='b'||!J&&t.loop==='w'&&(plain||t.free||!beer(t)||tour))}
const cutWay=t=>{const e=t.path[t.path.length-1],x=e&&/^(N1|C[MR]|WTOP|NA)$/.test(e[0])&&!mix?nxt(e,t)[0]:'';return x==='TC'||x==='CO'};
function nxt(E,t,plain){if(!plain&&!mix&&t.lk&&t.lk[0]===E)return[t.lk[1],E[1]];let e=E[0],f=E[1];
 if(CCW||ONCO){if(e==='WYE')return[f&&ONTS?'WS':f?'WJ':'NB',f&&!ONTS?false:f];if(f){if(e==='NX')return['N2',f];if(e==='ARA'||e==='WS'||e==='TSL')return['ARRS',f];if(e==='TC'||e==='TB'||e==='CO')e='E1';if(e==='L3')return['N2',false]}else{if(e==='TC'||e==='L3')return['N1',f];if(e==='CO')e='N1';if(e==='NX')return['WE',f];if(e==='ARA')e='ARRS';else if(e==='ARRS'&&ONTS)return['ARA',f];if(e==='TB')return['N2',true];if(e==='WS')return['WYE',f];if(e==='TSL')return['WC',true]}}
 const n=nxt0(e==='S2'?['S1',f]:e===E[0]?E:[e,f],t,plain);let s=n[0];
 if(CCW||ONCO){if(ONTB&&(s==='N2'&&f&&e==='WE'||s==='WE'&&e==='N2'))s='NX';if(ONTS&&s==='ARRS'&&f)s='ARA';if((s==='L1'&&e==='N1'&&f||s==='E1'&&!f)&&ONTB&&cut(t,plain))s='TC';if((s==='N1'&&f||s==='E1'&&!f)&&ONCO&&cut(t,plain))s='CO'}
 return GONE[s]?[MAINOF[s],n[1]]:ON2&&s==='S1'&&t.by2&&!plain?['S2',n[1]]:[s,n[1]]}
function nxt0(E,t,plain){""",1)
    sub("if(!mix){const e=t.path[t.path.length-1][0]","if(!mix&&ON2&&!/^(NW|NL|E2|WLOW|ARRS)$/.test(t.path[t.path.length-1][0]))t.by2=busy(t,'S1');if(!mix){const e=t.path[t.path.length-1][0]")
    sub("if(p==='S1'&&t.dir!==false","if((p==='S1'||p==='S2')&&t.dir!==false",opt=own2 or "/^S[123]$/.test(p)" in h)
    # Phase 3: the planner chooses between C and the siding beside it, so C in use must not change the distances for orders to other places
    sub("(av('c')||t.byc)&&!plain","(av('c')&&!mix||t.byc)&&!plain")
    # ---- loading at A can be off
    sub("act={b:true,c:false,n:false,d:true,a2:false}","act={b:true,c:false,n:false,d:true,a2:false,a:true}")
    rsub(r"LPS=\(\)=>av\('a2'\)\?\['WT','CR'\]:\['WT'\],LX=w=>[^,]*?SA,","avA=()=>phase===1||act.a||!act.a2,LC=GONE.CR?'CM':'CR',LN=GONE.NL?'NW':'NL',LPS=()=>[...(avA()?['WT']:[]),...(av('a2')?[LC]:[])],LX=w=>w==='WT'?SA:w==='SM'?DX:len[w]/2,TWO=()=>LPS().length>1,CTON=()=>av('a2')&&av('n'),LPF=(t,to)=>t.ct||CTON()&&to==='n'?[LC]:LPS(),")
    sub("KP=()=>[av('a2'),","KP=()=>[avA(),av('a2'),"); sub("U={b:'WE',c:'WC',n:'NL',d:'SM'}","U={b:'WE',c:'WC',n:GONE.NL?'NW':'NL',d:'SM'}")
    sub("n:len.NL/2","n:len[U.n]/2",n=0)
    sub("Y&&J.lp==='CR'","Y&&J.lp!=='WT'"); sub("t.job.lp!=='CR'","t.job.lp==='WT'")
    sub("if(j.lp==='CR'&&!av('a2'))j.lp='WT'","if(j.lp&&!LPS().includes(j.lp))j.lp=LPS()[0]")
    sub("['a2','CR'],['b','WE'],['c','WC'],['n','NL']","['a2',LC],['b','WE'],['c','WC'],['n',U.n]"); sub("t.at===(s==='WT'||s==='CR'?0:2)","t.at===(s==='WT'||s===LC?0:2)")
    sub("v=k==='a'||av(k);","v=k==='a'?avA():av(k);"); sub("j.lp==='CR'&&(j.st||0)<2","j.lp===LC&&(j.st||0)<2"); sub("idle(t)==='CR'?TAG.a2","idle(t)!=='WT'?TAG.a2",n=0)
    # Phases 1 and 2: an idle beer train leaves its place when another train cannot get on, but not from the Creston siding, where it is in nobody's way
    sub("||jam(t))return''","||jam(t)&&!(t.path.length===1&&(t.path[0][0]===LC&&!GONE.CR||NLHOME()&&t.path[0][0]==='NL')))return''")
    # Phase 2 without the Creston siding: the beer train for Creston waits in the Nelson siding right beside it, not on the main
    sub("const L=t.cr?['WT']:LPS();","const L=t.cr?['WT']:LPS().map(w=>w===LC&&NLHOME()?'NL':w);"); sub("nl=()=>two&&to==='n'?'NL':'NW'","nl=()=>two&&to==='n'||ld==='NL'?'NL':'NW'")
    sub("const beer=t=>t.id[0]==='b',","const NLHOME=()=>!mix&&!!GONE.CR&&!GONE.NL&&av('n'),beer=t=>t.id[0]==='b',")
    # Phases 1 and 2: a beer train that stands by gives back the track ahead of it, so that the others can use the siding beside it (VAR.hold=1: as before)
    sub("if(t.pkd&&!t.job&&!(t.sp>0)||!g.every(c=>free(c,t))||yl&&","if((t.pkd&&!t.job||t.ctH)&&!(t.sp>0)||!g.every(c=>free(c,t))||yl&&")
    sub("q.job.st===0&&q.job.lp===w||q.st===w||","q.job.st===0&&q.job.lp===w||w===LC&&ctJob(q)||w==='NL'&&NLHOME()&&!!q.job&&q.job.to==='n'||q.st===w||")
    # an order goes to a beer train that can get there: without the south office siding a beer train that runs against both long trains never reaches D (exact: check/reach2.js). Nobody can: as before
    sub("const j=wait[0],B=trains.filter(t=>beer(t)&&t.on&&!t.job);let b=null;","const F=trains.filter(t=>beer(t)&&t.on&&!t.job);if(!F.length)return;const qi=wait.findIndex(j=>F.some(t=>reach(t,j.to)));if(qi<0&&trains.some(t=>beer(t)&&t.on&&t.job&&wait.some(j=>reach(t,j.to))))return;if(qi>0)wait.unshift(wait.splice(qi,1)[0]);const j=wait[0],B=qi<0?F:F.filter(t=>reach(t,j.to));let b=null;")
    sub("function give(){","const RM={};function reach(t,to){if(!mix||PAR.flip>0||CTON()&&to==='n')return true;const T=crew(),g=T.indexOf(t),D=T.map(x=>x.dir),S=g<0?null:safeSet(T,D),P0=T.map(x=>x.st),k0=P0.join();if(!S||!S.has(k0))return true;const L=LPF(t,to),key=KP()+T.map((x,i)=>x.id+D[i]).join()+g+to+L+'|'+k0;if(RM[key]!==undefined)return RM[key];const M=toGo(T,g,U[to]);if(!M.has(k0))return RM[key]=false;const seen=new Set([k0]),Q=[P0];for(let q=0;q<Q.length;q++){const P=Q[q];if(L.includes(P[g]))return RM[key]=true;for(let i=0;i<T.length;i++)for(const m of hops(T[i],P[i],D[i]))if(!m.w&&okMove(P,i,m)){const N=[...P];N[i]=m.to;const n=keyOf(N);if(!seen.has(n)&&M.has(n)){seen.add(n);Q.push(N)}}}return RM[key]=false}\nfunction give(){")
    # distances for choosing the train: with the Creston turn, Creston and Nelson are next to each other
    rsub(r"const trip=\(t,w,to\)=>\{.*?return d\};","""const trip=(t,w,to)=>{const c={job:{st:0,lp:w,to},opt:new Set,loop:'kitchen'},sh=(len[LC]+len[LN])/2+len.E2;let e=t.path[t.path.length-1],d=len[e[0]]-t.h;if(e[0]===w&&t.h<=(e[1]?LX(w):len[w]-LX(w))+t.L/2+.1)d=0;else if(w===LC&&CTON()&&e[0]===LN&&!(t.sp>0))d=sh;else for(let i=0;i<30;i++){e=nxt(e,c);if(e[0]===w)break;d+=len[e[0]]}if(w===LC&&to==='n')return d+sh;c.job.st=2;e=[w,e[1]];for(let i=0;i<30;i++){e=nxt(e,c);if(e[0]===U[to])break;d+=len[e[0]]}return d};""")
    sub("j.lp=t.cr?'WT':LPS().map(","j.lp=t.cr?'WT':LPF(t,j.to).map("); rsub(r"for\(const w of LPS\(\)\)\{const d=trip\(","for(const w of LPF(t,j.to)){const d=trip(")
    # ---- standing by. A loading place whose siding is not built lies on the main: in Phase 3 the train that waits for an order stands beside it, not on it
    sub("if(mix&&homeT)return t===homeT?L.find(w=>t.path.some(e=>e[0]===w))||L[0]:'';","if(mix){const w=homeOf(t);return w&&SBY(w)===w?w:''}",opt=True) or sub("return L.find(w=>t.path","if(mix){const w=homeOf(t);return w&&SBY(w)===w?w:''}return L.find(w=>t.path")
    sub("function control(){","""const SBY=w=>w==='WT'&&GONE.WQ?'N2':w===LC&&GONE.CR?(av('n')&&!GONE.NL?'NL':'N2'):w;const TWOH=()=>TWO()&&SBY(LC)!==SBY('WT');let home2=null;
const ctJob=t=>!!t&&t.on&&!!t.job&&CTON()&&t.job.to==='n'&&t.job.lp===LC&&SBY(LC)===LC;
const homeOf=t=>t===home2&&TWOH()?LC:t===homeT?LPS()[0]:'';
// the Creston turn. Loading at Creston, unloading at Nelson right beside it: no lap. A beer train that stands at either place may leave it the way it came; the short hop between the two is an ordinary movement for the planner and for the block logic
const wantCR=t=>{if(!CTON()||t.cr||t.free||t.turn||tour)return false;if(t.job)return t.job.st===0&&t.job.lp===LC;if(SBY(LC)!==LC)return false;if(trains.some(q=>q!==t&&q.on&&beer(q)&&(q.path.some(e=>e[0]===LC)||q.job&&q.job.st===0&&q.job.lp===LC||q.st===LC)))return false;if(!mix)return idle(t)===LC||!idle(t)&&!TWO();return TWOH()?!home2||home2===t||!!home2.job:!homeT||homeT===t||!!homeT.job};
const ctWay=t=>[LC,'E2',LN].flatMap(k=>chunks[k]).flatMap(c=>c.r).filter(r=>!/^(K1|K4|JC)$/.test(r)||own[r]===t.id),ctBlk=t=>ctWay(t).map(r=>own[r]).filter(o=>o&&o!==t.id);
// Phases 1 and 2: a beer train that is about to make the short hop sets the track for it aside, piece by piece, as soon as no other train still needs it. Otherwise the next train takes it 100 s before it gets there, and the beer goes the long way. Never takes back what another train holds
function ctRes(t){t.rw=null;const j=t.job,ok=!mix&&CTON()&&beer(t)&&j&&j.to==='n'&&j.lp===LC&&j.st<3&&!(j.st===2&&t.ct)&&!t.cr&&!t.crOn&&!t.turn&&(t.path.length===1&&t.path[0][0]===LC&&!(j.st===2&&t.sp>0)||t.ct&&j.st===0&&t.path.some(e=>e[0]===LC));if(!ok){t.cRs=null;t.rT=0;return}t.rT=t.rT||T0;if(T0-t.rT>3e5){t.cRs=null;return}
 const W=ctWay(t);for(const id of new Set(ctBlk(t))){const q=trains.find(q=>q.id===id);if(q&&ahead(q,600).some(c=>!c.body&&c.r.some(r=>W.includes(r))))return}t.rw=new Set(W);t.cRs=t.cRs||new Set;for(const r of W)if(!own[r]||own[r]===t.id){own[r]=t.id;t.cRs.add(r)}}
const ctPass=r=>{const x=trains.find(x=>x.on&&x.rw&&x.rw.has(r));if(x){own[r]=x.id;x.cRs.add(r)}};
function ctFlip(t){if(T0-(t.fT||-1e9)<2000)return false;if(!mix&&ctBlk(t).length)return false;t.fT=T0;const e=t.path[0],B=new Set(ahead(t,1e9).filter(c=>c.body).flatMap(c=>c.r));if(t.path.length>1||t.sp>0)return false;const more=Object.keys(own).filter(r=>own[r]===t.id&&!B.has(r));more.forEach(r=>delete own[r]);const o={path:t.path,h:t.h,q:t.q,rev:t.rev,dir:t.dir,st:t.st,est:t.est,lk:t.lk,sp:t.sp,ct:t.ct,esc:t.esc};
 endFor(t);t.dir=t.path[0][1];t.q=[];t.lk=null;t.sp=0;t.est=t.h;t.ct=t.ct?0:1;let ok=[...new Set(ahead(t,1e9).filter(c=>c.body).flatMap(c=>c.r))].every(r=>B.has(r));if(ok&&mix){t.st=e[0];force=1;ok=dispatch();force=0;if(!ok)ok=!!adopt(crew(),[],coreOf().adj);if(window.CTLOG&&!ok)CTLOG.push(crew().map(x=>x.id+(x.dir?'>':'<')+x.path.map(e=>e[0]).join('/')+'~'+x.q.map(e=>e[0]).join('/')).join(' | '))}if(!ok){Object.assign(t,o);more.forEach(r=>{if(!own[r])own[r]=t.id});return false}if(!mix){ctWay(t).forEach(r=>{if(!own[r])own[r]=t.id})}t.ctn=(t.ctn||0)+1;t.ctH=0;dirty=1;return true}
// another train is just passing between the two places: a short stop is better than the long way round
const ctHold=t=>{if(mix)return 0;const B=ctBlk(t).map(o=>trains.find(q=>q.id===o));if(!B.length||B.some(q=>q&&q.stall>25000)||t.hT&&T0-t.hT>2.4e5)return 0;t.hT=t.hT||T0;return 1};
function creston(t){t.ctH=0;if(!mix)ctRes(t);else t.rw=t.cRs=null;if(!beer(t)||!CTON()||t.sp>0||t.crOn||t.cr||t.turn||!t.path.length)return;const e=t.path[t.path.length-1],s=e[0],j=t.job;if(s!==LC&&s!==LN)return;
 if(s===LC){const n=j&&j.to==='n'&&j.lp===LC;if(n?!e[1]:t.ct){if(!mix&&n&&j.st<2&&t.h<=halt(t,e)+.05&&!(GONE.NL&&!ctBlk(t).length)){t.ctH=1;return}if(!ctFlip(t))t.ctH=!mix&&t.ct?1:ctHold(t)}else t.hT=0;return}
 if(j&&j.st>1||t.wait>0)return;const free0=chunks[LC].every(c=>c.r.every(r=>!own[r]||own[r]===t.id)),w=wantCR(t)&&(free0||t.ct);if(w&&e[1]){if(!ctFlip(t)){if(!mix&&t.ct)t.ctH=1;else if(!GONE.NL)t.ctH=ctHold(t)}else if(mix&&!j){if(TWOH()){home2=t;if(homeT===t)homeT=null}else homeT=t}}else if(t.ct&&(!w||!free0&&t.stall>20000)&&!ctFlip(t)&&!mix&&!w)t.ctH=1}
function control(){""")
    sub("function step(t,dt){","function step(t,dt){creston(t);"); sub("const yl=yields(t);","const yl=yields(t)||t.ctH;")
    sub("made++;last1=T0-t.job.t0;t.job=null;if(wait.length)give()}","made++;last1=T0-t.job.t0;t.job=null;if(wait.length)give();t.hT=0;t.fT=-1e9;creston(t)}"); sub("if(t.job&&t.job.st===1)t.job.st=2;","if(t.job&&t.job.st===1){t.job.st=2;t.hT=0;t.fT=-1e9;creston(t)}")
    sub("for(const r in own)if(own[r]===t.id&&!keep.has(r))delete own[r];","for(const r in own)if(own[r]===t.id&&!keep.has(r)&&!(t.cRs&&t.cRs.has(r))){delete own[r];ctPass(r)}")
    sub(" D=Math.max(0,D);const w="," D=t.ctH?0:Math.max(0,D);const w=")   # hold = stand still, not creep
    sub("jam=t=>!mix&&trains.some(q=>q!==t&&q.on&&q.stall>60000&&(","jam=t=>!mix&&trains.some(q=>q!==t&&q.on&&q.stall>60000&&!q.ctH&&(")   # a planned short hold is not a jam
    sub("if(q===t||!q.on||q.crOn||!(q.stall>(q.job?8000:180000))","if(q===t||!q.on||q.crOn||q.ctH||!(q.stall>(q.job?8000:180000))"); sub("if(!b.on||!b.job||b.job.st>2||b.stall>15000","if(!b.on||!b.job||b.rT||b.job.st>2||b.stall>15000")   # nobody gives way to a train that only waits for the short hop: it does not come their way
    sub("function put(t){","function put(t){t.cRs=t.rw=null;t.rT=0;t.ct=0;t.ctH=0;t.fT=-1e9;")
    h=re.sub(r"function resting\(t\)\{if\(t\.path\.some\(e=>e\[0\]==='WE'(?:\|\|e\[0\]==='CO')?\)\)",lambda m:"function resting(t){if(t.path.some(e=>/^(WE|TC|CO|WS)$/.test(e[0])))",h)   # a long train rests after each lap, also after one past the wellness room
    # relay of the final page (PAR.slot): one long train runs, the other rests in a north siding. Where the north siding is not built it rests in the kitchen south siding, else in the south office siding; where none of them is there, only one of the two can rest
    h=re.sub(r"if\(t\.path\.some\(e=>e\[0\]==='WE'(?:\|\|e\[0\]==='CO')?\)\)t\.thru=1;",lambda m:"if(t.path.some(e=>/^(WE|TC|CO|WS)$/.test(e[0])))t.thru=1;",h)
    sub("cs=()=>ld==='CR'?","cs=()=>ld==='CR'||t.ct&&!mix?",opt=True); sub("nl=()=>two&&to==='n'||ld==='NL'?","nl=()=>two&&to==='n'||ld==='NL'||t.ct&&!mix?",opt=True)
    sub("inRelay=t=>t.on&&","inRelay=t=>!GONE.NS&&!GONE.SS&&t.on&&",opt=True)
    sub("function berthOf(t){","function berthOf(t){if(CCW&&t.turn)return'';",opt=True)   # a train that is to turn does not go and rest first
    if sub("REST=/^(NM|NS)$/;","RS2=!GONE.NS?'NS':ON2?'S2':!GONE.SS?'SS':'',REST=new RegExp('^(NM'+(RS2&&'|'+RS2)+')$');",opt=True):
        sub("return me||(ot?ot==='NM'?'NS':'NM':t.id==='pa'?'NM':'NS')","return me||(ot?ot==='NM'?RS2:'NM':t.id==='pa'?'NM':RS2)",opt=True)
    # ---- the planner's goals
    rsub(r"homeT=B\.filter\((?=\w+\)\.sort)","homeT=B.filter(t=>t!==home2).filter("); sub("trip(a,'WT','b')-trip(b,'WT','b')","trip(a,LPS()[0],'b')-trip(b,LPS()[0],'b')",n=0); sub("(a,'WT','d')-trip(b,'WT','d')","(a,LPS()[0],'d')-trip(b,LPS()[0],'d')",opt=True)
    sub("if(!homeT||!can(homeT))homeT=","if(!homeT||!can(homeT)&&!(!TWOH()&&ctJob(homeT)))homeT=",opt=True) or sub("if(!homeT||!Can(homeT))homeT=","if(!homeT||!Can(homeT)&&!(!TWOH()&&ctJob(homeT)))homeT=")
    sub("let home=homeT;","const notP=t=>typeof portT==='undefined'||t!==portT;if(!TWOH())home2=null;else if(!home2||!can(home2)&&!ctJob(home2)||home2===homeT||!notP(home2))home2=B.filter(t=>can(t)&&t!==homeT&&notP(t))[0]||null;const hp=(t,to)=>{const w=to==='n'&&CTON()||!TWO()&&!avA()?LC:LPS()[0];return[w,LX(w)]};let home=homeT;")
    sub("goal(t,'WT',SA,DWELL/1000,.6)","goal(t,...hp(t,w.to),DWELL/1000,.6)"); sub("goal(t,'WT',SA,0,.1)","goal(t,...(w=>[SBY(w),SBY(w)===w?LX(w):len[SBY(w)]-20])(hp(t)[0]),0,.1)")
    m=re.search(r"const w=idle\(t\);((?:(?!G\.set\().)*?)G\.set\(t,w&&(!rm&&)?\(t===home((?:\|\|t===\w+)*)\|\|!PAR\.laps\)\?\[goal\(t,w,LX\(w\),([^\[\]]*?),\.25\)\]:\[\]\)",h,re.S); assert m,'goal of the train that stands by'
    pre,rm,oth,dw=m.group(1),m.group(2) or '',m.group(3),m.group(4)
    h=h.replace(m.group(0),"const w=idle(t),b=homeOf(t);"+pre+"G.set(t,b&&"+rm+"SBY(b)!==b?[{s:SBY(b),at:{true:len[SBY(b)]-ends[SBY(b)][3]-10,false:len[SBY(b)]-ends[SBY(b)][1]-10},dw:0,w:.25}]:w&&"+rm+"(t===home||t===home2"+oth+"||!PAR.laps)?[goal(t,w,LX(w),"+dw+",.25)]:[])")
    # the way to Nelson is planned only when the train stands the right way round for it
    sub("if(j.st<3)g.push(goal(t,U[j.to],","if(j.st<3&&!(j.st===0&&j.lp===LC&&j.to==='n'&&t.dir===false))g.push(goal(t,U[j.to],")
    sub("G.set(t,g)}","if(j.st===0&&g.length===1)g[0].w=1+Math.min(5,(T0-j.t0)/3e5);G.set(t,g)}")
    sub("lap:t!==home&&","lap:t!==home&&t!==home2&&",opt=True) or sub("lap:(t!==home&&","lap:(t!==home&&t!==home2&&")
    sub("w:{N1:90,NW:90,NL:90,CM:90,CR:90,S1:90,","w:{N1:90,NW:90,NL:90,CM:90,CR:90,S1:90,S2:90,CO:90,"); sub("w:['N1','CM','CR','NW','NL','S1',","w:['N1','CM','CR','NW','NL','S1','S2','CO',")
    m=re.search(r"if\(t\.L>30&&!t\.opt\.has\('south'\)\)\{av\.SM=[^;]+;av\.SS=0[^{}]*\}",h); assert m,'avoid list of the long trains'
    sub(m.group(0),m.group(0)+"if(ON2&&!av.S2)av.S2=9;if(t.L>60&&auto&&(CCW||ONCO)&&!t.opt.has('well')){av.WT=1500;av.WQ=1500}for(const g in GONE)if(/^[SN]S$/.test(g))av[MAINOF[g]]=0;")
    sub("S1:'on the Nelson Line by the kitchen',","S1:'on the Nelson Line by the kitchen',S2:'in the kitchen south siding',")
    h,c=re.subn(r"\['NM','NS','SM','SS','S1'((?:,'\w+')*)\]:SD",r"['NM','NS','SM','SS','S1',...(HAS2?['S2']:[]),...(HASCO?['CO']:[])\1]:SD",h); assert c==1,'list of places for a new long train'

    # ---- what the tests need
    sub("window.kittTest={","window.kittTest={turns,cut,COMP,CCW,LTURN,reach,ctBlk,P,el,ends,VAR,GONE,HAS2,sigs:sig,LK:()=>LK,LC,LN,LPS,CTON,TWO,trip,idleOf:t=>idle(t),homes:()=>[homeT&&homeT.id,home2&&home2.id],busyT:t=>!!(t.crOn),setSeed:s=>{Math.random=(a=>()=>{a=a*16807%2147483647;return a/2147483647})(s*7919%2147483646+1)},calm:()=>{CORE={};planT=zoneT=fixT=-1e9;fixMsg='';dirty=1;lostT=force=0;wait=[];homeT=home2=null;if(typeof portT!=='undefined')portT=null;if(typeof tok!=='undefined'){tok='';if(typeof goT!=='undefined')goT=0}trains.forEach(t=>{t.job=null;t.at=-1;t.wait=0;t.cr=false;t.free=false;t.ct=0;t.old=0;t.d0=0;t.can=t.ld=t.rest=t.thru=t.roam=0;t.rm=false;t.fT=-1e9;t.lk=null;t.cRs=t.rw=null;t.rT=0;t.esc=0;t.by2=0;t.run=0;t.say=null;t.vc=1;t.dev=0;t.jT=t.hT=undefined;t.ctH=0;t.go2='';t.eta=0;t.off=null;t.byp=t.byc=false;t.holdBy='';t.vf=undefined});mark()},safeNow:()=>{const T=crew();return safeSet(T,T.map(x=>x.dir)).has(T.map(x=>x.st).join())},wins:()=>T0,")
    return h

def variant(h,var):
    q=patched(h); i=q.index('<script>'); u=var.get('unload')
    js='window.KITT_VAR=%s;'%json.dumps(var)
    q=q[:i]+'<script>'+js+'</script>\n'+q[i:]
    act={'a':var.get('load','A')!='Creston','a2':var.get('load','A')!='A',**({k:k in u for k in 'bcdn'} if u else {})}
    boot="<script>addEventListener('load',()=>{const K=kittTest,A=%s,p=%s;if(p>1)K.setPhase(p);Object.assign(K.act,A);K.graph();K.show()})</script>"%(json.dumps(act),int(var.get('phase',3)))
    return q.replace('</body>',boot+'</body>')

if __name__=='__main__':
    a=sys.argv[1:]
    if len(a)<2: print(__doc__); sys.exit()
    o={a[i][2:]:a[i+1] for i in range(2,len(a),2)}; L=lambda k:[x for x in o.get(k,'').split(',') if x]
    bad=[x for x in L('gone') if x not in SIDINGS]+[x for x in L('add') if x not in ADD]; assert not bad,bad
    v={'gone':L('gone'),'add':L('add'),'lt':int(o.get('lt',0)),'load':o.get('load','A'),'unload':L('unload'),'phase':o.get('phase','3')}
    s=io.open(a[0],encoding='utf-8',newline='').read(); io.open(a[1],'w',encoding='utf-8',newline='').write(variant(s,v)); print('ok',a[1],v)
