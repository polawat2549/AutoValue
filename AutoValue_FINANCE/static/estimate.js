const estimateForm = document.querySelector("#estimate");
function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

estimateForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = document.querySelector("#result");
  const button = estimateForm.querySelector("button");
  button.disabled = true;
  button.textContent = "กำลังประเมินราคา…";
  result.className = "panel";
  result.setAttribute("aria-busy", "true");
  const loading = element(
    "p",
    "กำลังเปรียบเทียบข้อมูลรถ กรุณารอสักครู่…",
    "loading-state",
  );
  const spinner = element("span", "", "loading-spinner");
  spinner.setAttribute("aria-hidden", "true");
  loading.prepend(spinner);
  result.replaceChildren(loading);
  try {
    const response = await fetch(
      "/api/estimate?" + new URLSearchParams(new FormData(estimateForm)),
    );
    if (!response.ok)
      throw Error("ยังประเมินราคาไม่ได้ กรุณาตรวจสอบข้อมูลรถแล้วลองอีกครั้ง");
    const data = await response.json();
    if (!data.available) {
      result.replaceChildren(
        element("h2", "ยังมีข้อมูลไม่เพียงพอ"),
        element("p", data.message),
      );
      return;
    }
    const heading = data.is_demo
      ? "ผลทดลองจากข้อมูลสาธิต ไม่ใช่ราคาตลาดจริง"
      : "ช่วงราคาประเมินเบื้องต้น";
    const low = data.suggested_low.toLocaleString("th-TH");
    const high = data.suggested_high.toLocaleString("th-TH");
    result.replaceChildren(
      element("h2", heading),
      element("p", `${low}–${high} บาท`, "estimate-price"),
      element(
        "p",
        `${data.data_type} · เปรียบเทียบ ${data.count} ประกาศ · ความเชื่อมั่น${data.confidence} (คำนวณจากจำนวนและความกระจายของราคา ไม่ใช่การยืนยันความถูกต้องของประกาศ)`,
      ),
      element(
        "p",
        "เปรียบเทียบราคาตั้งขายของยี่ห้อและรุ่นเดียวกัน (กรองรุ่นย่อยเมื่อระบุ) ในช่วงปีใกล้เคียง ปรับตามระยะทางและใช้ค่ามัธยฐาน ไม่ใช่ราคาซื้อขายสำเร็จหรือผลจาก AI ที่ผ่านการฝึก",
        "muted",
      ),
    );
    const details = document.createElement("details");
    details.append(element("summary", "ดูแหล่งข้อมูลและวันที่บันทึก (สูงสุด 30 รายการ)"));
    const list = document.createElement("ul");
    for (const item of data.sources || []) {
      const li = document.createElement("li");
      li.textContent = `${item.source} · ปี ${item.year} · ${item.trim || "ไม่ระบุรุ่นย่อย"} · ${Number(item.price).toLocaleString("th-TH")} บาท · วันที่บันทึก ${item.collected_at || "ไม่ระบุ"}`;
      try {
        const url = new URL(item.url);
        if (["http:", "https:"].includes(url.protocol)) {
          const a = element("a", " เปิดแหล่งข้อมูล ↗");
          a.href = url.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          li.append(a);
        }
      } catch {}
      list.append(li);
    }
    details.append(list);
    result.append(details);
  } catch (error) {
    result.className = "notice";
    result.textContent =
      error instanceof TypeError
        ? "เชื่อมต่อไม่ได้ ข้อมูลที่กรอกยังอยู่ กรุณาลองอีกครั้ง"
        : error.message;
  } finally {
    result.setAttribute("aria-busy", "false");
    button.disabled = false;
    button.textContent = "ทดลองประเมินราคารถคันนี้";
  }
});
