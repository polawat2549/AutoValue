"""Shared validation and bounded CSV/XLSX interchange. No formulas are evaluated."""

import csv
import io
import posixpath
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


VEHICLE_COLUMNS = ["brand", "model", "trim", "year", "mileage", "price"]
CAR_COLUMNS = [*VEHICLE_COLUMNS, "description"]
COMPARABLE_COLUMNS = [*VEHICLE_COLUMNS, "source", "source_url"]
MAX_IMPORT_BYTES = 2 * 1024 * 1024


def insert_comparable(c, data, *, active=True):
    return c.execute(
        """INSERT INTO comparables(brand,model,trim,year,mileage,price,source,source_url,is_active)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (*[data[k] for k in COMPARABLE_COLUMNS], int(active)),
    ).lastrowid


def vehicle(row):
    result = {}
    for key in ("brand", "model", "trim"):
        value = str(row.get(key) or "").strip()
        if len(value) > 100 or (key != "trim" and not value):
            raise ValueError("กรุณาระบุยี่ห้อและรุ่นให้ครบ ข้อความไม่เกิน 100 ตัวอักษร")
        result[key] = value
    for key, low, high in [
        ("year", 1980, datetime.now().year + 1),
        ("mileage", 0, 2000000),
        ("price", 1000, 100000000),
    ]:
        try:
            raw = row.get(key, "")
            if isinstance(raw, float) and raw.is_integer():
                raw = int(raw)
            value = int(str(raw))
        except (ValueError, TypeError):
            raise ValueError("ปี เลขไมล์ และราคาต้องเป็นจำนวนเต็ม")
        if not low <= value <= high:
            raise ValueError("ปี เลขไมล์ หรือราคาอยู่นอกช่วงที่กำหนด")
        result[key] = value
    result["description"] = str(row.get("description") or "").strip()
    if len(result["description"]) > 3000:
        raise ValueError("รายละเอียดต้องไม่เกิน 3,000 ตัวอักษร")
    return result


def car_duplicate(c, row, user_id, exclude=0):
    return c.execute(
        "SELECT id FROM cars WHERE user_id=? AND id!=? AND lower(trim(brand))=lower(?) AND lower(trim(model))=lower(?) AND lower(trim(trim))=lower(?) AND year=? AND mileage=? AND price=?",
        (
            user_id,
            exclude,
            *[row[k] for k in VEHICLE_COLUMNS],
        ),
    ).fetchone()


def spreadsheet_rows(raw, filename, required):
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValueError("ไฟล์ต้องไม่เกิน 2 MB")
    if filename.lower().endswith(".csv"):
        try:
            reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
            if not required.issubset(set(reader.fieldnames or [])):
                raise ValueError("คอลัมน์ไม่ครบ กรุณาใช้แม่แบบ")
            rows = []
            for number, row in enumerate(reader, 2):
                if number > 2001:
                    raise ValueError("สูงสุด 2,000 แถวต่อครั้ง")
                rows.append((number, row))
            return rows
        except (UnicodeDecodeError, csv.Error) as error:
            raise ValueError("กรุณาใช้ CSV แบบ UTF-8 หรือไฟล์ Excel .xlsx") from error
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("รองรับ CSV และ Excel .xlsx เท่านั้น ไม่รองรับ .xls หรือ .xlsm")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 200 or sum(i.file_size for i in z.infolist()) > 20 * 1024 * 1024:
                raise ValueError("ไฟล์ Excel มีข้อมูลภายในมากเกินกำหนด")
            if any(
                "vbaProject" in n or "externalLinks/" in n or "embeddings/" in n
                for n in z.namelist()
            ):
                raise ValueError("ไม่รองรับไฟล์ที่มีมาโคร ลิงก์ภายนอก หรือไฟล์ฝัง")

            def xml(path):
                data = z.read(path)
                if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
                    raise ValueError("รูปแบบ XML ไม่รองรับ")
                return ET.fromstring(data)

            workbook = xml("xl/workbook.xml")
            sheet = workbook.find("{" + NS + "}sheets/{" + NS + "}sheet")
            if sheet is None:
                raise ValueError("ไม่พบชีตข้อมูล")
            rid = sheet.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
            )
            rels = xml("xl/_rels/workbook.xml.rels")
            target = next(
                (
                    r.get("Target")
                    for r in rels
                    if r.get("Id") == rid and r.get("TargetMode") != "External"
                ),
                None,
            )
            if not target:
                raise ValueError("ไม่พบชีตข้อมูล")
            path = (
                posixpath.normpath("xl/" + target)
                if not target.startswith("/")
                else target.lstrip("/")
            )
            if not path.startswith("xl/"):
                raise ValueError("ตำแหน่งชีตไม่ถูกต้อง")
            shared = []
            if "xl/sharedStrings.xml" in z.namelist():
                for si in xml("xl/sharedStrings.xml"):
                    shared.append("".join(t.text or "" for t in si.iter("{" + NS + "}t")))
            values = []
            for row in xml(path).findall(".//{" + NS + "}sheetData/{" + NS + "}row"):
                cells = {}
                for cell in row.findall("{" + NS + "}c"):
                    if cell.find("{" + NS + "}f") is not None:
                        raise ValueError("ไฟล์นำเข้าต้องเป็นค่าข้อมูล ไม่มีสูตร กรุณาวางเป็นค่าแล้วบันทึกใหม่")
                    ref = cell.get("r", "")
                    letters = "".join(ch for ch in ref if ch.isalpha())
                    col = 0
                    for ch in letters:
                        col = col * 26 + ord(ch.upper()) - 64
                    if not 1 <= col <= 40:
                        raise ValueError("รองรับไม่เกิน 40 คอลัมน์")
                    kind = cell.get("t")
                    v = cell.find("{" + NS + "}v")
                    value = v.text if v is not None and v.text is not None else ""
                    if kind == "s":
                        value = shared[int(value)]
                    elif kind == "inlineStr":
                        value = "".join(t.text or "" for t in cell.iter("{" + NS + "}t"))
                    elif kind in ("e", "b"):
                        raise ValueError("กรุณาใช้ข้อความหรือจำนวนในช่องข้อมูล")
                    elif value:
                        try:
                            if len(value) > 100:
                                raise ValueError("ตัวเลขใน Excel ยาวเกินกำหนด")
                            number = Decimal(value)
                            if not number.is_finite() or abs(number.adjusted()) > 18:
                                raise ValueError("ตัวเลขใน Excel อยู่นอกช่วงที่รองรับ")
                            if number == number.to_integral_value():
                                value = str(int(number))
                        except InvalidOperation:
                            raise ValueError("ค่าตัวเลขใน Excel ไม่ถูกต้อง")
                    cells[col - 1] = value
                if any(str(v).strip() for v in cells.values()):
                    values.append((int(row.get("r", len(values) + 1)), cells))
                if len(values) > 2001:
                    raise ValueError("สูงสุด 2,000 แถวต่อครั้ง")
            if not values:
                raise ValueError("ไฟล์ไม่มีข้อมูล")
            headers = values[0][1]
            if not required.issubset(set(headers.values())):
                raise ValueError("คอลัมน์ไม่ครบ กรุณาใช้แม่แบบ")
            if len(set(headers.values())) != len(headers):
                raise ValueError("ชื่อคอลัมน์ซ้ำ")
            return [
                (n, {name: cells.get(i, "") for i, name in headers.items()})
                for n, cells in values[1:]
            ]
    except (zipfile.BadZipFile, KeyError, IndexError, ET.ParseError, TypeError) as error:
        raise ValueError("ไฟล์ Excel ไม่ถูกต้อง กรุณาบันทึกเป็น .xlsx แล้วลองใหม่") from error


def export_xlsx(columns, rows):
    def col_name(n):
        out = ""
        while n:
            n, k = divmod(n - 1, 26)
            out = chr(65 + k) + out
        return out

    def clean(value):
        return "".join(
            ch
            for ch in str(value)
            if ch in "\t\n\r"
            or 32 <= ord(ch) <= 0xD7FF
            or 0xE000 <= ord(ch) <= 0xFFFD
            or 0x10000 <= ord(ch) <= 0x10FFFF
        )[:32767]

    body = []
    for number, row in enumerate([columns, *rows], 1):
        cells = []
        for index, value in enumerate(row, 1):
            ref = col_name(index) + str(number)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}" s="{0 if number > 1 else 1}"><v>{value}</v></c>')
            else:
                cells.append(
                    f'<c r="{ref}" t="inlineStr" s="{0 if number > 1 else 1}"><is><t xml:space="preserve">{escape(clean(value if value is not None else ""))}</t></is></c>'
                )
        body.append(f'<row r="{number}">' + "".join(cells) + "</row>")
    last = col_name(len(columns)) + str(len(rows) + 1)
    worksheet = (
        f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{NS}"><dimension ref="A1:{last}"/><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="{len(columns)}" width="22" customWidth="1"/></cols><sheetData>'
        + "".join(body)
        + f'</sheetData><autoFilter ref="A1:{last}"/></worksheet>'
    )
    files = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{NS}"><fonts count="2"><font><sz val="11"/><name val="Tahoma"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Tahoma"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF17634D"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": worksheet,
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content.encode())
    return output.getvalue()


def export_csv(columns, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns)
    for row in rows:
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in row
            ]
        )
    return ("\ufeff" + stream.getvalue()).encode("utf-8")
