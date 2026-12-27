"""作成から30分以内に、送信元と宛先が直接会う割合 (E-Prophet の実行の接触記録)。"""
import sys,glob,re,statistics as st
d=sys.argv[1]  # 例: experiments/results/aligned_full/sanga/E_ProphetRouter
LIMIT=float(sys.argv[2]) if len(sys.argv)>2 else 1800  # 秒
import collections
def g(s): return glob.glob(f"{d}/seed{k}/*{s}.txt")
out=[]
for k in (1,2,3):
    c=g("CreatedMessagesReport"); n=g("ConnectivityONEReport")
    if not c or not n: continue
    num=lambda h:int(re.sub(r"\D","",h))
    want=collections.defaultdict(list); N=0
    for l in open(c[0]):
        if l.startswith("#"): continue
        p=l.split(); a,b=num(p[3]),num(p[4]); want[(min(a,b),max(a,b))].append(float(p[0])); N+=1
    iv=collections.defaultdict(list)
    for l in open(n[0]):
        p=l.split()
        if len(p)<5: continue
        a,b=int(p[2]),int(p[3]); q=(a,b) if a<b else (b,a)
        if q in want: iv[q].append((float(p[0]),p[4]))
    hit=0; reps=[]
    for q,ts in want.items():
        for t0 in ts:
            up=None;ok=False
            for t,e in iv[q]:
                if e=="up":
                    if t0<=t<=t0+LIMIT: ok=True;break
                    up=t
                else:
                    if up is not None and up<=t0<=t: ok=True;break
                    up=None
            hit+=ok
    out.append(100*hit/N)
print(d.split("results/")[1], [round(x,1) for x in out], round(st.mean(out),1) if out else None)
