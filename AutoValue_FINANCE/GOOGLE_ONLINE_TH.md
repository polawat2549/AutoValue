# เปิดเว็บออนไลน์และค้นหาผ่าน Google

## สิ่งที่เพิ่ม

- ปุ่ม “ค้นหาผ่าน Google” บนหน้าแรกส่งยี่ห้อ/รุ่น/งบไปเปิด Google ในแท็บใหม่ ปุ่ม “ค้นหารุ่นนี้ผ่าน Google” ในหน้ารายละเอียดรถ
- เป็นลิงก์ค้นหาภายนอก ไม่ดึงผลมาแสดงในเว็บ ไม่ scrape ไม่ใช้ Google API และไม่นำผลไปคำนวณราคา งบในคำค้นไม่ใช่ตัวกรองราคาที่รับประกัน
- SEO title/description/canonical, robots.txt, sitemap.xml และช่อง verification สำหรับ Search Console
- หน้า DEMO และหน้าบัญชี/จัดการรถใช้ noindex ไม่เอาประกาศสมมติเข้า sitemap
- เว็บเดโมและเว็บหลักใช้ไฟล์ตั้งค่า Render คนละชุด ดูรายละเอียดด้านล่าง

## ลองใช้ในเครื่อง

แตกไฟล์แล้วเปิด START_WINDOWS.bat ตามเดิม ค้นหา Honda และงบ 200000 จากนั้นกด “ค้นหาผ่าน Google” ได้ทันที
ในเครื่อง ALLOW_INDEXING ปิดเป็นค่าเริ่มต้น เพื่อไม่ส่ง URL localhost ไปให้ Google

## เลือกวิธีเปิดเว็บ

| จุดประสงค์ | ไฟล์ในรีโป | สิ่งที่ต้องตรวจ |
| --- | --- | --- |
| สาธิตฟีเจอร์ผู้ซื้อ | [render.yaml](../render.yaml) | ใช้ซอร์สจากสาขา `deploy` และแผน Free ไม่มีดิสก์ถาวร |
| ให้บริการเว็บหลัก | [render.production.yaml](render.production.yaml) | ใช้สาขา `portfolio` และโฟลเดอร์ `AutoValue_FINANCE` แผน Starter และดิสก์มีค่าใช้จ่าย |

### สาธิตด้วยข้อมูลสมมติ

เปิด [ตัวช่วยสร้างเดโมบน Render](https://render.com/deploy?repo=https://github.com/polawat2549/AutoValue/tree/deploy) แล้วตรวจว่าแผนที่แสดงเป็น Free ก่อนยืนยัน ระบบสร้างรถสมมติ 40 คันเมื่อเริ่มโปรเซสใหม่ เดโมไม่รับสมัครสมาชิก ไม่เปิดหน้าแอดมินหรือการอัปโหลด และไม่ส่งอีเมล รายการโปรดบันทึกในเบราว์เซอร์ เครื่องมือค้นหาจะได้รับคำสั่งไม่ให้จัดทำดัชนี

### เว็บหลักที่ใช้ดิสก์ถาวร

1. อ่าน [คู่มือเตรียมระบบ](docs/ENGINEERING_TH.md) แล้วตรวจค่าใช้จ่ายและขนาดดิสก์ก่อนสร้างบริการ
2. เมื่อต้องการใช้บริการแบบชำระเงิน ให้เลือกสาขา `portfolio` แล้วระบุ Blueprint Path เป็น `AutoValue_FINANCE/render.production.yaml` ด้วยตัวเอง
3. ตั้ง `SITE_URL` ให้ตรงกับโดเมน HTTPS จริง ใช้ `SECURE_COOKIES=1` และ `SEED_DEMO=0` ตรวจความพร้อมก่อนเปิด `ALLOW_INDEXING=1` หากต้องใช้ OTP ให้ตั้งค่า SMTP ในระบบเก็บความลับของผู้ให้บริการ
4. ใช้เพียงหนึ่งโปรเซสกับ SQLite และสำรองข้อมูลนอกเครื่อง เก็บฐานข้อมูลและไฟล์สื่อไว้ที่ `/var/data` ห้ามนำไฟล์ส่วนตัวหรือรหัสผ่านเข้า Git
5. ตรวจ `/health` การเข้าสู่ระบบ และการเก็บข้อมูลหลังรีสตาร์ตก่อนเปิดให้ผู้ใช้เข้าถึง

ดู [คู่มือ Blueprint ของ Render](https://render.com/docs/blueprint-spec) สำหรับตัวเลือกการตั้งค่า

## ให้ Google รู้จักเว็บ

1. เข้า https://search.google.com/search-console แล้วเพิ่ม URL จริงของเว็บเป็น URL-prefix property
2. เลือกยืนยันด้วย HTML tag คัดลอกเฉพาะค่า content ของ google-site-verification ไปตั้ง env GOOGLE_SITE_VERIFICATION แล้ว deploy ใหม่ จากนั้นกดยืนยันใน Search Console อย่าใส่รหัสผ่านหรือ token บัญชี Google ในแชต
3. ส่ง sitemap.xml ของโดเมนจริงผ่านเมนู Sitemaps
4. ตรวจหน้าแรกด้วย URL Inspection แล้ว Request indexing เมื่อตรวจว่าเข้าถึงได้และมีเนื้อหาพร้อมแล้ว
5. Google ไม่รับประกันเวลา การจัดอันดับ หรือการนำหน้าเข้า index หน้า DEMO ถูก noindex โดยตั้งใจ ต้องเพิ่มประกาศจริงก่อนให้รายการรถเหล่านั้นถูกค้นพบ

การเตรียม SEO ไม่เท่ากับเว็บเผยแพร่สำเร็จ และผลทดสอบในเครื่องไม่เท่ากับผล deploy จริง

## แหล่งทางการ

- https://render.com/docs/deploy-fastapi
- https://render.com/docs/disks
- https://render.com/docs/blueprint-spec
- https://developers.google.com/search/docs/essentials/technical
- https://developers.google.com/search/help/crawling-index-faq
