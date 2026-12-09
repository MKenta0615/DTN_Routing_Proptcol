#!/usr/bin/env python3
"""
試合日の観客の動きを JuPedSim(歩行者シミュレータ)で作り、ONE の ExternalMovement 用の
軌跡ファイルに変換する。

流れ:  人の行動計画(入場/ハーフタイム/退場)  ->  JuPedSim で「人が動く時間帯だけ」計算
       ->  着席中などの静止区間は変換側で補完  ->  ONE 用 trace (time id x y) を出力

ONE の ExternalMovement の制約(src/movement/ExternalMovement.java 参照)への対処:
  * 全ノードが最初の時刻に存在する必要がある  -> 会場外は「会場外グリッド」に待機させる
  * 途中で消えられない                          -> 退場後は会場外グリッドへ戻す
  * サンプリング間隔は先頭2時刻の差で決まる    -> t=0 と t=1 は全ノードを必ず出力
  * 静止ノードは出力を省略できる                -> 動く直前と動いている間だけ出力(容量削減)

使い方:  crowd/.venv/bin/python crowd/stadium_crowd.py --n 400 --seed 1
"""
import argparse
import json
import math
import random
from pathlib import Path

import numpy as np
from shapely.geometry import box
from shapely.ops import unary_union

import jupedsim as jps

# ---------------------------------------------------------------- 時間軸 [秒]
# t=0 はキックオフの100分前。ONE の時刻もこれに合わせる。
KICKOFF = 6000
FIRST_HALF_END = KICKOFF + 45 * 60 + 60      # 前半終了(アディショナル1分込み)
HT_END = FIRST_HALF_END + 15 * 60            # 後半開始
FULL_TIME = HT_END + 45 * 60 + 120           # 試合終了
END_TIME = FULL_TIME + 60 * 60               # シミュレーション終了(終了後1時間)

# ---------------------------------------------------------------- 会場レイアウト [m]
# 「スタンド1区画 + コンコース + ゲート + 広場(駅側)」を取り出した模式図。
# 実スタジアムのOSMデータに差し替えるときは、この節(と SEAT 配置)だけ変えればよい。
GATE_Y = [12.0, 24.0, 36.0, 48.0]            # 入場ゲートの中心y(幅3m)
VOM_Y = [24.0, 36.0]                         # スタンドへの出入口(ボミトリー)の中心y(幅3m)
WC_POINTS = [(52.0, 6.0), (52.0, 54.0)]      # トイレ前
SHOP_POINTS = [(52.0, 16.0), (52.0, 44.0)]   # 売店前
STAND_X0, STAND_Y0 = 62.0, 20.0
ROW_PITCH, SEAT_PITCH = 0.85, 0.5            # 前後・左右の座席間隔
ROWS, SEATS_PER_ROW = 10, 40                 # 400席 (--n に合わせて下で再計算)
STATION_X = 1.0                              # 駅側の出入口(広場の西端)


def build_geometry(rows, seats):
    stand_w = rows * ROW_PITCH + 0.1
    stand_d = seats * SEAT_PITCH
    parts = [
        box(0, 0, 40, 60),                                     # 広場
        box(42, 0, 60, 60),                                    # コンコース
        box(STAND_X0, STAND_Y0, STAND_X0 + stand_w, STAND_Y0 + stand_d),  # スタンド
    ]
    parts += [box(39.8, y - 1.5, 42.2, y + 1.5) for y in GATE_Y]   # ゲート開口
    parts += [box(59.8, y - 1.5, 62.2, y + 1.5) for y in VOM_Y]    # ボミトリー開口
    geom = unary_union(parts)
    assert geom.geom_type == "Polygon", geom.geom_type
    return geom


def seat_xy(r, k):
    return (STAND_X0 + 0.425 + r * ROW_PITCH, STAND_Y0 + 0.25 + k * SEAT_PITCH)


# ---------------------------------------------------------------- 行動計画の生成
def make_people(n, rng, rows, seats):
    """観客nを2〜4人のグループにまとめ、席・到着時刻・行動を割り当てる。"""
    sizes, left = [], n
    while left > 0:
        s = min(left, rng.choices([1, 2, 3, 4], [0.2, 0.4, 0.2, 0.2])[0])
        sizes.append(s)
        left -= s
    rng.shuffle(sizes)

    ptr = [0] * rows
    people = []
    for gid, size in enumerate(sizes):
        # グループは隣り合う席に座る(入りきらなければ分割)
        need, seat_list = size, []
        while need > 0:
            cand = [r for r in range(rows) if seats - ptr[r] >= need] or \
                   [r for r in range(rows) if seats - ptr[r] > 0]
            r = rng.choice(cand)
            take = min(need, seats - ptr[r])
            seat_list += [seat_xy(r, ptr[r] + j) for j in range(take)]
            ptr[r] += take
            need -= take

        # 到着: キックオフの何分前か (中央値35分, 3〜95分に収める)
        before = min(95.0, max(3.0, rng.lognormvariate(math.log(35), 0.55)))
        t_arr = KICKOFF - before * 60
        gate = rng.randrange(len(GATE_Y))
        u = rng.random()
        detour = None
        if u < 0.35:
            detour = ("shop", rng.uniform(120, 420))
        elif u < 0.50:
            detour = ("wc", rng.uniform(60, 180))
        # ハーフタイム: 45%のグループが席を立つ
        ht = None
        if rng.random() < 0.45:
            ht = (rng.choice(["wc", "shop"]), rng.uniform(60, 300),
                  FIRST_HALF_END - 90 + rng.expovariate(1 / 150))
        # 退場: 8%は終了前に出る / 60%は直後に / 32%は混雑を避けて遅れて出る
        u = rng.random()
        if u < 0.08:
            t_exit = FULL_TIME - rng.uniform(120, 600)
        elif u < 0.68:
            t_exit = FULL_TIME + 30 + rng.expovariate(1 / 240)
        else:
            t_exit = FULL_TIME + rng.uniform(480, 1800)
        ey = rng.uniform(8, 52)

        for sx, sy in seat_list:
            people.append(dict(pid=len(people), gid=gid, seat=(sx, sy), gate=gate,
                               t_arr=t_arr + rng.uniform(0, 6), detour=detour, ht=ht,
                               t_exit=t_exit + rng.uniform(0, 6), ey=ey,
                               speed=min(1.8, max(0.8, rng.gauss(1.3, 0.2)))))
    return people


def near_vom(seat):
    return min(VOM_Y, key=lambda y: abs(y - seat[1]))


def poi(kind, rng):
    px, py = rng.choice(WC_POINTS if kind == "wc" else SHOP_POINTS)
    return (px + rng.uniform(-2, 2), py + rng.uniform(-2, 2))


def specs_arrival(people, rng):
    out = []
    for p in people:
        vy = near_vom(p["seat"])
        legs = [((41.0, GATE_Y[p["gate"]]), 1.5, 0)]
        if p["detour"]:
            legs.append((poi(p["detour"][0], rng), 1.0, p["detour"][1]))
        legs += [((61.0, vy), 1.5, 0), (p["seat"], 0.7, 0)]
        out.append(dict(pid=p["pid"], t0=p["t_arr"], speed=p["speed"], legs=legs,
                        start=(rng.uniform(0.8, 3.0), rng.uniform(3, 57))))
    return out


def specs_halftime(people, rng):
    out = []
    for p in people:
        if not p["ht"]:
            continue
        kind, dwell, t0 = p["ht"]
        vy = near_vom(p["seat"])
        legs = [((61.0, vy), 1.5, 0), (poi(kind, rng), 1.0, dwell),
                ((61.0, vy), 1.5, 0), (p["seat"], 0.7, 0)]
        out.append(dict(pid=p["pid"], t0=t0 + rng.uniform(0, 6), speed=p["speed"],
                        legs=legs, start=p["seat"]))
    return out


def specs_exit(people, rng):
    out = []
    for p in people:
        vy = near_vom(p["seat"])
        gy = GATE_Y[rng.randrange(len(GATE_Y))]
        legs = [((61.0, vy), 1.5, 0), ((41.0, gy), 1.5, 0),
                ((STATION_X, p["ey"]), 2.5, 0)]
        out.append(dict(pid=p["pid"], t0=p["t_exit"], speed=p["speed"], legs=legs,
                        start=p["seat"]))
    return out


# ---------------------------------------------------------------- JuPedSim で1フェーズ計算
# 売店・トイレでの滞在が終わった記録 [(pid, 時刻, 種別)]。口コミの発信タイミングに使う。
VISIT_LOG = []
# 時間切れ・出現失敗で「目的地へ飛ばした」人の記録 [(フェーズ名, pid, 理由, 位置)]。原因調査用(結果には影響しない)
FORCED_LOG = []


def run_phase(name, specs, t_start, t_limit, geom, rng, dt=0.05):
    """specs の各人を t0 に出現させ、legs を順にたどらせて、最後の目的地に着いたら取り除く。
    返り値: {pid: [(t, x, y), ...]} (1秒ごと)"""
    sim = jps.Simulation(model=jps.CollisionFreeSpeedModelV2(), geometry=geom, dt=dt)
    from shapely.geometry import Point
    from shapely.prepared import prep
    inner = prep(geom.buffer(-0.4))          # 壁から0.4m以上内側だけを出現位置にする
    cache = {}

    def target(pos, tol):
        key = (round(pos[0], 2), round(pos[1], 2), tol)
        if key not in cache:
            sid = sim.add_waypoint_stage(pos, tol)
            cache[key] = (sim.add_journey(jps.JourneyDescription([sid])), sid)
        return cache[key]

    pending = sorted(specs, key=lambda s: s["t0"])
    active, traj = {}, {}
    sim_pos = {}
    n_forced = 0
    steps = round(1.0 / dt)
    t = t_start
    while t < t_limit and (pending or active):
        # 出現
        still = []
        for s in pending:
            if s["t0"] > t:
                still.append(s)
                continue
            jid, sid = target(*s["legs"][0][:2])
            ok = False
            for k in range(12):
                x, y = s["start"]
                if k > 0:
                    r = 0.3 + 0.25 * k
                    x += rng.uniform(-r, r)
                    y += rng.uniform(-r, r)
                if not inner.contains(Point(x, y)):
                    continue
                try:
                    aid = sim.add_agent(jps.CollisionFreeSpeedModelV2AgentParameters(
                        position=(x, y), desired_speed=s["speed"], radius=0.18,
                        journey_id=jid, stage_id=sid))
                    ok = True
                    break
                except Exception:
                    continue
            if ok:
                active[aid] = dict(s=s, i=0, dwell_until=None)
                traj[s["pid"]] = [(t, x, y)]
            else:
                s["fails"] = s.get("fails", 0) + 1
                if s["fails"] > 180:          # 3分出られなければ打ち切り(件数は報告する)
                    n_forced += 1
                    FORCED_LOG.append((name, s["pid"], "spawn", tuple(s["start"])))
                    traj[s["pid"]] = [(t, *s["legs"][-1][0])]
                else:
                    still.append(s)           # 場所が空かなければ次の秒に回す
        pending = still

        sim.iterate(steps)
        t += 1

        done = []
        sim_pos = {}
        for ag in sim.agents():
            st = active[ag.id]
            x, y = ag.position
            sim_pos[ag.id] = (x, y)
            traj[st["s"]["pid"]].append((t, x, y))
            if st["dwell_until"] is not None:
                if t < st["dwell_until"]:
                    continue
                st["dwell_until"] = None
                leg = st["s"]["legs"][st["i"]]
                if len(leg) > 3:
                    VISIT_LOG.append((st["s"]["pid"], t, leg[3]))
                adv = True
            else:
                (px, py), tol, dwell = st["s"]["legs"][st["i"]][:3]
                if math.hypot(x - px, y - py) > tol:
                    continue
                if dwell > 0:
                    st["dwell_until"] = t + dwell
                    continue
                adv = True
            if adv:
                st["i"] += 1
                if st["i"] >= len(st["s"]["legs"]):
                    done.append(ag.id)
                else:
                    jid, sid = target(*st["s"]["legs"][st["i"]][:2])
                    sim.switch_agent_journey(ag.id, jid, sid)
        for aid in done:
            sim.mark_agent_for_removal(aid)
            st = active.pop(aid)
            fx, fy = st["s"]["legs"][-1][0]
            traj[st["s"]["pid"]].append((t, fx, fy))   # 目的地にぴったり着いたことにする
    # 時間切れで終わらなかった人は目的地へ飛ばす(件数は報告する)
    for aid, st in active.items():
        n_forced += 1
        FORCED_LOG.append((name, st["s"]["pid"], f"stuck leg{st['i']}", tuple(round(c, 1) for c in sim_pos.get(aid, (0, 0)))))
        fx, fy = st["s"]["legs"][-1][0]
        traj[st["s"]["pid"]].append((t + 1, fx, fy))
    for s in pending:
        n_forced += 1
        traj[s["pid"]] = [(int(s["t0"]), *s["legs"][-1][0])]
    print(f"  [{name}] 人数={len(specs)} 終了時刻={t}s 強制到着={n_forced}")
    return traj


# ---------------------------------------------------------------- ONE 用に変換
def offsite_grid(n, spacing=12.0, cols=20, x_right=-20.0):
    """会場外の待機位置。互いに通信範囲(10m)より離す。"""
    return [(x_right - spacing * (i % cols), spacing * (i // cols)) for i in range(n)]


def stitch(n, phases, T, off=None):
    """各人の1秒ごとの位置 pos[pid] (T+1, 2) を作る。会場外グリッド→入場→...→退場→会場外。"""
    off = off or offsite_grid(n)
    pos = np.zeros((n, T + 1, 2))
    presence = {}
    for pid in range(n):
        cur, t_cur = off[pid], 0
        segs = []
        for traj in phases:
            if pid in traj:
                segs.append(traj[pid])
        segs.sort(key=lambda s: s[0][0])
        on_site_from = None
        for si, seg in enumerate(segs):
            t0 = int(seg[0][0])
            pos[pid, t_cur:t0] = cur
            if on_site_from is None:
                on_site_from = t0
            last_t = t0
            for (t, x, y) in seg:
                t = min(int(t), T)
                pos[pid, last_t:t + 1] = pos[pid, last_t]   # 抜けた秒は直前の位置を保つ
                pos[pid, t] = (x, y)
                last_t = t
            cur, t_cur = (pos[pid, last_t, 0], pos[pid, last_t, 1]), last_t + 1
        # 最後(退場)の後は会場外へ戻す
        t_off = min(T, t_cur + 2)
        pos[pid, t_cur:t_off] = cur
        pos[pid, t_off:] = off[pid]
        presence[pid] = (on_site_from, t_off)
    return np.round(pos, 2), presence


def write_trace(pos, path, shift):
    n, T1, _ = pos.shape
    pos = pos + np.array(shift)
    moved = np.any(pos[:, 1:] != pos[:, :-1], axis=2)          # (n, T): t->t+1 で動くか
    need = np.zeros((n, T1), dtype=bool)
    need[:, 1:] |= moved
    need[:, :-1] |= moved
    need[:, :2] = True                                          # 先頭2時刻は全員(サンプリング間隔の決定用)
    max_x, max_y = float(np.ceil(pos[..., 0].max())) + 1, float(np.ceil(pos[..., 1].max())) + 1
    with open(path, "w") as f:
        f.write(f"0 {T1 - 1} 0 {max_x:g} 0 {max_y:g} 0 0\n")
        for t in range(T1):
            for i in np.nonzero(need[:, t])[0]:
                f.write(f"{t} {i} {pos[i, t, 0]:.2f} {pos[i, t, 1]:.2f}\n")
    return max_x, max_y, int(need.sum())


def snapshot_png(pos, geom, path, times):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(1, len(times), figsize=(4.2 * len(times), 4.4))
    gx, gy = geom.exterior.xy
    for ax, (label, t) in zip(axs, times):
        ax.plot(gx, gy, "k-", lw=0.8)
        p = pos[:, t]
        on = (p[:, 0] > -5) & (p[:, 0] < 80)
        ax.scatter(p[on, 0], p[on, 1], s=5, c="tab:red")
        ax.set_title(f"{label}  (on site: {int(on.sum())})", fontsize=9)
        ax.set_xlim(-2, 80); ax.set_ylim(-2, 62); ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(path, dpi=110)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(Path(__file__).parent / "out"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)

    rows = max(1, round(a.n / SEATS_PER_ROW))
    seats = math.ceil(a.n / rows)
    geom = build_geometry(rows, seats)
    people = make_people(a.n, rng, rows, seats)
    print(f"観客{a.n}人 / {len({p['gid'] for p in people})}グループ / 座席 {rows}行x{seats}席")

    print("歩行シミュレーション:")
    ph_arr = run_phase("入場", specs_arrival(people, rng), 0, FIRST_HALF_END - 60, geom, rng)
    ph_ht = run_phase("ハーフタイム", specs_halftime(people, rng), FIRST_HALF_END - 150,
                      HT_END + 600, geom, rng)
    ph_ex = run_phase("退場", specs_exit(people, rng), FULL_TIME - 700, END_TIME - 1, geom, rng)

    pos, presence = stitch(a.n, [ph_arr, ph_ht, ph_ex], END_TIME)
    shift = (260.0, 0.0)          # 会場外グリッドの座標を正にする(ONE側の座標=ここ+shift)
    max_x, max_y, nlines = write_trace(pos, out / f"trace_seed{a.seed}.txt", shift)
    meta = dict(seed=a.seed, n=a.n, end_time=END_TIME, kickoff=KICKOFF,
                first_half_end=FIRST_HALF_END, second_half_start=HT_END, full_time=FULL_TIME,
                shift=shift, world_size=[max_x, max_y], trace_lines=nlines,
                server_in_one=[51.0 + shift[0], 30.0 + shift[1]])
    (out / f"trace_meta_seed{a.seed}.json").write_text(json.dumps(meta, indent=1))
    with open(out / f"presence_seed{a.seed}.csv", "w") as f:
        f.write("node,on_site_from,on_site_to\n")
        for pid, (t0, t1) in sorted(presence.items()):
            f.write(f"{pid},{t0},{t1}\n")
    snapshot_png(pos, geom, out / f"snapshots_seed{a.seed}.png",
                 [("arrival peak (K-15min)", KICKOFF - 900), ("halftime (+2.5min)", FIRST_HALF_END + 150),
                  ("full time +2min", FULL_TIME + 120), ("full time +10min", FULL_TIME + 600)])
    print(f"出力: {out}/trace_seed{a.seed}.txt ({nlines}行) world={max_x:g}x{max_y:g}")


if __name__ == "__main__":
    main()
