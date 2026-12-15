const estimateForm = document.querySelector("#estimate");
estimateForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = document.querySelector("#result");
  const button = estimateForm.querySelector("button");
  button.disabled = true;
  button.textContent = "กำลังประเมินราคา…";
  result.className = "panel";
  result.setAttribute("aria-busy", "true");
  const loading = document.createElement("p");
  loading.className = "loading-state";
  const spinner = document.createElement("span");
  spinner.className = "loading-spinner";
  spinner.setAttribute("aria-hidden", "true");
  loading.append(
    spinner,
    document.createTextNode("กำลังเปรียบเทียบข้อมูลรถ กรุณารอสักครู่…"),
  );
  result.replaceChildren(loading);
  try {
    const response = await fetch(
      "/api/estimate?" + new URLSearchParams(new FormData(estimateForm)),
    );
    if (!response.ok)
      throw Error("ยังประเมินราคาไม่ได้ กรุณาตรวจสอบข้อมูลรถแล้วลองอีกครั้ง");
    const data = await response.json();
    result.replaceChildren();
    result.className = "panel";
    const heading = document.createElement("h2");
    heading.textContent = data.available
      ? data.is_demo
        ? "ผลทดลองจากข้อมูลสาธิต ไม่ใช่ราคาตลาดจริง"
        : "ช่วงราคาประเมินเบื้องต้น"
      : "ยังมีข้อมูลไม่เพียงพอ";
    result.append(heading);
    const message = document.createElement("p");
    if (data.available) {
      message.className = "estimate-price";
      message.textContent =
        data.suggested_low.toLocaleString("th-TH") +
        "–" +
        data.suggested_high.toLocaleString("th-TH") +
        " บาท";
      result.append(message);
      const source = document.createElement("p");
      source.textContent =
        data.data_type +
        " · เปรียบเทียบ " +
        data.count +
        " ประกาศ · ความเชื่อมั่น" +
        data.confidence +
        " (คำนวณจากจำนวนและความกระจายของราคา ไม่ใช่การยืนยันความถูกต้องของประกาศ)";
      result.append(source);
      const note = document.createElement("p");
      note.className = "muted";
      note.textContent =
        "เปรียบเทียบราคาตั้งขายของยี่ห้อและรุ่นเดียวกัน (กรองรุ่นย่อยเมื่อระบุ) ในช่วงปีใกล้เคียง ปรับตามระยะทางและใช้ค่ามัธยฐาน ไม่ใช่ราคาซื้อขายสำเร็จหรือผลจาก AI ที่ผ่านการฝึก";
      result.append(note);
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "ดูแหล่งข้อมูลและวันที่บันทึก (สูงสุด 30 รายการ)";
      details.append(summary);
      const list = document.createElement("ul");
      for (const item of data.sources || []) {
        const li = document.createElement("li");
        li.textContent = `${item.source} · ปี ${item.year} · ${item.trim || "ไม่ระบุรุ่นย่อย"} · ${Number(item.price).toLocaleString("th-TH")} บาท · วันที่บันทึก ${item.collected_at || "ไม่ระบุ"}`;
        try {
          const url = new URL(item.url);
          if (["http:", "https:"].includes(url.protocol)) {
            const a = document.createElement("a");
            a.href = url.href;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            a.textContent = " เปิดแหล่งข้อมูล ↗";
            li.append(a);
          }
        } catch {}
        list.append(li);
      }
      details.append(list);
      result.append(details);
    } else {
      message.textContent = data.message;
      result.append(message);
    }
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
