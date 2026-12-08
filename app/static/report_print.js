// บันทึกประวัติการพิมพ์ทุกครั้งที่เปิดหน้าต่างพิมพ์ (ปุ่มพิมพ์หรือ Ctrl+P) — ส่งเฉพาะเซิร์ฟเวอร์ในเครื่อง
(function () {
  var me = document.currentScript, form = document.getElementById("print-log"), last = 0;
  if (!me || !form) return;
  window.addEventListener("beforeprint", function () {
    if (Date.now() - last < 2000) return; // กันบันทึกซ้ำจากเหตุการณ์เดียวกัน
    last = Date.now();
    fetch(me.getAttribute("data-log"), { method: "POST", body: new FormData(form), keepalive: true, credentials: "same-origin" });
  });
  var btn = document.getElementById("do-print");
  if (btn) btn.addEventListener("click", function () { window.print(); });
})();
