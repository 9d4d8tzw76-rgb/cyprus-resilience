"""Add road-exit results and the cascade model inputs to dashboard_data.json.
Usage: python3 -I add_infra.py OUTDIR EXITS_JSON INFRA_CONFIG_JSON
"""
import json, sys
O, EX, CFG = sys.argv[1:4]
p = f"{O}/dashboard_data.json"; d = json.load(open(p))
ex = json.load(open(EX))
d["exits"] = {e["code"]: [e["exits_road"], e["exits_with_tracks"], e.get("cuts", [])] for e in ex}
cfg = json.load(open(CFG)); cfg.pop("note", None); d["infra"] = cfg
json.dump(d, open(p, "w"), ensure_ascii=False, separators=(",", ":"))
n1 = sum(1 for v in d["exits"].values() if v[0] == 1); n2 = sum(1 for v in d["exits"].values() if v[0] == 2)
print("exits added:", len(d["exits"]), "one:", n1, "two:", n2)
