/*
 * 各ステージの周り(radius m 以内)にいる来場者数を、granularity 秒ごとに記録する。
 * FestivalMovement のステージ位置を使う。確認用であり、人の集散のグラフにも使える。
 * 出力: 時刻(秒) ステージ1の人数 ステージ2の人数 ... 来場者の総数
 *
 * 設定: StageCrowdReport.granularity (秒, 既定300) / StageCrowdReport.radius (m, 既定15)
 *       StageCrowdReport.groupPrefix (数えるホストのグループ名の先頭, 既定 guest)
 */
package report;

import java.util.List;

import core.Coord;
import core.DTNHost;
import core.Settings;
import core.UpdateListener;
import movement.FestivalMovement;

public class StageCrowdReport extends Report implements UpdateListener {
	private final int granularity;
	private final double radius;
	private final String prefix;
	private double lastUpdate = -1e9;

	public StageCrowdReport() {
		Settings s = getSettings();
		this.granularity = s.contains("granularity") ? s.getInt("granularity") : 300;
		this.radius = s.contains("radius") ? s.getDouble("radius") : 15.0;
		this.prefix = s.contains("groupPrefix") ? s.getSetting("groupPrefix") : "guest";
		init();
	}

	@Override
	public void updated(List<DTNHost> hosts) {
		double now = getSimTime();
		if (now - lastUpdate < granularity) {
			return;
		}
		lastUpdate = now;
		List<Coord> stages = FestivalMovement.getStageLocations();
		int[] near = new int[stages.size()];
		int total = 0;
		for (DTNHost h : hosts) {
			if (!h.toString().startsWith(prefix)) {
				continue;
			}
			total++;
			for (int i = 0; i < near.length; i++) {
				if (h.getLocation().distance(stages.get(i)) <= radius) {
					near[i]++;
				}
			}
		}
		StringBuilder sb = new StringBuilder();
		sb.append((int) now);
		for (int c : near) {
			sb.append('\t').append(c);
		}
		sb.append('\t').append(total);
		write(sb.toString());
	}
}
