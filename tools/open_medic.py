"""Télécharge la dernière base Open Medic (Assurance Maladie, data.gouv.fr)
et l'agrège par présentation (CIP13) : boîtes, base de remboursement, montant remboursé.
Données publiques, licence ouverte. Sortie : data/medic/open_medic_<année>_cip13.csv"""
import io, json, re, sys, zipfile, gzip, pathlib, urllib.request, urllib.parse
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
    m = re.search(r"Open ?Medic ?(20\d\d)", t, re.I)
    if m and "Base_Complete" in u:
        cands.append((int(m.group(1)), r))
(OUT / "resources.txt").write_text("\n".join(lines), encoding="utf-8")
print("\n".join(lines))
if not cands:
    print("Aucune ressource OPEN_MEDIC_<année> trouvée"); sys.exit(1)
year, r = sorted(cands, key=lambda x: x[0])[-1]
url = r["url"]
print("Ressource retenue", year, r.get("title"), url)
raw = get(url)
print("Taille", len(raw))
if raw.lstrip()[:1] == b"<":
    html = raw.decode("latin-1", "ignore")
    links = re.findall(r'href=["\']([^"\']+)["\']', html, re.I)
    print("Liens de la page", links)
    files = [l for l in links if re.search(r"\.(zip|csv|gz)", l, re.I) or "download_file" in l.lower()]
    if not files:
        print(html[:1500]); sys.exit(1)
    target = urllib.parse.urljoin(url, files[0].replace("&amp;", "&"))
    print("Fichier", target)
    raw = get(target)
    print("Taille", len(raw))

def open_stream(raw, url):
    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        names = z.namelist(); print("Archive", names)
        name = sorted(names, key=lambda n: z.getinfo(n).file_size)[-1]
        f = z.open(name)
        return gzip.GzipFile(fileobj=f) if name.lower().endswith(".gz") else f
    if raw[:2] == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=io.BytesIO(raw))
    return io.BytesIO(raw)

stream = open_stream(raw, url)
head = stream.read(4000).decode("latin-1"); print("Entête", head.splitlines()[0][:300])
stream = open_stream(raw, url)
sep = ";" if head.count(";") > head.count(",") else ","
num_parts, lab_parts = [], []
for chunk in pd.read_csv(stream, sep=sep, encoding="latin-1", dtype=str, chunksize=500000):
    cols = {c.lower(): c for c in chunk.columns}
    c_cip = cols.get("cip13")
    labs = [cols[k] for k in ("l_cip13", "atc5", "l_atc5") if k in cols]
    nums = [cols[k] for k in ("boites", "rem", "bse") if k in cols]
    df = chunk[[c_cip] + labs + nums].copy()
    for c in nums:
        x = df[c].fillna("").str.replace(" ", "", regex=False).str.replace("\u00a0", "", regex=False)
        comma = x.str.contains(",", regex=False)
        x = x.where(~comma, x.str.replace(".", "", regex=False).str.replace(",", ".", regex=False))
        df[c] = pd.to_numeric(x, errors="coerce").fillna(0)
        bad = (pd.to_numeric(x, errors="coerce").isna() & (x != "")).sum()
        if bad: print("Valeurs illisibles", c, bad, x[pd.to_numeric(x, errors="coerce").isna() & (x != "")].head(3).tolist())
    num_parts.append(df.groupby(c_cip)[nums].sum())
    if labs:
        lab_parts.append(df.groupby(c_cip)[labs].first())
agg = pd.concat(num_parts).groupby(level=0).sum()
if lab_parts:
    agg = agg.join(pd.concat(lab_parts).groupby(level=0).first())
agg = agg.reset_index()
agg.columns = [c.lower() for c in agg.columns]
agg.to_csv(OUT / f"open_medic_{year}_cip13.csv", index=False, encoding="utf-8")
print("Présentations", len(agg), "boîtes", agg.get("boites", pd.Series()).sum(), "BSE", agg.get("bse", pd.Series()).sum())
