// Flat-rate estimate, equal monthly payments, no balloon or financed fees.
export function calculate(input) {
  const limits = {
    price: [1000, 100000000],
    down: [0, 100000000],
    rate: [0, 30],
    months: [1, 120],
    income: [0, 100000000],
    debt: [0, 100000000],
    living: [0, 100000000],
    savings: [0, 100000000],
    running: [0, 100000000],
    monthlyFees: [0, 100000000],
    upfrontFees: [0, 100000000],
    debtRatio: [1, 100],
  };
  const x = {};
  for (const [key, [min, max]] of Object.entries(limits)) {
    const value = input[key];
    if (
      value === null ||
      value === undefined ||
      String(value).trim() === "" ||
      !Number.isFinite(Number(value)) ||
      Number(value) < min ||
      Number(value) > max
    )
      throw new Error("กรุณากรอกข้อมูลให้ครบและอยู่ในช่วงที่กำหนด");
    x[key] = Number(value);
  }
  if (!Number.isInteger(x.months)) throw new Error("จำนวนเดือนต้องเป็นจำนวนเต็ม");
  if (x.down > x.price) throw new Error("เงินดาวน์ต้องไม่เกินราคารถ");
  const loan = x.price - x.down;
  const interest = (((loan * x.rate) / 100) * x.months) / 12;
  const payment = (loan + interest) / x.months;
  const monthlyCar = payment + x.running + x.monthlyFees;
  const remaining = x.income - x.debt - x.living - monthlyCar;
  const afterSavings = remaining - x.savings;
  const cashBudget =
    x.income - x.debt - x.living - x.savings - x.running - x.monthlyFees;
  const ratioBudget = (x.income * x.debtRatio) / 100 - x.debt - x.monthlyFees;
  const budget = Math.max(0, Math.min(cashBudget, ratioBudget));
  const maxLoan = (budget * x.months) / (1 + ((x.rate / 100) * x.months) / 12);
  const requiredDown = Math.min(x.price, Math.max(0, x.price - maxLoan));
  return {
    ...x,
    loan,
    interest,
    payment,
    monthlyCar,
    remaining,
    afterSavings,
    budget,
    maxLoan,
    requiredDown,
    upfront: x.down + x.upfrontFees,
    total: x.down + loan + interest + x.upfrontFees + x.monthlyFees * x.months,
    assessed: x.income > 0,
    withinBudget:
      cashBudget >= 0 && ratioBudget >= 0 && payment <= budget + 1e-8,
  };
}
