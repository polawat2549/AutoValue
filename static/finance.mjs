import { calculate } from "./finance-core.mjs";
const form = document.querySelector("#finance-form");
const money = (v) =>
  v.toLocaleString("th-TH", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const result = document.querySelector("#finance-result");
function text(id, value) {
  document.getElementById(id).textContent = value;
}
function update(assess = false) {
  try {
    const inputs = assess
      ? form.querySelectorAll("input")
      : document.querySelector("#finance-plan").querySelectorAll("input");
    for (const input of inputs) {
      if (!input.reportValidity()) {
        result.hidden = true;
        return;
      }
    }
    const values = {
      income: 0,
      debt: 0,
      living: 0,
      savings: 0,
      running: 0,
      debtRatio: 30,
      ...Object.fromEntries(new FormData(form)),
    };
    if (!assess)
      Object.assign(values, {
        income: 0,
        debt: 0,
        living: 0,
        savings: 0,
        running: 0,
        debtRatio: 30,
      });
    const r = calculate(values);
    text("finance-error", "");
    const basic = document.querySelector("#finance-basic");
    basic.hidden = false;
    text("basic-payment", money(r.payment + r.monthlyFees) + " บาท / เดือน");
    text(
      "basic-summary",
      `ยอดกู้ ${money(r.loan)} บาท · ดอกเบี้ยรวม ${money(r.interest)} บาท · เงินวันออกรถ ${money(r.upfront)} บาท · รวมตลอดแผน ${money(r.total)} บาท`,
    );
    if (!assess) {
      result.hidden = true;
      basic.focus();
      return;
    }
    result.hidden = false;
    text("finance-error", "");
    for (const key of [
      "loan",
      "interest",
      "payment",
      "monthlyCar",
      "remaining",
      "afterSavings",
      "budget",
      "upfront",
      "total",
    ])
      text("out-" + key, money(r[key]) + " บาท");
    text("out-down-percent", ((r.down / r.price) * 100).toFixed(1) + "%");
    const status = document.querySelector("#budget-status");
    if (!r.assessed) {
      status.className = "notice";
      status.textContent =
        "ยังไม่ประเมินงบ: กรอกรายได้สุทธิต่อเดือนมากกว่า 0 เพื่อเทียบเงินที่เหลือ";
    } else if (r.withinBudget) {
      status.className = "notice budget-ok";
      status.textContent =
        "ค่างวดอยู่ในงบตามข้อมูลและเพดานที่คุณกำหนด ผลนี้ไม่ใช่การรับรองว่าจะได้รับสินเชื่อ";
    } else {
      status.className = "notice budget-warning";
      status.textContent =
        "เกินงบที่ตั้งไว้: พิจารณารถราคาต่ำลง เพิ่มเงินดาวน์ หรือปรับแผนค่าใช้จ่าย โดยตรวจเงินสดคงเหลือด้วย";
    }
    const suggestion = document.querySelector("#down-suggestion");
    suggestion.textContent = !r.assessed
      ? ""
      : r.income - r.debt - r.living - r.savings - r.running - r.monthlyFees < 0
        ? "แม้ไม่ผ่อนรถ รายได้ยังไม่ครอบคลุมค่าใช้จ่ายและเงินเก็บที่กรอก ต้องปรับแผนก่อนซื้อรถ"
        : `สำหรับรถราคานี้ เงินดาวน์ที่ทำให้ค่างวดไม่เกินงบคำนวณได้ประมาณ ${money(Math.ceil(r.requiredDown))} บาท (ยังไม่รวมค่าใช้จ่ายวันออกรถ) ไม่ได้หมายความว่ามีเงินดาวน์จำนวนนี้แล้ว`;
    const body = document.querySelector("#term-options");
    body.replaceChildren();
    for (const months of [36, 48, 60, 72, 84]) {
      const row = calculate({ ...values, months });
      const tr = document.createElement("tr");
      for (const value of [
        months + " เดือน",
        money(row.payment),
        money(row.interest),
        money(row.afterSavings),
        !row.assessed
          ? "ยังไม่เทียบงบ"
          : row.withinBudget
            ? "อยู่ในงบที่ตั้ง"
            : "เกินงบที่ตั้ง",
      ]) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.append(td);
      }
      body.append(tr);
    }
    text(
      "formula",
      `ยอดกู้ ${money(r.loan)} × ดอกเบี้ย ${r.rate}% ต่อปี × ${r.months}/12 ปี = ดอกเบี้ย ${money(r.interest)} บาท; ค่างวด = (ยอดกู้ + ดอกเบี้ย) ÷ ${r.months}`,
    );
  } catch (e) {
    text("finance-error", e.message);
    result.hidden = true;
  }
}
form.addEventListener("submit", (e) => {
  e.preventDefault();
  update(e.submitter?.id === "budget-submit");
  if (!result.hidden) result.focus();
});
document.querySelector("#budget-open").addEventListener("click", () => {
  const budget = document.querySelector("#finance-budget");
  budget.hidden = false;
  budget.disabled = false;
  document.querySelector("#fin-income").focus();
});
form.addEventListener("input", (e) => {
  result.hidden = true;
  text("finance-error", "ข้อมูลเปลี่ยนแล้ว กดคำนวณเพื่ออัปเดตผล");
  if (e.target.closest("#finance-plan"))
    document.querySelector("#finance-basic").hidden = true;
});
