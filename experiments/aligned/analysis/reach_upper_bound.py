"""接触だけで決まる到達の上限: バッファ・電池・通信時間の制約がない場合に、期限30分以内に宛先へ届く割合。"""
import glob,sys,statistics as st,collections
import os
R=os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","..","")
def ev(sc,s):
    out=[]
    for l in open(f"{R}aligned/inputs_full/events_{sc}_seed{s}.txt"):
        p=l.split()
        if len(p)>=5 and p[1]=="C": out.append((float(p[0]),p[2],int(p[3]),int(p[4])))
    return out
def created(sc,s):
    f=glob.glob(f"{R}results/aligned_full/{sc}/E_ProphetRouter/seed{s}/*CreatedMessagesReport.txt")[0]
    return {l.split()[1] for l in open(f) if not l.startswith("#")}
def delivered(sc,s,r):
    f=glob.glob(f"{R}results/aligned_full/{sc}/{r}/seed{s}/*DeliveredMessagesReport.txt")[0]
    return {l.split()[1]:float(l.split()[4]) for l in open(f) if not l.startswith("#")}
def run(sc,s,end):
    f=glob.glob(f"{R}results/aligned_full/{sc}/E_ProphetRouter/seed{s}/*ConnectivityONEReport.txt")[0]
    con=[]
    for l in open(f):
        p=l.split()
        if len(p)>=5 and p[1]=="CONN":
            t=float(p[0])
            if t>end+1800: break
            con.append((t,int(p[2]),int(p[3]),p[4]=="up"))
    cr=created(sc,s); msgs=[m for m in ev(sc,s) if m[1] in cr and m[0]<=end]
    adj=collections.defaultdict(set); live={}; res={}; dirc={}
    inf={}  # id->set
    ci=mi=0
    # 接触中の伝播は即時
    def spread(mid,start,t):
        S=inf[mid]; q=list(start)
        while q:
            u=q.pop()
            for w in adj[u]:
                if w not in S: S.add(w); q.append(w)
    evs=sorted([(c[0],0,c) for c in con]+[(m[0],1,m) for m in msgs],key=lambda x:(x[0],x[1]))
    for t,k,x in evs:
        if k==0:
            _,a,b,up=x
            if up:
                adj[a].add(b); adj[b].add(a)
                for mid in list(live):
                    t0,src,dst=live[mid]
                    if t-t0>1800: del live[mid]; del inf[mid]; continue
                    if (a==src and b==dst) or (b==src and a==dst): dirc.setdefault(mid,t-t0)
                    S=inf[mid]
                    if (a in S)!=(b in S):
                        n=b if a in S else a; S.add(n); spread(mid,[n],t)
                        if dst in S and mid not in res: res[mid]=t-t0
            else: adj[a].discard(b); adj[b].discard(a)
        else:
            t0,mid,src,dst=x; live[mid]=(t0,src,dst); inf[mid]={src}; spread(mid,[src],t0)
            if dst in inf[mid]: res[mid]=0
            if dst in adj[src]: dirc[mid]=0
    N=len(msgs); ids={m[1] for m in msgs}
    o=dict(N=N,upper=100*len(res)/N,upper5=100*sum(v<=300 for v in res.values())/N,med=st.median(res.values()),direct=100*len(dirc)/N)
    for r,k in [("E_ProphetRouter","E"),("ProphetV2Router","V2"),("ProphetRouterFuzzy","F")]:
        d={i:v for i,v in delivered(sc,s,r).items() if i in ids}
        o[k]=100*len(d)/N; o[k+"5"]=100*sum(v<=300 for v in d.values())/N
        o[k+"_med"]=st.median(d.values()); 
    return o
if __name__=="__main__":
    for sc,end in [("sanga",1e9),("evac",1e9),("festival",16200)]:
        rs=[run(sc,s,end) for s in (1,2,3)]
        print(sc," ".join(f"{k}={st.mean(r[k] for r in rs):.1f}" for k in rs[0]),flush=True)
