#!/usr/bin/env python3
"""Compute the set of unique string ids that belong to 'chrome' blocks
(title, kicker, deck, cover-credit, folio-meta, toc, jump-answers, headings
h2/h3/h4, keywords, summary, th). Body blocks (p, li, blockquote, td, dt, dd)
are excluded from the translation scope (left as English original)."""
import os, re, json, copy
from lxml import etree, html as lxml_html

HERE=os.path.dirname(os.path.abspath(__file__))
WORK=os.path.join(HERE,"work")
REPO=os.path.dirname(os.path.dirname(HERE))
CHROME_SELECTORS=[
 '.mag-kicker','.mag-title','.mag-deck','.mag-cover-credit','.mag-folio-meta',
 '.post-toc .toc-title','.post-toc .toc-link','.jump-answers',
 '.mag-body h2','.mag-body h3','.mag-body h4','.mag-body summary','.mag-body th',
 '.mag-keywords'
]
SKIP={'code','kbd','samp','script','style','svg','math','template','noscript'}
pool=json.load(open(os.path.join(WORK,'source_pool.json'),encoding='utf-8'))  # {id:str}
str_to_id={v:k for k,v in pool.items()}
chrome_ids=set()
def collect(el):
    def walk(n):
        for c in list(n):
            tag=etree.QName(c).localname.lower() if isinstance(c.tag,str) else ''
            if tag in SKIP: continue
            for t in (c.text,c.tail):
                if t and t.strip():
                    s=re.sub(r'\s+',' ',t.strip())
                    if s in str_to_id: chrome_ids.add(str_to_id[s])
            walk(c)
    if el.text and el.text.strip():
        s=re.sub(r'\s+',' ',el.text.strip())
        if s in str_to_id: chrome_ids.add(str_to_id[s])
    walk(el)

import time,sys
t0=time.time()
bd=os.path.join(REPO,'blog')
for n,slug in enumerate(sorted(os.listdir(bd))):
    p=os.path.join(bd,slug,'index.html')
    if not os.path.exists(p): continue
    try: doc=lxml_html.fromstring(open(p,'rb').read())
    except: continue
    arts=doc.cssselect('article.mag')
    if not arts: continue
    art=arts[0]
    for sel in CHROME_SELECTORS:
        for el in art.cssselect(sel):
            if not (el.text_content() or '').strip(): continue
            cl=copy.deepcopy(el); cl.tail=None
            collect(cl)
    if (n+1)%2000==0: print(f'  {n+1} chrome_ids={len(chrome_ids)}',file=sys.stderr)
chrome_list=sorted(chrome_ids, key=lambda k:int(k))
json.dump(chrome_list, open(os.path.join(WORK,'chrome_ids.json'),'w'), ensure_ascii=False)
chars=sum(len(pool[i]) for i in chrome_list)
print(f"chrome_ids={len(chrome_list)} chars={chars} (~{chars/1e6:.2f}MB) time={time.time()-t0:.1f}s")
