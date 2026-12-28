"""Import only JM tag fields from JSONL album metadata, no account data or URLs."""
import argparse,json
from pathlib import Path
from jm import FILE,FIELDS,merge

def extract(album,origin):
    for field,ns in FIELDS.items():
        values=album.get(field) or []
        if isinstance(values,str):
            values=[values]
        for item in values:
            if isinstance(item,str):
                item={'name':item}
            name=item['name'].strip()
            if not name:
                continue
            for label in item.get('translations') or [item.get('translation') or name]:
                yield ns,name,label,origin

def collect(path,origin,base=FILE):
    old=json.loads(base.read_text('utf8'))
    rows=[(r['namespace'],r['name'],r['translation'],src) for r in old for src in r['sources']]
    for line in path.read_text('utf8').splitlines():
        if line.strip():
            rows.extend(extract(json.loads(line),origin))
    return merge(rows)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('input',type=Path)
    p.add_argument('source')
    args=p.parse_args()
    records=collect(args.input,args.source)
    FILE.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n','utf8')
