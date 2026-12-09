// ปุ่ม ก- ก ก+ ปรับขนาดตัวอักษรทั้งหน้า · จำค่าไว้ในเบราว์เซอร์ของเครื่องนี้ (ไม่ส่งไปที่เซิร์ฟเวอร์)
(function () {
  var KEY = "visit-font-step", MIN = -1, MAX = 2, root = document.documentElement;
  function get() {
    var v = 0;
    try { v = parseInt(localStorage.getItem(KEY), 10) || 0; } catch (e) {}
    return Math.min(MAX, Math.max(MIN, v));
  }
  function apply(v) {
    root.setAttribute("data-fs", String(v));
    document.querySelectorAll("[data-fs-step]").forEach(function (b) {
      var d = b.getAttribute("data-fs-step");
      b.disabled = (d === "-1" && v <= MIN) || (d === "1" && v >= MAX);
      if (d === "0") b.setAttribute("aria-pressed", v === 0 ? "true" : "false");
    });
  }
  apply(get());  // เรียกใน <head> ก่อนวาดหน้า จึงไม่กระพริบ
  document.addEventListener("DOMContentLoaded", function () {
    apply(get());
    document.addEventListener("click", function (e) {
      var b = e.target.closest && e.target.closest("[data-fs-step]");
      if (!b) return;
      var d = parseInt(b.getAttribute("data-fs-step"), 10);
      var v = d === 0 ? 0 : Math.min(MAX, Math.max(MIN, get() + d));
      try { localStorage.setItem(KEY, String(v)); } catch (e2) {}
      apply(v);
    });
  });
})();
