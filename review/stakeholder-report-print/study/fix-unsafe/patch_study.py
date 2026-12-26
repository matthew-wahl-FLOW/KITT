"""patch_study.py variants_in.py variants_out.py: repairs the layout switches of the studies (optimization/variants.py). The map page does not have this code.
1. Creston turn, Phases 1 and 2: a train that faces against all others stays in the siding until it can turn back,
   it goes only to the other siding of the pair, and one that stands past the loading stop is not held there for ever.
2. A layout without the north siding NS or the south siding SS: the long trains do not take turns resting, because the place to rest is not there.
3. A train that was taken off the track gets no track handed on by a passing train (this ended runs with a program error)."""
import io, sys
R = [
 ("return}if(!ctFlip(t))t.ctH=ctHold(t)}else t.hT=0;return}", "return}if(!ctFlip(t))t.ctH=!mix&&t.ct?1:ctHold(t)}else t.hT=0;return}"),
 ("if(!ctFlip(t)){if(!GONE.NL)t.ctH=ctHold(t)}else if(mix&&!j)", "if(!ctFlip(t)){if(!mix&&t.ct)t.ctH=1;else if(!GONE.NL)t.ctH=ctHold(t)}else if(mix&&!j)"),
 ("else if(t.ct&&(!w||!free0&&t.stall>20000))ctFlip(t)}", "else if(t.ct&&(!w||!free0&&t.stall>20000)&&!ctFlip(t)&&!mix&&!w)t.ctH=1}"),
 ("if(!mix&&n&&j.st<2&&!(GONE.NL&&!ctBlk(t).length)){t.ctH=1;return}", "if(!mix&&n&&j.st<2&&t.h<=halt(t,e)+.05&&!(GONE.NL&&!ctBlk(t).length)){t.ctH=1;return}"),
 ("const x=trains.find(x=>x.rw&&x.rw.has(r));", "const x=trains.find(x=>x.on&&x.rw&&x.rw.has(r));"),
 ("    sub(\"function berthOf(t){\",", "    sub(\"cs=()=>ld==='CR'?\",\"cs=()=>ld==='CR'||t.ct&&!mix?\",opt=True); sub(\"nl=()=>two&&to==='n'||ld==='NL'?\",\"nl=()=>two&&to==='n'||ld==='NL'||t.ct&&!mix?\",opt=True)\n    sub(\"inRelay=t=>t.on&&\",\"inRelay=t=>!GONE.NS&&!GONE.SS&&t.on&&\",opt=True)\n    sub(\"function berthOf(t){\","),
]

def main(a, b):
    t = io.open(a, encoding='utf-8', newline='').read(); nl = '\r\n' if '\r\n' in t else '\n'
    for x, y in R:
        if t.count(x) != 1: sys.exit('text found %d times in place of once: %s' % (t.count(x), x[:90]))
        t = t.replace(x, y.replace('\n', nl))
    io.open(b, 'w', encoding='utf-8', newline='').write(t); print('%d replacements' % len(R))

if __name__ == '__main__': main(*sys.argv[1:3])
