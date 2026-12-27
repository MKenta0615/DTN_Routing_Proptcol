"""計測用: src のコピー (引数のフォルダの src/) に、転送判断の内訳を数える処理を加える。元の src は変更しない。
先に Diag.java を <フォルダ>/src/routing/ に置く。結果は -Ddiag.out=<ファイル> に出る。"""
import re,sys
b=sys.argv[1]+"/src/routing/"
def sub(f,pairs):
    t=open(b+f).read()
    for o,n,k in pairs:
        assert t.count(o)==k,(f,o,t.count(o)); t=t.replace(o,n)
    open(b+f,"w").write(t)
H='''
	private Tuple<Message, Connection> diagTry(List<Tuple<Message, Connection>> ms) {
		Tuple<Message, Connection> t = tryMessagesForConnected(ms);
		if (t != null) {
			DTNHost o = t.getValue().getOtherNode(getHost());
			%s r = (%s) o.getRouter();
			Diag.start(t.getKey(), getHost(), o, getPredFor(t.getKey().getTo()), r.getPredFor(t.getKey().getTo()), r.getFreeBufferSize()/(double)r.getBufferSize());
		}
		return t;
	}
'''
for f in ["E_ProphetRouter","ProphetV2Router","ProphetRouterFuzzy"]:
    t=open(b+f+".java").read()
    n=t.count("return tryMessagesForConnected(messages)"); assert n>=1,(f,n)
    t=t.replace("return tryMessagesForConnected(messages)","return diagTry(messages)")
    j=re.search(r"public class "+f+r" extends ActiveRouter\s*\{",t).end()
    t=t[:j]+H%(f,f)+t[j:]
    open(b+f+".java","w").write(t)
sub("E_ProphetRouter.java",[("this.deleteMessage(m.getId(), false);","Diag.removed(m); this.deleteMessage(m.getId(), false);",1)])
# 配送の記録 (3手法共通): ActiveRouter ではなく MessageRouter.messageTransferred で
t=open(b+"MessageRouter.java").read()
i=t.index("public Message messageTransferred("); i=t.index("{",i)+1
t=t[:i]+"\n\t\t{ Message d = this.incomingMessages.get(id + \"_\" + from.toString()); if (d!=null && d.getTo()==this.host) Diag.delivered.add(id); }\n"+t[i:]
open(b+"MessageRouter.java","w").write(t)
