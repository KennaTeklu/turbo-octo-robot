#!/usr/bin/env python3
"""Extract translatable text from every blog, aligned with site/language.js.

Replicates the client block selection (BLOCK_SELECTOR) and the
`textContent.trim()` non-empty filter, so block arrays align 1:1 with what
the browser sends. Walks text nodes, skipping code/kbd/samp/script/style/svg/math.
Emits:
  work/source_pool.json        {id: unique_source_string}
  work/blocks.jsonl            one JSON line per (slug, blockIndex): {slug, bi, skel, ids}
  work/stats.json              summary
"""
import os, re, json, sys, time, html, copy
from lxml import etree, html as lxml_html

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
REPO = os.path.dirname(os.path.dirname(HERE))
os.makedirs(WORK, exist_ok=True)

BLOCK_SELECTOR = [
    '.mag-kicker','.mag-title','.mag-deck','.mag-cover-credit','.mag-folio-meta',
    '.post-toc .toc-title','.post-toc .toc-link','.jump-answers',
    '.mag-body h2','.mag-body h3','.mag-body h4','.mag-body p','.mag-body li',
    '.mag-body blockquote','.mag-body summary','.mag-body th','.mag-body td',
    '.mag-body dt','.mag-body dd','.mag-keywords'
]
SEL = ', '.join(BLOCK_SELECTOR)

# Tags whose text content is NOT translated (kept verbatim).
SKIP_TAGS = {'code','kbd','samp','script','style','svg','math','template','noscript'}

MARKER_OPEN = '\uE000'
MARKER_CLOSE = '\uE001'
MARK_RE = re.compile(r'\uE000(\d+)\uE001')

# unique-string dedup
pool = {}
id_of = {}
next_id = [0]

def intern_string(s):
    s = s.strip()
    if not s:
        return None
    # collapse internal whitespace
    s = re.sub(r'\s+', ' ', s)
    if not s:
        return None
    i = id_of.get(s)
    if i is None:
        i = next_id[0]; next_id[0]+=1
        id_of[s] = i
        pool[str(i)] = s
    return i

def text_content(el):
    """mimic Element.textContent (all descendant text)."""
    return ''.join(el.itertext())

def build_skeleton(el):
    """Mutate a CLONE's text nodes into markers; return (innerHTML, ids[]).
    innerHTML matches the client's el.innerHTML (element content, not tail)."""
    ids = []
    def walk(node):
        for child in list(node):
            tag = etree.QName(child).localname.lower() if isinstance(child.tag, str) else ''
            if tag in SKIP_TAGS:
                continue
            if child.text and child.text.strip():
                sid = intern_string(child.text)
                if sid is not None:
                    ids.append(sid)
                    child.text = f'{MARKER_OPEN}{sid}{MARKER_CLOSE}'
            walk(child)
            if child.tail and child.tail.strip():
                sid = intern_string(child.tail)
                if sid is not None:
                    ids.append(sid)
                    child.tail = f'{MARKER_OPEN}{sid}{MARKER_CLOSE}'
    if el.text and el.text.strip():
        sid = intern_string(el.text)
        if sid is not None:
            ids.append(sid)
            el.text = f'{MARKER_OPEN}{sid}{MARKER_CLOSE}'
    walk(el)
    inner = (el.text or '') + ''.join(
        etree.tostring(child, encoding='unicode', with_tail=True) for child in el)
    return inner, ids

def extract_blog(slug):
    p = os.path.join(REPO, 'blog', slug, 'index.html')
    if not os.path.exists(p):
        return None
    try:
        with open(p, 'rb') as f:
            raw = f.read()
        doc = lxml_html.fromstring(raw)
    except Exception:
        return None
    # find article.mag (the client uses document.querySelector('article.mag'))
    articles = doc.cssselect('article.mag')
    if not articles:
        return None
    article = articles[0]
    blocks = article.cssselect(SEL)
    out = []
    bi = 0
    for el in blocks:
        tc = text_content(el).strip()
        if not tc:
            continue  # replicate client filter
        clone = copy.deepcopy(el)
        clone.tail = None
        skel, ids = build_skeleton(clone)
        out.append({'slug': slug, 'bi': bi, 'skel': skel, 'ids': ids})
        bi += 1
    return out

def main():
    t0 = time.time()
    blog_dir = os.path.join(REPO, 'blog')
    slugs = sorted(os.listdir(blog_dir))
    total_blocks = 0
    total_ids = 0
    empty_blogs = 0
    with open(os.path.join(WORK, 'blocks.jsonl'), 'w', encoding='utf-8') as bf:
        for n, slug in enumerate(slugs):
            recs = extract_blog(slug)
            if not recs:
                empty_blogs += 1
                continue
            for rec in recs:
                bf.write(json.dumps(rec, ensure_ascii=False) + '\n')
                total_blocks += 1
                total_ids += len(rec['ids'])
            if (n+1) % 1000 == 0:
                print(f'  {n+1}/{len(slugs)} blogs, blocks={total_blocks} ids={total_ids} unique={len(pool)}', file=sys.stderr)
    # save pool
    with open(os.path.join(WORK, 'source_pool.json'), 'w', encoding='utf-8') as f:
        json.dump(pool, f, ensure_ascii=False)
    uniq_chars = sum(len(v) for v in pool.values())
    stats = {
        'blogs_total': len(slugs),
        'blogs_with_blocks': len(slugs)-empty_blogs,
        'blogs_empty': empty_blogs,
        'blocks': total_blocks,
        'text_nodes': total_ids,
        'unique_strings': len(pool),
        'unique_chars': uniq_chars,
        'seconds': round(time.time()-t0,1),
    }
    with open(os.path.join(WORK, 'stats.json'), 'w', encoding='utf-8') as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats, indent=2))
    print(f'unique chars ~{uniq_chars/1e6:.2f} MB; est z-ai calls @3500chars/call = {uniq_chars/3500:.0f}')

if __name__ == '__main__':
    main()
