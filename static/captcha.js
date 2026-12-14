/* MC Copilot — 滑动拼图验证码（原生 JS，无第三方依赖）
 * 用法：const cap = new SliderCaptcha(el, { onSuccess(pass) { ... } });
 *       提交表单时带上 cap.getToken() 返回的 { ticket, randstr, check }
 */
(() => {
  "use strict";

  const WIDTH = 280;
  const HEIGHT = 170;
  const RAIL = 40; // 滑块宽度
  const GAP = 8; // 拼图与滑轨间距
  const FULL_H = HEIGHT + GAP + RAIL;

  const DEFAULTS = {
    width: WIDTH,
    height: HEIGHT,
    issueUrl: "/api/captcha/issue",
    checkUrl: "/api/captcha/check",
    barText: "向右滑动填充拼图",
    loadingText: "加载中",
    failedText: "请再试一次",
    successText: "验证成功",
    loadFailedText: "加载失败，点击右上角刷新",
    autoLoad: true,
    onSuccess: null,
    onFail: null,
  };

  const REFRESH_SVG =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
    '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/></svg>';

  class SliderCaptcha {
    constructor(el, options) {
      if (!el) throw new Error("SliderCaptcha: 找不到容器元素");
      this.el = el;
      this.opts = Object.assign({}, DEFAULTS, options || {});
      this.width = this.opts.width;
      this.height = this.opts.height;

      this.pass = null;
      this.challenge = "";
      this.stamp = 0;
      this.scale = 1;
      this.loaded = false;
      this.loading = false;
      this.checking = false;
      this.dragging = false;
      this.moveX = -1;
      this.originX = 0;
      this.originY = 0;
      this.trail = [];

      this._build();
      this._bind();
      this.fit();
      if (this.opts.autoLoad) this.load();
    }

    /* ---------------- DOM ---------------- */

    _build() {
      const inner = document.createElement("div");
      inner.className = "slidercaptcha-inner";

      const bg = document.createElement("canvas");
      bg.className = "captcha-body-bg placeholder";
      bg.width = this.width - 2;
      bg.height = this.height;

      const block = document.createElement("canvas");
      block.className = "captcha-body-bar";
      block.width = this.width - 2;
      block.height = this.height;

      const refresh = document.createElement("button");
      refresh.type = "button";
      refresh.className = "refreshIcon";
      refresh.setAttribute("aria-label", "换一张");
      refresh.title = "换一张";
      refresh.innerHTML = REFRESH_SVG;

      const box = document.createElement("div");
      box.className = "sliderContainer";

      const mask = document.createElement("div");
      mask.className = "sliderMask";

      const slider = document.createElement("div");
      slider.className = "captcha-slider";
      slider.setAttribute("role", "slider");
      slider.setAttribute("aria-label", "拖动滑块完成拼图");
      slider.tabIndex = 0;

      const icon = document.createElement("i");
      icon.className = "sliderIcon";
      icon.setAttribute("aria-hidden", "true");
      slider.appendChild(icon);

      const text = document.createElement("span");
      text.className = "sliderText";

      box.appendChild(mask);
      box.appendChild(slider);
      box.appendChild(text);
      inner.appendChild(bg);
      inner.appendChild(block);
      inner.appendChild(refresh);
      inner.appendChild(box);

      this.el.classList.add("slidercaptcha");
      this.el.textContent = "";
      this.el.appendChild(inner);

      this.inner = inner;
      this.bgCanvas = bg;
      this.blockCanvas = block;
      this.refreshBtn = refresh;
      this.sliderBox = box;
      this.slider = slider;
      this.mask = mask;
      this.text = text;
      this.bgCtx = bg.getContext("2d");
      this.blockCtx = block.getContext("2d");
    }

    _bind() {
      this.refreshBtn.addEventListener("click", () => this.refresh());

      this.slider.addEventListener("pointerdown", (e) => this._onDown(e));
      // move/up 挂在 window 上，拖出滑轨甚至拖出组件也能继续跟随、松手结算
      window.addEventListener("pointermove", (e) => this._onMove(e));
      window.addEventListener("pointerup", (e) => this._onUp(e));
      window.addEventListener("pointercancel", (e) => this._onUp(e));

      this._onResize = () => this.fit();
      window.addEventListener("resize", this._onResize);
      if (typeof ResizeObserver === "function" && this.el.parentElement) {
        this._ro = new ResizeObserver(() => this.fit());
        this._ro.observe(this.el.parentElement);
      }
    }

    /* ---------------- 自适应宽度 ---------------- */

    fit() {
      const parent = this.el.parentElement;
      const avail = parent ? parent.clientWidth : this.width;
      let scale = 1;
      if (avail > 0 && avail < this.width) scale = Math.max(0.5, avail / this.width);
      this.scale = scale;
      this.inner.style.transform = scale < 1 ? `scale(${scale})` : "";
      this.el.style.width = `${Math.round(this.width * scale)}px`;
      this.el.style.height = `${Math.round(FULL_H * scale)}px`;
    }

    /* ---------------- 对外方法 ---------------- */

    /** 当前通过的通行证；还没通过或已重置时返回 null */
    getToken() {
      return this.pass ? Object.assign({}, this.pass) : null;
    }

    /** 换一道新题（清掉已通过的通行证） */
    refresh() {
      this.load();
    }

    /** 兼容外部统一叫法：重置等同换新题 */
    reset() {
      this.load();
    }

    /** 静默作废：丢掉通行证与当前题目，不立即发请求；下次 ensureLoaded 再取新题 */
    invalidate() {
      this.stamp += 1;
      this.pass = null;
      this.challenge = "";
      this.loading = false;
      this.loaded = false;
      this.checking = false;
      this._resetHandle();
      this._setText(this.opts.barText, false);
    }

    /** 延迟加载：弹窗首次打开时再请求题目 */
    ensureLoaded() {
      this.fit();
      if (!this.loaded && !this.loading) this.load();
    }

    /* ---------------- 文字与状态 ---------------- */

    _setText(text, loading, danger) {
      this.text.classList.toggle("text-danger", !!danger);
      if (loading) {
        this.text.innerHTML = '<span class="slidercaptcha-loading" aria-hidden="true"></span>';
        this.text.appendChild(document.createTextNode(text));
      } else {
        this.text.textContent = text;
      }
    }

    _resetHandle() {
      this.sliderBox.classList.remove(
        "sliderContainer_active",
        "sliderContainer_success",
        "sliderContainer_fail"
      );
      this.slider.style.left = "0px";
      this.blockCanvas.style.left = "0px";
      this.mask.style.width = "0px";
      this.dragging = false;
      this.moveX = -1;
      this.trail = [];
    }

    /* ---------------- 发题与绘制 ---------------- */

    load() {
      const stamp = ++this.stamp;
      this.pass = null;
      this.challenge = "";
      this.loaded = false;
      this.loading = true;
      this.checking = false;
      this._resetHandle();
      this.bgCanvas.classList.add("placeholder");
      this.bgCtx.clearRect(0, 0, this.bgCanvas.width, this.bgCanvas.height);
      this.blockCtx.clearRect(0, 0, this.blockCanvas.width, this.blockCanvas.height);
      this._setText(this.opts.loadingText, true);

      const ctrl = new AbortController();
      const timer = setTimeout(() => {
        try {
          ctrl.abort();
        } catch (_) {}
      }, 12000);

      fetch(this.opts.issueUrl, {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
        signal: ctrl.signal,
      })
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          return res.json();
        })
        .then((data) => {
          clearTimeout(timer);
          if (stamp !== this.stamp) return null;
          if (!data || !data.bg || !data.piece || typeof data.challenge !== "string") {
            throw new Error("bad payload");
          }
          return this._paint(data, stamp);
        })
        .catch(() => {
          clearTimeout(timer);
          if (stamp !== this.stamp) return;
          this.loading = false;
          this.loaded = false;
          this.challenge = "";
          this._setText(this.opts.loadFailedText, false, true);
          this._call(this.opts.onFail);
        });
    }

    _paint(data, stamp) {
      return new Promise((resolve, reject) => {
        const bg = new Image();
        const piece = new Image();
        let pending = 2;
        let failed = false;

        const finish = () => {
          pending -= 1;
          if (pending > 0 || failed) return;
          if (stamp !== this.stamp) {
            reject(new Error("stale"));
            return;
          }
          this.challenge = data.challenge;
          this.loaded = true;
          this.loading = false;
          this.bgCanvas.classList.remove("placeholder");
          this._setText(this.opts.barText, false);
          resolve();
        };
        const fail = () => {
          if (failed) return;
          failed = true;
          reject(new Error("image"));
        };

        bg.onload = () => {
          if (stamp !== this.stamp) return fail();
          this.bgCtx.clearRect(0, 0, this.bgCanvas.width, this.bgCanvas.height);
          this.bgCtx.drawImage(bg, 0, 0);
          finish();
        };
        piece.onload = () => {
          if (stamp !== this.stamp) return fail();
          const w = piece.naturalWidth || piece.width;
          this.blockCanvas.width = w;
          this.blockCanvas.height = this.height;
          this.blockCtx.clearRect(0, 0, w, this.height);
          this.blockCtx.drawImage(piece, 0, 0);
          finish();
        };
        bg.onerror = fail;
        piece.onerror = fail;
        bg.src = data.bg;
        piece.src = data.piece;
      });
    }

    /* ---------------- 拖动 ---------------- */

    _onDown(e) {
      if (this.checking || this.dragging || !this.challenge || this.pass) return;
      if (typeof e.button === "number" && e.button !== 0) return;
      this.dragging = true;
      this.originX = e.clientX;
      this.originY = e.clientY;
      this.moveX = -1;
      this.trail = [];
      this.sliderBox.classList.add("sliderContainer_active");
      this.sliderBox.classList.remove("sliderContainer_success", "sliderContainer_fail");
      try {
        this.slider.setPointerCapture(e.pointerId);
      } catch (_) {}
      if (e.cancelable) e.preventDefault();
    }

    _onMove(e) {
      if (!this.dragging) return;
      const dx = (e.clientX - this.originX) / this.scale;
      this.moveX = dx;
      if (dx < 0 || dx + RAIL > this.width) return;
      if (e.cancelable) e.preventDefault();
      this.slider.style.left = `${dx - 1}px`;
      const blockLeft = ((this.width - RAIL - 20) / (this.width - RAIL)) * dx;
      this.blockCanvas.style.left = `${blockLeft}px`;
      this.mask.style.width = `${dx + 4}px`;
      this.trail.push(Math.round((e.clientY - this.originY) / this.scale));
    }

    _onUp() {
      if (!this.dragging) return;
      this.dragging = false;
      this.sliderBox.classList.remove("sliderContainer_active");
      if (this.moveX < 0 || this.checking) return;
      const left = parseFloat(this.blockCanvas.style.left) || 0;
      this._submit(left, this.trail.slice());
    }

    /* ---------------- 校验 ---------------- */

    _submit(offset, trail) {
      if (this.checking || !this.challenge) return;
      this.checking = true;
      const stamp = this.stamp;
      this._setText(this.opts.loadingText, true);

      const ctrl = new AbortController();
      const timer = setTimeout(() => {
        try {
          ctrl.abort();
        } catch (_) {}
      }, 12000);

      const fail = () => {
        clearTimeout(timer);
        if (stamp !== this.stamp) return;
        this.checking = false;
        this.pass = null;
        this.sliderBox.classList.remove("sliderContainer_success", "sliderContainer_active");
        this.sliderBox.classList.add("sliderContainer_fail");
        this._setText(this.opts.failedText, false);
        this._call(this.opts.onFail);
        // 给失败态一点展示时间，然后换一道新题
        setTimeout(() => {
          if (stamp === this.stamp) this.refresh();
        }, 700);
      };

      fetch(this.opts.checkUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
        body: JSON.stringify({
          challenge: this.challenge,
          offset: Math.round(offset),
          trail,
        }),
      })
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          return res.json();
        })
        .then((data) => {
          clearTimeout(timer);
          if (stamp !== this.stamp) return;
          if (!data || !data.ticket || !data.randstr || !data.check) throw new Error("bad pass");
          this.checking = false;
          this.pass = { ticket: data.ticket, randstr: data.randstr, check: data.check };
          this.sliderBox.classList.remove("sliderContainer_active", "sliderContainer_fail");
          this.sliderBox.classList.add("sliderContainer_success");
          this._setText(this.opts.successText, false);
          this._call(this.opts.onSuccess, this.pass);
        })
        .catch(() => fail());
    }

    _call(fn, arg) {
      if (typeof fn !== "function") return;
      try {
        fn(arg);
      } catch (err) {
        if (window.console && console.error) console.error(err);
      }
    }
  }

  window.SliderCaptcha = SliderCaptcha;
})();
