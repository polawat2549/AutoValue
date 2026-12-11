import json
import secrets
from datetime import datetime,timedelta,timezone
from urllib.parse import urlencode,urlsplit
from fastapi import Request,Form,Query,File,UploadFile,HTTPException
from fastapi.responses import Response
from data_tools import vehicle,car_duplicate,spreadsheet_rows,export_csv,export_xlsx
from admin_support import record

CAR_COLUMNS=['brand','model','trim','year','mileage','price','description']
COMPARABLE_COLUMNS=['brand','model','trim','year','mileage','price','source','source_url']


def compare_ids(request):
    ids=[]
    for value in request.cookies.get('compare','').split(',')[:10]:
        if value.isdigit() and 0<int(value)<2**63 and int(value) not in ids:ids.append(int(value))
    return ids[:3]


def install(app,db,page,require_user,require_csrf,redirect,database):
    with db() as c:
        columns={r[1] for r in c.execute('PRAGMA table_info(admin_imports)')}
    if 'kind' not in columns:
        from database_backup import backup
        backup(database,label='before_features_3_7')
    with db() as c:
        if 'kind' not in columns:c.execute("ALTER TABLE admin_imports ADD COLUMN kind TEXT NOT NULL DEFAULT 'comparables'")
        c.execute('CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(user_id,car_id))')

    def admin(request):
        user=require_user(request)
        if not user['is_admin']:raise HTTPException(403,'สำหรับผู้ดูแลระบบเท่านั้น')
        return user

    def available(c,car_id):
        return c.execute('SELECT cars.*,users.name AS seller FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=? AND cars.is_visible=1 AND users.is_active=1',(car_id,)).fetchone()

    def return_path(value,car_id):
        allowed={'/','/favorites','/compare','/cars/'+str(car_id)}
        parsed=urlsplit(value)
        return value if not parsed.scheme and not parsed.netloc and parsed.path in allowed else '/'

    @app.get('/favorites')
    def favorites(request: Request,p: int=Query(1,ge=1)):
        try:user=require_user(request)
        except HTTPException as error:
            if error.status_code==401:return redirect('/login?next=%2Ffavorites')
            raise
        with db() as c:
            total=c.execute('SELECT COUNT(*) FROM favorites WHERE user_id=?',(user['id'],)).fetchone()[0]
            pages=max(1,(total+19)//20);p=min(p,pages)
            saved=c.execute('SELECT car_id FROM favorites WHERE user_id=? ORDER BY created_at DESC,car_id DESC LIMIT 20 OFFSET ?',(user['id'],(p-1)*20)).fetchall()
            entries=[dict(car=available(c,row['car_id']),id=row['car_id']) for row in saved]
        return page(request,'favorites.html',entries=entries,total=total,p=p,pages=pages)

    @app.post('/cars/{car_id}/favorite')
    def favorite(request: Request,car_id: int,csrf: str=Form(...),action: str=Form(...),return_to: str=Form('/')):
        user=require_user(request);require_csrf(request,csrf)
        if action not in ('save','remove'):raise HTTPException(400,'คำสั่งไม่ถูกต้อง')
        with db() as c:
            if action=='save':
                if not available(c,car_id):raise HTTPException(404,'ประกาศนี้ไม่เปิดให้บันทึก')
                c.execute('INSERT OR IGNORE INTO favorites(user_id,car_id) VALUES(?,?)',(user['id'],car_id))
            else:c.execute('DELETE FROM favorites WHERE user_id=? AND car_id=?',(user['id'],car_id))
        return redirect(return_path(return_to,car_id))

    @app.get('/compare')
    def compare(request: Request,full: int=0):
        ids=compare_ids(request)
        with db() as c:entries=[dict(id=key,car=available(c,key)) for key in ids]
        for entry in entries:
            try:entry['specs']=json.loads(entry['car']['specs'] or '{}') if entry['car'] else {}
            except (ValueError,TypeError):entry['specs']={}
            if not isinstance(entry['specs'],dict):entry['specs']={}
        return page(request,'compare.html',entries=entries,limit_error=bool(full))

    @app.post('/compare/{car_id}')
    def change_compare(request: Request,car_id: int,csrf: str=Form(...),action: str=Form(...),return_to: str=Form('/compare')):
        require_csrf(request,csrf)
        ids=compare_ids(request)
        if action=='add':
            with db() as c:
                if not available(c,car_id):raise HTTPException(404,'ประกาศนี้ไม่เปิดให้เปรียบเทียบ')
            if car_id not in ids:
                if len(ids)>=3:return redirect('/compare?full=1')
                ids.append(car_id)
        elif action=='remove':ids=[key for key in ids if key!=car_id]
        else:raise HTTPException(400,'คำสั่งไม่ถูกต้อง')
        response=redirect(return_path(return_to,car_id))
        response.set_cookie('compare',','.join(map(str,ids)),httponly=True,samesite='lax',max_age=30*86400,secure=request.url.scheme=='https')
        return response

    @app.get('/admin/data-quality')
    def quality(request: Request):
        admin(request)
        with db() as c:
            issues=c.execute("SELECT id,brand,model,year,mileage,price,description,image FROM cars WHERE trim(brand)='' OR trim(model)='' OR year<1980 OR year>? OR mileage<0 OR mileage>2000000 OR price<1000 OR price>100000000 OR trim(description)='' OR image='' ORDER BY id DESC LIMIT 100",(datetime.now().year+1,)).fetchall()
            duplicates=c.execute("SELECT MIN(id) AS id,GROUP_CONCAT(id) AS ids,brand,model,user_id,year,mileage,price,COUNT(*) AS count FROM cars GROUP BY user_id,lower(trim(brand)),lower(trim(model)),lower(trim(trim)),year,mileage,price HAVING COUNT(*)>1 LIMIT 50").fetchall()
            sources=c.execute("SELECT source,COUNT(*) AS total,SUM(is_active) AS active,MAX(collected_at) AS latest,SUM(CASE WHEN trim(source_url)='' THEN 1 ELSE 0 END) AS missing_url FROM comparables GROUP BY source ORDER BY source").fetchall()
            real=c.execute("SELECT COUNT(*) FROM comparables WHERE is_active=1 AND lower(trim(source)) NOT IN ('demo','sample','ตัวอย่าง') AND source_url!=''").fetchone()[0]
            demo=c.execute("SELECT COUNT(*) FROM comparables WHERE is_active=1 AND lower(trim(source)) IN ('demo','sample','ตัวอย่าง')").fetchone()[0]
        rows=[]
        for car in issues:
            notes=[]
            try:vehicle(dict(car,trim=''))
            except ValueError as error:notes.append(str(error))
            if not car['description'].strip():notes.append('ยังไม่มีรายละเอียด')
            if not car['image']:notes.append('ยังไม่มีรูปหลัก')
            rows.append(dict(car=car,notes=notes))
        return page(request,'data_quality.html',issues=rows,duplicates=duplicates,sources=sources,real=real,demo=demo)

    @app.get('/admin/cars-transfer')
    def transfer(request: Request):
        admin(request)
        return page(request,'cars_transfer.html')

    @app.get('/admin/cars-transfer/{file}')
    def car_export(request: Request,file: str):
        admin(request)
        if file not in ('template.csv','template.xlsx','export.csv','export.xlsx'):raise HTTPException(404)
        columns=CAR_COLUMNS if file.startswith('template') else ['id','user_id',*CAR_COLUMNS,'is_visible','review_status']
        rows=[]
        if file.startswith('export'):
            with db() as c:rows=[list(row) for row in c.execute('SELECT '+','.join(columns)+' FROM cars ORDER BY id')]
        xlsx=file.endswith('.xlsx')
        data=export_xlsx(columns,rows) if xlsx else export_csv(columns,rows)
        return Response(data,media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if xlsx else 'text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="cars-'+file+'"'})

    @app.get('/admin/comparables/template.xlsx')
    def comparable_template(request: Request):
        admin(request)
        return Response(export_xlsx(COMPARABLE_COLUMNS,[]),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="comparables-template.xlsx"'})

    @app.get('/admin/comparables/export.xlsx')
    def comparable_export(request: Request):
        admin(request)
        columns=['id',*COMPARABLE_COLUMNS,'collected_at','is_active']
        with db() as c:rows=[list(row) for row in c.execute('SELECT '+','.join(columns)+' FROM comparables ORDER BY id')]
        return Response(export_xlsx(columns,rows),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="comparables.xlsx"'})

    @app.post('/admin/cars-transfer/preview')
    async def car_preview(request: Request,csrf: str=Form(...),authorized: str=Form(''),file: UploadFile=File(...)):
        user=admin(request);require_csrf(request,csrf)
        if authorized!='yes':raise HTTPException(400,'กรุณายืนยันสิทธิ์ลงประกาศรถในไฟล์นี้')
        raw=await file.read(2*1024*1024+1)
        try:rows=spreadsheet_rows(raw,file.filename or '',set(CAR_COLUMNS)-{'trim','description'})
        except ValueError as error:return page(request,'admin_import_error.html',message=str(error))
        accepted=[];errors=[];skipped=0;seen=set()
        with db() as c:
            for number,row in rows:
                try:
                    data=vehicle(row)
                    key=tuple(str(data[k]).lower() for k in CAR_COLUMNS[:6])
                    if key in seen or car_duplicate(c,data,user['id']):skipped+=1;continue
                    seen.add(key);accepted.append(data)
                except ValueError as error:errors.append(dict(line=number,message=str(error)))
            token=secrets.token_urlsafe(32)
            c.execute('INSERT INTO admin_imports(token,actor_id,rows_json,expires_at,kind) VALUES(?,?,?,?,?)',(token,user['id'],json.dumps(accepted,ensure_ascii=False),(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),'cars'))
        return page(request,'cars_import.html',accepted=accepted[:20],accepted_count=len(accepted),errors=errors[:50],error_count=len(errors),skipped=skipped,token=token)

    @app.post('/admin/cars-transfer/commit')
    def car_commit(request: Request,csrf: str=Form(...),token: str=Form(...)):
        user=admin(request);require_csrf(request,csrf)
        inserted=skipped=0
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            staged=c.execute("SELECT * FROM admin_imports WHERE token=? AND actor_id=? AND kind='cars' AND used=0 AND expires_at>?",(token,user['id'],datetime.now(timezone.utc).isoformat())).fetchone()
            if not staged:raise HTTPException(400,'รายการนำเข้าหมดอายุ ถูกใช้แล้ว หรือไม่ใช่ของบัญชีนี้')
            for row in json.loads(staged['rows_json']):
                data=vehicle(row)
                if car_duplicate(c,data,user['id']):skipped+=1;continue
                cursor=c.execute('INSERT INTO cars(brand,model,trim,year,mileage,price,description,user_id) VALUES(?,?,?,?,?,?,?,?)',(*[data[k] for k in CAR_COLUMNS],user['id']))
                current=c.execute('SELECT * FROM cars WHERE id=?',(cursor.lastrowid,)).fetchone()
                record(c,user,'นำเข้าประกาศรถ','cars',cursor.lastrowid,None,current);inserted+=1
            c.execute('UPDATE admin_imports SET used=1 WHERE token=?',(token,))
        return page(request,'cars_import_done.html',inserted=inserted,skipped=skipped)
