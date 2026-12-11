import os, sqlite3, hashlib, hmac, secrets, statistics, uuid, logging, smtplib, ssl
from email.message import EmailMessage
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('AUTOVALUE_DATA_DIR', str(ROOT))).resolve()
DATA.mkdir(parents=True,exist_ok=True)
DB = DATA / 'autovalue.db'
UPLOAD = (DATA/'uploads') if DATA != ROOT else ROOT/'static'/'uploads'
MODELS = (DATA/'models') if DATA != ROOT else ROOT/'static'/'models'
MODELS.mkdir(parents=True,exist_ok=True)
SITE_URL = os.environ.get('SITE_URL','').rstrip('/')
from urllib.parse import urlsplit, urlencode
if SITE_URL:
    parsed=urlsplit(SITE_URL)
    if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise RuntimeError('SITE_URL must be an origin, e.g. https://your-domain.com')
INDEXING = os.environ.get('ALLOW_INDEXING') == '1' and SITE_URL.startswith('https://')
SECURE_COOKIES = os.environ.get('SECURE_COOKIES') == '1'
MEDIA_LIMIT_BYTES = 512 * 1024 * 1024
MEDIA_RESERVE_BYTES = 256 * 1024 * 1024
logger = logging.getLogger(__name__)

def media_file(url):
    name=Path(url).name
    return (UPLOAD/name) if url.startswith('/static/uploads/') else MODELS/name
UPLOAD.mkdir(parents=True, exist_ok=True)
app = FastAPI(title='AutoValue')
app.mount('/static/uploads', StaticFiles(directory=UPLOAD), name='uploads')
app.mount('/static/models', StaticFiles(directory=MODELS), name='models')
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
templates = Jinja2Templates(directory=str(ROOT/'templates'))

@contextmanager
def db():
    conn=sqlite3.connect(DB)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        yield conn
        conn.commit()
    finally: conn.close()

def init():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS password_reset_codes(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, salt TEXT NOT NULL, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS password_reset_requests(id INTEGER PRIMARY KEY, email_hash TEXT NOT NULL, ip_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS password_reset_requests_email_time ON password_reset_requests(email_hash,created_at);
        CREATE INDEX IF NOT EXISTS password_reset_requests_ip_time ON password_reset_requests(ip_hash,created_at);
        CREATE TABLE IF NOT EXISTS cars(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, brand TEXT NOT NULL, model TEXT NOT NULL, trim TEXT DEFAULT '', year INTEGER NOT NULL, mileage INTEGER NOT NULL, price INTEGER NOT NULL, description TEXT DEFAULT '', accident_free INTEGER NOT NULL DEFAULT 0, original_paint INTEGER NOT NULL DEFAULT 0, inspected INTEGER NOT NULL DEFAULT 0, image TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS comparables(id INTEGER PRIMARY KEY, brand TEXT NOT NULL, model TEXT NOT NULL, trim TEXT DEFAULT '', year INTEGER NOT NULL, mileage INTEGER NOT NULL, price INTEGER NOT NULL, source TEXT NOT NULL, source_url TEXT DEFAULT '', collected_at TEXT DEFAULT CURRENT_TIMESTAMP);
        ''')
init()

# Additive migration: existing listings and accounts stay intact.
def migrate_details():
    import sqlite3
    backup = DATA / 'backups'
    with sqlite3.connect(DB) as source:
        columns = {r[1] for r in source.execute('PRAGMA table_info(cars)')}
        if 'specs' not in columns or 'model_path' not in columns:
            backup.mkdir(exist_ok=True)
            target = backup / ('before_details_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '_' + uuid.uuid4().hex[:8] + '.db')
            with sqlite3.connect(target) as dest:
                source.backup(dest)
                if dest.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise RuntimeError('Database backup verification failed')
    with db() as c:
        for column in ('specs', 'model_path'):
            if column not in columns:
                c.execute(f"ALTER TABLE cars ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        c.execute('CREATE TABLE IF NOT EXISTS car_photos(id INTEGER PRIMARY KEY, car_id INTEGER NOT NULL REFERENCES cars(id) ON DELETE CASCADE, path TEXT NOT NULL)')
migrate_details()

def migrate_admin():
    with db() as c:
        user_columns = {r[1] for r in c.execute('PRAGMA table_info(users)')}
        car_columns = {r[1] for r in c.execute('PRAGMA table_info(cars)')}
    if 'is_admin' not in user_columns or 'review_status' not in car_columns:
        from database_backup import backup
        backup(DB, label='before_admin')
        with db() as c:
            if 'is_admin' not in user_columns:
                c.execute('ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0 CHECK(is_admin IN (0,1))')
            if 'review_status' not in car_columns:
                c.execute("ALTER TABLE cars ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN ('pending','reviewed'))")
migrate_admin()
from admin_support import migrate as migrate_admin_suite, record as audit_record
migrate_admin_suite(db, DB)

def password_hash(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,260000)
    return salt.hex()+':'+digest.hex()

def verify_password(password, stored):
    try:
        salt,digest=stored.split(':')
        actual=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),260000)
        return hmac.compare_digest(actual,bytes.fromhex(digest))
    except (ValueError,TypeError): return False

def smtp_settings():
    host=os.environ.get('SMTP_HOST','').strip()
    sender=os.environ.get('SMTP_FROM',os.environ.get('SMTP_USER','')).strip()
    username=os.environ.get('SMTP_USER','').strip()
    password=os.environ.get('SMTP_PASSWORD','')
    try: port=int(os.environ.get('SMTP_PORT','587'))
    except ValueError as exc: raise RuntimeError('SMTP_PORT must be an integer') from exc
    use_ssl=os.environ.get('SMTP_USE_SSL','0')=='1'
    if not host or not sender or not 1<=port<=65535 or bool(username)!=bool(password):
        raise RuntimeError('Password reset email is not configured')
    return {'host':host,'port':port,'sender':sender,'username':username,'password':password,'use_ssl':use_ssl}

def send_password_reset_email(email, code, settings):
    message=EmailMessage()
    message['Subject']='รหัส OTP สำหรับตั้งรหัสผ่าน AutoValue'
    message['From']=settings['sender']
    message['To']=email
    message.set_content(f'รหัส OTP สำหรับตั้งรหัสผ่าน AutoValue คือ {code}\nรหัสนี้ใช้ได้ 10 นาที และใช้ได้ครั้งเดียว หากคุณไม่ได้ร้องขอ สามารถละเว้นอีเมลนี้ได้')
    context=ssl.create_default_context()
    smtp_class=smtplib.SMTP_SSL if settings['use_ssl'] else smtplib.SMTP
    with smtp_class(settings['host'],settings['port'],timeout=10,context=context) if settings['use_ssl'] else smtp_class(settings['host'],settings['port'],timeout=10) as server:
        if not settings['use_ssl']:
            server.starttls(context=context)
        if settings['username']:
            server.login(settings['username'],settings['password'])
        server.send_message(message)

def reset_request_rate_limited(connection, email_hash, ip_hash, now):
    recent=(now-timedelta(hours=1)).isoformat()
    oldest=(now-timedelta(days=1)).isoformat()
    connection.execute('DELETE FROM password_reset_requests WHERE created_at<?',(oldest,))
    email_rows=connection.execute('SELECT created_at FROM password_reset_requests WHERE email_hash=? AND created_at>=? ORDER BY created_at DESC',(email_hash,recent)).fetchall()
    ip_count=connection.execute('SELECT COUNT(*) FROM password_reset_requests WHERE ip_hash=? AND created_at>=?',(ip_hash,recent)).fetchone()[0]
    if len(email_rows)>=3 or ip_count>=10:
        return True
    return bool(email_rows and now-datetime.fromisoformat(email_rows[0]['created_at'])<timedelta(seconds=60))

def verify_reset_code(email, code, new_password, now=None):
    if len(new_password)<8 or len(new_password)>1024 or len(code)!=6 or not code.isascii() or not code.isdigit():
        return False
    now=now or datetime.now(timezone.utc)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT users.id,password_reset_codes.salt,password_reset_codes.code_hash,password_reset_codes.expires_at,password_reset_codes.attempts FROM users JOIN password_reset_codes ON users.id=password_reset_codes.user_id WHERE users.email=? AND users.is_active=1',(email,)).fetchone()
        if not row:
            return False
        if datetime.fromisoformat(row['expires_at'])<=now or row['attempts']>=5:
            c.execute('DELETE FROM password_reset_codes WHERE user_id=?',(row['id'],))
            return False
        digest=hashlib.pbkdf2_hmac('sha256',code.encode(),bytes.fromhex(row['salt']),200000).hex()
        if not hmac.compare_digest(digest,row['code_hash']):
            attempts=row['attempts']+1
            if attempts>=5:
                c.execute('DELETE FROM password_reset_codes WHERE user_id=?',(row['id'],))
            else:
                c.execute('UPDATE password_reset_codes SET attempts=? WHERE user_id=?',(attempts,row['id']))
            return False
        c.execute('UPDATE users SET password_hash=? WHERE id=?',(password_hash(new_password),row['id']))
        c.execute('DELETE FROM sessions WHERE user_id=?',(row['id'],))
        c.execute('DELETE FROM password_reset_codes WHERE user_id=?',(row['id'],))
    return True

def user_for(request):
    token=request.cookies.get('session')
    if not token: return None
    th=hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        return c.execute('SELECT users.id, users.name, users.email, users.is_admin, users.is_active FROM users JOIN sessions ON users.id=sessions.user_id WHERE users.is_active=1 AND sessions.token_hash=? AND sessions.expires_at>?',(th,datetime.now(timezone.utc).isoformat())).fetchone()

def csrf_token(request):
    token=request.cookies.get('csrf')
    return token if token and len(token)==64 else secrets.token_hex(32)

def page(request,name,**kwargs):
    token=csrf_token(request)
    car=kwargs.get('car')
    titles={'index.html':'AutoValue | ค้นหารถมือสองและประเมินราคา','estimate.html':'ประเมินราคารถมือสอง | AutoValue','dashboard.html':'รถของฉัน | AutoValue','auth.html':'บัญชีผู้ใช้ | AutoValue','media.html':'จัดการรูปและ 3D | AutoValue','car_form.html':'จัดการประกาศรถ | AutoValue','finance.html':'คำนวณค่าผ่อนรถและงบ First Jobber | AutoValue'}
    titles.update({'price_references.html':'ข้อมูลราคาอ้างอิง Altis | AutoValue','favorites.html':'รายการโปรด | AutoValue','compare.html':'เปรียบเทียบรถ | AutoValue','data_quality.html':'ตรวจคุณภาพข้อมูล | AutoValue','cars_transfer.html':'นำเข้าและส่งออกรถ | AutoValue','cars_import.html':'ตรวจไฟล์นำเข้ารถ | AutoValue','cars_import_done.html':'ผลนำเข้ารถ | AutoValue'})
    title=titles.get(name,'จัดการระบบ | AutoValue' if name.startswith('admin') else 'AutoValue')
    description='ค้นหาประกาศรถมือสอง ดูรายละเอียด ภาพถ่าย และโมเดล 3D เมื่อมีข้อมูล พร้อมระบบประเมินราคา ข้อมูล DEMO ใช้สาธิตเท่านั้น'
    public=name in ('index.html','estimate.html','detail.html','finance.html')
    if name=='detail.html' and car:
        title=f"{car['brand']} {car['model']} {car['trim']} ปี {car['year']} | AutoValue"
        description=f"{car['brand']} {car['model']} ปี {car['year']} ระยะทาง {car['mileage']:,} กม. ราคาเสนอขาย {car['price']:,} บาท ดูรายละเอียดและภาพของประกาศ"
        if car['seller_email']=='demo@autovalue.example':
            public=False
            description='ประกาศรถสมมติ DEMO สำหรับทดลอง AutoValue ไม่ใช่รถขายจริงหรือราคาตลาด'
    canonical=(SITE_URL+request.url.path) if SITE_URL and public else ''
    noindex=not (INDEXING and public) or bool(request.url.query)
    current_user=user_for(request)
    from features_routes import compare_ids
    with db() as c:
        favorite_ids={row[0] for row in c.execute('SELECT car_id FROM favorites WHERE user_id=?',(current_user['id'],))} if current_user else set()
    response=templates.TemplateResponse(request,name,{'favorite_ids':favorite_ids,'comparison_ids':compare_ids(request),'user':current_user,'csrf':token,'seo_title':title,'seo_description':description,'canonical':canonical,'robots':'noindex,follow' if noindex else 'index,follow','google_verification':os.environ.get('GOOGLE_SITE_VERIFICATION',''),**kwargs})
    if noindex: response.headers['X-Robots-Tag']='noindex, follow'
    response.headers['Cache-Control']='private, no-store'
    if request.cookies.get('csrf')!=token:
        response.set_cookie('csrf',token,httponly=True,samesite='lax',secure=SECURE_COOKIES)
    return response

def require_csrf(request, value):
    cookie=request.cookies.get('csrf')
    if not cookie or not hmac.compare_digest(cookie,value): raise HTTPException(403,'Invalid CSRF token')

def require_user(request):
    user=user_for(request)
    if not user: raise HTTPException(401,'Please sign in')
    return user

def redirect(path): return RedirectResponse(path,status_code=303)

SEARCH_SORTS={
    'newest':('ใหม่ล่าสุด','cars.id DESC'),
    'price_asc':('ราคา ต่ำไปสูง','cars.price ASC, cars.id DESC'),
    'price_desc':('ราคา สูงไปต่ำ','cars.price DESC, cars.id DESC'),
    'year_desc':('ปี ใหม่ไปเก่า','cars.year DESC, cars.id DESC'),
    'mileage_asc':('เลขไมล์ น้อยไปมาก','cars.mileage ASC, cars.id DESC'),
}

@app.get('/')
def home(request:Request,q:str='',brand:str='',max_price:str='',sort:str='newest'):
    sort=sort if sort in SEARCH_SORTS else 'newest'
    budget,error=parse_budget(max_price)
    sql='SELECT cars.*, users.name AS seller FROM cars JOIN users ON users.id=cars.user_id WHERE cars.is_visible=1 AND users.is_active=1'
    args=[]
    for term in q.split()[:12]:
        sql+=" AND (cars.brand || ' ' || cars.model || ' ' || cars.trim) LIKE ? ESCAPE '\\'"
        args.append('%'+term.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
    if brand: sql+=' AND cars.brand=?';args.append(brand)
    if budget>0: sql+=' AND cars.price<=?';args.append(budget)
    sql+=' ORDER BY '+SEARCH_SORTS[sort][1]+' LIMIT 100'
    with db() as c: cars=c.execute(sql,args).fetchall()
    return page(request,'index.html',cars=[] if error else cars,q=q,brand=brand,max_price=max_price,error=error,sort=sort,sort_options=SEARCH_SORTS,**search_controls(q,brand,max_price,sort))

def parse_budget(value):
    value=str(value).strip()
    if not value: return 0,''
    if not value.isascii() or not value.isdigit() or len(value)>9 or int(value)>100000000:
        return 0,'กรุณากรอกงบเป็นจำนวนเต็มตั้งแต่ 0 ถึง 100,000,000 บาท หรือเว้นว่างเพื่อไม่จำกัดงบ'
    return int(value),''


def search_controls(q: str, brand: str, max_price: str, sort: str) -> dict:
    values={'q':q,'brand':brand,'max_price':max_price,'sort':sort}
    budget,error=parse_budget(max_price)
    filters=[]
    for key,label in [('q','ชื่อรถ'),('brand','ยี่ห้อ'),('max_price','งบ')]:
        value=values[key]
        if not value.strip() or (key=='max_price' and not error and budget==0):continue
        caption=f'ไม่เกิน {budget:,} บาท' if key=='max_price' and not error else f'{label}: {value}'
        remaining={k:v for k,v in values.items() if k!=key and v}
        filters.append({'key':key,'label':caption,'remove_url':'/?'+urlencode(remaining)})
    return {'active_filters':filters,'clear_filters_url':'/?'+urlencode({'sort':sort})}


def safe_next(value):
    import re
    return value if re.fullmatch(r'/(?:favorites|compare|dashboard|garage|cars/[1-9][0-9]*)',value or '') else '/dashboard'


def auth_page(request,mode,error='',target=None,email='',info=''):
    target=safe_next(target if target is not None else request.query_params.get('next',''))
    return page(request,'auth.html',mode=mode,error=error,info=info,next_target=target,email=email)


@app.get('/register')
def register_page(request:Request): return auth_page(request,'register')
@app.post('/register')
def register(request:Request,name:str=Form(...),email:str=Form(...),password:str=Form(...),csrf:str=Form(...),next:str=Form('')):
    require_csrf(request,csrf)
    email=email.strip().lower();name=name.strip()
    if not name or '@' not in email or len(password)<8: return auth_page(request,'register',target=next,email=email,error='กรอกข้อมูลให้ถูกต้อง รหัสผ่านอย่างน้อย 8 ตัวอักษร')
    try:
        with db() as c: c.execute('INSERT INTO users(name,email,password_hash) VALUES(?,?,?)',(name,email,password_hash(password)))
    except sqlite3.IntegrityError: return auth_page(request,'register',target=next,email=email,error='อีเมลนี้มีผู้ใช้งานแล้ว')
    return redirect('/login?'+urlencode({'next':safe_next(next)}))
@app.get('/login')
def login_page(request:Request):
    info='เปลี่ยนรหัสผ่านแล้ว กรุณาเข้าสู่ระบบด้วยรหัสผ่านใหม่' if request.query_params.get('reset')=='1' else ''
    return auth_page(request,'login',info=info)
@app.post('/login')
def login(request:Request,email:str=Form(...),password:str=Form(...),csrf:str=Form(...),next:str=Form('')):
    require_csrf(request,csrf)
    with db() as c:
        user=c.execute('SELECT * FROM users WHERE email=?',(email.strip().lower(),)).fetchone()
        if not user or not user['is_active'] or not verify_password(password,user['password_hash']): return auth_page(request,'login',target=next,email=email,error='อีเมลหรือรหัสผ่านไม่ถูกต้อง')
        token=secrets.token_urlsafe(32)
        c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user['id'],(datetime.now(timezone.utc)+timedelta(days=7)).isoformat()))
    response=redirect(safe_next(next))
    response.set_cookie('session',token,httponly=True,samesite='lax',secure=SECURE_COOKIES,max_age=604800)
    return response

@app.get('/forgot-password')
def forgot_password_page(request:Request): return auth_page(request,'forgot')

@app.post('/forgot-password')
def forgot_password(request:Request,email:str=Form(...),csrf:str=Form(...)):
    require_csrf(request,csrf)
    email=email.strip().lower()
    if len(email)>254 or '@' not in email:
        return auth_page(request,'forgot',email=email,error='กรุณากรอกอีเมลที่ถูกต้อง')
    try:
        settings=smtp_settings()
    except RuntimeError:
        logger.exception('Password reset email configuration is invalid')
        return auth_page(request,'forgot',email=email,error='ระบบส่งอีเมลยังไม่พร้อมใช้งาน กรุณาลองใหม่ภายหลัง')
    now=datetime.now(timezone.utc)
    email_hash=hashlib.sha256(email.encode()).hexdigest()
    client_ip=request.client.host if request.client else 'unknown'
    ip_hash=hashlib.sha256(client_ip.encode()).hexdigest()
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if reset_request_rate_limited(c,email_hash,ip_hash,now):
            return auth_page(request,'forgot',email=email,error='มีคำขอมากเกินไป กรุณารอสักครู่แล้วลองใหม่')
        c.execute('INSERT INTO password_reset_requests(email_hash,ip_hash,created_at) VALUES(?,?,?)',(email_hash,ip_hash,now.isoformat()))
        user=c.execute('SELECT id FROM users WHERE email=? AND is_active=1',(email,)).fetchone()
        if user:
            code=f'{secrets.randbelow(1000000):06d}'
            salt=secrets.token_bytes(16)
            code_hash=hashlib.pbkdf2_hmac('sha256',code.encode(),salt,200000).hex()
            c.execute('INSERT OR REPLACE INTO password_reset_codes(user_id,salt,code_hash,expires_at,attempts,created_at) VALUES(?,?,?,?,0,?)',(user['id'],salt.hex(),code_hash,(now+timedelta(minutes=10)).isoformat(),now.isoformat()))
            user_id=user['id']
        else:
            code=None
            user_id=None
    if code is not None:
        try:
            send_password_reset_email(email,code,settings)
        except (OSError,RuntimeError,ValueError,smtplib.SMTPException):
            logger.exception('Password reset email delivery failed')
            with db() as c: c.execute('DELETE FROM password_reset_codes WHERE user_id=?',(user_id,))
            return auth_page(request,'forgot',email=email,error='ส่งอีเมลไม่สำเร็จ กรุณาลองใหม่ภายหลัง')
    return auth_page(request,'reset',email=email,info='หากอีเมลนี้มีบัญชี เราจะส่งรหัส OTP ไปให้ รหัสมีอายุ 10 นาที')

@app.post('/reset-password')
def reset_password(request:Request,email:str=Form(...),otp:str=Form(...),new_password:str=Form(...),csrf:str=Form(...)):
    require_csrf(request,csrf)
    email=email.strip().lower()
    if len(new_password)<8 or len(new_password)>1024:
        return auth_page(request,'reset',email=email,error='รหัสผ่านใหม่ต้องมีความยาว 8 ถึง 1,024 ตัวอักษร')
    if not verify_reset_code(email,otp,new_password):
        return auth_page(request,'reset',email=email,error='OTP ไม่ถูกต้องหรือหมดอายุ กรุณาขอรหัสใหม่')
    return redirect('/login?reset=1')

@app.post('/logout')
def logout(request:Request,csrf:str=Form(...)):
    require_csrf(request,csrf)
    token=request.cookies.get('session','')
    with db() as c: c.execute('DELETE FROM sessions WHERE token_hash=?',(hashlib.sha256(token.encode()).hexdigest(),))
    response=redirect('/');response.delete_cookie('session');return response

@app.get('/dashboard')
def dashboard(request:Request):
    user=require_user(request)
    with db() as c: cars=c.execute('SELECT * FROM cars WHERE user_id=? ORDER BY id DESC',(user['id'],)).fetchall()
    return page(request,'dashboard.html',cars=cars)

@app.get('/cars/new')
def new_car(request:Request):
    require_user(request)
    return page(request,'car_form.html',car=None,error='')
@app.get('/cars/{car_id}/edit')
def edit_car(request:Request,car_id:int):
    user=require_user(request)
    with db() as c: car=c.execute('SELECT * FROM cars WHERE id=? AND user_id=?',(car_id,user['id'])).fetchone()
    if not car: raise HTTPException(404)
    return page(request,'car_form.html',car=car,error='')

def write_media(folder, data, suffix):
    # Retained files stay usable by backups and count against the same budget.
    path = folder / (uuid.uuid4().hex + suffix)
    created = False
    try:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            used = 0
            for directory in (UPLOAD, MODELS):
                for existing in directory.iterdir():
                    try:
                        if existing.is_file():
                            used += existing.stat().st_size
                    except FileNotFoundError:
                        pass  # Another request may have removed its failed upload.
            if used + len(data) > MEDIA_LIMIT_BYTES:
                raise HTTPException(413, 'พื้นที่รูปภาพและโมเดลรวมถึงไฟล์ย้อนหลังครบ 512 MB แล้ว กรุณาติดต่อผู้ดูแลระบบ')
            if shutil.disk_usage(folder).free - len(data) < MEDIA_RESERVE_BYTES:
                raise HTTPException(507, 'พื้นที่ว่างไม่พอ ต้องสำรองอย่างน้อย 256 MB สำหรับฐานข้อมูลและชุดสำรอง')
            with path.open('xb') as output:
                created = True
                output.write(data)
    except BaseException:
        if created:
            path.unlink(missing_ok=True)
        raise
    return path


async def save_image(image):
    if not image or not image.filename: return ''
    data=await image.read(5*1024*1024+1)
    if len(data)>5*1024*1024: raise HTTPException(400,'รูปภาพต้องไม่เกิน 5 MB')
    ext={b'\xff\xd8\xff':'.jpg',b'\x89PNG\r\n\x1a\n':'.png',b'RIFF':'.webp'}
    suffix=next((e for magic,e in ext.items() if data.startswith(magic)),None)
    if suffix=='.webp' and data[8:12]!=b'WEBP': suffix=None
    if not suffix: raise HTTPException(400,'รองรับ JPG PNG WEBP เท่านั้น')
    path=write_media(UPLOAD,data,suffix)
    return '/static/uploads/'+path.name

@app.post('/cars/save')
async def save_car(request:Request,csrf:str=Form(...),car_id:int=Form(0),brand:str=Form(...),model:str=Form(...),trim:str=Form(''),year:int=Form(...),mileage:int=Form(...),price:int=Form(...),description:str=Form(''),accident_free:bool=Form(False),original_paint:bool=Form(False),image:UploadFile|None=File(None),duplicate_ack:bool=Form(False)):
    require_csrf(request,csrf);user=require_user(request)
    from data_tools import vehicle,car_duplicate
    submitted=dict(id=car_id,brand=brand,model=model,trim=trim,year=year,mileage=mileage,price=price,description=description,accident_free=accident_free,original_paint=original_paint)
    try:data=vehicle(submitted)
    except ValueError as error:return page(request,'car_form.html',car=submitted,error=str(error))
    new_image=''
    try:
        with db() as c:
            old=c.execute('SELECT * FROM cars WHERE id=? AND user_id=?',(car_id,user['id'])).fetchone() if car_id else None
            if car_id and not old: raise HTTPException(404)
            duplicate=car_duplicate(c,data,user['id'],car_id)
            if duplicate and not duplicate_ack:
                return page(request,'car_form.html',car=submitted,error='พบประกาศของคุณที่มีข้อมูลตรงกัน #'+str(duplicate['id'])+' กรุณาตรวจสอบหรือยืนยันว่าเป็นรถคนละคัน',duplicate_warning=True)
            new_image=await save_image(image)
            img=new_image
            if not img and old: img=old['image']
            vals=(brand.strip(),model.strip(),trim.strip(),year,mileage,price,description[:3000],int(accident_free),int(original_paint),img)
            if old:
                c.execute("UPDATE cars SET brand=?,model=?,trim=?,year=?,mileage=?,price=?,description=?,accident_free=?,original_paint=?,image=?,inspected=0,review_status='pending' WHERE id=? AND user_id=?",(*vals,car_id,user['id']))
            else:
                c.execute('INSERT INTO cars(brand,model,trim,year,mileage,price,description,accident_free,original_paint,image,user_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(*vals,user['id']))
            saved_id=car_id or c.execute('SELECT last_insert_rowid()').fetchone()[0]
            current=c.execute('SELECT * FROM cars WHERE id=?',(saved_id,)).fetchone()
            audit_record(c,user,'แก้ไขประกาศ' if old else 'เพิ่มประกาศ','cars',saved_id,old,current)
    except BaseException:
        if new_image: media_file(new_image).unlink(missing_ok=True)
        raise
    return redirect('/dashboard')

@app.post('/cars/{car_id}/delete')
def delete_car(request:Request,car_id:int,csrf:str=Form(...)):
    require_csrf(request,csrf);user=require_user(request)
    with db() as c:
        old=c.execute('SELECT * FROM cars WHERE id=? AND user_id=?',(car_id,user['id'])).fetchone()
        if old:
            audit_record(c,user,'ลบประกาศ','cars',car_id,old,None)
            c.execute('DELETE FROM cars WHERE id=? AND user_id=?',(car_id,user['id']))
    return redirect('/dashboard')

@app.get('/cars/{car_id}')
def car_detail(request:Request,car_id:int):
    with db() as c: car=c.execute('SELECT cars.*, users.name AS seller,users.email AS seller_email FROM cars JOIN users ON users.id=cars.user_id WHERE cars.id=?',(car_id,)).fetchone()
    if not car: raise HTTPException(404)
    viewer=user_for(request)
    with db() as c: active=c.execute('SELECT is_active FROM users WHERE id=?',(car['user_id'],)).fetchone()[0]
    if (not car['is_visible'] or not active) and not (viewer and (viewer['is_admin'] or viewer['id']==car['user_id'])):
        raise HTTPException(404, 'ประกาศนี้ไม่เปิดให้เข้าชม')
    with db() as c: photos=c.execute('SELECT * FROM car_photos WHERE car_id=? ORDER BY id',(car_id,)).fetchall()
    import json
    try:specs=json.loads(car['specs'] or '{}')
    except (ValueError,TypeError):specs={}
    if not isinstance(specs,dict):specs={}
    return page(request,'detail.html',car=car,photos=photos,specs=specs)

@app.get('/estimate')
def estimate_page(request:Request): return page(request,'estimate.html')
@app.get('/api/estimate')
def estimate(brand:str,model:str,year:int,mileage:int,trim:str=''):
    if not brand.strip() or not model.strip() or not 1980<=year<=datetime.now().year+1 or not 0<=mileage<=2000000:
        raise HTTPException(400,'Invalid vehicle')
    with db() as c:
        rows=c.execute('SELECT * FROM comparables WHERE is_active=1 AND lower(trim(brand))=lower(?) AND lower(trim(model))=lower(?) AND year BETWEEN ? AND ? ORDER BY abs(year-?), id DESC LIMIT 300',
                       (brand.strip(),model.strip(),year-3,year+3,year)).fetchall()
    # Do not blend illustrative samples with actual imported listings.
    real=[r for r in rows if r['source'].strip().lower() not in ('demo','sample','ตัวอย่าง')]
    rows=real if real else rows
    target_trim=' '.join(trim.lower().split())
    if target_trim:
        matching=[r for r in rows if ' '.join(r['trim'].lower().split())==target_trim]
        if len(matching)>=3: rows=matching
        else:
            return {'available':False,'count':len(matching),'message':'ข้อมูลรุ่นย่อยนี้ไม่เพียงพอ (ต้องมีอย่างน้อย 3 รายการ) เพื่อไม่ให้เทียบกับรุ่นย่อยที่ราคาต่างกัน'}
    # Deduplicate source URLs (or fallback to identical vehicle characteristics).
    unique={}
    for r in rows:
        key=r['source_url'].strip() or (r['source'].lower(),r['brand'].lower(),r['model'].lower(),r['trim'].lower(),r['year'],r['mileage'],r['price'])
        unique.setdefault(key,r)
    rows=list(unique.values())
    if len(rows)<3:
        return {'available':False,'count':len(rows),'message':'ข้อมูลรถเทียบเคียงไม่เพียงพอ (ต้องมีอย่างน้อย 3 รายการ) กรุณานำเข้าข้อมูลราคาที่ได้รับอนุญาต'}
    adjusted=[]
    for r in rows:
        year_factor=max(0.5,1+0.065*(year-r['year']))
        mileage_factor=max(0.6,1+0.0000015*(r['mileage']-mileage))
        adjusted.append(r['price']*year_factor*mileage_factor)
    # Trim extremes for larger datasets to reduce outlier influence.
    ordered=sorted(adjusted)
    cleaned=ordered[max(0,int(len(ordered)*.1)):len(ordered)-int(len(ordered)*.1)] if len(ordered)>=10 else ordered
    midpoint=round(statistics.median(cleaned)/1000)*1000
    spread=(max(cleaned)-min(cleaned))/midpoint if midpoint else 0
    confidence='สูง' if len(rows)>=20 and spread<0.25 else 'ปานกลาง' if len(rows)>=8 and spread<0.45 else 'ต่ำ'
    return {'available':True,'count':len(rows),'median':midpoint,'suggested_low':round(midpoint*.96/1000)*1000,
            'suggested_high':round(midpoint*1.04/1000)*1000,'confidence':confidence,
            'is_demo':not bool(real),'data_type':'ข้อมูลสาธิต' if not real else 'ข้อมูลนำเข้า (ต้องตรวจสอบแหล่งที่มาและสิทธิ์การใช้งาน)',
            'method':'Comparable asking prices: same brand/model/trim, year ±3, mileage adjustment, median; not a trained AI or sold prices',
            'sources':[{'source':r['source'],'url':r['source_url'],'price':r['price'],'year':r['year'],
                        'mileage':r['mileage'],'trim':r['trim'],'collected_at':r['collected_at']} for r in rows[:30]]}


# Owner-only media and extended vehicle details.
def owned_car(request, car_id):
    user = require_user(request)
    with db() as c:
        car = c.execute('SELECT * FROM cars WHERE id=? AND user_id=?',(car_id,user['id'])).fetchone()
    if not car:
        raise HTTPException(404, 'ไม่พบรถของคุณ')
    return car

@app.get('/garage')
def garage(request: Request):
    return dashboard(request)

@app.get('/cars/{car_id}/media')
def media_page(request: Request, car_id: int):
    import json
    car = owned_car(request, car_id)
    with db() as c:
        photos = c.execute('SELECT * FROM car_photos WHERE car_id=? ORDER BY id',(car_id,)).fetchall()
    return page(request,'media.html',car=car,photos=photos,specs=json.loads(car['specs'] or '{}'))

@app.post('/cars/{car_id}/specs')
def save_specs(request: Request, car_id: int, csrf: str=Form(...), transmission: str=Form(''), fuel: str=Form(''), engine: str=Form(''), color: str=Form(''), body: str=Form(''), seats: str=Form(''), features: str=Form(''), service: str=Form('')):
    import json
    require_csrf(request,csrf)
    old=owned_car(request,car_id)
    values=locals()
    specs={key:values[key].strip()[:1000] for key in ('transmission','fuel','engine','color','body','seats','features','service')}
    with db() as c:
        c.execute("UPDATE cars SET specs=?,review_status='pending' WHERE id=?",(json.dumps(specs,ensure_ascii=False),car_id))
        audit_record(c,require_user(request),'แก้ไขรายละเอียดรถ','cars',car_id,old,c.execute('SELECT * FROM cars WHERE id=?',(car_id,)).fetchone())
    return redirect(f'/cars/{car_id}/media')

@app.post('/cars/{car_id}/photos')
async def add_photos(request: Request, car_id: int, csrf: str=Form(...), photos: list[UploadFile]=File(...)):
    require_csrf(request,csrf)
    old=owned_car(request,car_id)
    if not 1<=len(photos)<=20: raise HTTPException(400,'อัปโหลดครั้งละ 1–20 รูป')
    paths=[]
    try:
        from PIL import Image, UnidentifiedImageError
        from io import BytesIO
        for photo in photos:
            raw=await photo.read(5*1024*1024+1)
            if len(raw)>5*1024*1024: raise HTTPException(400,'รูปต้องไม่เกิน 5 MB')
            try:
                with Image.open(BytesIO(raw)) as im:
                    if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>40000000: raise ValueError()
                    im.verify()
            except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError):
                raise HTTPException(400,'ไฟล์รูปไม่ถูกต้อง รองรับ JPG PNG WEBP')
            await photo.seek(0)
            paths.append(await save_image(photo))
        with db() as c:
            count=c.execute('SELECT count(*) FROM car_photos WHERE car_id=?',(car_id,)).fetchone()[0]
            if count+len(paths)>120: raise HTTPException(400,'เก็บได้สูงสุด 120 รูปต่อคัน')
            for path in paths: c.execute('INSERT INTO car_photos(car_id,path) VALUES(?,?)',(car_id,path))
            c.execute("UPDATE cars SET image=CASE WHEN image='' THEN ? ELSE image END WHERE id=?",(paths[0],car_id))
            c.execute("UPDATE cars SET review_status='pending' WHERE id=?",(car_id,))
            audit_record(c,require_user(request),'เพิ่มรูปภาพรถ','cars',car_id,dict(image=old['image']),dict(added_paths=paths))
    except Exception:
        for path in paths: media_file(path).unlink(missing_ok=True)
        raise
    return redirect(f'/cars/{car_id}/media')

@app.post('/cars/{car_id}/photos/{photo_id}/delete')
def remove_photo(request: Request,car_id: int,photo_id: int,csrf: str=Form(...)):
    require_csrf(request,csrf)
    owned_car(request,car_id)
    with db() as c:
        photo=c.execute('SELECT path FROM car_photos WHERE id=? AND car_id=?',(photo_id,car_id)).fetchone()
        if not photo: raise HTTPException(404)
        audit_record(c,require_user(request),'นำรูปออกจากประกาศ','car_photos',photo_id,dict(photo),None)
        c.execute("UPDATE cars SET review_status='pending' WHERE id=?",(car_id,))
        c.execute('DELETE FROM car_photos WHERE id=?',(photo_id,))
        next_photo=c.execute('SELECT path FROM car_photos WHERE car_id=? ORDER BY id LIMIT 1',(car_id,)).fetchone()
        c.execute('UPDATE cars SET image=? WHERE id=? AND image=?',(next_photo['path'] if next_photo else '',car_id,photo['path']))
    # Keep file bytes for backups; the deleted photo is no longer linked.
    return redirect(f'/cars/{car_id}/media')

@app.post('/cars/{car_id}/model')
async def add_model(request: Request,car_id: int,csrf: str=Form(...),model: UploadFile=File(...)):
    import json, struct
    require_csrf(request,csrf)
    old=owned_car(request,car_id)
    data=await model.read(50*1024*1024+1)
    try:
        if len(data)>50*1024*1024 or len(data)<20: raise ValueError()
        magic,version,length=struct.unpack_from('<4sII',data)
        if magic!=b'glTF' or version!=2 or length!=len(data): raise ValueError()
        size,kind=struct.unpack_from('<II',data,12)
        if kind!=0x4e4f534a or 20+size>len(data): raise ValueError()
        doc=json.loads(data[20:20+size])
        if doc.get('asset',{}).get('version')!='2.0' or not doc.get('meshes'): raise ValueError()
        # Accept embedded resources only, to avoid network requests from uploads.
        if any('uri' in r for group in ('buffers','images') for r in doc.get(group,[])): raise ValueError()
        if doc.get('extensionsRequired'): raise ValueError()
        offset=20+size
        while offset<len(data):
            chunk_size,_=struct.unpack_from('<II',data,offset)
            offset+=8+chunk_size
        if offset!=len(data): raise ValueError()
    except (ValueError,TypeError,AttributeError,struct.error):
        raise HTTPException(400,'ต้องเป็น GLB 2.0 แบบฝัง texture ไม่มี external URI หรือส่วนขยายบังคับ ขนาดไม่เกิน 50 MB')
    path=write_media(MODELS,data,'.glb')
    try:
        with db() as c:
            c.execute("UPDATE cars SET model_path=?,review_status='pending' WHERE id=?",('/static/models/'+path.name,car_id))
            audit_record(c,require_user(request),'เพิ่มโมเดลรถ','cars',car_id,dict(model_path=old['model_path']),dict(model_path='/static/models/'+path.name))
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return redirect(f'/cars/{car_id}')

@app.get('/cars/{car_id}/photos.zip')
def export_photos(request: Request,car_id: int):
    import io,zipfile
    from fastapi.responses import Response
    owned_car(request,car_id)
    with db() as c: photos=c.execute('SELECT path FROM car_photos WHERE car_id=? ORDER BY id',(car_id,)).fetchall()
    if not photos: raise HTTPException(400,'ยังไม่มีรูปถ่าย')
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_STORED) as z:
        for i,photo in enumerate(photos):
            path=media_file(photo['path'])
            if path.is_file(): z.write(path,f'{i+1:03d}{path.suffix}')
    return Response(output.getvalue(),media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="car_{car_id}_photos.zip"'})


@app.get('/health')
def health():
    with db() as c: c.execute('SELECT 1').fetchone()
    return {'status':'ok'}

@app.get('/search/google')
def google_search(request:Request,q: str='',brand: str='',max_price: str=''):
    budget,error=parse_budget(max_price)
    if error:return home(request,q,brand,max_price)
    terms=['รถมือสอง']
    for value in (brand,q):
        value=' '.join(value.split())[:150]
        if value: terms.append(value)
    if budget>0: terms.append(f'งบไม่เกิน {budget:,} บาท')
    return RedirectResponse('https://www.google.com/search?'+urlencode({'q':' '.join(terms),'hl':'th'}),status_code=303,headers={'X-Robots-Tag':'noindex, follow'})

@app.get('/robots.txt')
def robots_txt():
    from fastapi.responses import PlainTextResponse
    if not INDEXING: return PlainTextResponse('User-agent: *\nDisallow: /\n')
    return PlainTextResponse('User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /search/\nDisallow: /static/uploads/\nDisallow: /static/models/\nSitemap: '+SITE_URL+'/sitemap.xml\n')

@app.get('/sitemap.xml')
def sitemap():
    from fastapi.responses import Response
    from xml.sax.saxutils import escape
    paths=[]
    if INDEXING:
        paths=['/','/estimate','/finance']
        with db() as c:
            rows=c.execute("SELECT cars.id FROM cars JOIN users ON cars.user_id=users.id WHERE cars.is_visible=1 AND users.is_active=1 AND users.email != 'demo@autovalue.example' ORDER BY cars.id LIMIT 40000").fetchall()
        paths.extend('/cars/'+str(row['id']) for row in rows)
    xml='<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    xml+=''.join('<url><loc>'+escape(SITE_URL+path)+'</loc></url>' for path in paths)+'</urlset>'
    return Response(xml,media_type='application/xml')


@app.get('/finance')
def finance_page(request: Request, price: int=300000):
    if not 1000<=price<=100000000:
        raise HTTPException(400,'ราคารถต้องอยู่ระหว่าง 1,000–100,000,000 บาท')
    return page(request,'finance.html',price=price,initial_down=round(price*.2))

from admin_routes import install as install_admin
install_admin(app, db, page, require_user, require_csrf, redirect)

from admin_extra import install as install_admin_extra
install_admin_extra(app, db, page, require_user, require_csrf, redirect, DB)

from features_routes import install as install_features
install_features(app, db, page, require_user, require_csrf, redirect, DB)

from curated_prices import install as install_price_references
install_price_references(app, db, page, DB)
