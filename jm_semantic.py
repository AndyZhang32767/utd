"""Build an offline JM parody crosswalk with local multilingual embeddings."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sqlite3

import jm
import utd

MODEL = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
REVISION = 'e8f8c211226b894fcb81acc59f3b34ba3efd5f42'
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


def generate(db, encode, report=lambda processed, total: None):
    originals = defaultdict(set)
    for name, in db.execute("""
        SELECT name FROM jm_observed AS o WHERE ns='tag' AND NOT EXISTS (
            SELECT 1 FROM native AS n WHERE n.site='jm' AND n.ns='parody'
                AND n.name=o.name AND n.kind!='semantic'
        )
    """):
        for form in variants(name):
            originals[form].add(name)
    owners = defaultdict(set)
    for title, uid in db.execute("""
        SELECT a.original, a.id FROM alias AS a JOIN concept AS c ON c.id=a.id
        WHERE c.ns='parody' AND a.source!='jm'
    """):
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
                        best[name, uid] = max(score, best.get((name, uid), 0.0))
        report(start + len(batch), len(forms))
    return [{'name': name, 'id': uid, 'score': score}
            for (name, uid), score in sorted(best.items())]


def progress(processed, total):
    if processed % 3840 == 0 or processed == total:
        print(f'Compared {processed}/{total} normalized JM names', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model_dir', type=Path, help='directory containing model.onnx and tokenizer.json')
    args = parser.parse_args()
    with sqlite3.connect(utd.DB.as_uri() + '?mode=ro', uri=True) as db:
        matches = generate(db, local_encoder(args.model_dir), progress)
    document = {'model': MODEL, 'model_revision': REVISION, 'threshold': jm.SEMANTIC_THRESHOLD,
                'snapshot_sha256': utd.digest(jm.snapshot_bytes()), 'matches': matches}
    tmp = jm.SEMANTIC.with_suffix('.tmp')
    tmp.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    tmp.replace(jm.SEMANTIC)
    print(f'Generated {len(matches)} semantic links')


if __name__ == '__main__':
    main()
