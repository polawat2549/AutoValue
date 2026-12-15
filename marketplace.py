import re

ALIASES = {
    "โตโยต้า": "toyota",
    "โตโยตา": "toyota",
    "ฮอนด้า": "honda",
    "ฮอนดา": "honda",
    "มาสด้า": "mazda",
    "นิสสัน": "nissan",
    "ซูซูกิ": "suzuki",
    "มิตซูบิชิ": "mitsubishi",
    "อีซูซุ": "isuzu",
    "อีซูซู": "isuzu",
    "ฟอร์ด": "ford",
    "ยาริส": "yaris",
    "ยาริสเอทีฟ": "yaris ativ",
    "อัลติส": "altis",
    "อัลทิส": "altis",
    "โคโรลล่า": "corolla",
    "ซีวิค": "civic",
    "ซิตี้": "city",
    "ดีแม็กซ์": "dmax",
    "ดีแมกซ์": "dmax",
    "ดีแม็ก": "dmax",
    "แคมรี่": "camry",
    "วีออส": "vios",
    "รีโว่": "revo",
    "สวิฟท์": "swift",
    "ฟอร์จูนเนอร์": "fortuner",
    "อัลเมร่า": "almera",
    "แจ๊ส": "jazz",
}
ALIASES_RE = re.compile("|".join(sorted(ALIASES, key=len, reverse=True)))
STATUSES = {"available": "พร้อมขาย", "reserved": "จองแล้ว", "sold": "ขายแล้ว"}


def normalize(value):
    return ALIASES_RE.sub(
        lambda m: ALIASES[m[0]], value.lower().replace("-", "")
    ).replace(" ", "")
