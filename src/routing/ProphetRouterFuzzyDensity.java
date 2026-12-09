/*
 * 提案手法: 混雑度を考慮する Fuzzy-PRoPHET。
 * ProphetRouterFuzzy(到達確率・エネルギー・バッファによる中継適合度)に、
 * 2段目のファジィ推論を追加する。2段目は「適合度の差」と「周囲のノード数」を入力し、
 * 混雑した場所では適合度の差が大きいときだけ複製を渡す(過剰な複製を抑える)。
 * 2段目も起動時に格子へ事前計算し、実行中は2線形補間で引く。
 *
 * 設定(namespace ProphetRouterFuzzyDensity):
 *   maxNeighbors : 混雑度1.0とみなす周囲ノード数(既定 15)
 *   gapScale     : 適合度の差を 0..1 に正規化する幅(既定 0.5)
 */
package routing;

import net.sourceforge.jFuzzyLogic.FIS;

import core.Settings;

public class ProphetRouterFuzzyDensity extends ProphetRouterFuzzy {

    public static final String DENSITY_NS = "ProphetRouterFuzzyDensity";
    public static final String MAX_NEIGHBORS_S = "maxNeighbors";
    public static final String GAP_SCALE_S = "gapScale";

    private static final String FCL_FILENAME = "fuzzyDensity.fcl";
    private static final int GRID = 41;
    private static final double FORWARD_THRESHOLD = 0.5;
    private static double[] decisionTable;

    private double maxNeighbors;
    private double gapScale;

    public ProphetRouterFuzzyDensity(Settings s) {
        super(s);
        Settings ds = new Settings(DENSITY_NS);
        this.maxNeighbors = ds.contains(MAX_NEIGHBORS_S) ? ds.getDouble(MAX_NEIGHBORS_S) : 15.0;
        this.gapScale = ds.contains(GAP_SCALE_S) ? ds.getDouble(GAP_SCALE_S) : 0.5;
        getDecisionTable();
    }

    protected ProphetRouterFuzzyDensity(ProphetRouterFuzzyDensity r) {
        super(r);
        this.maxNeighbors = r.maxNeighbors;
        this.gapScale = r.gapScale;
    }

    private static synchronized double[] getDecisionTable() {
        if (decisionTable != null) {
            return decisionTable;
        }

        FIS fis = FIS.load(FCL_FILENAME, true);
        if (fis == null) {
            throw new RuntimeException("Can't load FCL file: " + FCL_FILENAME);
        }

        double[] table = new double[GRID * GRID];
        double step = 1.0 / (GRID - 1);
        for (int g = 0; g < GRID; g++) {
            for (int d = 0; d < GRID; d++) {
                fis.setVariable("gap", g * step);
                fis.setVariable("density", d * step);
                fis.evaluate();
                table[g * GRID + d] = fis.getVariable("forward").getValue();
            }
        }
        decisionTable = table;
        return table;
    }

    static double lookupDecision(double gap, double density) {
        double[] t = getDecisionTable();
        double x = gap * (GRID - 1);
        double y = density * (GRID - 1);
        int x0 = Math.min((int) x, GRID - 2);
        int y0 = Math.min((int) y, GRID - 2);
        double fx = x - x0;
        double fy = y - y0;

        return (1 - fx) * (1 - fy) * t[x0 * GRID + y0]
                + (1 - fx) * fy * t[x0 * GRID + y0 + 1]
                + fx * (1 - fy) * t[(x0 + 1) * GRID + y0]
                + fx * fy * t[(x0 + 1) * GRID + y0 + 1];
    }

    @Override
    protected boolean shouldForward(double myFitness, double otherFitness) {
        double diff = otherFitness - myFitness;
        if (!super.shouldForward(myFitness, otherFitness)) {
            return false;
        }
        double gap = clamp01(diff / gapScale);
        double density = clamp01(getConnections().size() / maxNeighbors);
        return lookupDecision(gap, density) > FORWARD_THRESHOLD;
    }

    @Override
    public MessageRouter replicate() {
        return new ProphetRouterFuzzyDensity(this);
    }
}
