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
  let verifying = false;

  function showError(msg, focusPassword) {
    clearTimeout(timer);
    err.textContent = msg;
    err.classList.add("show");
    err.classList.remove("shake");
    if (focusPassword !== false) {
      field.classList.add("bad");
      pw.focus();
      pw.select();
    }
    void err.offsetWidth;
    err.classList.add("shake");
    timer = setTimeout(() => err.classList.remove("shake"), 400);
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
    if (submit.disabled || verifying) return;

    const password = pw.value.trim();
    if (!password) {
      showError("请先输入管理密码");
      return;
    }

    clearError();

    // 点击登录时弹出滑块验证，通过后拿到一次性通行证再提交登录
    verifying = true;
    let pass = null;
    try {
      if (window.SliderCaptcha && SliderCaptcha.verify) {
        pass = await SliderCaptcha.verify({
          title: "管理员登录验证",
          subtitle: "拖动滑块完成拼图，验证通过后将继续登录",
          scope: "login",
        });
      } else {
        showError("验证组件加载失败，请刷新页面后重试");
      }
    } finally {
      verifying = false;
    }
    if (!pass) {
      // 用户关闭了验证弹窗，留在登录页
      pw.focus();
      return;
    }

    submit.disabled = true;
    submit.classList.add("loading");
    submit.querySelector(".txt").textContent = "验证中";

    try {
      const body = {
        password: password,
        remember: remember.checked,
        ticket: pass.ticket,
        randstr: pass.randstr,
        check: pass.check,
      };
      const res = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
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
