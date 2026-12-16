const viewer = document.querySelector("model-viewer");
const status = document.querySelector("#model-status");
viewer.addEventListener(
  "load",
  () => (status.textContent = "โมเดลพร้อมแล้ว ลากเพื่อหมุนดูรถ"),
);
viewer.addEventListener(
  "error",
  () =>
    (status.textContent =
      "เปิดโมเดลไม่ได้ กรุณาตรวจไฟล์ GLB หรือความสามารถ WebGL ของเบราว์เซอร์"),
);
document.querySelector("#rotate-toggle").addEventListener("click", () => {
  viewer.autoRotate = !viewer.autoRotate;
});
