"""Extra-seed check: which (scenario, season) cells change category between seeds 1-100 and seeds 1-300.
Reads the saved output of c_analyse.py; category rule = the article's thresholds (Section 5.3).
Run: python -B extra_seed_categories.py c_analyse_output.txt"""
import re
import sys
C = sys.argv[1]
def cat(n, k, fast):
    if k == 0 and fast > 750: return "none within 750 y"
    p = k / n
    return "under half" if p < 0.5 else ("half to 95%" if p < 0.95 else "95% or more")
d, cur = {}, None
for line in open(C):
    m = re.match(r"## (\S+):", line)
    if m: cur = m.group(1); continue
    f = line.rstrip("\n").split("\t")
    if cur and len(f) == 10 and f[0].isdigit():
        d[(cur, int(f[0]), f[1])] = cat(int(f[2]), int(f[4]), float(f[7].split("(")[0]))
cells = sorted({(a, b) for a, b, _ in d})
ch = [(a, b, d[(a, b, "1-100")], d[(a, b, "1-300")]) for a, b in cells if d[(a, b, "1-100")] != d[(a, b, "1-300")]]
print(f"cells: {len(cells)} (4 scenarios x {len(cells)//4} season lengths)")
print(f"cells changing category 1-100 -> 1-300: {len(ch)}")
for x in ch: print("  ", *x, sep="\t")
print("90-day cells:", [(a, d[(a, 90, '1-100')], d[(a, 90, '1-300')]) for a, _ in cells if _ == 90])
