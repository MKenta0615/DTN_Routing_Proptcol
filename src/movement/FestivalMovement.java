/*
 * 神山祭シミュレーション用の移動モデル。
 *
 * ShortestPathMapBasedMovement (模擬店POIを巡る) に、ステージ観覧を加えたもの。
 *  - 人ごとに「観覧派」か「非観覧派」かを1回だけ決める (watcherRatio)。
 *  - 観覧派は、ステージの各公演枠について、行くかどうかを確率 attendProb で決める。
 *    行く場合は、開演の leadTime 前から枠の終わりまでの間のどこかで着き、
 *    stayMin〜stayMax 秒だけ滞在して、また通常の行動(模擬店POI巡り)に戻る。
 *  - 非観覧派は、ステージを目的地にしない(模擬店POI巡りのまま)。
 *  - 行動の判断は「次の行き先を決めるとき」にだけ行うので、実際に着くのは
 *    予定より最大で waitTime 分(60〜300秒)+移動時間 遅れうる。
 *
 * 設定 (名前空間 FestivalMovement):
 *   nrofStages     ステージの数
 *   stage<i>Poi    ステージ位置のWKTファイル(地図上の道路ノード座標に一致させる)
 *   stage<i>Slots  公演枠 "開始秒,終了秒,開始秒,終了秒,..." (シミュレーション時間)
 *   watcherRatio   観覧派の割合 (0-1)
 *   attendProb     観覧派が各枠に行く確率 (0-1)
 *   stayMin/stayMax  滞在時間(秒)
 *   leadTime       開演の何秒前から集まり始めるか(秒)
 *   stageSpread    ステージの周りに散らばる半径(m)。観客は1点ではなく、
 *                  ステージ位置を中心とする円の中のランダムな位置に立つ。0なら1点。
 */
package movement;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import movement.map.DijkstraPathFinder;
import movement.map.MapNode;
import movement.map.SimMap;
import core.Coord;
import core.Settings;
import core.SettingsError;
import core.SimClock;
import input.WKTReader;

public class FestivalMovement extends ShortestPathMapBasedMovement {
	public static final String FESTIVAL_NS = "FestivalMovement";
	public static final String NROF_STAGES_S = "nrofStages";
	public static final String STAGE_POI_S = "Poi";
	public static final String STAGE_SLOTS_S = "Slots";
	public static final String WATCHER_RATIO_S = "watcherRatio";
	public static final String ATTEND_PROB_S = "attendProb";
	public static final String STAY_MIN_S = "stayMin";
	public static final String STAY_MAX_S = "stayMax";
	public static final String LEAD_TIME_S = "leadTime";
	public static final String STAGE_SPREAD_S = "stageSpread";

	/** 全ステージ共通の設定・位置(プロトタイプで1回だけ読む) */
	private static List<MapNode> stageNodes = new ArrayList<MapNode>();
	private static List<Coord> stageCoords = new ArrayList<Coord>();

	/** 1つの公演枠 */
	private static class Slot {
		final int stage;
		final double start, end;
		Slot(int stage, double start, double end) {
			this.stage = stage; this.start = start; this.end = end;
		}
	}

	private List<Slot> slots;
	private double watcherRatio, attendProb, stayMin, stayMax, leadTime, stageSpread;
	private DijkstraPathFinder stagePathFinder;

	/** この人の状態 */
	private boolean watcher;
	private double[] joinAt;   // 枠ごとの到着予定(行かない枠は NaN)
	private double[] leaveAt;  // 枠ごとの退出予定
	private boolean[] done;    // その枠は処理済み
	private boolean goingToStage;
	private double stayUntil;

	public FestivalMovement(Settings settings) {
		super(settings);
		Settings fs = new Settings(FESTIVAL_NS);
		this.watcherRatio = fs.getDouble(WATCHER_RATIO_S);
		this.attendProb = fs.getDouble(ATTEND_PROB_S);
		this.stayMin = fs.getDouble(STAY_MIN_S);
		this.stayMax = fs.getDouble(STAY_MAX_S);
		this.leadTime = fs.getDouble(LEAD_TIME_S);
		this.stageSpread = fs.contains(STAGE_SPREAD_S) ? fs.getDouble(STAGE_SPREAD_S) : 0.0;
		if (stayMax < stayMin) {
			throw new SettingsError(FESTIVAL_NS + ": stayMax < stayMin");
		}
		this.slots = new ArrayList<Slot>();
		stageNodes = new ArrayList<MapNode>();
		stageCoords = new ArrayList<Coord>();
		int n = fs.getInt(NROF_STAGES_S);
		for (int i = 1; i <= n; i++) {
			MapNode node = readStageNode(fs.getSetting("stage" + i + STAGE_POI_S), getMap());
			stageNodes.add(node);
			stageCoords.add(node.getLocation());
			double[] s = fs.getCsvDoubles("stage" + i + STAGE_SLOTS_S);
			if (s.length % 2 != 0) {
				throw new SettingsError(FESTIVAL_NS + ".stage" + i + STAGE_SLOTS_S
						+ " must have start,end pairs");
			}
			for (int k = 0; k < s.length; k += 2) {
				if (s[k + 1] <= s[k]) {
					throw new SettingsError(FESTIVAL_NS + ".stage" + i + STAGE_SLOTS_S
							+ ": end must be after start");
				}
				slots.add(new Slot(i - 1, s[k], s[k + 1]));
			}
		}
		this.stagePathFinder = new DijkstraPathFinder(getOkMapNodeTypes());
	}

	/** 複製(ホストごと)。人ごとの性格と、枠ごとの行動予定をここで決める。 */
	protected FestivalMovement(FestivalMovement proto) {
		super(proto);
		this.slots = proto.slots;
		this.watcherRatio = proto.watcherRatio;
		this.attendProb = proto.attendProb;
		this.stayMin = proto.stayMin;
		this.stayMax = proto.stayMax;
		this.leadTime = proto.leadTime;
		this.stageSpread = proto.stageSpread;
		this.stagePathFinder = proto.stagePathFinder;

		int m = slots.size();
		this.joinAt = new double[m];
		this.leaveAt = new double[m];
		this.done = new boolean[m];
		this.watcher = rng.nextDouble() < watcherRatio;
		for (int i = 0; i < m; i++) {
			// 乱数の消費順を人の性格に依らず一定にするため、常に同じ回数だけ引く
			double a = rng.nextDouble();
			double b = rng.nextDouble();
			double c = rng.nextDouble();
			Slot s = slots.get(i);
			if (!watcher || a >= attendProb) {
				joinAt[i] = Double.NaN;
				leaveAt[i] = Double.NaN;
				done[i] = true;
				continue;
			}
			double len = s.end - s.start;
			double stay = Math.min(stayMin + b * (stayMax - stayMin), len);
			double earliest = s.start - leadTime;
			double latest = Math.max(earliest, s.end - stay);
			joinAt[i] = earliest + c * (latest - earliest);
			leaveAt[i] = Math.min(joinAt[i] + stay, s.end);
		}
	}

	/** WKTの座標を地図ノードに対応づける(PointsOfInterest と同じ変換)。 */
	private static MapNode readStageNode(String file, SimMap map) {
		List<Coord> coords;
		try {
			coords = new WKTReader().readPoints(new File(file));
		} catch (IOException e) {
			throw new SettingsError("Couldn't read stage POI file '" + file
					+ "': " + e.getMessage());
		}
		if (coords.size() != 1) {
			throw new SettingsError("Stage POI file must have exactly one point: " + file);
		}
		Coord c = coords.get(0);
		if (map.isMirrored()) {
			c.setLocation(c.getX(), -c.getY());
		}
		c.translate(map.getOffset().getX(), map.getOffset().getY());
		MapNode node = map.getNodeByCoord(c);
		if (node == null) {
			throw new SettingsError("No MapNode at stage POI " + c + " from " + file);
		}
		return node;
	}

	@Override
	public Path getPath() {
		double now = SimClock.getTime();
		if (watcher) {
			for (int i = 0; i < slots.size(); i++) {
				if (done[i]) {
					continue;
				}
				if (now >= leaveAt[i]) {
					done[i] = true; // 間に合わなかった
					continue;
				}
				if (now >= joinAt[i]) {
					done[i] = true;
					return pathToStage(slots.get(i).stage, leaveAt[i]);
				}
			}
		}
		goingToStage = false;
		return super.getPath();
	}

	private Path pathToStage(int stage, double leaveTime) {
		Path p = new Path(generateSpeed());
		MapNode to = stageNodes.get(stage);
		List<MapNode> nodePath = stagePathFinder.getShortestPath(lastMapNode, to);
		for (MapNode node : nodePath) {
			p.addWaypoint(node.getLocation());
		}
		if (stageSpread > 0) {
			// ステージ位置を中心とする円の中の一様ランダムな点に立つ
			double r = stageSpread * Math.sqrt(rng.nextDouble());
			double a = 2 * Math.PI * rng.nextDouble();
			Coord c = to.getLocation().clone();
			c.translate(r * Math.cos(a), r * Math.sin(a));
			p.addWaypoint(c);
		}
		lastMapNode = to;
		goingToStage = true;
		stayUntil = leaveTime;
		return p;
	}

	@Override
	public double nextPathAvailable() {
		if (goingToStage) {
			goingToStage = false;
			return Math.max(SimClock.getTime(), stayUntil);
		}
		return super.nextPathAvailable();
	}

	@Override
	public FestivalMovement replicate() {
		return new FestivalMovement(this);
	}

	/** 観覧派かどうか(確認用)。 */
	public boolean isWatcher() {
		return watcher;
	}

	/** ステージ位置(レポート用)。 */
	public static List<Coord> getStageLocations() {
		return stageCoords;
	}
}
