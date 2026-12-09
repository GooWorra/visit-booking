// แผง "สรุปก่อนบันทึก" ในหน้ารับจอง: แสดงค่าที่เลือก (ไม่ส่งข้อมูลไปไหน)
(function () {
  var f = document.getElementById("booking-form");
  if (!f) return;
  function update() {
    f.querySelectorAll("[data-sum]").forEach(function (dd) {
      var el = f.querySelector('input[name="' + dd.dataset.sum + '"]:checked');
      dd.textContent = el ? el.closest("label").textContent.replace(/\s+/g, " ").trim() : "-";
    });
  }
  f.addEventListener("change", update);
  update();
})();
