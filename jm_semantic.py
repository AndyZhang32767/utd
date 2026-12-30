"""Build an offline JM parody crosswalk with local multilingual embeddings."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import jm
import utd

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
GOOGLE_MODEL = 'gemini-embedding-2'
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


def corroborating_aliases(db):
    """Index independently known aliases, excluding cross-concept collisions."""
    aliases = defaultdict(set)
    for label, uid, ns in db.execute("""
        SELECT a.original, a.id, c.ns FROM alias AS a JOIN concept AS c ON c.id=a.id
        WHERE a.source!='jm'
    """):
        if ns not in jm.TAG_TARGETS:
            continue
        key = alias_key(label)
        if len(key) >= 2:
            aliases[key].add(uid)
    return {key: next(iter(ids)) for key, ids in aliases.items()
            if len(ids) == 1 and next(iter(ids)).startswith('parody:')}


def alias_key(name):
    return re.sub(r'[^\w]', '', utd.fold(name))


def google_encoder(api_key):
    import numpy as np

    def encode(texts):
        batches = []
        for start in range(0, len(texts), 64):
            batch = texts[start:start + 64]
            requests = [
                {'model': 'models/' + GOOGLE_MODEL, 'outputDimensionality': 768,
                 'content': {'parts': [{'text': 'task: sentence similarity | query: ' + title}]}}
                for title in batch
            ]
            request = Request(
                GOOGLE_ENDPOINT, data=json.dumps({'requests': requests}).encode('utf8'),
                headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
            )
            for attempt in range(4):
                try:
                    with urlopen(request, timeout=60) as response:
                        embeddings = json.load(response)['embeddings']
                    break
                except HTTPError as error:
                    if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                        raise
                    retry_after = error.headers.get('Retry-After', '')
                    time.sleep(min(int(retry_after), 60) if retry_after.isdigit() else 2 ** attempt)
            vectors = np.asarray([row['values'] for row in embeddings], dtype=np.float64)
            if vectors.shape != (len(batch), 768):
                raise ValueError('Unexpected Gemini embedding response shape')
            norms = np.linalg.norm(vectors, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or (norms == 0).any():
                raise ValueError('Invalid Gemini embedding')
            batches.append((vectors / norms).astype(np.float32))
        return np.concatenate(batches)

    return encode


def generate(db, encode, report=lambda processed, total: None):
    corroborated = corroborating_aliases(db)
    originals = defaultdict(set)
    for name, in db.execute("""
        SELECT name FROM jm_observed AS o WHERE ns='tag' AND NOT EXISTS (
            SELECT 1 FROM native AS n WHERE n.site='jm' AND n.ns='parody'
                AND n.name=o.name AND n.kind!='semantic'
        )
    """):
        if alias_key(name) in corroborated:
            for form in variants(name):
                originals[form].add(name)
    candidate_ids = {corroborated[alias_key(name)] for names in originals.values() for name in names}
    owners = defaultdict(set)
    for title, uid in db.execute("""
        SELECT a.original, a.id FROM alias AS a JOIN concept AS c ON c.id=a.id
        WHERE c.ns='parody' AND a.source!='jm'
    """):
        if uid in candidate_ids:
            for form in variants(title):
                owners[form].add(uid)
    if not originals or not owners:
        return []
    titles = sorted(owners, key=lambda text: (len(text), text))
    title_vectors = encode(titles)
    forms = sorted(originals, key=lambda text: (len(text), text))
    best = {}
    for start in range(0, len(forms), 384):
        batch = forms[start:start + 384]
        vectors = encode(batch)
        for form, scores in zip(batch, vectors @ title_vectors.T):
            for index in (scores >= jm.SEMANTIC_THRESHOLD).nonzero()[0]:
                score = min(1.0, float(scores[index]))
                for name in originals[form]:
                    for uid in owners[titles[index]]:
                        if uid == corroborated[alias_key(name)]:
                            best[name, uid] = max(score, best.get((name, uid), 0.0))
        report(start + len(batch), len(forms))
    return [{'name': name, 'id': uid, 'score': score}
            for (name, uid), score in sorted(best.items())]


def progress(processed, total):
    if processed % 3840 == 0 or processed == total:
        print(f'Compared {processed}/{total} normalized JM names', flush=True)


def main():
    parser = argparse.ArgumentParser(description='Generate a JM parody crosswalk using embeddings.')
    parser.add_argument('model_dir', type=Path, nargs='?',
                        help='directory containing the local model.onnx and tokenizer.json')
    google = parser.add_mutually_exclusive_group()
    google.add_argument('--google', action='store_true', help='regenerate the snapshot with Gemini Embeddings')
    google.add_argument('--google-smoke', action='store_true', help='score four titles with Gemini')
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
        model = {'model': GOOGLE_MODEL, 'output_dimensions': 768}
    else:
        if not args.model_dir:
            parser.error('Supply the local model directory or use --google')
        encode = local_encoder(args.model_dir)
        model = {'model': MODEL, 'model_revision': REVISION}
    with sqlite3.connect(utd.DB.as_uri() + '?mode=ro', uri=True) as db:
        matches = generate(db, encode, progress)
    document = {**model, 'threshold': jm.SEMANTIC_THRESHOLD, 'alias_corroboration': True,
                'snapshot_sha256': utd.digest(jm.snapshot_bytes()), 'matches': matches}
    tmp = jm.SEMANTIC.with_suffix('.tmp')
    tmp.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    tmp.replace(jm.SEMANTIC)
    print(f'Generated {len(matches)} semantic links')


if __name__ == '__main__':
    main()
