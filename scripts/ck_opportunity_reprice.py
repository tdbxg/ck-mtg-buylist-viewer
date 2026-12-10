"""Reprice verified comparisons when CK identity fields are unchanged."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import zlib

VERSION = 1
PRICE_FIELDS = {'conditions', 'cashUsd', 'qtyBuying'}

class IdentityChanged(ValueError):
    pass

def identity_key(row):
    identity = {key:value for key,value in row.items() if key not in PRICE_FIELDS}
    return hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False,
                                    separators=(',', ':'),allow_nan=False).encode()).hexdigest()

def identity_digest(keys):
    # Order changes are harmless; duplicate claims remain part of the proof.
    return hashlib.sha256('\n'.join(sorted(keys)).encode()).hexdigest()

def engine_digest(directory):
    digest = hashlib.sha256()
    for path in sorted(Path(directory).glob('*.py')):
        digest.update(path.name.encode()+b'\0'+path.read_bytes())
    return digest.hexdigest()

class CacheWriter:
    """Write each verified binding immediately, without a second graph in RAM."""
    def __init__(self,path):
        self.path=Path(path);self.pending=self.path.with_suffix(self.path.suffix+'.tmp')
        self.templates=0;self.static=0;self.finished=False
    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True);self.pending.unlink(missing_ok=True)
        self.db=sqlite3.connect(self.pending)
        self.db.execute('CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
        self.db.execute('CREATE TABLE templates (id INTEGER PRIMARY KEY, full_key TEXT NOT NULL, recent_key TEXT, max_buy REAL, min_sale REAL, payload BLOB NOT NULL)')
        self.db.execute('CREATE TABLE static_routes (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)')
        return self
    @staticmethod
    def packed(value):
        return zlib.compress(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),1)
    def add_template(self,row):
        maximum=max((q['priceJpy'] for q in row['buys']),default=None)
        minimum=min((q['priceJpy'] for q in row['sales']),default=None)
        self.db.execute('INSERT INTO templates(full_key,recent_key,max_buy,min_sale,payload) VALUES(?,?,?,?,?)',
                        (row['fullKey'],row.get('recentKey'),maximum,minimum,self.packed(row)))
        self.templates+=1
    def add_static(self,row):
        self.db.execute('INSERT INTO static_routes(payload) VALUES(?)',(self.packed(row),));self.static+=1
    def finish(self,header):
        header={**header,'format':'sqlite-v1','templates':self.templates,'staticRoutes':self.static}
        self.db.execute('INSERT INTO metadata(name,value) VALUES(?,?)',('header',json.dumps(header,ensure_ascii=False,allow_nan=False)))
        self.finished=True
    def __exit__(self,kind,value,traceback):
        try:
            if kind is None and self.finished:
                self.db.commit();self.db.close();self.pending.replace(self.path)
            else:
                self.db.rollback();self.db.close();self.pending.unlink(missing_ok=True)
        except BaseException:
            self.db.close();self.pending.unlink(missing_ok=True);raise

def read_cache_header(path):
    with sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        return json.loads(db.execute("SELECT value FROM metadata WHERE name='header'").fetchone()[0])

def price_graph(cache, ck, recent, fx, db, *, at=None):
    from build_japan_market import (fresh, opportunity, ck_hareruya_comparison,
        ck_hareruya_price_eligible, CK_HARERUYA_COMPARISON_MIN_RATIO)
    if cache.get('version') != VERSION:
        raise IdentityChanged('Unsupported comparison cache')
    lookup = []
    for snapshot, expected in [(ck,cache['ckIdentity']), (recent,cache['recentIdentity'])]:
        rows = defaultdict(list)
        keys = []
        for row in snapshot['cards']:
            key=identity_key(row); keys.append(key); rows[key].append(row)
        if identity_digest(keys) != expected:
            raise IdentityChanged('CK printing, language, finish or duplicate claims changed')
        lookup.append(rows)
    at = at or datetime.now(timezone.utc).isoformat(timespec='seconds')
    rate = float(fx['rates']['JPY'])
    if not math.isfinite(rate) or rate <= 0: raise ValueError('Invalid exchange rate')
    fx_fresh = fresh(fx.get('sourceAt'),at,72)
    items=[]; comparisons=[]
    def add(card,sale,buy):
        row=opportunity(card,sale,buy,at,fx_fresh)
        if row: items.append(row)
    for (payload,) in db.execute('SELECT payload FROM static_routes ORDER BY id'):
        route=json.loads(zlib.decompress(payload))
        add(route['card'],route['sale'],route['buy'])
    selected=0
    for template_id,full_key,recent_key,maximum,minimum in db.execute('SELECT id,full_key,recent_key,max_buy,min_sale FROM templates ORDER BY id'):
        candidates=lookup[0][full_key]
        if len(candidates)!=1: raise IdentityChanged('Ambiguous CK cached claim')
        row=candidates[0]
        observed=ck['meta']['generatedAt'];source_time=ck['meta'].get('cardKingdomCreatedAt')
        if recent_key and fresh(observed,recent['meta'].get('capturedAt'),24*365):
            candidates=lookup[1][recent_key]
            if len(candidates)!=1: raise IdentityChanged('Ambiguous recent CK claim')
            row={**row,**{k:v for k,v in candidates[0].items() if k in PRICE_FIELDS}}
            observed=recent['meta']['capturedAt'];source_time=recent['meta'].get('sourceCreatedAtRaw')
        condition=row.get('conditions',{})
        sale_price=float(condition.get('nm_price') or 0); buy_price=row.get('cashUsd',0)
        if not all(math.isfinite(float(price)) for price in (sale_price,buy_price)):
            raise ValueError('Invalid CK quote')
        sale_possible=sale_price>0 and maximum is not None and maximum>round(sale_price*rate,4)
        near_possible=sale_price>0 and maximum is not None and ck_hareruya_price_eligible(round(sale_price*rate,4),maximum)
        buy_possible=buy_price>0 and row.get('qtyBuying',0)>0 and minimum is not None and minimum<round(buy_price*rate,4)
        if not (sale_possible or buy_possible or near_possible): continue
        payload=db.execute('SELECT payload FROM templates WHERE id=?',(template_id,)).fetchone()[0]
        template=json.loads(zlib.decompress(payload));selected+=1
        def quote(price, quantity):
            return {**template['offer'],'priceJpy':round(float(price)*rate,4),
                    'originalPrice':float(price),'quantity':quantity,
                    'capturedAt':observed,'sourceTimeRaw':source_time}
        if sale_possible or near_possible:
            sale=quote(sale_price,condition.get('nm_qty'))
            for buy in template['buys']:
                if sale_possible: add(template['card'],sale,buy)
                comparison=ck_hareruya_comparison(template['card'],sale,buy,at,fx_fresh)
                if comparison: comparisons.append(comparison)
        if buy_possible:
            buy=quote(buy_price,row['qtyBuying'])
            sellers=defaultdict(list)
            for sale in template['sales']: sellers[sale['store']].append(sale)
            for group in sellers.values():
                if len(group)!=1 and not all(q.get('retailSource') for q in group): continue
                for sale in group: add(template['card'],sale,buy)
    items.sort(key=lambda row:-row['grossJpy'])
    comparisons.sort(key=lambda row:-row['grossJpy'])
    meta={**cache['meta'],'generatedAt':at,'opportunities':len(items),'usdJpy':rate,
          'fxSourceAt':fx.get('sourceAt'),'ckObservedAt':ck['meta']['generatedAt'],
          'ckSourceTimeRaw':ck['meta'].get('cardKingdomCreatedAt'),
          'ckRecentObservedAt':recent['meta'].get('capturedAt'),
          'ckRecentSourceTimeRaw':recent['meta'].get('sourceCreatedAtRaw'),
          'sourceSnapshotGeneratedAt':cache['meta']['generatedAt'],'calculationMode':'verifiedCkReprice',
          'ckHareruyaComparisonMinRatio':CK_HARERUYA_COMPARISON_MIN_RATIO,
          'ckHareruyaComparisonRows':len(comparisons)}
    return {'meta':meta,'stores':cache['stores'],'items':items,'ckHareruyaComparisons':comparisons}

def reprice(cache_path,input_dir,output,*,at=None):
    from build_japan_market import read_ck_snapshot, write
    with sqlite3.connect(Path(cache_path).resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        cache=json.loads(db.execute("SELECT value FROM metadata WHERE name='header'").fetchone()[0])
        if cache.get('format')!='sqlite-v1' or cache.get('engineSha256')!=engine_digest(Path(__file__).parent):
            raise IdentityChanged('Comparison engine changed; rebuild verified bindings')
        source=Path(input_dir)
        ck=read_ck_snapshot(source/'data.json.gz')
        recent=read_ck_snapshot(source/'hareruya_ck_retail.json.gz',{'meta':{},'cards':[]})
        fx=json.loads((source/'hareruya_ck_fx.json').read_text())
        value=price_graph(cache,ck,recent,fx,db,at=at)
    output=Path(output);write(output.name,value,output.parent)
    return value['meta']

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--input-dir',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        meta=reprice(args.cache,args.input_dir,args.output)
        print(json.dumps({'status':'REPRICED','meta':meta},ensure_ascii=False))
    except IdentityChanged as error:
        print(json.dumps({'status':'IDENTITY_REBUILD_REQUIRED','reason':str(error)}))
        raise SystemExit(3)
