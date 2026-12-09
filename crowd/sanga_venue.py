"""
サンガスタジアム by KYOCERA 周辺の歩行空間を OSM から組み立てる。

実データ(OSM, crowd/data/sanga_osm_raw.json)から取るもの:
  スタジアム外形・ピッチ・建物・道路/歩道・駐車場・JR亀岡駅の位置
OSM に無いので「仮定」として生成するもの(公式のゲート配置図などが手に入れば置き換える):
  * ゲート: 外形の周囲に GATES 個、等間隔(駅側ほど多く使われる)
  * 座席: ピッチを囲む同心の列(列間0.85m, 席間0.5m)。収容席数のうち attendance 人分だけ埋める
  * スタンドとコンコースの間の壁と出入口(ボミトリー): 約25mおき
  * トイレ・売店: コンコースの中ほどに等間隔
座標はスタジアム中心付近を原点とするメートル(局所正距円筒図法)。
"""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, unary_union

RAW = Path(__file__).parent / "data" / "sanga_osm_raw.json"
LAT0, LON0 = 35.0170, 135.5848
KX = 111320 * math.cos(math.radians(LAT0))
KY = 110946.0

ROAD_WIDTH = {"primary": 12, "secondary": 10, "tertiary": 8, "unclassified": 6, "residential": 6,
              "service": 4, "track": 3, "footway": 2.5, "path": 2.5, "cycleway": 2.5,
              "pedestrian": 4, "steps": 2}
WORK_BOX = box(-320, -170, 330, 330)     # この範囲だけをシミュレーションの歩行空間にする
N_GATES = 8
SEAT_ROW_PITCH, SEAT_PITCH = 0.85, 0.5
PITCH_MARGIN = 3.0                       # ピッチと最前列の間
CONCOURSE_DEPTH = 13.0                   # 外壁からスタンド壁までの幅(コンコース)
VOM_SPACING = 25.0                       # スタンドの出入口の間隔


def proj(lon, lat):
    return ((lon - LON0) * KX, (lat - LAT0) * KY)


@dataclass
class Venue:
    geom: Polygon
    footprint: Polygon
    pitch: Polygon
    rows: list = field(default_factory=list)        # 各列の座席座標 [[(x,y),...], ...]
    vomitories: list = field(default_factory=list)  # スタンド出入口の座標
    gates: list = field(default_factory=list)       # dict(out, inn, p): 外側/内側の通過点
    wc: list = field(default_factory=list)
    shops: list = field(default_factory=list)
    sources: list = field(default_factory=list)     # dict(name, share, anchor, region)
    station: tuple = (0, 0)
    stand_outer: Polygon = None


def _ways(d):
    out = {"roads": [], "buildings": [], "parking": [], "stadium": None, "pitch": None, "station": None}
    for e in d["elements"]:
        t = e.get("tags", {})
        if e["type"] == "node" and t.get("railway") == "station":
            out["station"] = proj(e["lon"], e["lat"])
        if e["type"] != "way":
            continue
        pts = [proj(g["lon"], g["lat"]) for g in e["geometry"]]
        if t.get("leisure") == "stadium":
            out["stadium"] = Polygon(pts)
        elif t.get("leisure") == "pitch" and t.get("sport") == "soccer":
            out["pitch"] = Polygon(pts)
        elif "highway" in t and t["highway"] in ROAD_WIDTH:
            out["roads"].append((LineString(pts), ROAD_WIDTH[t["highway"]]))
        elif t.get("amenity") == "parking" and len(pts) >= 4:
            out["parking"].append(Polygon(pts).buffer(0))
        elif "building" in t and t["building"] not in ("roof", "train_station", "stadium") \
                and len(pts) >= 4:
            out["buildings"].append(Polygon(pts).buffer(0))
    return out


def _along(line, spacing, offset=0.0):
    """線に沿って spacing おきの点列。"""
    n = max(1, int(line.length // spacing))
    return [line.interpolate((offset + i * line.length / n) % line.length) for i in range(n)]


def build(attendance_seats_needed=None):
    d = json.load(open(RAW))
    w = _ways(d)
    F, P, station = w["stadium"], w["pitch"], w["station"]
    assert F is not None and P is not None and station is not None

    # ---------- 外側の歩行空間: 道路・歩道・前庭・駅前広場・駐車場 (建物は除く)
    outside = unary_union(
        [ln.buffer(wd / 2) for ln, wd in w["roads"]]
        + [F.buffer(30), Point(station).buffer(35)]
        + [p for p in w["parking"]])
    outside = outside.intersection(WORK_BOX)
    outside = outside.difference(unary_union(w["buildings"])).difference(F)

    # ---------- 内側: 外形の1m内側 - ピッチ周り - スタンド壁(出入口を除く)
    inner = F.buffer(-1.0)
    stand_outer = P.buffer(PITCH_MARGIN + 40).intersection(F.buffer(-CONCOURSE_DEPTH))
    wall_line = stand_outer.boundary
    vom_pts = []
    for ring in (wall_line.geoms if hasattr(wall_line, "geoms") else [wall_line]):
        vom_pts += [(p.x, p.y) for p in _along(ring, VOM_SPACING)]
    wall = wall_line.buffer(0.35).difference(unary_union([Point(p).buffer(1.7) for p in vom_pts]))
    inside = inner.difference(P.buffer(2.0)).difference(wall)

    # ---------- ゲート: 外形の周囲に等間隔。外形の外壁に開口を作る
    ext = F.exterior
    gates, bridges = [], []
    cx, cy = F.centroid.x, F.centroid.y
    for p in _along(ext, ext.length / N_GATES, offset=ext.length / (2 * N_GATES)):
        ux, uy = p.x - cx, p.y - cy
        nrm = math.hypot(ux, uy)
        ux, uy = ux / nrm, uy / nrm
        out_pt, inn_pt = (p.x + 8 * ux, p.y + 8 * uy), (p.x - 6 * ux, p.y - 6 * uy)
        bridges.append(LineString([(p.x - 3 * ux, p.y - 3 * uy), (p.x + 3 * ux, p.y + 3 * uy)]).buffer(2.5))
        gates.append(dict(out=out_pt, inn=inn_pt))
    bridges = unary_union(bridges)

    total = unary_union([outside, inside, bridges])
    total = total.buffer(-0.35).buffer(0.35).simplify(0.2, preserve_topology=True)
    # スタンドの席列に使う領域は inside 側に含まれる。最大の連結成分だけを残す
    comps = list(total.geoms) if hasattr(total, "geoms") else [total]
    comps.sort(key=lambda g: g.area, reverse=True)
    geom = comps[0]

    v = Venue(geom=geom, footprint=F, pitch=P, station=station, stand_outer=stand_outer,
              vomitories=vom_pts, gates=gates)

    # ---------- 座席: ピッチを囲む同心の列
    seat_zone = stand_outer.buffer(-0.6)
    d0 = PITCH_MARGIN
    r = 0
    while True:
        ring = P.buffer(d0 + r * SEAT_ROW_PITCH).exterior
        n = int(ring.length // SEAT_PITCH)
        row = []
        for i in range(n):
            pt = ring.interpolate(i * ring.length / n)
            if seat_zone.contains(pt):
                row.append((round(pt.x, 2), round(pt.y, 2)))
        if r > 0 and len(row) == 0:
            break
        v.rows.append(row)
        r += 1
        if r > 80:
            break

    # ---------- トイレ・売店: コンコース中ほど
    mid = F.buffer(-(1 + CONCOURSE_DEPTH / 2 - 0.5)).exterior
    v.wc = [(p.x, p.y) for p in _along(mid, mid.length / 10, 0)]
    v.shops = [(p.x, p.y) for p in _along(mid, mid.length / 10, mid.length / 20)]

    # ---------- 来場手段ごとの出発地
    safe = geom.buffer(-0.8)                 # 出現位置は壁から0.8m以上内側

    def snap(pt):
        q = nearest_points(safe, Point(pt))[0]
        return (q.x, q.y)

    st_anchor = snap((station[0] + 25, station[1]))
    v.sources.append(dict(name="station", share=0.60, anchor=st_anchor,
                          region=safe.intersection(Point(st_anchor).buffer(10))))
    park = [p.intersection(safe) for p in w["parking"] if p.intersection(WORK_BOX).area > 300
            and p.distance(F) < 330]
    park = [p for p in park if not p.is_empty and p.area > 100]
    for i, p in enumerate(park):
        v.sources.append(dict(name=f"parking{i}", share=0.30 * p.area / sum(q.area for q in park),
                              anchor=snap((p.centroid.x, p.centroid.y)), region=p))
    ne = snap((300, 250))
    v.sources.append(dict(name="walk_ne", share=0.10, anchor=ne,
                          region=safe.intersection(Point(ne).buffer(8))))
    return v


def gate_prob(v, anchor, scale=120.0):
    """出発地に近いゲートほど使われやすい。"""
    w = [math.exp(-math.hypot(g["out"][0] - anchor[0], g["out"][1] - anchor[1]) / scale) for g in v.gates]
    s = sum(w)
    return [x / s for x in w]


if __name__ == "__main__":
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    v = build()
    seats = sum(len(r) for r in v.rows)
    print(f"歩行空間 面積={v.geom.area:.0f}m2 穴={len(v.geom.interiors)} 頂点={len(v.geom.exterior.coords)}")
    print(f"座席候補 {seats}席 / {len(v.rows)}列 / 出入口 {len(v.vomitories)} / ゲート {len(v.gates)}")
    print("出発地:", [(s["name"], round(s["share"], 3)) for s in v.sources][:12])
    fig, ax = plt.subplots(figsize=(14, 12))
    x, y = v.geom.exterior.xy
    ax.fill(x, y, color="0.88")
    for h in v.geom.interiors:
        hx, hy = h.xy
        ax.fill(hx, hy, color="white")
    ax.plot(*v.footprint.exterior.xy, "r-", lw=1)
    ax.plot(*v.pitch.exterior.xy, "g-")
    for row in v.rows[::4]:
        if row:
            xs, ys = zip(*row)
            ax.plot(xs, ys, ".", ms=1, color="tab:blue")
    ax.plot(*zip(*v.vomitories), "ko", ms=3)
    ax.plot(*zip(*[g["out"] for g in v.gates]), "rs", ms=6)
    ax.plot(*zip(*v.wc), "m^", ms=5); ax.plot(*zip(*v.shops), "y^", ms=5)
    ax.plot(*v.station, "k*", ms=14)
    for s in v.sources:
        ax.plot(*s["anchor"], "c*", ms=9)
    ax.set_aspect("equal"); ax.set_xlim(-330, 340); ax.set_ylim(-180, 340)
    fig.savefig(Path(__file__).parent / "out" / "sanga_venue.png", dpi=75)
