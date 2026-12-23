"""Identity check of part files (the same criterion as the revision's rev_id90 check): every part file of the new run
has the same content as the file of the same name in the reference run (.gz files compared after decompression, since
the gzip header holds the write time; other files byte for byte).
  default: the reference folder must hold a run of the SAME signature (variant A against the reported run: same code,
           same configuration, same prepared tables);
  --any-signature: compare with the reference's only signature folder (tc_A_nc8 against tc_A_p10: the population
           ceiling does not bind at the baseline counts, so the ceiling-off scenario must give the same part files;
           .gz part files only, the seed subset of the new run).
Run: python -B identity_parts.py <new parts/alliance_<scenario>> <reference parts/alliance_<scenario>> [--any-signature]
"""
import sys, os, gzip, hashlib

new, ref = sys.argv[1], sys.argv[2]
anysig = "--any-signature" in sys.argv[3:]
sn, sr = os.listdir(new), os.listdir(ref)
print("signature folders: new", sn, "reference", sr)
assert len(sn) == 1
nd = os.path.join(new, sn[0])
if anysig:
    assert len(sr) == 1
    rd = os.path.join(ref, sr[0])
else:
    rd = os.path.join(ref, sn[0])
    assert os.path.isdir(rd), "the new run's signature differs from the reference run's"
fn = sorted(f for f in os.listdir(nd) if not anysig or (f.startswith("seed_") and f.endswith(".gz")))
missing = [f for f in fn if not os.path.exists(os.path.join(rd, f))]


def h(p):
    b = gzip.open(p).read() if p.endswith(".gz") else open(p, "rb").read()
    return hashlib.sha256(b).hexdigest()


diff = [f for f in fn if f not in missing and h(os.path.join(nd, f)) != h(os.path.join(rd, f))]
seeds = sorted({f[5:9] for f in fn if f.startswith("seed_")})
print(f"files compared {len(fn)}; seeds {len(seeds)} ({seeds[0]}-{seeds[-1]}); missing in reference {len(missing)}; "
      f"content differs {len(diff)} {diff[:5]}")
print("VERDICT:", "PASS" if not missing and not diff else "FAIL")
