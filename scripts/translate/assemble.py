#!/usr/bin/env python3
"""Assemble static translation JSON for a language.

Reads:
  work/source_pool.json   {id: original English string}
  work/blocks.jsonl       {slug, bi, skel, ids}   (bi = block index in document order)
  work/t/<lang>.json      {id: translated string}  (partial ok)
Writes (into the repo, served statically):
  translations/<lang>/index.json      {slug: shardFile}
  translations/<lang>/shard-NNN.json   {slug: [translatedInnerHTML, ...]}  each < SHARD_MAX bytes

Untranslated ids (e.g. body paragraphs, out of chrome scope) are backfilled with
the original English string, so every page stays well-formed and complete.
"""
import os, re, json, sys, html, argparse

HERE=os.path.dirname(os.path.abspath(__file__))
WORK=os.path.join(HERE,"work")
REPO=os.path.dirname(os.path.dirname(HERE))
SHARD_MAX=18_000_000  # bytes; keep comfortably under 25 MB
MARK_RE=re.compile(r'\uE000(\d+)\uE001')

def esc(t):
    return html.escape(t or '', quote=False)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("lang")
    a=ap.parse_args()
    lang=a.lang
    pool=json.load(open(os.path.join(WORK,"source_pool.json"),encoding="utf-8"))
    # merge main checkpoint + all body shards: t/<lang>.json + t/<lang>.body*.json
    trans={}
    tdir=os.path.join(WORK,"t")
    for fn in sorted(os.listdir(tdir)):
        if fn==f"{lang}.json" or fn.startswith(f"{lang}.body") or fn.startswith(f"{lang}.chrome"):
            if fn.endswith(".json"):
                try:
                    trans.update(json.load(open(os.path.join(tdir,fn),encoding="utf-8")))
                except Exception:
                    print(f"warn: unreadable checkpoint {fn}, skipped")
    outdir=os.path.join(REPO,"translations",lang)
    os.makedirs(outdir, exist_ok=True)

    # group blocks by slug, build array indexed by bi
    per_slug={}  # slug -> {bi: innerHTML}
    maxbi={}
    nblocks=0; ntranslated=0; nbackfilled=0
    with open(os.path.join(WORK,"blocks.jsonl"),encoding="utf-8") as f:
        for line in f:
            if not line.strip(): continue
            rec=json.loads(line)
            slug=rec["slug"]; bi=rec["bi"]; skel=rec["skel"]; ids=rec.get("ids",[])
            def repl(m):
                nonlocal ntranslated, nbackfilled
                i=m.group(1)
                if i in trans:
                    ntranslated+=1
                    return esc(trans[i])
                else:
                    nbackfilled+=1
                    return esc(pool.get(i,''))
            inner=MARK_RE.sub(repl, skel)
            d=per_slug.setdefault(slug,{})
            d[bi]=inner
            if bi>maxbi.get(slug,-1): maxbi[slug]=bi
            nblocks+=1

    # build arrays (0..maxbi), contiguous
    index={}
    shard_no=1
    cur={}
    cur_size=2  # "{" + "}"
    def flush():
        nonlocal cur, shard_no, cur_size
        if not cur: return
        name=f"shard-{shard_no:03d}.json"
        path=os.path.join(outdir,name)
        data=json.dumps(cur, ensure_ascii=False, separators=(',',':'))
        with open(path,"w",encoding="utf-8") as fh: fh.write(data)
        for s in cur: index[s]=name
        shard_no+=1; cur={}; cur_size=2

    for slug in sorted(per_slug):
        m=maxbi[slug]
        arr=[per_slug[slug].get(i,"") for i in range(m+1)]
        key=json.dumps(slug,ensure_ascii=False,separators=(',',':'))
        # estimate size: key + ":" + array json
        est=len(key)+2+len(json.dumps(arr,ensure_ascii=False,separators=(',',':')))
        if cur and cur_size+est+1 > SHARD_MAX:
            flush()
        cur[slug]=arr
        cur_size+=est+1  # +1 for comma
    flush()

    with open(os.path.join(outdir,"index.json"),"w",encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, separators=(',',':'))
    print(f"{lang}: blocks={nblocks} translated_ids={ntranslated} backfilled={nbackfilled} "
          f"blogs={len(per_slug)} shards={shard_no-1}")
    # report shard sizes
    import glob
    for p in sorted(glob.glob(os.path.join(outdir,"shard-*.json"))):
        print(f"  {os.path.basename(p)}: {os.path.getsize(p)/1e6:.2f} MB")

if __name__=="__main__":
    main()
