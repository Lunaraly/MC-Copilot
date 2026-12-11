(function () {
  "use strict";

  const form = document.getElementById("loginForm");
  const pw = document.getElementById("pw");
  const eye = document.getElementById("eye");
  const remember = document.getElementById("remember");
  const err = document.getElementById("err");
  const submit = document.getElementById("submit");
  const field = pw.closest(".field");

  const params = new URLSearchParams(location.search);
  const rawNext = params.get("next") || "/admin";
  const next = rawNext.startsWith("/") && !rawNext.startsWith("//") ? rawNext : "/admin";

  let timer = null;

  function showError(msg) {
    clearTimeout(timer);
    err.textContent = msg;
    err.classList.add("show");
    err.classList.remove("shake");
    field.classList.add("bad");
    void err.offsetWidth;
    err.classList.add("shake");
    timer = setTimeout(() => err.classList.remove("shake"), 400);
    pw.focus();
    pw.select();
  }

  function clearError() {
    err.classList.remove("show", "shake");
    field.classList.remove("bad");
  }

  eye.addEventListener("click", () => {
    const show = pw.type === "password";
    pw.type = show ? "text" : "password";
    eye.querySelector(".eye-on").classList.toggle("hidden", show);
    eye.querySelector(".eye-off").classList.toggle("hidden", !show);
    eye.setAttribute("aria-label", show ? "隐藏密码" : "显示密码");
    pw.focus();
  });

  pw.addEventListener("input", clearError);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (submit.disabled) return;

    const password = pw.value.trim();
    if (!password) {
      showError("请先输入管理密码");
      return;
    }

    clearError();
    submit.disabled = true;
    submit.classList.add("loading");
    submit.querySelector(".txt").textContent = "验证中";

    try {
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: password, remember: remember.checked }),
      });

      if (res.ok) {
        submit.querySelector(".txt").textContent = "登录成功";
        location.replace(next);
        return;
      }

      let detail = "登录失败，请重试";
      try {
        const data = await res.json();
        if (data && typeof data.detail === "string") detail = data.detail;
      } catch (_) {
        if (res.status === 429) detail = "请求过于频繁，请稍后再试";
      }
      showError(detail);
    } catch (_) {
      showError("网络异常，请检查连接后重试");
    } finally {
      submit.disabled = false;
      submit.classList.remove("loading");
      submit.querySelector(".txt").textContent = "登录后台";
    }
  });

  pw.focus();
})();
