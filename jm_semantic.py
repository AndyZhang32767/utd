"""Compare observed JM tags with UTD tags and parodies using multilingual embeddings."""
import argparse
from collections import defaultdict
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import jm
import utd

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
GOOGLE_MODEL = 'gemini-embedding-2'
GOOGLE_DIMENSIONS = 768
GOOGLE_BATCH_SIZE = 64
GOOGLE_FORMS_PER_MINUTE = 2850
GOOGLE_PROMPT = 'task: sentence similarity | query: '
GOOGLE_ENDPOINT = ('https://generativelanguage.googleapis.com/v1beta/models/'
                   + GOOGLE_MODEL + ':batchEmbedContents')
ASSETS = {
    'model.onnx': '98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f',
    'tokenizer.json': '2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8',
}


def local_encoder(directory):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    for filename, sha256 in ASSETS.items():
        if utd.digest((directory / filename).read_bytes()) != sha256:
            raise ValueError(f'Model asset checksum mismatch: {filename}')
    tokenizer = Tokenizer.from_file(str(directory / 'tokenizer.json'))
    tokenizer.enable_truncation(max_length=128)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id('<pad>'), pad_token='<pad>')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.enable_mem_pattern = False
    options.enable_cpu_mem_arena = False
    session = ort.InferenceSession(str(directory / 'model.onnx'), sess_options=options,
                                   providers=['CPUExecutionProvider'])
    inputs = {item.name for item in session.get_inputs()}

    def encode(texts):
        vectors = []
        for start in range(0, len(texts), 24):
            batch = tokenizer.encode_batch(texts[start:start + 24])
            mask = np.asarray([row.attention_mask for row in batch], dtype=np.int64)
            values = {
                'attention_mask': mask,
                'input_ids': np.asarray([row.ids for row in batch], dtype=np.int64),
                'token_type_ids': np.asarray([row.type_ids for row in batch], dtype=np.int64),
            }
            hidden, = session.run(None, {key: values[key] for key in inputs})
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
            vectors.append((pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).astype(np.float32))
        return np.concatenate(vectors)

    return encode


def variants(name):
    # Preserve kana and original Han forms as well as the OpenCC-folded form.
    return {form for form in (utd.norm(name), utd.fold(name)) if form}


def google_encoder(api_key):
    import numpy as np

    next_start = 0.0

    def wait_for_slot(size):
        nonlocal next_start
        start = max(time.monotonic(), next_start)
        next_start = start + size * 60 / GOOGLE_FORMS_PER_MINUTE
        time.sleep(max(0, start - time.monotonic()))

    def encode(texts):
        batches = []
        for start in range(0, len(texts), GOOGLE_BATCH_SIZE):
            batch = texts[start:start + GOOGLE_BATCH_SIZE]
            requests = [
                {'model': 'models/' + GOOGLE_MODEL, 'outputDimensionality': GOOGLE_DIMENSIONS,
                 'content': {'parts': [{'text': GOOGLE_PROMPT + title}]}}
                for title in batch
            ]
            request = Request(
                GOOGLE_ENDPOINT, data=json.dumps({'requests': requests}).encode('utf8'),
                headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
            )
            for attempt in range(6):
                wait_for_slot(len(batch))
                try:
                    with urlopen(request, timeout=60) as response:
                        embeddings = json.load(response)['embeddings']
                    break
                except HTTPError as error:
                    try:
                        details = json.load(error).get('error', {})
                    except ValueError:
                        details = {}
                    retryable = error.code in {429, 500, 502, 503, 504}
                    # A gateway sometimes returns a bare 404. A Google model
                    # NOT_FOUND response is permanent for this API configuration.
                    retryable |= error.code == 404 and not details
                    if not retryable or attempt == 5:
                        status = details.get('status', 'unknown')
                        raise RuntimeError(
                            f'Gemini embedding HTTP {error.code} ({status})'
                        ) from None
                    delay = 2 ** attempt
                    retry_after = error.headers.get('Retry-After', '')
                    if retry_after.isdecimal():
                        delay = max(delay, int(retry_after))
                    for item in details.get('details', []):
                        duration = item.get('retryDelay', '')
                        if (duration.endswith('s') and
                                duration[:-1].replace('.', '', 1).isdecimal()):
                            delay = max(delay, float(duration[:-1]))
                    time.sleep(delay)
                except (URLError, TimeoutError, ConnectionError):
                    if attempt == 5:
                        raise RuntimeError('Could not reach the Gemini embedding API') from None
                    time.sleep(2 ** attempt)
            vectors = np.asarray([row['values'] for row in embeddings], dtype=np.float64)
            if vectors.shape != (len(batch), GOOGLE_DIMENSIONS):
                raise ValueError('Unexpected Gemini embedding response shape')
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or (norms == 0).any():
                raise ValueError('Invalid Gemini embedding')
            batches.append((vectors / norms).astype(np.float32))
        return np.concatenate(batches)

    return encode


def comparison_inputs(db):
    owners = defaultdict(set)
    for title, uid, ns in db.execute("""
        SELECT a.original, a.id, c.ns
        FROM alias AS a JOIN concept AS c ON c.id=a.id
        WHERE a.source!='jm'
    """):
        if ns in jm.SEMANTIC_TARGETS:
            for form in variants(title):
                owners[form].add(uid)
    originals = defaultdict(set)
    for name, in db.execute("SELECT name FROM jm_observed WHERE ns='tag'"):
        for form in variants(name):
            originals[form].add(name)
    return owners, originals


def cached_google_encoder(path, encode):
    import numpy as np

    def encode_cached(texts):
        vectors = np.empty((len(texts), GOOGLE_DIMENSIONS), dtype=np.float32)
        namespace = json.dumps([GOOGLE_ENDPOINT, GOOGLE_DIMENSIONS, GOOGLE_PROMPT])
        with closing(sqlite3.connect(path)) as cache:
            cache.execute("""CREATE TABLE IF NOT EXISTS embedding (
                configuration TEXT, title TEXT, vector BLOB,
                PRIMARY KEY(configuration, title)) WITHOUT ROWID""")
            positions = {text: index for index, text in enumerate(texts)}
            missing = dict(positions)
            for title, raw in cache.execute(
                    'SELECT title, vector FROM embedding WHERE configuration=?', (namespace,)):
                if title in missing:
                    vectors[missing.pop(title)] = np.frombuffer(raw, dtype='<f4')
            print(f'Gemini embeddings: {len(positions) - len(missing)} cached, '
                  f'{len(missing)} to request', flush=True)
            titles = list(missing)
            for start in range(0, len(titles), GOOGLE_BATCH_SIZE):
                batch = titles[start:start + GOOGLE_BATCH_SIZE]
                result = encode(batch)
                with cache:
                    for title, vector in zip(batch, result):
                        vectors[positions[title]] = vector
                        cache.execute('INSERT OR REPLACE INTO embedding VALUES(?,?,?)',
                                      (namespace, title, vector.astype('<f4').tobytes()))
                done = start + len(batch)
                if done % 4096 == 0 or done == len(titles):
                    print(f'Fetched {done}/{len(titles)} embeddings', flush=True)
        return vectors

    return encode_cached


def collect_scores(owners, originals, vectors, positions):
    import numpy as np

    titles = sorted(owners)
    title_vectors = vectors[[positions[title] for title in titles]]
    forms = sorted(originals)
    best = defaultdict(dict)
    threshold = np.float32(jm.SEMANTIC_THRESHOLD)
    if float(threshold) < jm.SEMANTIC_THRESHOLD:
        threshold = np.nextafter(threshold, np.float32(np.inf))
    for start in range(0, len(forms), 256):
        batch = forms[start:start + 256]
        scores = vectors[[positions[form] for form in batch]] @ title_vectors.T
        rows, columns = np.nonzero(scores >= threshold)
        for row, column in zip(rows, columns):
            form, title = batch[row], titles[column]
            score = min(1.0, float(scores[row, column]))
            for name in originals[form]:
                for uid in owners[title]:
                    previous = best[name].get(uid)
                    if previous is None or score > previous[0]:
                        best[name][uid] = (score, form, title)
        if start % 8192 == 0 or start + len(batch) == len(forms):
            print(f'Compared {start + len(batch)}/{len(forms)} JM forms', flush=True)
    return best


def classify(db, scores):
    aliases = jm.semantic_aliases(db)
    exact = defaultdict(set)
    for name, uid in db.execute("""
        SELECT name, id FROM native WHERE site='jm' AND ns!='artist' AND kind!='semantic'
    """):
        exact[name].add(uid)

    matches, exact_candidates, review = [], [], []
    for name, candidates in sorted(scores.items()):
        corroboration = aliases.get(jm.semantic_alias_key(utd.fold(name)), {})
        for uid, (score, query_form, alias_form) in sorted(candidates.items()):
            ns = uid.split(':', 1)[0]
            other_exact = sorted(exact[name] - {uid})
            alias_ids = sorted(corroboration)
            evidence = {
                'matched_alias_form': alias_form,
                'compared_jm_form': query_form,
                'normalized_alias_concepts': alias_ids,
                'supporting_aliases': [
                    {'source': source, 'text': title}
                    for source, title in sorted(corroboration.get(uid, ()))
                ],
            }
            row = dict(name=name, id=uid, namespace=ns, score=score, evidence=evidence)
            evidence['semantic_concept_count'] = len(candidates)
            if uid in exact[name]:
                exact_candidates.append(row)
                continue
            restricted = uid == 'language:chinese' and name != '中文'
            if score > jm.SEMANTIC_DIRECT_THRESHOLD and not restricted:
                matches.append(dict(row, acceptance='score_above_direct_threshold'))
                continue
            reasons = []
            if len(candidates) > 1:
                reasons.append('multiple_semantic_concepts')
            if other_exact:
                reasons.append('conflicting_exact_associations')
                evidence['conflicting_exact_ids'] = other_exact
            if alias_ids != [uid]:
                reasons.append('no_unique_supporting_alias')
            if restricted:
                reasons.append('restricted_native_spelling')
            if reasons:
                review.append(dict(row, reasons=reasons))
            else:
                matches.append(dict(row, acceptance='unique_alias'))
    return matches, exact_candidates, review


def summarize(db, matches, exact_candidates, review):
    total = db.execute("SELECT count(*) FROM jm_observed WHERE ns='tag'").fetchone()[0]
    stats = {}
    for ns in ('tag', 'parody'):
        existing = list(db.execute("""
            SELECT DISTINCT name, id FROM native
            WHERE site='jm' AND ns=? AND kind!='semantic'
        """, (ns,)))
        def in_namespace(rows):
            return [row for row in rows if jm.semantic_namespace(row['namespace']) == ns]

        added = in_namespace(matches)
        pending = in_namespace(review)
        exact_hits = in_namespace(exact_candidates)
        exact_names = {name for name, _ in existing}
        added_names = {row['name'] for row in added}
        pending_names = {row['name'] for row in pending}
        stats[ns] = dict(
            source_tags=total,
            existing_exact_associations=len(existing),
            existing_exact_names=len(exact_names),
            new_associations=len(added),
            exact_semantic_candidates=len(exact_hits),
            review_candidates=len(pending),
            review_names=len(pending_names),
            unmatched_names=total - len(exact_names | added_names | pending_names),
        )
        if ns == 'parody':
            covered = {uid for _, uid in existing} | {row['id'] for row in added}
            stats[ns]['utd_concepts_covered'] = len(covered)
            stats[ns]['utd_concepts_total'] = db.execute(
                "SELECT count(*) FROM concept WHERE ns='parody'").fetchone()[0]
    return stats


def write_json(path, document):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', 'utf8')
    tmp.replace(path)


def write_review(path, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf8', newline='\n') as output:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, separators=(',', ':')), file=output)
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description='Compare JM tags with ordinary UTD tags and parodies.')
    parser.add_argument('model_dir', type=Path, nargs='?',
                        help='directory containing the local model.onnx and tokenizer.json')
    google = parser.add_mutually_exclusive_group()
    google.add_argument('--google', action='store_true', help='regenerate the snapshot with Gemini Embeddings')
    google.add_argument('--google-smoke', action='store_true', help='score a small title sample with Gemini')
    parser.add_argument('--cache', type=Path, default=utd.OUT / 'jm-gemini-cache.sqlite',
                        help='local cache for resuming Gemini embedding requests')
    args = parser.parse_args()
    if args.google or args.google_smoke:
        if args.model_dir:
            parser.error('Use a local model directory or a Gemini option')
        api_key = os.getenv('GEMINI_API_KEY') or os.getenv('GOOGLE_API_KEY')
        if not api_key:
            parser.error('GEMINI_API_KEY is required for Gemini Embeddings')
        encode = google_encoder(api_key)
        if args.google_smoke:
            titles = ['龙王的工作', '龍王的工作', 'りゅうおうのおしごと！', '海賊王']
            vectors = encode(titles)
            print(json.dumps(dict(zip(titles, map(float, vectors @ vectors[0]))), ensure_ascii=False))
            return
        encode = cached_google_encoder(args.cache, encode)
        model = {'model': GOOGLE_MODEL, 'output_dimensions': GOOGLE_DIMENSIONS,
                 'prompt_prefix': GOOGLE_PROMPT}
    else:
        if not args.model_dir:
            parser.error('Supply the local model directory or use --google')
        encode = local_encoder(args.model_dir)
        model = {'model': MODEL, 'model_revision': REVISION}
    with closing(sqlite3.connect(utd.DB.as_uri() + '?mode=ro', uri=True)) as db:
        owners, originals = comparison_inputs(db)
        texts = sorted(owners.keys() | originals.keys())
        vectors = encode(texts)
        positions = {form: index for index, form in enumerate(texts)}
        scores = collect_scores(owners, originals, vectors, positions)
        matches, exact_candidates, review = classify(db, scores)
        stats = summarize(db, matches, exact_candidates, review)
    review_path = jm.SEMANTIC.with_name('jm-semantic-review.jsonl')
    write_review(review_path, review)
    write_json(jm.SEMANTIC, {
        **model,
        'threshold': jm.SEMANTIC_THRESHOLD,
        'direct_threshold': jm.SEMANTIC_DIRECT_THRESHOLD,
        'snapshot_sha256': utd.digest(jm.snapshot_bytes()),
        'utd_snapshot_sha256': utd.digest((utd.OUT / 'utd.jsonl').read_bytes()),
        'review_file': review_path.name,
        'review_sha256': utd.digest(review_path.read_bytes()),
        'embedded_forms': len(texts),
        'compared_jm_forms': len(originals),
        'compared_utd_forms': len(owners),
        'stats': stats,
        'matches': matches,
        'exact_candidates': exact_candidates,
    })
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
