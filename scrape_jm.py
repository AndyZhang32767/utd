"""Read public JM album metadata from a list of URLs or an offline HTML directory."""
import argparse,json,time,re
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import urlopen
from jm import FIELDS

class Album(HTMLParser):
    def __init__(self):
        super().__init__()
        self.data={k:[] for k in FIELDS}
        self.field=None
        self.buf=None
        self.depth=0

    def handle_starttag(self,tag,attrs):
        if tag=='span':
            if self.field:
                self.depth+=1
            else:
                k=dict(attrs).get('data-type')
                k='actors' if k=='actor' else k
                if k in FIELDS:
                    self.field=k
                    self.depth=1
        if self.field and tag=='a':
            self.buf=[]

    def handle_data(self,data):
        if self.buf is not None:
            self.buf.append(data)

    def handle_endtag(self,tag):
        if tag=='a' and self.buf is not None:
            value=''.join(self.buf).strip()
            if value and value not in self.data[self.field]:
                self.data[self.field].append(value)
            self.buf=None
        if tag=='span' and self.field:
            self.depth-=1
            if not self.depth:
                self.field=self.buf=None

def pages(path):
    if path.is_dir():
        for file in sorted(path.glob('*.html')):
            yield file.read_text('utf8')
        return
    for i,url in enumerate(dict.fromkeys(path.read_text('utf8').splitlines())):
        if not url.strip():
            continue
        u=urlsplit(url)
        if u.scheme!='https' or u.netloc not in ('18comic.vip','www.18comic.vip') or not re.fullmatch(r'/album/[0-9]+/?',u.path) or u.query or u.fragment:
            raise ValueError('Expected a public JM album URL without parameters')
        if i:
            time.sleep(3)
        with urlopen(url,timeout=20) as response:
            yield response.read(4*1024*1024).decode('utf8')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('input',type=Path)
    for html in pages(p.parse_args().input):
        parser=Album()
        parser.feed(html)
        parser.close()
        if not any(parser.data.values()):
            raise ValueError('No metadata found; check page format or access')
        print(json.dumps(parser.data,ensure_ascii=False),flush=True)
