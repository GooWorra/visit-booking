// แบบฟอร์ม A5: ถ้าเนื้อหาแผ่นไหนยาวเกินพื้นที่พิมพ์ (เช่น ตำแหน่งผู้ลงนาม 3 บรรทัด) ย่อตัวอักษรแผ่นนั้นทีละ 0.25pt จนพอดี
// กันท้ายแบบฟอร์มถูกตัด (ผู้ใช้แจ้ง 11 ธ.ค. 2569) · ขนาดปกติ 13.5pt ย่อได้ถึง 11pt
(function () {
  var BASE = 13.5, MIN = 11, STEP = 0.25;

  function over(copy) {
    var box = copy.getBoundingClientRect();
    var limit = box.bottom - parseFloat(getComputedStyle(copy).paddingBottom);
    var last = 0;
    for (var i = 0; i < copy.children.length; i++) {
      last = Math.max(last, copy.children[i].getBoundingClientRect().bottom);
    }
    return last > limit + 0.5;
  }

  function fit() {
    var sheets = document.querySelectorAll(".sheet");
    for (var i = 0; i < sheets.length; i++) {
      var sh = sheets[i], copy = sh.querySelector(".copy"), fs = BASE;
      if (!copy) continue;
      sh.style.fontSize = "";
      while (over(copy) && fs > MIN) {
        fs -= STEP;
        sh.style.fontSize = fs + "pt";
      }
      sh.setAttribute("data-fit", fs);
    }
  }

  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fit);
  } else {
    window.addEventListener("load", fit);
  }
  window.addEventListener("beforeprint", fit);
})();
