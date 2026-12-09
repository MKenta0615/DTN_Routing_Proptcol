/*
 * Fuzzy-PRoPHET (Fathima & Wahidabanu 型): PRoPHET の到達予測確率 P(a,b) を
 * Mamdani FIS の入力の1つとして、残りエネルギー・空きバッファと同時に評価する。
 * 転送判定は「相手の中継適合度 > 自分の中継適合度」(PRoPHET の GRTR 比較を
 * 適合度に置き換えたもの)。ルールベースは fuzzyEnergy.fcl を参照。
 *
 * FIS.evaluate() は 1 回が重く、全ノード×全メッセージ×0.1秒刻みで呼ぶと
 * シミュレーションが事実上終わらない。そのため FCL の出力を起動時に
 * 3次元格子(エネルギー×バッファ×P)へ事前計算し、実行中は3線形補間で引く。
 */
package routing;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import net.sourceforge.jFuzzyLogic.FIS;

import core.Connection;
import core.DTNHost;
import core.Message;
import core.Settings;
import core.SimClock;
import util.Tuple;
import routing.util.RoutingInfo;
import routing.util.EnergyModel;


public class ProphetRouterFuzzy extends ActiveRouter {

    public static final double P_INIT = 0.75;
    public static final double DEFAULT_BETA = 0.25;
    public static final double GAMMA = 0.98;
    public static final String PROPHET_NS = "ProphetRouterFuzzy";
    public static final String SECONDS_IN_UNIT_S = "secondsInTimeUnit";
    public static final String BETA_S = "beta";

    /** EnergyModel の initialEnergy が読めないときの正規化基準 */
    private static final double DEFAULT_ENERGY_MAX = 5000.0;
    private static final String FCL_FILENAME = "fuzzyEnergy.fcl";

    /** 事前計算格子の1軸あたりの点数(刻み 1/(GRID-1) = 0.05) */
    private static final int GRID = 21;
    /** 適合度の同値判定の許容誤差(補間の丸め誤差で転送が揺れないように) */
    private static final double FITNESS_EPS = 1e-6;
    private static double[] fitnessTable;

    private int secondsInTimeUnit;
    private double beta;
    private double energyMax;
    private Map<DTNHost, Double> preds;
    private double lastAgeUpdate;
    private double[] resourcesCache;
    private double resourcesCacheTime;

    public ProphetRouterFuzzy(Settings s) {
        super(s);
        Settings prophetSettings = new Settings(PROPHET_NS);
        this.secondsInTimeUnit = prophetSettings.getInt(SECONDS_IN_UNIT_S);
        if (prophetSettings.contains(BETA_S)) {
            this.beta = prophetSettings.getDouble(BETA_S);
        } else {
            this.beta = DEFAULT_BETA;
        }

        this.energyMax = DEFAULT_ENERGY_MAX;
        if (s.contains(EnergyModel.INIT_ENERGY_S)) {
            double max = 0;
            for (double v : s.getCsvDoubles(EnergyModel.INIT_ENERGY_S)) {
                max = Math.max(max, v);
            }
            if (max > 0) {
                this.energyMax = max;
            }
        }

        initPreds();
        getFitnessTable();
    }

    protected ProphetRouterFuzzy(ProphetRouterFuzzy r) {
        super(r);
        this.secondsInTimeUnit = r.secondsInTimeUnit;
        this.beta = r.beta;
        this.energyMax = r.energyMax;
        initPreds();
    }

    private void initPreds() {
        this.preds = new HashMap<DTNHost, Double>();
    }

    /** FCL を全格子点で評価した表を一度だけ作る。 */
    private static synchronized double[] getFitnessTable() {
        if (fitnessTable != null) {
            return fitnessTable;
        }

        FIS fis = FIS.load(FCL_FILENAME, true);
        if (fis == null) {
            throw new RuntimeException("Can't load FCL file: " + FCL_FILENAME);
        }

        double[] table = new double[GRID * GRID * GRID];
        double step = 1.0 / (GRID - 1);
        for (int e = 0; e < GRID; e++) {
            for (int b = 0; b < GRID; b++) {
                for (int p = 0; p < GRID; p++) {
                    fis.setVariable("current_Energy", e * step);
                    fis.setVariable("free_Buffer", b * step);
                    fis.setVariable("pred_val", p * step);
                    fis.evaluate();
                    table[(e * GRID + b) * GRID + p] = fis.getVariable("ToU").getValue();
                }
            }
        }
        fitnessTable = table;
        return table;
    }

    /** 3入力(各 0..1)に対する FIS 出力を、事前計算表の3線形補間で返す。 */
    static double lookupFitness(double energy, double buffer, double pred) {
        double[] t = getFitnessTable();
        double x = energy * (GRID - 1);
        double y = buffer * (GRID - 1);
        double z = pred * (GRID - 1);
        int x0 = Math.min((int) x, GRID - 2);
        int y0 = Math.min((int) y, GRID - 2);
        int z0 = Math.min((int) z, GRID - 2);
        double fx = x - x0;
        double fy = y - y0;
        double fz = z - z0;

        double result = 0;
        for (int dx = 0; dx <= 1; dx++) {
            double wx = dx == 0 ? 1 - fx : fx;
            for (int dy = 0; dy <= 1; dy++) {
                double wy = dy == 0 ? 1 - fy : fy;
                for (int dz = 0; dz <= 1; dz++) {
                    double wz = dz == 0 ? 1 - fz : fz;
                    result += wx * wy * wz
                            * t[((x0 + dx) * GRID + (y0 + dy)) * GRID + (z0 + dz)];
                }
            }
        }
        return result;
    }

    @Override
    public void changedConnection(Connection con) {
        super.changedConnection(con);
        if (con.isUp()) {
            DTNHost otherHost = con.getOtherNode(getHost());
            updateDeliveryPredFor(otherHost);
            updateTransitivePreds(otherHost);
        }
    }

    private void updateDeliveryPredFor(DTNHost host) {
        double oldValue = getPredFor(host);
        double newValue = oldValue + (1 - oldValue) * P_INIT;
        preds.put(host, newValue);
    }

    public double getPredFor(DTNHost host) {
        ageDeliveryPreds();
        if (preds.containsKey(host)) {
            return preds.get(host);
        }
        return 0;
    }

    private void updateTransitivePreds(DTNHost host) {
        MessageRouter otherRouter = host.getRouter();
        if (!(otherRouter instanceof ProphetRouterFuzzy)) {
            return;
        }

        double pForHost = getPredFor(host);
        Map<DTNHost, Double> othersPreds = ((ProphetRouterFuzzy) otherRouter).getDeliveryPreds();

        for (Map.Entry<DTNHost, Double> e : othersPreds.entrySet()) {
            if (e.getKey() == getHost()) {
                continue;
            }
            double pOld = getPredFor(e.getKey());
            double pNew = pOld + (1 - pOld) * pForHost * e.getValue() * beta;
            preds.put(e.getKey(), pNew);
        }
    }

    private void ageDeliveryPreds() {
        double timeDiff = (SimClock.getTime() - this.lastAgeUpdate) / secondsInTimeUnit;
        if (timeDiff <= 0) {
            return;
        }

        double mult = Math.pow(GAMMA, timeDiff);
        for (Map.Entry<DTNHost, Double> e : preds.entrySet()) {
            e.setValue(e.getValue() * mult);
        }
        this.lastAgeUpdate = SimClock.getTime();
    }

    private Map<DTNHost, Double> getDeliveryPreds() {
        ageDeliveryPreds();
        return this.preds;
    }

    /**
     * このルータが表すホストの、宛先 dest への中継適合度。
     * EnergyModel が無い場合はエネルギー満タン(1.0)として扱う。
     */
    private double getRelayFitness(DTNHost dest, double[] resources) {
        return lookupFitness(resources[0], resources[1], clamp01(getPredFor(dest)));
    }

    /**
     * {正規化エネルギー, 空きバッファ率}。getFreeBufferSize() はバッファ内の
     * 全メッセージを走査するため、メッセージごとではなく呼び出し側で1回だけ求める。
     */
    private double[] getResources() {
        double now = SimClock.getTime();
        if (resourcesCache != null && now == resourcesCacheTime) {
            return resourcesCache;
        }

        double energy = 1.0;
        if (getHost().getComBus().containsProperty(EnergyModel.ENERGY_VALUE_ID)) {
            double current = (Double) getHost().getComBus().getProperty(EnergyModel.ENERGY_VALUE_ID);
            energy = clamp01(current / energyMax);
        }

        double bufferRatio = 1.0;
        double maxBuffer = getBufferSize();
        if (maxBuffer > 0) {
            bufferRatio = clamp01(getFreeBufferSize() / maxBuffer);
        }

        resourcesCache = new double[] {energy, bufferRatio};
        resourcesCacheTime = now;
        return resourcesCache;
    }

    /** 転送するかどうかの判定。派生クラスで置き換えられる。 */
    protected boolean shouldForward(double myFitness, double otherFitness) {
        return otherFitness > myFitness + FITNESS_EPS;
    }

    protected static double clamp01(double v) {
        if (v > 1.0) {
            return 1.0;
        }
        if (v < 0.0) {
            return 0.0;
        }
        return v;
    }

    @Override
    public void update() {
        super.update();
        if (!canStartTransfer() || isTransferring()) {
            return;
        }
        if (exchangeDeliverableMessages() != null) {
            return;
        }
        tryOtherMessages();
    }

    private Tuple<Message, Connection> tryOtherMessages() {
        Collection<Message> msgCollection = getMessageCollection();
        if (msgCollection.isEmpty()) {
            return null;
        }

        List<MessageCandidate> candidates = new ArrayList<MessageCandidate>();
        double[] myResources = getResources();

        for (Connection con : getConnections()) {
            DTNHost other = con.getOtherNode(getHost());
            MessageRouter otherRouter = other.getRouter();
            if (!(otherRouter instanceof ProphetRouterFuzzy)) {
                continue;
            }

            ProphetRouterFuzzy othRouter = (ProphetRouterFuzzy) otherRouter;
            if (othRouter.isTransferring()) {
                continue;
            }

            double[] othResources = othRouter.getResources();

            for (Message m : msgCollection) {
                if (othRouter.hasMessage(m.getId())) {
                    continue;
                }

                DTNHost dest = m.getTo();
                double myFitness = getRelayFitness(dest, myResources);
                double otherFitness = othRouter.getRelayFitness(dest, othResources);

                if (shouldForward(myFitness, otherFitness)) {
                    candidates.add(new MessageCandidate(m, con, otherFitness));
                }
            }
        }

        if (candidates.isEmpty()) {
            return null;
        }

        Collections.sort(candidates, new MessageCandidateComparator());

        List<Tuple<Message, Connection>> messages = new ArrayList<Tuple<Message, Connection>>(candidates.size());
        for (MessageCandidate candidate : candidates) {
            messages.add(new Tuple<Message, Connection>(candidate.message, candidate.connection));
        }

        return tryMessagesForConnected(messages);
    }

    private static class MessageCandidate {
        private final Message message;
        private final Connection connection;
        private final double score;

        private MessageCandidate(Message message, Connection connection, double score) {
            this.message = message;
            this.connection = connection;
            this.score = score;
        }
    }

    private static class MessageCandidateComparator implements Comparator<MessageCandidate> {
        @Override
        public int compare(MessageCandidate c1, MessageCandidate c2) {
            int res = Double.compare(c2.score, c1.score);
            if (res == 0) {
                return c1.message.getId().compareTo(c2.message.getId());
            }
            return res;
        }
    }

    @Override
    public RoutingInfo getRoutingInfo() {
        ageDeliveryPreds();
        RoutingInfo top = super.getRoutingInfo();
        RoutingInfo ri = new RoutingInfo(preds.size() + " delivery prediction(s)");
        for (Map.Entry<DTNHost, Double> e : preds.entrySet()) {
            ri.addMoreInfo(new RoutingInfo(String.format("%s : %.6f", e.getKey(), e.getValue())));
        }

        top.addMoreInfo(ri);
        return top;
    }

    @Override
    public MessageRouter replicate() {
        return new ProphetRouterFuzzy(this);
    }
}
