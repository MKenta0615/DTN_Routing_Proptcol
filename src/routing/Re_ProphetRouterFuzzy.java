/* * Copyright 2010 Aalto University, ComNet
 * Released under GPLv3. See LICENSE.txt for details. 
 */
package routing;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

// jFuzzyLogicのインポート
import net.sourceforge.jFuzzyLogic.FIS;

import core.Connection;
import core.DTNHost;
import core.Message;
import core.Settings;
import core.SimClock;
import util.Tuple;
import routing.util.RoutingInfo;
import routing.util.EnergyModel;

/**
 * Prophet Router with jFuzzyLogic Library
 */
public class Re_ProphetRouterFuzzy extends ActiveRouter {

    // 定数定義
    public static final double P_INIT = 0.75;
    public static final double DEFAULT_BETA = 0.25;
    public static final double GAMMA = 0.98;
    public static final String PROPHET_NS = "Re_ProphetRouterFuzzy";
    public static final String SECONDS_IN_UNIT_S = "secondsInTimeUnit";
    public static final String BETA_S = "beta";

    // FCLファイル名 (プロジェクトルートに配置すること)
    private static final String FCL_FILENAME = "fuzzyEnergy.fcl";

    private int secondsInTimeUnit;
    private double beta;
    private Map<DTNHost, Double> preds;
    private double lastAgeUpdate;

    // Fuzzy Inference System オブジェクト
    private FIS fis;

    public Re_ProphetRouterFuzzy(Settings s) {
        super(s);
        Settings prophetSettings = new Settings(PROPHET_NS);
        secondsInTimeUnit = prophetSettings.getInt(SECONDS_IN_UNIT_S);
        beta = prophetSettings.contains(BETA_S) ? prophetSettings.getDouble(BETA_S) : DEFAULT_BETA;
        
        initPreds();
        initFuzzyLogic(); // FCLファイルの読み込み
    }

    protected Re_ProphetRouterFuzzy(Re_ProphetRouterFuzzy r) {
        super(r);
        this.secondsInTimeUnit = r.secondsInTimeUnit;
        this.beta = r.beta;
        initPreds();
        this.fis = r.fis; // 複製時はFISインスタンスを共有（再ロード負荷軽減）
    }

    private void initPreds() {
        this.preds = new HashMap<DTNHost, Double>();
    }

    // ★ FCLファイルを読み込む処理
    private void initFuzzyLogic() {
        try {
            // ファイルをロード。第2引数trueでエラー時に詳細表示
            this.fis = FIS.load(FCL_FILENAME, true);
            if (this.fis == null) {
                System.err.println("Error: Can't load file: '" + FCL_FILENAME + "'");
                // エラー時は強制終了させないとシミュレーションが進んでから落ちて原因不明になる
                throw new RuntimeException("Can't load FCL file: " + FCL_FILENAME);
            }
        } catch (Exception e) {
            e.printStackTrace();
            throw new RuntimeException("Error loading fuzzy logic file", e);
        }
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
        } else {
            return 0;
        }
    }

    private void updateTransitivePreds(DTNHost host) {
        MessageRouter otherRouter = host.getRouter();
        if (!(otherRouter instanceof Re_ProphetRouterFuzzy)) return;

        double pForHost = getPredFor(host);
        Map<DTNHost, Double> othersPreds = ((Re_ProphetRouterFuzzy) otherRouter).getDeliveryPreds();

        for (Map.Entry<DTNHost, Double> e : othersPreds.entrySet()) {
            if (e.getKey() == getHost()) continue;
            double pOld = getPredFor(e.getKey());
            double pNew = pOld + (1 - pOld) * pForHost * e.getValue() * beta;
            preds.put(e.getKey(), pNew);
        }
    }

    private void ageDeliveryPreds() {
        double timeDiff = (SimClock.getTime() - this.lastAgeUpdate) / secondsInTimeUnit;
        if (timeDiff == 0) return;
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

    // =========================================================
    // ★ jFuzzyLogic を使った計算メソッド
    // =========================================================

    /**
     * ホストの状態(Energy, Buffer)からファジィ有用度(ToU)を計算する
     */
    private double getFuzzyToU(DTNHost host) {
        if (this.fis == null) return 0.5; // ロード失敗時のフォールバック

        // 1. エネルギー情報の取得と正規化
        double energyCurrent = 0;
        double energyMax = 1.0; 

        if (host.getComBus().containsProperty(EnergyModel.ENERGY_VALUE_ID)) {
            energyCurrent = (Double) host.getComBus().getProperty(EnergyModel.ENERGY_VALUE_ID);
            energyMax = 5000.0; // 設定ファイルに合わせて調整してください
        } else {
            energyCurrent = 1.0;
            energyMax = 1.0;
        }

        double normalizedEnergy = energyCurrent / energyMax;
        if (normalizedEnergy > 1.0) normalizedEnergy = 1.0;
        if (normalizedEnergy < 0.0) normalizedEnergy = 0.0;

        // 2. バッファ情報の取得と正規化
        // 【修正箇所】host.getRouter() を経由してバッファ情報を取得します
        double freeBufferBytes = host.getRouter().getFreeBufferSize();
        double maxBufferBytes = host.getRouter().getBufferSize();
        
        // 空き割合 (0.0 ～ 1.0)
        double bufferRatio = freeBufferBytes / maxBufferBytes;

        double scaledBuffer = bufferRatio;

        // 3. FCLに入力値をセット
        fis.setVariable("current_Energy", normalizedEnergy);
        fis.setVariable("free_Buffer", scaledBuffer);

        // 4. 計算実行
        fis.evaluate();

        // 5. 出力値の取得
        double result = fis.getVariable("ToU").getValue();

        return result;
    }

    @Override
    public void update() {
        super.update();
        if (!canStartTransfer() || isTransferring()) return;
        if (exchangeDeliverableMessages() != null) return;
        tryOtherMessages();
    }

    private Tuple<Message, Connection> tryOtherMessages() {
        List<Tuple<Message, Connection>> messages = new ArrayList<Tuple<Message, Connection>>();
        Collection<Message> msgCollection = getMessageCollection();

        for (Connection con : getConnections()) {
            DTNHost other = con.getOtherNode(getHost());
            ActiveRouter othRouter = (ActiveRouter)other.getRouter();

            if (othRouter.isTransferring()) continue;

            for (Message m : msgCollection) {
                if (othRouter.hasMessage(m.getId())) continue;
                
                DTNHost dest = m.getTo();

                // 評価ロジック:
                // 通常のPRoPHET確率 P(node, dest) と
                // ファジィ推論によるノード状態評価 ToU(node) を掛け合わせてスコアとする
                // Score = P(node, dest) * ToU(node)
                
                double myPred = getPredFor(dest);
                double myToU = getFuzzyToU(getHost());
                double myScore = myPred * myToU;

                double otherPred = ((Re_ProphetRouterFuzzy)othRouter).getPredFor(dest);
                double otherToU = ((Re_ProphetRouterFuzzy)othRouter).getFuzzyToU(other);
                double otherScore = otherPred * otherToU;

                // 相手の方がスコアが高ければ転送候補へ
                if (otherScore > myScore) {
                    messages.add(new Tuple<Message, Connection>(m, con));
                }
            }
        }

        if (messages.size() == 0) return null;
        Collections.sort(messages, new TupleComparator());
        return tryMessagesForConnected(messages);
    }

    // 比較用クラス
    private class TupleComparator implements Comparator<Tuple<Message, Connection>> {
        public int compare(Tuple<Message, Connection> t1, Tuple<Message, Connection> t2) {
            DTNHost peer1 = t1.getValue().getOtherNode(getHost());
            DTNHost peer2 = t2.getValue().getOtherNode(getHost());
            DTNHost dest1 = t1.getKey().getTo();
            DTNHost dest2 = t2.getKey().getTo();

            // ここでも同じスコア計算ロジックを使用
            double p1 = ((Re_ProphetRouterFuzzy)peer1.getRouter()).getPredFor(dest1);
            double tou1 = ((Re_ProphetRouterFuzzy)peer1.getRouter()).getFuzzyToU(peer1);
            double s1 = p1 * tou1;

            double p2 = ((Re_ProphetRouterFuzzy)peer2.getRouter()).getPredFor(dest2);
            double tou2 = ((Re_ProphetRouterFuzzy)peer2.getRouter()).getFuzzyToU(peer2);
            double s2 = p2 * tou2;

            int res = Double.compare(s2, s1);
            if (res == 0) {
                return t1.getKey().getId().compareTo(t2.getKey().getId());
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
        
        // デバッグ用に現在のファジィ値も表示に追加
        ri.addMoreInfo(new RoutingInfo("Current Fuzzy ToU: " + String.format("%.4f", getFuzzyToU(getHost()))));
        
        top.addMoreInfo(ri);
        return top;
    }

    @Override
    public MessageRouter replicate() {
        return new Re_ProphetRouterFuzzy(this);
    }
}
