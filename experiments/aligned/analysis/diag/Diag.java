package routing;
import java.util.*;
import java.io.*;
/** 計測専用。転送の開始ごとに、判断の内訳を数える。 */
public class Diag {
  static TreeMap<String,Long> c = new TreeMap<>();
  static Set<String> had = new HashSet<>();
  static Set<String> delivered = new HashSet<>();
  static void inc(String k){ c.merge(k,1L,Long::sum); }
  static { Runtime.getRuntime().addShutdownHook(new Thread(() -> {
    try (PrintWriter w = new PrintWriter(System.getProperty("diag.out"))) { for (Map.Entry<String,Long> e: c.entrySet()) w.println(e.getKey()+" "+e.getValue()); } catch(Exception e){ e.printStackTrace(); } })); }
  static void start(core.Message m, core.DTNHost from, core.DTNHost to, double own, double oth, double freeRatio){
    inc("start");
    if (own==0 && oth==0) inc("pred_bothzero"); 
    if (oth>own) inc("pred_higher"); else if (oth==own) inc("pred_equal"); else inc("pred_lower");
    if (freeRatio<0.2) inc("recv_buffer_lt20");
    had.add(m.getId()+"@"+m.getFrom());
    if (!had.add(m.getId()+"@"+to)) inc("rereceive");
    if (delivered.contains(m.getId())) inc("after_delivered");
  }
  static void removed(core.Message m){ inc(delivered.contains(m.getId())?"removed_already_delivered":"removed_not_delivered"); }
}
