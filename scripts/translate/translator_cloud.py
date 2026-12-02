#!/usr/bin/env python3
"""Cloud translator (GitHub Actions runner). Uses the FREE Google Translate
endpoint via `deep-translator` (same Google NMT the original /api/translate used,
no API key, $0). Resumable, multi-threaded, retries on rate-limit (429).

Usage: python3 translator_cloud.py <lang> [--scope chrome|body|all] [--part K --parts N] [--workers 4]

Body scope is large (~245k strings), so it is split into N stable shards by id
hash; each shard writes its own checkpoint t/<lang>.body<K>.json so parallel
jobs never collide. assemble.py merges t/<lang>.json + all t/<lang>.body*.json.

Paths are repo-relative (computed from this file's location), so it runs
identically on a GitHub Actions runner after `actions/checkout`:
  HERE  = <repo>/scripts/translate
  WORK  = <repo>/scripts/translate/work   (source_pool.json, blocks.jsonl, chrome_ids.json, t/<lang>.json)
  REPO  = <repo>                           (translations/<lang>/ written by assemble.py)

Each runner is a separate IP, so the per-IP free-endpoint limit (~5 req/s,
~200k req/day) applies PER runner — matrix parallelism multiplies throughput.
"""
import os, re, json, sys, time, random, argparse, threading, hashlib, concurrent.futures

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, 'work')
REPO = os.path.dirname(os.path.dirname(HERE))
os.makedirs(os.path.join(WORK, 't'), exist_ok=True)

from deep_translator import GoogleTranslator
from deep_translator.exceptions import TooManyRequests, RequestError

# Google free endpoint uses 'pt' (no pt-BR variant); map special codes.
GOOGLE_LANG_MAP = {'pt-BR': 'pt', 'pt-PT': 'pt', 'zh-TW': 'zh-TW', 'zh-CN': 'zh-CN'}

pool = json.load(open(os.path.join(WORK, 'source_pool.json'), encoding='utf-8'))

def load_scope(name):
    if name == 'chrome':
        return json.load(open(os.path.join(WORK, 'chrome_ids.json'), encoding='utf-8'))
    if name == 'body':
        chrome = set(json.load(open(os.path.join(WORK, 'chrome_ids.json'), encoding='utf-8')))
        return [i for i in pool if i not in chrome]
    return list(pool.keys())

def shard_ids(ids, part, parts):
    """Stable hash partition (md5 % parts) so every rerun sharded identically."""
    if parts <= 1:
        return ids
    return [i for i in ids if int(hashlib.md5(i.encode()).hexdigest(), 16) % parts == part]

# Thread-local translator instance (GoogleTranslator is cheap but not shared-safe).
_LOCAL = threading.local()
def translator_for(glang):
    if not hasattr(_LOCAL, 't') or getattr(_LOCAL, 'glang', None) != glang:
        _LOCAL.t = GoogleTranslator(source='en', target=glang)
        _LOCAL.glang = glang
    return _LOCAL.t

def translate_text(text, glang, attempts=7):
    t = translator_for(glang)
    for a in range(attempts):
        try:
            tr = t.translate(text)
            if tr:
                return tr
        except TooManyRequests:
            # 429: back off and retry; the endpoint refills ~5 req/s per IP.
            time.sleep(3 + a * 4 + random.uniform(0, 2))
        except (RequestError, Exception):
            time.sleep(1 + a)
    return None

done = {}
LOCK = threading.Lock()
# Light global rate cap to stay under the ~5 req/s per-IP ceiling and avoid 429 storms.
LAST = [time.time()]
RATE_GAP = [0.18]   # ~5.5 req/s baseline
RL_LOCK = threading.Lock()
def rate_gate():
    with RL_LOCK:
        now = time.time()
        wait = LAST[0] + RATE_GAP[0] - now
        LAST[0] = max(now, LAST[0] + RATE_GAP[0])
    if wait > 0:
        time.sleep(wait)

def worker(item):
    id_, text, glang = item
    rate_gate()
    tr = translate_text(text, glang)
    return id_, tr

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('lang')
    ap.add_argument('--scope', default='chrome', choices=['chrome', 'body', 'all'])
    ap.add_argument('--part', type=int, default=0)
    ap.add_argument('--parts', type=int, default=1)
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args()
    lang = a.lang
    glang = GOOGLE_LANG_MAP.get(lang, lang)
    scope = shard_ids(load_scope(a.scope), a.part, a.parts)
    base = f'{lang}.body{a.part}.json' if (a.scope == 'body' and a.parts > 1) else f'{lang}.json'
    out_path = os.path.join(WORK, 't', base)
    log_path = os.path.join(WORK, 't', f'{lang}.log')
    global done
    if os.path.exists(out_path):
        try:
            done = json.load(open(out_path, encoding='utf-8'))
        except Exception:
            done = {}
    log = open(log_path, 'w')
    def wlog(*xs):
        log.write(' '.join(str(x) for x in xs) + '\n'); log.flush()
    todo = [(i, pool[i], glang) for i in scope if i not in done]
    wlog(f'lang={lang} google={glang} scope={len(scope)} done={len(done)} todo={len(todo)} workers={a.workers}')
    print(f'{lang}: scope={len(scope)} done={len(done)} todo={len(todo)} google={glang}', flush=True)
    if not todo:
        wlog('DONE nothing to do'); return
    t0 = time.time(); completed = [0]; fails = [0]
    def save():
        with LOCK:
            tmp = out_path + '.tmp'
            json.dump(done, open(tmp, 'w'), ensure_ascii=False)
            os.replace(tmp, out_path)
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=a.workers)
    futs = [ex.submit(worker, item) for item in todo]
    pending = set(futs)
    last_save = time.time()
    while pending:
        done_now, pending = concurrent.futures.wait(pending, timeout=15,
            return_when=concurrent.futures.FIRST_COMPLETED)
        for f in done_now:
            try:
                id_, tr = f.result()
            except Exception:
                continue
            if tr is not None:
                with LOCK:
                    done[id_] = tr
                completed[0] += 1
                fails[0] = 0
            else:
                fails[0] += 1
                if fails[0] >= 40:
                    save()
                    wlog(f'ABORT: {fails[0]} consecutive failures — provider blocked on this IP; will retry next run')
                    print('ABORT: provider blocked', flush=True)
                    ex.shutdown(wait=False)
                    sys.exit(2)
        if time.time() - last_save > 20:
            save(); last_save = time.time()
            dt = time.time() - t0
            rate = completed[0] / dt if dt > 0 else 0
            wlog(f'progress done={len(done)}/{len(scope)} rate={rate:.2f}/s '
                 f'eta={(len(scope) - completed[0]) / rate / 60:.1f}min elapsed={dt / 60:.1f}min')
    ex.shutdown(wait=True)
    save()
    missing = [i for i in scope if i not in done]
    wlog(f'DONE lang={lang} translated={len(done)}/{len(scope)} missing={len(missing)} '
         f'elapsed={(time.time() - t0) / 60:.1f}min')
    print(f'{lang}: DONE {len(done)}/{len(scope)} missing={len(missing)}', flush=True)

if __name__ == '__main__':
    main()
