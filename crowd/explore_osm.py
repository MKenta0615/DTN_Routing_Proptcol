import json, math
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely.geometry import LineString, Polygon, Point
d = json.load(open("crowd/data/sanga_osm_raw.json"))
LAT0, LON0 = 35.0170, 135.5848          # スタジアム中心付近
KX = 111320 * math.cos(math.radians(LAT0)); KY = 110946
def pr(lon, lat): return ((lon - LON0) * KX, (lat - LAT0) * KY)
fig, ax = plt.subplots(figsize=(13, 13))
st = None
for e in d["elements"]:
    t = e.get("tags", {})
    if e["type"] == "way":
        pts = [pr(g["lon"], g["lat"]) for g in e["geometry"]]
        xs, ys = zip(*pts)
        if "highway" in t:
            col = {"footway":"tab:green","path":"tab:green","steps":"tab:olive","pedestrian":"tab:green"}.get(t["highway"],"0.45")
            ax.plot(xs, ys, color=col, lw=0.6 if col=="0.45" else 0.9)
        elif t.get("leisure") == "stadium":
            ax.fill(xs, ys, color="tab:red", alpha=0.25); ax.plot(xs, ys, "r-", lw=1); st = Polygon(pts)
        elif t.get("leisure") == "pitch":
            ax.fill(xs, ys, color="tab:green", alpha=0.4)
        elif "building" in t:
            ax.fill(xs, ys, color="0.8", lw=0)
        elif t.get("amenity") == "parking":
            ax.fill(xs, ys, color="tab:blue", alpha=0.2)
        elif t.get("railway") == "platform":
            ax.plot(xs, ys, "k-", lw=2)
    elif e["type"] == "node":
        x, y = pr(e["lon"], e["lat"])
        if t.get("railway") == "station":
            ax.plot(x, y, "k*", ms=14); ax.annotate("JR Kameoka", (x, y))
            print("station", x, y, "dist to stadium center", math.hypot(x, y))
        elif t.get("amenity") == "toilets":
            ax.plot(x, y, "m^", ms=5)
ax.set_xlim(-650, 650); ax.set_ylim(-700, 600); ax.set_aspect("equal"); ax.grid(alpha=0.3)
fig.savefig("crowd/out/osm_overview.png", dpi=80)
print("stadium bounds", st.bounds, "area", st.area, "n verts", len(st.exterior.coords))
