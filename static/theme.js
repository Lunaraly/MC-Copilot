/* 主题引导与切换：默认白天，记住上次选择。
   主站的按钮由 app.js 接管（#btnTheme / #btnThemeSide），
   报错速查与分享页的浮动按钮（#themeBtn）由本文件接管。 */
(function () {
  var KEY = "mc-theme";
  var root = document.documentElement;

  function read() {
    try {
      var s = localStorage.getItem(KEY);
      if (s === "dark" || s === "light") return s;
    } catch (e) { /* 隐私模式下不可用 */ }
    return "light";
  }

  function paint(theme) {
    var dark = theme === "dark";
    root.setAttribute("data-theme", dark ? "dark" : "light");
    var m = document.querySelector('meta[name="theme-color"]');
    if (m) m.setAttribute("content", dark ? "#08080a" : "#f2f3f7");
    var b = document.getElementById("themeBtn");
    if (b) {
      var label = dark ? "切换白天模式" : "切换夜间模式";
      b.setAttribute("aria-label", label);
      b.setAttribute("title", label);
    }
  }

  var current = read();
  paint(current);

  document.addEventListener("DOMContentLoaded", function () {
    paint(current);
    var b = document.getElementById("themeBtn");
    if (b) {
      b.addEventListener("click", function () {
        current = current === "dark" ? "light" : "dark";
        paint(current);
        try { localStorage.setItem(KEY, current); } catch (e) {}
      });
    }
  });
})();
