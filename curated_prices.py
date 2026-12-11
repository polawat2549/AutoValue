"""Store factual source observations as inactive references, never as live prices."""
import argparse
import csv
from pathlib import Path
from fastapi import Request
from admin_support import record
from price_quality import report

ROOT=Path(__file__).resolve().parent
FIELDS=['currency','price_basis','price_before_tax','vat_percent','evidence_url','retrieved_at','verified_at','listing_updated_at','evidence_kind','rights_status','listing_status','notes']


def install(app,db,page,database):
    with db() as c:exists=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='comparable_evidence'").fetchone()
    if not exists:
        from database_backup import backup
        backup(database,label='before_price_evidence')
    with db() as c:
        columns=','.join(name+" TEXT NOT NULL DEFAULT ''" for name in FIELDS)
        c.execute('CREATE TABLE IF NOT EXISTS comparable_evidence(comparable_id INTEGER PRIMARY KEY REFERENCES comparables(id) ON DELETE CASCADE,'+columns+')')

    @app.get('/price-references')
    def references(request: Request):
        with db() as c:
            rows=c.execute('SELECT comparables.*,comparable_evidence.* FROM comparables JOIN comparable_evidence ON comparable_evidence.comparable_id=comparables.id ORDER BY comparables.id LIMIT 100').fetchall()
        return page(request,'price_references.html',references=rows)


def run(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:rows=list(csv.DictReader(stream))
    from datetime import datetime,timedelta,timezone
    validation=report(rows,datetime.now(timezone(timedelta(hours=7))).date())
    if validation['rejected']:raise SystemExit('Data check failed; no rows imported')
    from main import db,DB
    from database_backup import backup
    from admin_extra import validate_comparable
    for row in rows:validate_comparable(row)
    snapshot=backup(DB,label='before_reference_import')
    added=skipped=0
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        for raw in rows:
            data=validate_comparable(raw)
            existing=c.execute('SELECT id FROM comparables WHERE source_url=?',(data['source_url'],)).fetchone()
            if existing:
                skipped+=1;continue
            cursor=c.execute('INSERT INTO comparables(brand,model,trim,year,mileage,price,source,source_url,is_active) VALUES(?,?,?,?,?,?,?,?,0)',tuple(data[k] for k in ('brand','model','trim','year','mileage','price','source','source_url')))
            key=cursor.lastrowid
            c.execute('INSERT INTO comparable_evidence(comparable_id,'+','.join(FIELDS)+') VALUES('+','.join('?' for _ in range(len(FIELDS)+1))+')',(key,*[raw.get(k,'') for k in FIELDS]))
            current=c.execute('SELECT * FROM comparables WHERE id=?',(key,)).fetchone()
            record(c,dict(id=0,email='local-curation'),'เพิ่มข้อมูลอ้างอิงรอยืนยัน','comparables',key,None,dict(current,evidence_kind=raw['evidence_kind'],rights_status=raw['rights_status']))
            added+=1
    print(f'Added {added}; already present {skipped}; activated 0. References remain inactive. Backup: {snapshot}')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv',type=Path)
    args=parser.parse_args()
    run(args.csv)
