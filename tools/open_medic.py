"""Télécharge la dernière base Open Medic (Assurance Maladie, data.gouv.fr)
et l'agrège par présentation (CIP13) : boîtes, base de remboursement, montant remboursé.
Données publiques, licence ouverte. Sortie : data/medic/open_medic_<année>_cip13.csv"""
import io, json, re, sys, zipfile, gzip, pathlib, urllib.request
import pandas as pd

API = "https://www.data.gouv.fr/api/1/datasets/566e964188ee3875beaf0bf5/"
OUT = pathlib.Path("data/medic"); OUT.mkdir(parents=True, exist_ok=True)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "veille-amm"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()

meta = json.loads(get(API))
res = meta.get("resources", [])
lines = []
cands = []
for r in res:
    t, u = r.get("title", ""), r.get("url", "")
    lines.append(f"{t} | {r.get('format')} | {r.get('filesize')} | {u}")
    s = f"{t} {u}"
    m = re.search(r"OPEN_MEDIC_(20\d\d)", s, re.I)
    if m and not re.search(r"NB_|ATC\d|_SPE|PHMEV", s, re.I):
        cands.append((int(m.group(1)), r))
(OUT / "resources.txt").write_text("\n".join(lines), encoding="utf-8")
if not cands:
    print("Aucune ressource OPEN_MEDIC_<année> trouvée"); sys.exit(1)
year, r = sorted(cands, key=lambda x: x[0])[-1]
url = r["url"]
print("Ressource retenue", year, r.get("title"), url)
raw = get(url)
print("Taille", len(raw))

def open_stream(raw, url):
    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        name = [n for n in z.namelist() if n.lower().endswith((".csv", ".txt"))][0]
        print("Fichier dans l'archive", name)
        return z.open(name)
    if raw[:2] == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=io.BytesIO(raw))
    return io.BytesIO(raw)

stream = open_stream(raw, url)
head = stream.read(4000).decode("latin-1"); print("Entête", head.splitlines()[0][:300])
stream = open_stream(raw, url)
sep = ";" if head.count(";") > head.count(",") else ","
agg = None
for chunk in pd.read_csv(stream, sep=sep, encoding="latin-1", dtype=str, chunksize=500000):
    cols = {c.lower(): c for c in chunk.columns}
    c_cip = cols.get("cip13"); c_lib = cols.get("l_cip13"); c_atc = cols.get("atc5")
    nums = {k: cols[k] for k in ("boites", "rem", "bse") if k in cols}
    df = chunk[[c_cip] + ([c_lib] if c_lib else []) + ([c_atc] if c_atc else []) + list(nums.values())].copy()
    for k, c in nums.items():
        df[c] = pd.to_numeric(df[c].str.replace(" ", "").str.replace(",", "."), errors="coerce").fillna(0)
    g = df.groupby(c_cip).agg({**{c: "sum" for c in nums.values()},
                               **({c_lib: "first"} if c_lib else {}), **({c_atc: "first"} if c_atc else {})})
    agg = g if agg is None else agg.add(g[list(nums.values())], fill_value=0).combine_first(g)
agg = agg.reset_index()
agg.columns = [c.lower() for c in agg.columns]
agg.to_csv(OUT / f"open_medic_{year}_cip13.csv", index=False, encoding="utf-8")
print("Présentations", len(agg), "boîtes", agg.get("boites", pd.Series()).sum(), "BSE", agg.get("bse", pd.Series()).sum())
