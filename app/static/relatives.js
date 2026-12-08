// เปลี่ยนรายการอำเภอตามจังหวัด (ไฟล์ข้อมูลในเครื่อง ไม่โหลดจากอินเทอร์เน็ต)
(function () {
  var me = document.currentScript, prov = document.getElementById("province"), dist = document.getElementById("district");
  if (!me || !prov || !dist) return;
  var geo = null;
  function fill() {
    var keep = dist.value, list = (geo && geo[prov.value]) || [];
    dist.innerHTML = '<option value="">— ไม่ระบุ —</option>';
    list.forEach(function (d) {
      var o = document.createElement("option"); o.textContent = d; if (d === keep) o.selected = true; dist.appendChild(o);
    });
  }
  fetch(me.getAttribute("data-geo")).then(function (r) { return r.json(); }).then(function (j) { geo = j; });
  prov.addEventListener("change", function () { if (geo) fill(); });
})();
