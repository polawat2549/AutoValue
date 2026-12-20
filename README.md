# AutoValue

**Full-stack used car marketplace** · FastAPI · SQLite · Jinja2 · JavaScript

เว็บภาษาไทยสำหรับค้นหารถมือสอง เปรียบเทียบรถได้พร้อมกัน 3 คัน และลองคำนวณว่าเงินจะเหลือเท่าไรหลังจ่ายค่างวด ผู้ขายจัดการประกาศและรูปภาพได้ ส่วนผู้ดูแลตรวจประกาศและนำเข้าราคาเปรียบเทียบจาก CSV หรือ Excel ได้ก่อนเผยแพร่

[ลองรันในเครื่อง](#ทดลองในเครื่อง) · [ดูโค้ด](AutoValue_FINANCE/app) · [ผลทดสอบบน GitHub](https://github.com/polawat2549/AutoValue/actions/workflows/check.yml?query=branch%3Aportfolio)

<p>
  <img src="docs/screenshots/desktop.png" width="75%" alt="หน้าแรก AutoValue บนเดสก์ท็อป มีตัวกรองรถ งบ จังหวัด และการเรียงราคา">
  <img src="docs/screenshots/mobile.png" width="22.6%" alt="หน้าแรก AutoValue ที่ความกว้าง 400 พิกเซล พร้อมเมนูเปรียบเทียบและแบบค้นหา">
</p>

<details>
<summary>ดูตัวอย่างการเทียบราคาประกาศกับรถรุ่นเดียวกัน</summary>

รถสมมติ Honda Civic 1.8 ปี 2020 ตั้งราคา 614,000 บาท ระบบนำข้อมูลรถ 4 คันมาปรับตามปีและเลขไมล์ ได้ราคากลาง 583,000 บาท จึงแสดงส่วนต่าง 31,000 บาทให้ผู้ใช้เห็นก่อนลองคำนวณค่าผ่อน

![ตัวอย่างรายละเอียดรถและผลประเมินราคาจากข้อมูลสาธิต](docs/screenshots/detail.png)

</details>

## ทดลองในเครื่อง

ใช้ Python 3.11 ขึ้นไป เปิด PowerShell ที่รากรีโปแล้วรัน

```powershell
cd AutoValue_FINANCE
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:AUTOVALUE_DATA_DIR = "$PWD\.local-data"
$env:SEED_DEMO = "1"
.\.venv\Scripts\python.exe start.py
```

เปิด [หน้าแรก](http://127.0.0.1:8000/) แล้วลองค้นหา `ยาริส` เลือกรถสองคันเพื่อเปรียบเทียบ จากหน้ารายละเอียดกดคำนวณค่าผ่อน ลองเปลี่ยนเงินดาวน์แล้วสังเกตค่างวดและดอกเบี้ยรวม

เดโมเริ่มต้นด้วยรถสมมติ 40 คัน ไฟล์ฐานข้อมูลและรูปที่เพิ่มใหม่อยู่ใน `.local-data` การตั้ง `SEED_DEMO` เป็น `0` จะหยุดเพิ่มตัวอย่างเมื่อเริ่มระบบครั้งถัดไป ข้อมูลเดิมยังอยู่ในโฟลเดอร์เดิม

| จุดที่ลองได้ | สิ่งที่ควรเห็น |
| --- | --- |
| [ตรวจสถานะ](http://127.0.0.1:8000/health) | `{"status":"ok"}` เมื่ออ่านฐานข้อมูลได้ |
| [ทดลองประเมินราคา](http://127.0.0.1:8000/estimate) | ช่วงราคา จำนวนข้อมูลที่ใช้ และที่มาของราคา |
| [ตัวอย่างผลลัพธ์ JSON](http://127.0.0.1:8000/api/estimate?brand=Toyota&model=Corolla%20Altis&year=2021&mileage=60000) | ผลประเมิน Toyota Corolla Altis ปี 2021 ระยะทาง 60,000 กม. |
| [API documentation](http://127.0.0.1:8000/docs) | เส้นทางและพารามิเตอร์ของ FastAPI |

## จุดที่น่าสนใจในโค้ด

| ส่วนงาน | การออกแบบและเหตุผล |
| --- | --- |
| [ค้นหารถ](AutoValue_FINANCE/app/modules/search/router.py) | รองรับคำค้นไทยและอังกฤษ เลือกวิธีเรียงจากรายการที่กำหนดไว้ และเรียงก่อนแบ่งหน้า |
| [ประเมินราคา](AutoValue_FINANCE/app/modules/valuation/service.py) | กรองข้อมูลซ้ำ ปรับตามปีและเลขไมล์ แล้วใช้ค่ามัธยฐานเมื่อมีข้อมูลอย่างน้อย 3 รายการ แยกราคาสมมติออกเมื่อมีข้อมูลจริง |
| [คำนวณค่าผ่อน](AutoValue_FINANCE/static/finance-core.mjs) | แยกสูตรออกจากโค้ดแสดงผล คำนวณรายรับและรายจ่ายในเบราว์เซอร์ |
| [บัญชีผู้ใช้](AutoValue_FINANCE/app/modules/auth) | ใช้เซสชันและ CSRF token จำกัดจำนวนครั้งที่เข้าสู่ระบบและขอ OTP ยกเลิกเซสชันหลังรีเซ็ตรหัสผ่าน |
| [นำเข้าข้อมูล](AutoValue_FINANCE/app/modules/admin/transfer.py) | ตรวจข้อมูลและแสดงตัวอย่างก่อนบันทึก ผูกการยืนยันกับแอดมินและประเภทไฟล์ ตรวจข้อมูลซ้ำอีกครั้งในธุรกรรม |
| [ฐานข้อมูล](AutoValue_FINANCE/app/database) | แยกขั้นตอนปรับโครงสร้าง SQLite ตามรุ่น พร้อม [ระบบสำรองและกู้คืน](AutoValue_FINANCE/BACKUP_RESTORE_TH.md) |

## ทดสอบ

ปิดเซิร์ฟเวอร์ด้วย `Ctrl+C` แล้วรันจาก `AutoValue_FINANCE` ชุดทดสอบใช้ฐานข้อมูลชั่วคราวและกล่องเมลจำลองในเครื่อง

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe scripts/check.py
```

มีทั้ง [unit tests](AutoValue_FINANCE/tests/unit), [integration tests](AutoValue_FINANCE/tests/integration) และ [การทดสอบ HTTP กับ OTP](AutoValue_FINANCE/tests/e2e) ตัวรันแยกแต่ละชุดออกเป็นคนละโปรเซสเพื่อป้องกันข้อมูลทดสอบปะปนกัน

สำหรับตรวจโค้ดฝั่งเว็บ ใช้ Node.js 22 และรัน `npm ci --ignore-scripts`, `npm run types` และ `npm run check` ในโฟลเดอร์เดียวกัน ดูขั้นตอนทั้งหมดใน [GitHub Actions](.github/workflows/check.yml)

## เดโมและการนำขึ้นเซิร์ฟเวอร์

| รูปแบบ | ฟีเจอร์ | การตั้งค่า |
| --- | --- | --- |
| ทดลองในเครื่อง | ใช้ได้ทั้งหน้าลูกค้า ผู้ขาย และแอดมิน | ดูขั้นตอนด้านบน ใช้ [แม่แบบ CSV](AutoValue_FINANCE/authorized_comparables_template.csv) สำหรับทดลองนำเข้าข้อมูลที่มีสิทธิ์ใช้งาน |
| เดโมบน Render | ค้นหา เปรียบเทียบ ประเมินราคา คำนวณค่าผ่อน และเก็บรายการโปรดในเบราว์เซอร์ | [Blueprint สำหรับแผน Free](render.yaml) ชี้ไปยัง [สาขา deploy](https://github.com/polawat2549/AutoValue/tree/deploy) ใช้ข้อมูลสมมติและฐานข้อมูลชั่วคราวเท่านั้น |
| เว็บหลักบน Render | รองรับบัญชีผู้ใช้ การจัดการประกาศ และไฟล์สื่อ | [Blueprint เว็บหลัก](AutoValue_FINANCE/render.production.yaml) ต้องเลือกเอง **มีค่าใช้จ่าย** สำหรับแผน Starter และดิสก์ถาวร |

ดู [วิธีตั้งค่า Render](AutoValue_FINANCE/GOOGLE_ONLINE_TH.md) ก่อนสร้างบริการ เดโมไม่ขออีเมล ไม่ส่ง OTP และไม่เปิดส่วนแอดมิน

## ขอบเขตและการตั้งค่า

- ราคาตัวอย่างใช้สาธิตวิธีคำนวณเท่านั้น ผลประเมินมาจากราคาเสนอขาย ค่าผ่อนใช้ดอกเบี้ยแบบคงที่ตามสมมติฐานที่กรอก
- เปิดเว็บได้โดยไม่ต้องตั้งค่าอีเมล การส่ง OTP จริงต้องกำหนด SMTP ผ่านตัวแปรสภาพแวดล้อม ดูชื่อค่าที่ [ตัวอย่างการตั้งค่า](AutoValue_FINANCE/.env.example) แอปจะไม่อ่านไฟล์ `.env` อัตโนมัติ
- เว็บหลักใช้ SQLite หนึ่งโปรเซส ควรสำรองข้อมูลนอกเครื่องก่อนนำไปใช้งานจริง

[คู่มือดูแลระบบ](AutoValue_FINANCE/docs/ENGINEERING_TH.md) · [สร้างแอดมินคนแรก](AutoValue_FINANCE/docs/ADMIN_TH.md) · [สูตรค่าผ่อน](AutoValue_FINANCE/FINANCE_TH.md) · [รูปภาพและโมเดล 3D](AutoValue_FINANCE/PHOTO_TO_3D_TH.md)
