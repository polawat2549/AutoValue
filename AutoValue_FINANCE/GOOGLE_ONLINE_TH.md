# เปิดเว็บออนไลน์และค้นหาผ่าน Google

## สิ่งที่เพิ่ม

- ปุ่ม “ค้นหาผ่าน Google” บนหน้าแรกส่งยี่ห้อ/รุ่น/งบไปเปิด Google ในแท็บใหม่ ปุ่ม “ค้นหารุ่นนี้ผ่าน Google” ในหน้ารายละเอียดรถ
- เป็นลิงก์ค้นหาภายนอก ไม่ดึงผลมาแสดงในเว็บ ไม่ scrape ไม่ใช้ Google API และไม่นำผลไปคำนวณราคา งบในคำค้นไม่ใช่ตัวกรองราคาที่รับประกัน
- SEO title/description/canonical, robots.txt, sitemap.xml และช่อง verification สำหรับ Search Console
- หน้า DEMO และหน้าบัญชี/จัดการรถใช้ noindex ไม่เอาประกาศสมมติเข้า sitemap
- Dockerfile และ render.yaml สำหรับโฮสต์ Python พร้อมพื้นที่เก็บ SQLite/รูป/โมเดลถาวร

## ลองใช้ในเครื่อง

แตกไฟล์แล้วเปิด START_WINDOWS.bat ตามเดิม ค้นหา Honda และงบ 200000 จากนั้นกด “ค้นหาผ่าน Google” ได้ทันที
ในเครื่อง ALLOW_INDEXING ปิดเป็นค่าเริ่มต้น เพื่อไม่ส่ง URL localhost ไปให้ Google

## ขั้นตอนขึ้น Render ที่ยังต้องทำในบัญชีของคุณ

ยังไม่มีการสร้างบริการหรือสมัครแพ็กเกจให้ ชุดนี้เตรียมไฟล์พร้อมนำไป deploy เท่านั้น

1. สร้าง repository ใน GitHub ของคุณ แล้วนำเนื้อหาในโฟลเดอร์ AutoValue_GOOGLE ขึ้นไป ให้ Dockerfile และ render.yaml อยู่ระดับรากของ repository ห้ามอัปโหลดฐานข้อมูลบัญชีจริง backups หรือรูปส่วนตัวเข้า repository
2. เข้าบัญชี Render แล้วเลือก New > Blueprint เชื่อม repository นั้น หรือสร้าง Web Service แบบ Docker ด้วยตัวเอง
3. ตรวจค่าใช้จ่ายก่อนกดยืนยัน: render.yaml ใช้แผน starter และ Persistent Disk 1 GB ซึ่งมีค่าใช้จ่าย ไม่ใช่แผนฟรี Render ต้องมีดิสก์ถาวรเพื่อไม่ให้ SQLite และรูปหายตอน restart/redeploy
4. ใส่ SITE_URL เป็น URL HTTPS จริงที่ได้รับจากบริการ เช่น URL onrender.com ของคุณ ไม่มี / ท้ายหรือ path ต่อ ห้ามใส่ URL ตัวอย่างเป็นของจริง หากเปลี่ยนโดเมนภายหลังให้แก้ค่านี้แล้ว deploy ใหม่
5. ตรวจ env: AUTOVALUE_DATA_DIR=/var/data, SECURE_COOKIES=1, ALLOW_INDEXING=1, SEED_DEMO=1 ถ้าไม่ต้องการรถสมมติให้เปลี่ยน SEED_DEMO=0 ก่อนเปิดครั้งแรก
6. หลัง deploy สำเร็จ ทดสอบ /health, สมัครสมาชิก, เข้าสู่ระบบ, เพิ่มรถ, อัปโหลดภาพ และเปิด /sitemap.xml บน URL จริง แล้วตรวจว่าข้อมูลยังอยู่หลัง restart
7. หากต้องย้ายข้อมูลเดิมให้หยุดการเขียน สำรองก่อน แล้วนำ DB/รูป/โมเดลไปวางใน disk อย่างปลอดภัย: /var/data/autovalue.db, /var/data/uploads, /var/data/models การ deploy ไม่ได้ย้ายข้อมูลจากเครื่องผู้ใช้ให้อัตโนมัติ ใช้เพียงหนึ่ง instance สำหรับชุด SQLite นี้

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
