"""
災害避難シナリオ: 京都産業大学(神山キャンパス)を避難所とし、周辺の住宅地から徒歩で集まる地図を OSM から組み立てる。

実データ(OSM, crowd/data/osm_evac_tiles/*.osm。取得は crowd/data/fetch_osm_evac.sh)から取るもの:
  道路・歩道、建物(住宅の位置と、避難所にする総合体育館の外形)
仮定として置くもの(公式の避難所配置図などが手に入れば置き換える):
  * 避難所の範囲: 総合体育館とその周り SHELTER_MARGIN m (体育館の中は壁のない開けた空間として扱う)
  * 滞留者の置き場所: 体育館の中 INDOOR_SHARE / 外(体育館の周りの空き地) 残り。1人あたり PERSON_AREA m2
  * 出発地: 避難所から START_MIN〜START_MAX m にある建物。建物の床面積に比例して選ぶ(=住民数の代わり)
  * トイレ・配給所の位置: 避難所の範囲の中の固定点
座標は総合体育館の中心を原点とするメートル(局所正距円筒図法)。
"""
import heapq
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, unary_union
from shapely.prepared import prep

TILES = Path(__file__).parent / "data" / "osm_evac_tiles"
GYM_ID = "119134763"                       # 総合体育館 (OSM way)
LAT0, LON0 = 35.07247, 135.75548           # 原点 = 総合体育館のおよその中心
KX = 111320 * math.cos(math.radians(LAT0))
KY = 110946.0

WORK_RADIUS = 1300.0                       # 歩行空間にする範囲(避難所から) [m]
START_MIN, START_MAX = 150.0, 1100.0       # 出発地にする建物の距離 [m]
SHELTER_MARGIN = 45.0                      # 体育館の周りの避難所の範囲 [m]
JPS_RADIUS = 130.0                         # JuPedSim で歩かせる範囲(避難所の中心から) [m]
ENTRY_RADIUS = 110.0                       # この範囲に入った所から JuPedSim に引き継ぐ [m]
PERSON_AREA = 2.0                          # 滞留者1人あたりの面積 [m2] (仮定)
INDOOR_SHARE = 0.6                         # 体育館の中に入る割合(収まらなければ外へ)

ROAD_WIDTH = {"primary": 11, "secondary": 9, "tertiary": 7, "unclassified": 6, "residential": 5,
              "living_street": 4, "service": 3.5, "track": 3, "footway": 2.2, "path": 1.8,
              "cycleway": 2.5, "pedestrian": 4, "steps": 2.0, "primary_link": 7,
              "secondary_link": 6, "tertiary_link": 5}


def proj(lon, lat):
    return ((lon - LON0) * KX, (lat - LAT0) * KY)


@dataclass
class Evac:
    geom: Polygon
    gym: Polygon
    shelter: Polygon                                   # 避難所の範囲(体育館を含む)
    buildings: list = field(default_factory=list)
    homes: list = field(default_factory=list)          # dict(xy, area, dist)
    indoor_cells: list = field(default_factory=list)   # 滞留者の置き場所(体育館の中)
    outdoor_cells: list = field(default_factory=list)  # 同(体育館の外)
    wc: list = field(default_factory=list)
    ration: list = field(default_factory=list)
    gates: list = field(default_factory=list)          # 避難所の範囲への入口(道路が境界を横切る点)
    region: Polygon = None                             # JuPedSim で歩かせる範囲
    stats: dict = field(default_factory=dict)


def read_osm():
    nodes, ways = {}, []
    for f in sorted(TILES.glob("*.osm")):
        for _, el in ET.iterparse(f, events=("end",)):
            if el.tag == "node":
                nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")))
                el.clear()
            elif el.tag == "way":
                tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
                refs = [n.get("ref") for n in el.findall("nd")]
                ways.append((el.get("id"), tags, refs))
                el.clear()
    seen, uniq = set(), []
    for w in ways:                          # タイルの境界をまたぐ way は重複して返る
        if w[0] not in seen:
            seen.add(w[0])
            uniq.append(w)
    return nodes, uniq


def _grid_cells(region, pitch, rng_offset=0.0):
    minx, miny, maxx, maxy = region.bounds
    pr = prep(region.buffer(-0.5))
    cells = []
    y = miny + pitch / 2 + rng_offset
    while y < maxy:
        x = minx + pitch / 2 + rng_offset
        while x < maxx:
            if pr.contains(Point(x, y)):
                cells.append((round(x, 2), round(y, 2)))
            x += pitch
        y += pitch
    return cells


def _entry_ok(region, pt, targets, secs=420):
    """出口 pt から targets のそれぞれまで、JuPedSim の1人が secs 秒以内に着けるか。"""
    import jupedsim as jps
    for tgt in targets:
        sim = jps.Simulation(model=jps.CollisionFreeSpeedModelV2(), geometry=region, dt=0.1)
        sid = sim.add_waypoint_stage(tgt, 1.5)
        jid = sim.add_journey(jps.JourneyDescription([sid]))
        try:
            sim.add_agent(jps.CollisionFreeSpeedModelV2AgentParameters(
                position=(float(pt[0]), float(pt[1])), desired_speed=1.3, radius=0.18, journey_id=jid, stage_id=sid))
        except Exception:
            return False
        ok = False
        for _ in range(secs):
            sim.iterate(10)
            ag = list(sim.agents())
            if ag and math.hypot(ag[0].position[0] - tgt[0], ag[0].position[1] - tgt[1]) <= 3.0:
                ok = True
                break
        if not ok:
            return False
    return True


def build():
    nodes, ways = read_osm()
    roads, builds, gym = [], [], None
    for wid, t, refs in ways:
        pts = [proj(*nodes[r]) for r in refs if r in nodes]
        if len(pts) < 2:
            continue
        if "building" in t and len(pts) >= 4:
            p = Polygon(pts).buffer(0)
            if p.is_empty:
                continue
            if wid == GYM_ID:
                gym = p
            builds.append(p)
        elif t.get("highway") in ROAD_WIDTH and t.get("indoor") != "yes" and t.get("area") != "yes":
            roads.append((LineString(pts), ROAD_WIDTH[t["highway"]]))
    assert gym is not None, "総合体育館が見つからない"

    work = Point(0, 0).buffer(WORK_RADIUS)
    shelter = gym.buffer(SHELTER_MARGIN)
    other_b = [b for b in builds if not b.equals(gym)]
    other_u = unary_union(other_b)

    road_area = unary_union([ln.buffer(wd / 2) for ln, wd in roads]).intersection(work)
    # 避難所の範囲: 体育館の中と周りは歩ける(他の建物は除く)
    shelter_open = shelter.difference(other_u)
    walk = unary_union([road_area.difference(other_u), shelter_open])
    walk = walk.buffer(-0.3).buffer(0.3).simplify(0.4, preserve_topology=True)
    comps = list(walk.geoms) if hasattr(walk, "geoms") else [walk]
    comps.sort(key=lambda g: g.area, reverse=True)
    main = comps[0]
    assert main.contains(gym.representative_point()), "避難所が最大の連結成分に入っていない"

    # ---- 住宅(出発地): 避難所から START_MIN〜START_MAX m。建物は歩行空間の外にあるので、最寄りの歩行空間の点に寄せる
    homes = []
    safe = main.buffer(-0.6)
    for b in other_b:
        c = b.centroid
        d = math.hypot(c.x, c.y)
        if d < START_MIN or d > START_MAX or b.area < 25 or b.area > 1500:
            continue
        q = nearest_points(safe, c)[0]
        if q.distance(c) > 40:               # 歩行空間から遠い(道のない建物)は使わない
            continue
        homes.append(dict(xy=(round(q.x, 2), round(q.y, 2)), area=b.area, dist=d))

    # ---- 滞留者の置き場所: 1人 PERSON_AREA m2 の格子
    pitch = math.sqrt(PERSON_AREA)
    indoor = _grid_cells(gym, pitch)
    outdoor_region = shelter_open.difference(gym.buffer(1.0)).intersection(main)
    outdoor = _grid_cells(outdoor_region, pitch)

    # ---- 固定点: トイレ(体育館の外の4か所)、配給所(体育館の外の2か所)
    out_pts = sorted(outdoor, key=lambda p: math.atan2(p[1], p[0]))
    step = max(1, len(out_pts) // 4)
    wc = [out_pts[i * step + step // 2] for i in range(4)]
    ration = [outdoor[len(outdoor) // 5], outdoor[(len(outdoor) * 4) // 5]]

    # ---- 避難所の入口: 避難所の範囲の境界と道路が交わる点
    gates = []
    bd = shelter.boundary
    for ln, wd in roads:
        x = ln.intersection(bd)
        for p in ([x] if x.geom_type == "Point" else list(getattr(x, "geoms", []))):
            if p.geom_type == "Point" and safe.distance(p) < 2.0:
                gates.append((round(p.x, 2), round(p.y, 2)))

    # ---- JuPedSim で歩かせる範囲: 避難所の周り JPS_RADIUS m。街なかは道路網の最短経路を自由歩行で歩かせる
    reg = main.intersection(Point(0, 0).buffer(JPS_RADIUS))
    rc = list(reg.geoms) if hasattr(reg, "geoms") else [reg]
    rc = [g for g in rc if g.geom_type == "Polygon"]
    rc.sort(key=lambda g: g.area, reverse=True)
    region = rc[0]
    assert region.contains(gym.representative_point())
    reg_safe = region.buffer(-0.6)

    # ---- 道路網(OSM の道の節点をつないだグラフ)。避難所の周り ENTRY_RADIUS m 以内の節点を出口とする多点ダイクストラ
    gid, gxy, adj = {}, [], []
    for wid, t, refs in ways:
        if t.get("highway") not in ROAD_WIDTH or t.get("indoor") == "yes" or t.get("area") == "yes":
            continue
        prev = None
        for r in refs:
            if r not in nodes:
                prev = None
                continue
            x, y = proj(*nodes[r])
            if math.hypot(x, y) > WORK_RADIUS + 100:
                prev = None
                continue
            if r not in gid:
                gid[r] = len(gxy)
                gxy.append((x, y))
                adj.append([])
            if prev is not None and prev != gid[r]:
                d = math.hypot(gxy[prev][0] - x, gxy[prev][1] - y)
                adj[prev].append((gid[r], d))
                adj[gid[r]].append((prev, d))
            prev = gid[r]
    gxy = np.array(gxy)
    n_g = len(gxy)
    cand = [i for i in range(n_g) if math.hypot(gxy[i, 0], gxy[i, 1]) <= ENTRY_RADIUS
            and reg_safe.contains(Point(gxy[i, 0], gxy[i, 1]))]
    probe_to = [ration[0], indoor[len(indoor) // 2]]

    def routes(banned):
        dist = np.full(n_g, np.inf)
        pred = np.full(n_g, -1, dtype=int)
        heap = [(0.0, i) for i in cand if i not in banned]
        for _, i in heap:
            dist[i] = 0.0
        heapq.heapify(heap)
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for v, w in adj[u]:
                if d + w < dist[v]:
                    dist[v] = d + w
                    pred[v] = u
                    heapq.heappush(heap, (d + w, v))
        kept = []
        for h in homes:
            x, y = h["xy"]
            k = int(np.argmin(np.hypot(gxy[:, 0] - x, gxy[:, 1] - y)))
            if not np.isfinite(dist[k]) or math.hypot(gxy[k, 0] - x, gxy[k, 1] - y) > 60:
                continue
            pts = [(x, y)]
            while True:
                pts.append((gxy[k, 0], gxy[k, 1]))
                if pred[k] == -1:
                    break
                k = pred[k]
            ex, ey = pts[-1]
            if not reg_safe.contains(Point(ex, ey)):         # 出口の節点が歩行空間のすき間に落ちていたら寄せる
                q = nearest_points(reg_safe, Point(ex, ey))[0]
                pts[-1] = (q.x, q.y)
            pts = np.array(pts)
            kept.append(dict(h, route=pts, k_end=k, route_len=float(np.sum(np.hypot(*np.diff(pts, axis=0).T)))))
        return kept

    # 出口の点から JuPedSim で居場所まで本当に歩けるかを試す(道の行き止まりや狭いすき間で詰まる出口は使わない)
    banned = set()
    for _ in range(10):
        kept = routes(banned)
        ends = {}
        for h in kept:
            ends[h["k_end"]] = tuple(h["route"][-1])
        bad = {k for k, pt in ends.items() if not _entry_ok(region, pt, probe_to)}
        if not bad:
            break
        banned |= bad
    else:
        raise RuntimeError("使える出口が見つからない")
    homes = kept
    entries = sorted(set(tuple(np.round(h["route"][-1], 1)) for h in homes))

    e = Evac(geom=main, gym=gym, shelter=shelter, buildings=builds, homes=homes,
             indoor_cells=indoor, outdoor_cells=outdoor, wc=wc, ration=ration, gates=gates, region=region)
    rl = np.array([h["route_len"] for h in homes])
    e.stats = dict(roads=len(roads), buildings=len(builds), gym_area=gym.area, walk_area=main.area,
                   walk_vertices=len(main.exterior.coords) + sum(len(h.coords) for h in main.interiors),
                   homes=len(homes), indoor_cells=len(indoor), outdoor_cells=len(outdoor),
                   comps=len(comps), dropped_area=sum(c.area for c in comps[1:]),
                   graph_nodes=n_g, region_area=region.area, entries=entries, banned_entries=len(banned),
                   route_len_m=[round(float(np.percentile(rl, q))) for q in (5, 50, 95)])
    return e


if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    e = build()
    print(e.stats)
    print("避難所の範囲 面積", round(e.shelter.area), "m2 / 体育館", round(e.gym.area), "m2 / 入口", len(e.gates))
    fig, axs = plt.subplots(1, 2, figsize=(20, 10))
    ax = axs[0]
    ax.fill(*e.geom.exterior.xy, color="0.85")
    for h in e.geom.interiors:
        ax.fill(*h.xy, color="white")
    for b in e.buildings:
        ax.fill(*b.exterior.xy, color="0.6", lw=0)
    hx, hy = zip(*[h["xy"] for h in e.homes])
    ax.plot(hx, hy, ".", ms=1.5, color="tab:blue")
    ax.plot(*e.gym.exterior.xy, "r-")
    ax.set_aspect("equal"); ax.set_xlim(-1300, 1300); ax.set_ylim(-1300, 1300)
    ax.set_title(f"walkable area + homes ({len(e.homes)})")
    ax = axs[1]
    ax.fill(*e.geom.exterior.xy, color="0.85")
    for h in e.geom.interiors:
        ax.fill(*h.xy, color="white")
    for b in e.buildings:
        ax.fill(*b.exterior.xy, color="0.6", lw=0)
    ax.plot(*e.gym.exterior.xy, "r-")
    ax.plot(*e.shelter.exterior.xy, "m--")
    ix, iy = zip(*e.indoor_cells); ox, oy = zip(*e.outdoor_cells)
    ax.plot(ix, iy, ".", ms=2, color="tab:green"); ax.plot(ox, oy, ".", ms=2, color="tab:orange")
    ax.plot(*zip(*e.wc), "m^", ms=8); ax.plot(*zip(*e.ration), "ys", ms=8)
    if e.gates:
        ax.plot(*zip(*e.gates), "k*", ms=9)
    ax.set_aspect("equal"); ax.set_xlim(-110, 110); ax.set_ylim(-110, 110)
    ax.set_title(f"shelter: indoor {len(e.indoor_cells)} / outdoor {len(e.outdoor_cells)} cells")
    out = Path(__file__).parent / "out"
    out.mkdir(exist_ok=True)
    fig.savefig(out / "evac_venue.png", dpi=60)
    print("図:", out / "evac_venue.png")
