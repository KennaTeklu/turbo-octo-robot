#!/usr/bin/env python3
"""Per-language translation progress dashboard.
Reads work/t/*.json checkpoints against chrome/body scopes and prints a table.
"""
import os, json, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")

pool = json.load(open(os.path.join(WORK, "source_pool.json"), encoding="utf-8"))
chrome = set(json.load(open(os.path.join(WORK, "chrome_ids.json"), encoding="utf-8")))
body = [i for i in pool if i not in chrome]

def shard_of(i, parts):
    return int(hashlib.md5(i.encode()).hexdigest(), 16) % parts if parts > 1 else 0

langs = {}
if os.path.isdir(os.path.join(WORK, "t")):
    for fn in sorted(os.listdir(os.path.join(WORK, "t"))):
        if not fn.endswith(".json"):
            continue
        lang, rest = fn[:-5], fn[:-5]
        rest = ""
        if ".body" in lang:
            lang, _, rest = lang.partition(".body")
        langs.setdefault(lang, {"chrome": {}, "body": {}})
        data = json.load(open(os.path.join(WORK, "t", fn), encoding="utf-8"))
        if rest:
            langs[lang]["body"][int(rest)] = len(data)
        else:
            langs[lang]["chrome"] = data

print(f"{'lang':<8}{'chrome':>15}{'body parts':>22}{'body total':>15}{'%all':>8}")
tot_c, tot_b = len(chrome), len(body)
for lang, d in sorted(langs.items()):
    c_done = len(d["chrome"]) if isinstance(d["chrome"], dict) else 0
    parts = d["body"]
    b_done = sum(parts.values())
    pct = (c_done + b_done) / (tot_c + tot_b) * 100
    ptxt = " ".join(f"{k}:{v}" for k, v in sorted(parts.items())) or "-"
    print(f"{lang:<8}{c_done:>9}/{tot_c:<6}{ptxt:>22}{b_done:>9}/{tot_b:<6}{pct:>7.1f}%")
