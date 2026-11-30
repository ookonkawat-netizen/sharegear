(() => {
  "use strict";

  const TOKEN_KEY = "sharegear_token";

  const CATEGORY_NAMES = {
    camping: "อุปกรณ์แคมป์ปิ้ง",
    camera: "กล้อง & เลนส์",
    tools: "เครื่องมือช่างเฉพาะทาง",
    fashion: "แฟชั่น & ชุดออกงาน",
  };

  const ROLE_NAMES = {
    renter: "ผู้เช่า (Renter)",
    owner: "ผู้ให้เช่า (Owner)",
    admin: "ผู้ดูแลระบบ (Admin)",
  };

  const KYC_LABELS = {
    unverified: "ยังไม่ยืนยันตัวตน",
    pending: "รอเจ้าหน้าที่ตรวจสอบ",
    approved: "ยืนยันตัวตนแล้ว",
    rejected: "ไม่ผ่านการตรวจสอบ",
  };

  const STATUS_LABELS = {
    pending_payment: "รอชำระเงิน",
    confirmed: "ยืนยันการจอง",
    active: "กำลังใช้งาน",
    completed: "คืนของเรียบร้อย (คืนค่ามัดจำ)",
    cancelled: "ยกเลิก",
  };

  const state = {
    token: localStorage.getItem(TOKEN_KEY) || "",
    user: null,
    view: "home",
    gear: [],
    filters: {
      category: "all",
      location: "all",
      start_date: "",
      end_date: "",
      q: "",
    },
    adminTab: "overview",
    ownerTab: "inventory",
  };

  // ---------- UTILITIES ----------
  const $ = (id) => document.getElementById(id);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTHB(amount) {
    return "฿" + Number(amount || 0).toLocaleString("th-TH");
  }

  function todayISO() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function addDaysISO(iso, delta) {
    const [y, m, d] = iso.split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    dt.setDate(dt.getDate() + delta);
    return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(
      dt.getDate()
    ).padStart(2, "0")}`;
  }

  function diffDaysInclusive(startIso, endIso) {
    if (!startIso || !endIso) return 0;
    const [sy, sm, sd] = startIso.split("-").map(Number);
    const [ey, em, ed] = endIso.split("-").map(Number);
    const s = Date.UTC(sy, sm - 1, sd);
    const e = Date.UTC(ey, em - 1, ed);
    return Math.floor((e - s) / 86400000) + 1;
  }

  function showToast(message, isError = false) {
    const container = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast${isError ? " error" : ""}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, 3800);
  }

  async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }
    if (state.token) {
      headers["Authorization"] = `Bearer ${state.token}`;
    }
    const res = await fetch(path, {
      ...options,
      headers,
      body:
        options.body && typeof options.body === "object" && !(options.body instanceof FormData)
          ? JSON.stringify(options.body)
          : options.body,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `เกิดข้อผิดพลาด (${res.status})`);
    }
    return data;
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("ไม่สามารถอ่านไฟล์รูปภาพได้"));
      reader.readAsDataURL(file);
    });
  }

  // ---------- MODAL ----------
  function openModal(html) {
    $("modalBody").innerHTML = html;
    $("modalBackdrop").classList.remove("hidden");
    document.body.style.overflow = "hidden";
  }

  function closeModal() {
    $("modalBackdrop").classList.add("hidden");
    $("modalBody").innerHTML = "";
    document.body.style.overflow = "";
  }

  // ---------- AUTH & NAVIGATION ----------
  async function restoreSession() {
    if (!state.token) {
      updateAuthUI();
      return;
    }
    try {
      const res = await api("/api/auth/me");
      state.user = res.user;
    } catch {
      state.token = "";
      state.user = null;
      localStorage.removeItem(TOKEN_KEY);
    }
    updateAuthUI();
  }

  function updateAuthUI() {
    const loggedIn = Boolean(state.user);
    $("openAuthBtn").classList.toggle("hidden", loggedIn);
    $("userPill").classList.toggle("hidden", !loggedIn);

    $("navMyBookingsBtn").classList.toggle("hidden", !loggedIn);
    $("navOwnerBtn").classList.toggle(
      "hidden",
      !loggedIn || !["owner", "admin"].includes(state.user.role)
    );
    $("navAdminBtn").classList.toggle("hidden", !loggedIn || state.user.role !== "admin");

    if (loggedIn) {
      $("userNameDisplay").textContent = state.user.full_name;
      $("userRoleDisplay").textContent = ROLE_NAMES[state.user.role] || state.user.role;
      $("userAvatar").textContent = (state.user.full_name || "S").charAt(0).toUpperCase();
    }
  }

  async function switchView(viewName) {
    if (viewName === "renter" && !state.user) {
      openAuthModal("login");
      return;
    }
    if (viewName === "owner" && (!state.user || !["owner", "admin"].includes(state.user.role))) {
      showToast("กรุณาเข้าสู่ระบบด้วยบัญชีผู้ให้เช่า (Owner) หรือผู้ดูแลระบบ", true);
      openAuthModal("login");
      return;
    }
    if (viewName === "admin" && (!state.user || state.user.role !== "admin")) {
      showToast("เฉพาะผู้ดูแลระบบ (Admin) เท่านั้น", true);
      return;
    }

    state.view = viewName;
    $("homeView").classList.toggle("hidden", viewName !== "home");
    $("renterView").classList.toggle("hidden", viewName !== "renter");
    $("ownerView").classList.toggle("hidden", viewName !== "owner");
    $("adminView").classList.toggle("hidden", viewName !== "admin");

    document.querySelectorAll(".nav-tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    $("navbar").classList.remove("open");
    window.scrollTo({ top: 0, behavior: "smooth" });

    if (viewName === "home") {
      await loadGearCatalog();
    } else if (viewName === "renter") {
      await loadRenterPortal();
    } else if (viewName === "owner") {
      await loadOwnerPortal();
    } else if (viewName === "admin") {
      await loadAdminDashboard();
    }
  }

  // ---------- AUTH MODAL ----------
  function openAuthModal(defaultTab = "login") {
    openModal(`
      <div class="auth-modal">
        <div style="display:flex;gap:10px;margin-bottom:18px;">
          <button class="tab-btn ${defaultTab === "login" ? "active" : ""}" id="tabLoginBtn">เข้าสู่ระบบ</button>
          <button class="tab-btn ${defaultTab === "register" ? "active" : ""}" id="tabRegisterBtn">สมัครสมาชิกใหม่</button>
        </div>

        <form id="loginForm" class="form-stack ${defaultTab === "login" ? "" : "hidden"}">
          <h2 style="margin:0;">ยินดีต้อนรับสู่ SHAREGEAR</h2>
          <p style="margin:0;color:#64748b;font-size:0.9rem;">เข้าสู่ระบบเพื่อจองอุปกรณ์ อัปโหลดบัตรประชาชน KYC หรือจัดการร้านเช่า</p>
          <div class="field">
            <label>อีเมล</label>
            <input type="email" id="loginEmail" required placeholder="name@example.com" />
          </div>
          <div class="field">
            <label>รหัสผ่าน</label>
            <input type="password" id="loginPassword" required placeholder="อย่างน้อย 6 ตัวอักษร" />
          </div>
          <button type="submit" class="btn btn-emerald btn-lg">เข้าสู่ระบบ</button>

          <div class="demo-accounts">
            <strong style="font-size:0.86rem;color:#064e3b;">⚡ ทดลองใช้งานทันที (1-Click Demo Login)</strong>
            <div class="demo-btn-grid">
              <button type="button" class="btn btn-white btn-sm demo-login-btn" data-email="renter@sharegear.co" data-pass="renter123">ผู้เช่า (Renter)</button>
              <button type="button" class="btn btn-white btn-sm demo-login-btn" data-email="owner@sharegear.co" data-pass="owner123">ผู้ให้เช่า (Owner)</button>
              <button type="button" class="btn btn-lime btn-sm demo-login-btn" data-email="admin@sharegear.co" data-pass="admin123">ผู้ดูแลระบบ (Admin)</button>
              <button type="button" class="btn btn-white btn-sm demo-login-btn" data-email="pim@sharegear.co" data-pass="pim1234">สมาชิก รอตรวจ KYC</button>
            </div>
          </div>
        </form>

        <form id="registerForm" class="form-stack ${defaultTab === "register" ? "" : "hidden"}">
          <h2 style="margin:0;">สร้างบัญชี SHAREGEAR</h2>
          <div class="form-grid-2">
            <div class="field">
              <label>ชื่อ - นามสกุล</label>
              <input type="text" id="regName" required placeholder="เช่น สมชาย ใจดี" />
            </div>
            <div class="field">
              <label>เบอร์โทรศัพท์</label>
              <input type="tel" id="regPhone" required placeholder="08x-xxx-xxxx" />
            </div>
          </div>
          <div class="form-grid-2">
            <div class="field">
              <label>อีเมล</label>
              <input type="email" id="regEmail" required placeholder="you@example.com" />
            </div>
            <div class="field">
              <label>รหัสผ่าน (6 ตัวขึ้นไป)</label>
              <input type="password" id="regPassword" required minlength="6" placeholder="••••••" />
            </div>
          </div>
          <div class="field">
            <label>ประเภทบัญชีที่ต้องการ</label>
            <select id="regRole">
              <option value="renter">ผู้เช่าอุปกรณ์ (Renter) — ค้นหาและจองอุปกรณ์</option>
              <option value="owner">ผู้ให้เช่าอุปกรณ์ (Owner) — ลงปล่อยเช่าอุปกรณ์สร้างรายได้</option>
            </select>
          </div>
          <button type="submit" class="btn btn-lime btn-lg">สมัครสมาชิกและเข้าสู่ระบบ</button>
        </form>
      </div>
    `);

    $("tabLoginBtn").onclick = () => {
      $("tabLoginBtn").classList.add("active");
      $("tabRegisterBtn").classList.remove("active");
      $("loginForm").classList.remove("hidden");
      $("registerForm").classList.add("hidden");
    };
    $("tabRegisterBtn").onclick = () => {
      $("tabRegisterBtn").classList.add("active");
      $("tabLoginBtn").classList.remove("active");
      $("registerForm").classList.remove("hidden");
      $("loginForm").classList.add("hidden");
    };

    document.querySelectorAll(".demo-login-btn").forEach((btn) => {
      btn.onclick = async () => {
        await performLogin(btn.dataset.email, btn.dataset.pass);
      };
    });

    $("loginForm").onsubmit = async (e) => {
      e.preventDefault();
      await performLogin($("loginEmail").value, $("loginPassword").value);
    };

    $("registerForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/auth/register", {
          method: "POST",
          body: {
            full_name: $("regName").value.trim(),
            phone: $("regPhone").value.trim(),
            email: $("regEmail").value.trim(),
            password: $("regPassword").value,
            role: $("regRole").value,
          },
        });
        state.token = res.token;
        state.user = res.user;
        localStorage.setItem(TOKEN_KEY, res.token);
        updateAuthUI();
        closeModal();
        showToast(`ยินดีต้อนรับคุณ ${res.user.full_name}!`);
      } catch (err) {
        showToast(err.message, true);
      }
    };
  }

  async function performLogin(email, password) {
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: { email, password },
      });
      state.token = res.token;
      state.user = res.user;
      localStorage.setItem(TOKEN_KEY, res.token);
      updateAuthUI();
      closeModal();
      showToast(`เข้าสู่ระบบสำเร็จ: ${res.user.full_name}`);
      if (state.user.role === "admin") {
        switchView("admin");
      } else if (state.user.role === "owner") {
        switchView("owner");
      }
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // ---------- CATALOG & SEARCH ----------
  async function loadGearCatalog() {
    const params = new URLSearchParams();
    if (state.filters.category && state.filters.category !== "all") {
      params.set("category", state.filters.category);
    }
    if (state.filters.location && state.filters.location !== "all") {
      params.set("location", state.filters.location);
    }
    if (state.filters.start_date && state.filters.end_date) {
      params.set("start_date", state.filters.start_date);
      params.set("end_date", state.filters.end_date);
    }
    if (state.filters.q) {
      params.set("q", state.filters.q);
    }

    try {
      const data = await api(`/api/gear?${params.toString()}`);
      state.gear = data.items || [];
      renderGearGrid();
      updateFilterSummary();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function updateFilterSummary() {
    const parts = [];
    if (state.filters.category !== "all") {
      parts.push(`หมวดหมู่: ${CATEGORY_NAMES[state.filters.category]}`);
    }
    if (state.filters.location !== "all") {
      parts.push(`พื้นที่: ${state.filters.location}`);
    }
    if (state.filters.start_date && state.filters.end_date) {
      parts.push(`ว่างช่วง ${state.filters.start_date} ถึง ${state.filters.end_date}`);
    }
    if (state.filters.q) {
      parts.push(`คำค้น "${state.filters.q}"`);
    }
    $("catalogFilterSummary").textContent = parts.length
      ? `ตัวกรอง: ${parts.join(" • ")} (${state.gear.length} รายการ)`
      : `แสดงอุปกรณ์พร้อมเช่าทั้งหมด (${state.gear.length} รายการ)`;

    document.querySelectorAll("#categoryPills .pill").forEach((pill) => {
      pill.classList.toggle("active", pill.dataset.category === state.filters.category);
    });
    document.querySelectorAll(".category-card").forEach((card) => {
      card.classList.toggle("active", card.dataset.category === state.filters.category);
    });
  }

  function renderGearGrid() {
    const grid = $("gearGrid");
    if (!state.gear.length) {
      grid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <h3>ไม่พบอุปกรณ์ที่ตรงกับเงื่อนไข</h3>
          <p>ลองเปลี่ยนช่วงวันที่ หมวดหมู่ หรือพื้นที่ค้นหาใหม่อีกครั้ง</p>
        </div>
      `;
      return;
    }

    grid.innerHTML = state.gear
      .map(
        (item) => `
      <article class="gear-card">
        <div class="gear-thumb">
          <img src="${esc(item.image_url)}" alt="${esc(item.title)}" />
          <span class="gear-cat-badge">${esc(item.category_name)}</span>
          <span class="gear-loc-badge">📍 ${esc(item.location)}</span>
        </div>
        <div class="gear-body">
          <h3 class="gear-title">${esc(item.title)}</h3>
          <p class="gear-desc">${esc(item.description)}</p>
          <div class="gear-specs">
            ${(item.specs || [])
              .slice(0, 3)
              .map((sp) => `<span class="spec-chip">${esc(sp)}</span>`)
              .join("")}
          </div>
          <div class="gear-footer">
            <div class="gear-price">
              <strong>${formatTHB(item.daily_price)}</strong><span>/วัน</span>
              <span class="gear-deposit">มัดจำ ${formatTHB(item.deposit_amount)}</span>
            </div>
            <button class="btn btn-emerald btn-sm open-gear-btn" data-id="${item.id}">
              จองเลย
            </button>
          </div>
        </div>
      </article>
    `
      )
      .join("");

    grid.querySelectorAll(".open-gear-btn").forEach((btn) => {
      btn.onclick = () => openGearBookingModal(Number(btn.dataset.id));
    });
  }

  // ---------- BOOKING MODAL & INTERACTIVE CALENDAR ----------
  async function openGearBookingModal(gearId) {
    try {
      const data = await api(`/api/gear/${gearId}`);
      const item = data.item;
      const bookedRanges = data.booked_ranges || [];

      const today = todayISO();
      let initStart = state.filters.start_date >= today ? state.filters.start_date : addDaysISO(today, 1);
      let initEnd = state.filters.end_date >= initStart ? state.filters.end_date : initStart;

      // Check if default dates overlap; if so, clear initial selection so user picks free dates
      if (rangeOverlapsBooked(initStart, initEnd, bookedRanges)) {
        initStart = "";
        initEnd = "";
      }

      const calDate = new Date();
      const calState = {
        year: calDate.getFullYear(),
        month: calDate.getMonth(),
        start: initStart,
        end: initEnd,
      };

      openModal(`
        <div id="bookingStepContainer">
          <div class="booking-modal-grid">
            <div>
              <img src="${esc(item.image_url)}" alt="${esc(item.title)}" style="width:100%;height:210px;object-fit:cover;border-radius:16px;" />
              <div style="margin-top:14px;">
                <span class="tag-lime">${esc(item.category_name)} • 📍 ${esc(item.location)}</span>
                <h2 style="margin:8px 0 6px;font-size:1.3rem;">${esc(item.title)}</h2>
                <p style="margin:0 0 10px;color:#475569;font-size:0.9rem;">${esc(item.description)}</p>
                <div class="gear-specs" style="margin-bottom:12px;">
                  ${(item.specs || []).map((s) => `<span class="spec-chip">${esc(s)}</span>`).join("")}
                </div>
                <div style="font-size:0.84rem;color:#64748b;">
                  เจ้าของอุปกรณ์: <strong style="color:#064e3b;">${esc(item.owner_name)}</strong> • คะแนนรีวิว ★ ${esc(item.rating)}
                </div>
              </div>
            </div>

            <div>
              <h3 style="margin:0 0 10px;">เลือกวันที่ว่างจากปฏิทิน</h3>
              <div class="calendar-box">
                <div class="cal-header">
                  <button type="button" class="cal-nav-btn" id="calPrevBtn">‹</button>
                  <strong id="calMonthLabel"></strong>
                  <button type="button" class="cal-nav-btn" id="calNextBtn">›</button>
                </div>
                <div class="cal-weekdays">
                  <span>อา</span><span>จ</span><span>อ</span><span>พ</span><span>พฤ</span><span>ศ</span><span>ส</span>
                </div>
                <div class="cal-days" id="calDaysGrid"></div>
                <div class="cal-legend">
                  <span><i class="legend-dot" style="background:#064e3b;"></i>วันที่เลือก</span>
                  <span><i class="legend-dot" style="background:#fee2e2;border:1px solid #dc2626;"></i>ไม่ว่าง (มีคิวจอง)</span>
                </div>
              </div>

              <div class="form-grid-2" style="margin-top:12px;">
                <div class="field">
                  <label>วันที่รับอุปกรณ์</label>
                  <input type="date" id="bkStartDate" min="${today}" value="${esc(calState.start)}" />
                </div>
                <div class="field">
                  <label>วันที่คืนอุปกรณ์</label>
                  <input type="date" id="bkEndDate" min="${today}" value="${esc(calState.end)}" />
                </div>
              </div>

              <div class="field" style="margin-top:10px;">
                <label>หมายเหตุถึงผู้ให้เช่า (ถ้ามี)</label>
                <input type="text" id="bkNotes" placeholder="เช่น เวลารับ-คืนอุปกรณ์ที่สะดวก" />
              </div>

              <div class="summary-box" id="bkSummaryBox"></div>

              <button type="button" class="btn btn-lime btn-lg full-width" id="confirmBookingBtn" style="margin-top:14px;">
                ยืนยันการจองและไปหน้าชำระเงิน
              </button>
            </div>
          </div>
        </div>
      `);

      const renderCalendar = () => {
        const monthNames = [
          "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
          "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
        ];
        $("calMonthLabel").textContent = `${monthNames[calState.month]} ${calState.year + 543}`;
        const firstDay = new Date(calState.year, calState.month, 1).getDay();
        const daysInMonth = new Date(calState.year, calState.month + 1, 0).getDate();

        const cells = [];
        for (let i = 0; i < firstDay; i++) {
          cells.push(`<button type="button" class="cal-day empty" disabled></button>`);
        }
        for (let d = 1; d <= daysInMonth; d++) {
          const iso = `${calState.year}-${String(calState.month + 1).padStart(2, "0")}-${String(
            d
          ).padStart(2, "0")}`;
          const isPast = iso < today;
          const isBooked = dateInBookedRanges(iso, bookedRanges);
          const isSelected = iso === calState.start || iso === calState.end;
          const inRange =
            calState.start && calState.end && iso > calState.start && iso < calState.end;

          const classes = ["cal-day"];
          if (isPast) classes.push("past");
          if (isBooked) classes.push("booked");
          if (isSelected) classes.push("selected");
          else if (inRange) classes.push("in-range");

          cells.push(
            `<button type="button" class="${classes.join(" ")}" data-date="${iso}" ${
              isPast || isBooked ? "disabled" : ""
            }>${d}</button>`
          );
        }
        $("calDaysGrid").innerHTML = cells.join("");

        $("calDaysGrid").querySelectorAll(".cal-day[data-date]").forEach((btn) => {
          btn.onclick = () => {
            const clicked = btn.dataset.date;
            if (!calState.start || (calState.start && calState.end)) {
              calState.start = clicked;
              calState.end = "";
            } else if (clicked < calState.start) {
              calState.start = clicked;
              calState.end = "";
            } else {
              if (rangeOverlapsBooked(calState.start, clicked, bookedRanges)) {
                showToast("ช่วงวันที่เลือกมีวันไม่ว่างคั่นอยู่ กรุณาเลือกช่วงอื่น", true);
                return;
              }
              calState.end = clicked;
            }
            $("bkStartDate").value = calState.start;
            $("bkEndDate").value = calState.end || calState.start;
            renderCalendar();
            renderSummary();
          };
        });
      };

      const renderSummary = () => {
        const s = $("bkStartDate").value;
        const e = $("bkEndDate").value || s;
        if (!s) {
          $("bkSummaryBox").innerHTML = `<div style="color:#64748b;font-size:0.88rem;">กรุณาเลือกวันรับและวันคืนอุปกรณ์จากปฏิทิน</div>`;
          return;
        }
        if (e < s) {
          $("bkSummaryBox").innerHTML = `<div style="color:#dc2626;font-size:0.88rem;">วันที่คืนต้องไม่ก่อนวันที่รับอุปกรณ์</div>`;
          return;
        }
        if (rangeOverlapsBooked(s, e, bookedRanges)) {
          $("bkSummaryBox").innerHTML = `<div style="color:#dc2626;font-size:0.88rem;">⚠️ ช่วงวันที่เลือกซ้อนทับกับคิวจองที่มีอยู่แล้ว</div>`;
          return;
        }
        const days = diffDaysInclusive(s, e);
        const rentalTotal = days * item.daily_price;
        const grandTotal = rentalTotal + item.deposit_amount;
        $("bkSummaryBox").innerHTML = `
          <div class="summary-row"><span>ระยะเวลาเช่า</span><strong>${days} วัน (${s} ถึง ${e})</strong></div>
          <div class="summary-row"><span>ค่าเช่า (${formatTHB(item.daily_price)} × ${days} วัน)</span><span>${formatTHB(rentalTotal)}</span></div>
          <div class="summary-row"><span>ค่ามัดจำประกันอุปกรณ์ (คืนเมื่อส่งคืนครบ)</span><span>${formatTHB(item.deposit_amount)}</span></div>
          <div class="summary-row total"><span>ยอดชำระสุทธิ</span><span>${formatTHB(grandTotal)}</span></div>
        `;
      };

      $("calPrevBtn").onclick = () => {
        calState.month -= 1;
        if (calState.month < 0) {
          calState.month = 11;
          calState.year -= 1;
        }
        renderCalendar();
      };
      $("calNextBtn").onclick = () => {
        calState.month += 1;
        if (calState.month > 11) {
          calState.month = 0;
          calState.year += 1;
        }
        renderCalendar();
      };

      $("bkStartDate").onchange = () => {
        calState.start = $("bkStartDate").value;
        if (!$("bkEndDate").value || $("bkEndDate").value < calState.start) {
          $("bkEndDate").value = calState.start;
        }
        calState.end = $("bkEndDate").value;
        renderCalendar();
        renderSummary();
      };

      $("bkEndDate").onchange = () => {
        calState.end = $("bkEndDate").value;
        renderCalendar();
        renderSummary();
      };

      renderCalendar();
      renderSummary();

      $("confirmBookingBtn").onclick = async () => {
        if (!state.user) {
          showToast("กรุณาเข้าสู่ระบบก่อนทำการจองอุปกรณ์", true);
          openAuthModal("login");
          return;
        }
        const startDate = $("bkStartDate").value;
        const endDate = $("bkEndDate").value || startDate;
        if (!startDate || !endDate) {
          showToast("กรุณาเลือกวันที่ต้องการเช่า", true);
          return;
        }
        try {
          const res = await api("/api/bookings", {
            method: "POST",
            body: {
              gear_id: item.id,
              start_date: startDate,
              end_date: endDate,
              notes: $("bkNotes").value.trim(),
            },
          });
          showToast("สร้างรายการจองสำเร็จ! กรุณาชำระเงินและอัปโหลดสลิป");
          renderPaymentSlipStep(res.booking);
        } catch (err) {
          showToast(err.message, true);
        }
      };
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderPaymentSlipStep(booking) {
    $("bookingStepContainer").innerHTML = `
      <div style="text-align:center;max-width:520px;margin:0 auto;">
        <span class="status-badge status-pending_payment">สถานะ: ${esc(booking.status_label)}</span>
        <h2 style="margin:10px 0 6px;">สรุปยอดชำระเงิน #SG-${booking.id}</h2>
        <p style="margin:0 0 16px;color:#64748b;">${esc(booking.gear_title)} (${booking.days} วัน)</p>

        <div class="summary-box" style="text-align:left;margin-bottom:18px;">
          <div class="summary-row"><span>ค่าเช่ารวม</span><span>${formatTHB(booking.rental_total)}</span></div>
          <div class="summary-row"><span>ค่ามัดจำ</span><span>${formatTHB(booking.deposit_amount)}</span></div>
          <div class="summary-row total"><span>ยอดโอนชำระ</span><span>${formatTHB(booking.grand_total)}</span></div>
        </div>

        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:16px;padding:18px;margin-bottom:18px;">
          <strong style="color:#064e3b;">โอนเงินผ่านพร้อมเพย์ (SHAREGEAR ESCROW)</strong>
          <div style="margin:10px auto;width:150px;height:150px;background:#fff;border:2px solid #064e3b;border-radius:14px;display:grid;place-items:center;">
            <svg viewBox="0 0 100 100" width="124" height="124">
              <rect x="6" y="6" width="28" height="28" fill="#022c22"/>
              <rect x="12" y="12" width="16" height="16" fill="#fff"/>
              <rect x="16" y="16" width="8" height="8" fill="#022c22"/>
              <rect x="66" y="6" width="28" height="28" fill="#022c22"/>
              <rect x="72" y="12" width="16" height="16" fill="#fff"/>
              <rect x="76" y="16" width="8" height="8" fill="#022c22"/>
              <rect x="6" y="66" width="28" height="28" fill="#022c22"/>
              <rect x="12" y="72" width="16" height="16" fill="#fff"/>
              <rect x="16" y="76" width="8" height="8" fill="#022c22"/>
              <rect x="42" y="12" width="14" height="14" fill="#065f46"/>
              <rect x="42" y="42" width="18" height="18" fill="#84cc16"/>
              <rect x="66" y="46" width="24" height="12" fill="#022c22"/>
              <rect x="46" y="68" width="20" height="22" fill="#022c22"/>
              <rect x="72" y="72" width="18" height="18" fill="#fb923c"/>
            </svg>
          </div>
          <div style="font-size:0.86rem;color:#334155;">PromptPay: <strong>099-999-SHARE</strong> • บจก. แชร์เกียร์</div>
        </div>

        <form id="modalSlipForm" class="form-stack" style="text-align:left;">
          <div class="field">
            <label>อัปโหลดสลิปโอนเงิน (PNG / JPG / WEBP)</label>
            <input type="file" id="modalSlipInput" accept="image/*" required />
          </div>
          <button type="submit" class="btn btn-lime btn-lg full-width">ส่งสลิปโอนเงิน</button>
          <button type="button" class="btn btn-ghost full-width" id="goToMyBookingsAfterPay">ไว้ส่งภายหลัง (ดูรายการจองของฉัน)</button>
        </form>
      </div>
    `;

    $("modalSlipForm").onsubmit = async (e) => {
      e.preventDefault();
      const file = $("modalSlipInput").files[0];
      if (!file) return;
      try {
        const dataUri = await readFileAsDataUrl(file);
        await api(`/api/bookings/${booking.id}/slip`, {
          method: "POST",
          body: { slip_image: dataUri },
        });
        showToast("อัปโหลดสลิปเรียบร้อย! รอแอดมินตรวจสอบและยืนยันการจอง");
        closeModal();
        switchView("renter");
      } catch (err) {
        showToast(err.message, true);
      }
    };

    $("goToMyBookingsAfterPay").onclick = () => {
      closeModal();
      switchView("renter");
    };
  }

  function dateInBookedRanges(iso, ranges) {
    return ranges.some((r) => iso >= r.start_date && iso <= r.end_date);
  }

  function rangeOverlapsBooked(startIso, endIso, ranges) {
    return ranges.some((r) => r.start_date <= endIso && r.end_date >= startIso);
  }

  // ---------- RENTER PORTAL & KYC ----------
  async function loadRenterPortal() {
    try {
      const [meRes, bkRes] = await Promise.all([api("/api/auth/me"), api("/api/bookings/my")]);
      state.user = meRes.user;
      updateAuthUI();
      renderKycPanel();
      renderMyBookings(bkRes.bookings || []);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderKycPanel() {
    const u = state.user;
    const statusMap = {
      unverified: { cls: "status-pending_payment", text: KYC_LABELS.unverified },
      pending: { cls: "status-confirmed", text: KYC_LABELS.pending },
      approved: { cls: "status-completed", text: KYC_LABELS.approved },
      rejected: { cls: "status-cancelled", text: KYC_LABELS.rejected },
    };
    const badge = statusMap[u.kyc_status] || statusMap.unverified;

    $("kycPanel").innerHTML = `
      <div class="panel-header">
        <h3>ยืนยันตัวตน (KYC)</h3>
        <span class="status-badge ${badge.cls}">${esc(badge.text)}</span>
      </div>
      <p style="font-size:0.86rem;color:#64748b;margin-top:0;">
        อัปโหลดภาพถ่ายบัตรประชาชนเพื่อเพิ่มความน่าเชื่อถือและปลดล็อกสิทธิ์เช่า-ปล่อยเช่าอย่างมั่นใจ
      </p>
      ${
        u.kyc_id_card_path
          ? `<img src="${esc(u.kyc_id_card_path)}" alt="บัตรประชาชน KYC" class="kyc-doc-preview" style="margin-bottom:12px;" />`
          : ""
      }
      ${
        u.kyc_note
          ? `<div style="font-size:0.82rem;background:#f8fafc;border:1px solid #e2e8f0;padding:8px 12px;border-radius:10px;margin-bottom:12px;">หมายเหตุ: ${esc(u.kyc_note)}</div>`
          : ""
      }
      <form id="kycForm" class="form-stack">
        <div class="field">
          <label>เลขประจำตัวประชาชน 13 หลัก</label>
          <input type="text" id="kycIdNumber" maxlength="13" value="${esc(u.kyc_id_number || "")}" required placeholder="1100400xxxxxx" />
        </div>
        <div class="field">
          <label>อัปโหลดรูปบัตรประชาชน</label>
          <input type="file" id="kycFileInput" accept="image/*" ${u.kyc_status === "approved" ? "" : "required"} />
        </div>
        <div class="field">
          <label>หมายเหตุเพิ่มเติม (ถ้ามี)</label>
          <input type="text" id="kycNoteInput" placeholder="เช่น ส่งเอกสารยืนยันตัวตน" />
        </div>
        <button type="submit" class="btn btn-emerald">
          ${u.kyc_status === "approved" ? "อัปเดตเอกสาร KYC ใหม่" : "ส่งเอกสารยืนยันตัวตน KYC"}
        </button>
      </form>
    `;

    $("kycForm").onsubmit = async (e) => {
      e.preventDefault();
      const file = $("kycFileInput").files[0];
      if (!file) {
        showToast("กรุณาเลือกไฟล์รูปภาพบัตรประชาชน", true);
        return;
      }
      try {
        const dataUri = await readFileAsDataUrl(file);
        const res = await api("/api/kyc/submit", {
          method: "POST",
          body: {
            id_number: $("kycIdNumber").value.trim(),
            note: $("kycNoteInput").value.trim(),
            id_card_image: dataUri,
          },
        });
        state.user = res.user;
        renderKycPanel();
        showToast("ส่งเอกสาร KYC เรียบร้อย! รอเจ้าหน้าที่อนุมัติ");
      } catch (err) {
        showToast(err.message, true);
      }
    };
  }

  function renderStatusStepper(status) {
    if (status === "cancelled") {
      return `<div class="status-badge status-cancelled">รายการนี้ถูกยกเลิกแล้ว</div>`;
    }
    const order = ["pending_payment", "confirmed", "active", "completed"];
    const idx = order.indexOf(status);
    const labels = ["1. รอชำระเงิน", "2. ยืนยันการจอง", "3. กำลังใช้งาน", "4. คืนของ & คืนมัดจำ"];
    return `
      <div class="status-stepper">
        ${labels
          .map((lbl, i) => {
            const cls = i < idx ? "done" : i === idx ? "current" : "";
            return `<div class="stepper-node ${cls}">${lbl}</div>`;
          })
          .join("")}
      </div>
    `;
  }

  function renderMyBookings(bookings) {
    $("myBookingsCount").textContent = `${bookings.length} รายการ`;
    const list = $("myBookingsList");
    if (!bookings.length) {
      list.innerHTML = `<div class="empty-state">ยังไม่มีรายการจองอุปกรณ์ — เลือกอุปกรณ์จากหน้าหลักได้เลย!</div>`;
      return;
    }

    list.innerHTML = bookings
      .map(
        (b) => `
      <div class="booking-card">
        <div class="booking-top">
          <div class="booking-gear-info">
            <img src="${esc(b.gear_image)}" alt="${esc(b.gear_title)}" />
            <div>
              <strong>#SG-${b.id} • ${esc(b.gear_title)}</strong>
              <div style="font-size:0.82rem;color:#64748b;">ผู้ให้เช่า: ${esc(b.owner_name)} • 📍 ${esc(b.gear_location)}</div>
            </div>
          </div>
          <span class="status-badge status-${esc(b.status)}">${esc(b.status_label)}</span>
        </div>
        ${renderStatusStepper(b.status)}
        <div class="booking-meta-grid">
          <div><small>ช่วงวันที่เช่า</small><strong>${esc(b.start_date)} → ${esc(b.end_date)} (${b.days} วัน)</strong></div>
          <div><small>ค่าเช่ารวม</small><strong>${formatTHB(b.rental_total)}</strong></div>
          <div><small>ค่ามัดจำ</small><strong>${formatTHB(b.deposit_amount)}</strong></div>
          <div><small>ยอดชำระรวม</small><strong style="color:#064e3b;">${formatTHB(b.grand_total)}</strong></div>
        </div>
        <div class="booking-actions">
          ${
            b.status === "pending_payment"
              ? `<button class="btn btn-lime btn-sm upload-slip-btn" data-id="${b.id}">${
                  b.payment_slip_path ? "อัปโหลดสลิปใหม่" : "อัปโหลดสลิปโอนเงิน"
                }</button>`
              : ""
          }
          ${
            b.payment_slip_path
              ? `<button class="btn btn-outline-emerald btn-sm view-slip-btn" data-src="${esc(b.payment_slip_path)}">ดูสลิปที่แนบ</button>`
              : ""
          }
          ${
            ["pending_payment", "confirmed"].includes(b.status)
              ? `<button class="btn btn-danger btn-sm cancel-bk-btn" data-id="${b.id}">ยกเลิกการจอง</button>`
              : ""
          }
        </div>
      </div>
    `
      )
      .join("");

    list.querySelectorAll(".upload-slip-btn").forEach((btn) => {
      btn.onclick = () => {
        const bk = bookings.find((x) => x.id === Number(btn.dataset.id));
        if (bk) {
          openModal(`<div id="bookingStepContainer"></div>`);
          renderPaymentSlipStep(bk);
        }
      };
    });

    list.querySelectorAll(".view-slip-btn").forEach((btn) => {
      btn.onclick = () => openImagePreviewModal("สลิปโอนเงิน", btn.dataset.src);
    });

    list.querySelectorAll(".cancel-bk-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/bookings/${btn.dataset.id}/status`, {
            method: "POST",
            body: { status: "cancelled" },
          });
          showToast("ยกเลิกการจองเรียบร้อย");
          loadRenterPortal();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  }

  function openImagePreviewModal(title, src) {
    openModal(`
      <h3 style="margin-top:0;">${esc(title)}</h3>
      <img src="${esc(src)}" alt="${esc(title)}" style="max-height:72vh;margin:0 auto;border-radius:12px;border:1px solid #e2e8f0;" />
    `);
  }

  // ---------- OWNER PORTAL (INVENTORY CRUD) ----------
  async function loadOwnerPortal() {
    try {
      const [gearRes, bkRes] = await Promise.all([
        api("/api/owner/gear"),
        api("/api/owner/bookings"),
      ]);
      renderOwnerGear(gearRes.items || []);
      renderOwnerBookings(bkRes.bookings || []);
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderOwnerGear(items) {
    const grid = $("ownerGearList");
    if (!items.length) {
      grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">ยังไม่มีรายการอุปกรณ์ กด "+ เพิ่มอุปกรณ์ปล่อยเช่า" เพื่อเริ่มต้นสร้างรายได้</div>`;
      return;
    }

    grid.innerHTML = items
      .map(
        (item) => `
      <div class="owner-gear-card">
        <img src="${esc(item.image_url)}" alt="${esc(item.title)}" />
        <div class="owner-gear-body">
          <span class="tag-lime">${esc(item.category_name)} • ${esc(item.location)}</span>
          <h4 style="margin:4px 0 0;">${esc(item.title)}</h4>
          <div style="font-size:0.86rem;color:#334155;">
            ค่าเช่า <strong>${formatTHB(item.daily_price)}</strong>/วัน • มัดจำ <strong>${formatTHB(item.deposit_amount)}</strong>
          </div>
          <div style="display:flex;gap:8px;margin-top:auto;padding-top:10px;">
            <button class="btn btn-outline-emerald btn-sm edit-gear-btn" data-id="${item.id}" style="flex:1;">แก้ไข</button>
            <button class="btn btn-danger btn-sm delete-gear-btn" data-id="${item.id}">ลบ</button>
          </div>
        </div>
      </div>
    `
      )
      .join("");

    grid.querySelectorAll(".edit-gear-btn").forEach((btn) => {
      const target = items.find((g) => g.id === Number(btn.dataset.id));
      btn.onclick = () => openGearFormModal(target);
    });

    grid.querySelectorAll(".delete-gear-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/gear/${btn.dataset.id}`, { method: "DELETE" });
          showToast("ลบรายการอุปกรณ์เรียบร้อย");
          loadOwnerPortal();
          loadGearCatalog();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  }

  function renderOwnerBookings(bookings) {
    const list = $("ownerBookingsList");
    if (!bookings.length) {
      list.innerHTML = `<div class="empty-state">ยังไม่มีคิวการจองสำหรับอุปกรณ์ของคุณ</div>`;
      return;
    }

    list.innerHTML = bookings
      .map(
        (b) => `
      <div class="booking-card">
        <div class="booking-top">
          <div>
            <strong>#SG-${b.id} • ${esc(b.gear_title)}</strong>
            <div style="font-size:0.84rem;color:#475569;">ผู้เช่า: ${esc(b.renter_name)} (${esc(b.renter_phone || b.renter_email)}) • KYC: <strong>${esc(KYC_LABELS[b.renter_kyc_status] || b.renter_kyc_status)}</strong></div>
          </div>
          <span class="status-badge status-${esc(b.status)}">${esc(b.status_label)}</span>
        </div>
        <div class="booking-meta-grid">
          <div><small>วันเช่า-คืน</small><strong>${esc(b.start_date)} → ${esc(b.end_date)}</strong></div>
          <div><small>จำนวนวัน</small><strong>${b.days} วัน</strong></div>
          <div><small>ค่าเช่าที่ได้รับ</small><strong>${formatTHB(b.rental_total)}</strong></div>
          <div><small>ค่ามัดจำ (Escrow)</small><strong>${formatTHB(b.deposit_amount)}</strong></div>
        </div>
        ${
          b.status === "confirmed"
            ? `<div class="booking-actions"><button class="btn btn-lime btn-sm owner-handover-btn" data-id="${b.id}">ยืนยันส่งมอบอุปกรณ์ (กำลังใช้งาน)</button></div>`
            : ""
        }
      </div>
    `
      )
      .join("");

    list.querySelectorAll(".owner-handover-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/bookings/${btn.dataset.id}/status`, {
            method: "POST",
            body: { status: "active" },
          });
          showToast("อัปเดตสถานะเป็น 'กำลังใช้งาน' แล้ว");
          loadOwnerPortal();
        } catch (err) {
          showToast(err.message, true);
        }
      };
    });
  }

  function openGearFormModal(existing = null) {
    const isEdit = Boolean(existing);
    openModal(`
      <h2 style="margin-top:0;">${isEdit ? "แก้ไขข้อมูลอุปกรณ์" : "ลงปล่อยเช่าอุปกรณ์ใหม่"}</h2>
      <form id="gearCrudForm" class="form-stack">
        <div class="field">
          <label>ชื่ออุปกรณ์ / รุ่น</label>
          <input type="text" id="gTitle" required value="${esc(existing?.title || "")}" placeholder="เช่น กล้อง Fujifilm X-T5 + เลนส์ 16-55mm" />
        </div>
        <div class="form-grid-2">
          <div class="field">
            <label>หมวดหมู่</label>
            <select id="gCategory">
              <option value="camping" ${existing?.category === "camping" ? "selected" : ""}>อุปกรณ์แคมป์ปิ้ง</option>
              <option value="camera" ${existing?.category === "camera" ? "selected" : ""}>กล้อง &amp; เลนส์</option>
              <option value="tools" ${existing?.category === "tools" ? "selected" : ""}>เครื่องมือช่างเฉพาะทาง</option>
              <option value="fashion" ${existing?.category === "fashion" ? "selected" : ""}>แฟชั่น &amp; ชุดออกงาน</option>
            </select>
          </div>
          <div class="field">
            <label>พื้นที่รับ-ส่งอุปกรณ์</label>
            <select id="gLocation">
              ${["กรุงเทพฯ", "เชียงใหม่", "ภูเก็ต", "ขอนแก่น", "ชลบุรี", "นนทบุรี"]
                .map(
                  (loc) =>
                    `<option value="${loc}" ${existing?.location === loc ? "selected" : ""}>${loc}</option>`
                )
                .join("")}
            </select>
          </div>
        </div>
        <div class="form-grid-2">
          <div class="field">
            <label>ราคาเช่า / วัน (บาท)</label>
            <input type="number" id="gDailyPrice" min="1" required value="${esc(existing?.daily_price || 500)}" />
          </div>
          <div class="field">
            <label>ค่ามัดจำ (บาท)</label>
            <input type="number" id="gDeposit" min="0" required value="${esc(existing?.deposit_amount ?? 1500)}" />
          </div>
        </div>
        <div class="field">
          <label>จุดเด่น / สเปก (คั่นด้วยเครื่องหมายจุลภาค ,)</label>
          <input type="text" id="gSpecs" value="${esc((existing?.specs || []).join(", "))}" placeholder="เช่น แบต 2 ก้อน, กระเป๋ากันกระแทก, สภาพใหม่ 99%" />
        </div>
        <div class="field">
          <label>รายละเอียดเพิ่มเติม</label>
          <textarea id="gDesc" rows="3" placeholder="อธิบายสภาพอุปกรณ์ อุปกรณ์เสริมที่มีให้ และเงื่อนไขการรับส่ง">${esc(existing?.description || "")}</textarea>
        </div>
        <div class="field">
          <label>อัปโหลดรูปภาพอุปกรณ์ (ไม่บังคับ — หากไม่อัปโหลดจะใช้ภาพหมวดหมู่อัตโนมัติ)</label>
          <input type="file" id="gImageFile" accept="image/*" />
        </div>
        <button type="submit" class="btn btn-lime btn-lg">${isEdit ? "บันทึกการแก้ไข" : "ลงประกาศปล่อยเช่า"}</button>
      </form>
    `);

    $("gearCrudForm").onsubmit = async (e) => {
      e.preventDefault();
      try {
        let imageData = "";
        const file = $("gImageFile").files[0];
        if (file) {
          imageData = await readFileAsDataUrl(file);
        }
        const payload = {
          title: $("gTitle").value.trim(),
          category: $("gCategory").value,
          location: $("gLocation").value,
          daily_price: Number($("gDailyPrice").value),
          deposit_amount: Number($("gDeposit").value),
          specs: $("gSpecs").value,
          description: $("gDesc").value.trim(),
          image_url: existing?.image_url || "",
          image_data: imageData,
        };
        if (isEdit) {
          await api(`/api/gear/${existing.id}`, { method: "PUT", body: payload });
          showToast("บันทึกข้อมูลอุปกรณ์สำเร็จ");
        } else {
          await api("/api/gear", { method: "POST", body: payload });
          showToast("ลงปล่อยเช่าอุปกรณ์ใหม่สำเร็จ!");
        }
        closeModal();
        loadOwnerPortal();
        loadGearCatalog();
      } catch (err) {
        showToast(err.message, true);
      }
    };
  }

  // ---------- ADMIN DASHBOARD ----------
  async function loadAdminDashboard() {
    await Promise.all([loadAdminOverview(), loadAdminBookings(), loadAdminKyc()]);
  }

  async function loadAdminOverview() {
    try {
      const ov = await api("/api/admin/overview");
      $("adminKpiGrid").innerHTML = `
        <div class="kpi-card accent">
          <small>รายได้ค่าเช่ารวม (ยืนยันแล้ว)</small>
          <div class="kpi-value">${formatTHB(ov.total_revenue)}</div>
        </div>
        <div class="kpi-card">
          <small>ยอดการจองทั้งหมด</small>
          <div class="kpi-value">${ov.total_bookings} รายการ</div>
        </div>
        <div class="kpi-card">
          <small>อุปกรณ์ทั้งหมดในระบบ</small>
          <div class="kpi-value">${ov.total_gear} ชิ้น</div>
        </div>
        <div class="kpi-card">
          <small>KYC รอตรวจสอบ / ค่ามัดจำที่ดูแลอยู่</small>
          <div class="kpi-value">${ov.pending_kyc_count} คน <span style="font-size:0.9rem;color:#f97316;">(${formatTHB(ov.held_deposit)})</span></div>
        </div>
      `;

      const statusEntries = Object.entries(ov.bookings_by_status || {});
      const maxStatus = Math.max(1, ...statusEntries.map(([, c]) => c));
      $("adminStatusChart").innerHTML = statusEntries
        .map(
          ([st, cnt]) => `
        <div>
          <div class="bar-row-label">
            <span>${esc(STATUS_LABELS[st] || st)}</span>
            <strong>${cnt} รายการ</strong>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.round((cnt / maxStatus) * 100)}%"></div>
          </div>
        </div>
      `
        )
        .join("");

      const catEntries = ov.revenue_by_category || [];
      const maxRev = Math.max(1, ...catEntries.map((c) => c.revenue));
      $("adminCategoryChart").innerHTML = catEntries
        .map(
          (c) => `
        <div>
          <div class="bar-row-label">
            <span>${esc(c.category_name)} (${c.booking_count} จอง)</span>
            <strong>${formatTHB(c.revenue)}</strong>
          </div>
          <div class="bar-track">
            <div class="bar-fill orange" style="width:${Math.round((c.revenue / maxRev) * 100)}%"></div>
          </div>
        </div>
      `
        )
        .join("");
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function loadAdminBookings() {
    const status = $("adminBookingFilter").value || "all";
    try {
      const res = await api(`/api/admin/bookings?status=${encodeURIComponent(status)}`);
      const bookings = res.bookings || [];
      const list = $("adminBookingsList");
      if (!bookings.length) {
        list.innerHTML = `<div class="empty-state">ไม่พบรายการจองในสถานะที่เลือก</div>`;
        return;
      }

      list.innerHTML = bookings
        .map(
          (b) => `
        <div class="booking-card">
          <div class="booking-top">
            <div class="booking-gear-info">
              <img src="${esc(b.gear_image)}" alt="${esc(b.gear_title)}" />
              <div>
                <strong>#SG-${b.id} • ${esc(b.gear_title)}</strong>
                <div style="font-size:0.83rem;color:#475569;">
                  ผู้เช่า: <strong>${esc(b.renter_name)}</strong> (${esc(b.renter_email)}) • KYC: ${esc(KYC_LABELS[b.renter_kyc_status] || b.renter_kyc_status)}
                </div>
              </div>
            </div>
            <span class="status-badge status-${esc(b.status)}">${esc(b.status_label)}</span>
          </div>
          <div class="booking-meta-grid">
            <div><small>วันเช่า-คืน</small><strong>${esc(b.start_date)} → ${esc(b.end_date)} (${b.days} วัน)</strong></div>
            <div><small>ค่าเช่า</small><strong>${formatTHB(b.rental_total)}</strong></div>
            <div><small>ค่ามัดจำ</small><strong>${formatTHB(b.deposit_amount)}</strong></div>
            <div><small>ยอดรวม</small><strong>${formatTHB(b.grand_total)}</strong></div>
          </div>
          <div class="booking-actions">
            ${
              b.payment_slip_path
                ? `<button class="btn btn-outline-emerald btn-sm admin-view-slip" data-src="${esc(b.payment_slip_path)}">ดูสลิปโอนเงิน</button>`
                : `<span style="font-size:0.8rem;color:#f97316;">ยังไม่อัปโหลดสลิป</span>`
            }
            ${
              b.status === "pending_payment"
                ? `<button class="btn btn-lime btn-sm admin-status-btn" data-id="${b.id}" data-next="confirmed">✓ อนุมัติสลิป (ยืนยันการจอง)</button>`
                : ""
            }
            ${
              b.status === "confirmed"
                ? `<button class="btn btn-emerald btn-sm admin-status-btn" data-id="${b.id}" data-next="active">▶ ส่งมอบอุปกรณ์ (กำลังใช้งาน)</button>`
                : ""
            }
            ${
              b.status === "active"
                ? `<button class="btn btn-orange btn-sm admin-status-btn" data-id="${b.id}" data-next="completed">✓ ยืนยันคืนอุปกรณ์ &amp; คืนเงินมัดจำ</button>`
                : ""
            }
            ${
              ["pending_payment", "confirmed"].includes(b.status)
                ? `<button class="btn btn-danger btn-sm admin-status-btn" data-id="${b.id}" data-next="cancelled">ยกเลิก</button>`
                : ""
            }
          </div>
        </div>
      `
        )
        .join("");

      list.querySelectorAll(".admin-view-slip").forEach((btn) => {
        btn.onclick = () => openImagePreviewModal("ตรวจสอบสลิปโอนเงิน", btn.dataset.src);
      });

      list.querySelectorAll(".admin-status-btn").forEach((btn) => {
        btn.onclick = async () => {
          try {
            await api(`/api/bookings/${btn.dataset.id}/status`, {
              method: "POST",
              body: { status: btn.dataset.next },
            });
            showToast(`อัปเดตสถานะเป็น "${STATUS_LABELS[btn.dataset.next]}" เรียบร้อย`);
            await loadAdminDashboard();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  async function loadAdminKyc() {
    const status = $("adminKycFilter").value || "all";
    try {
      const res = await api(`/api/admin/kyc?status=${encodeURIComponent(status)}`);
      const users = res.users || [];
      const list = $("adminKycList");
      if (!users.length) {
        list.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">ไม่พบข้อมูลผู้ใช้งานในสถานะนี้</div>`;
        return;
      }

      list.innerHTML = users
        .map(
          (u) => `
        <div class="kyc-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
            <div>
              <strong>${esc(u.full_name)}</strong>
              <div style="font-size:0.82rem;color:#64748b;">${esc(u.email)} • ${esc(ROLE_NAMES[u.role] || u.role)}</div>
              <div style="font-size:0.82rem;color:#334155;">เลขบัตร: <strong>${esc(u.kyc_id_number || "ยังไม่กรอก")}</strong></div>
            </div>
            <span class="status-badge ${
              u.kyc_status === "approved"
                ? "status-completed"
                : u.kyc_status === "pending"
                ? "status-confirmed"
                : u.kyc_status === "rejected"
                ? "status-cancelled"
                : "status-pending_payment"
            }">${esc(KYC_LABELS[u.kyc_status] || u.kyc_status)}</span>
          </div>
          ${
            u.kyc_id_card_path
              ? `<img src="${esc(u.kyc_id_card_path)}" alt="บัตรประชาชน ${esc(u.full_name)}" class="kyc-doc-preview" />`
              : `<div style="padding:18px;text-align:center;color:#94a3b8;background:#fff;border-radius:10px;border:1px dashed #cbd5e1;">ยังไม่มีรูปบัตรประชาชน</div>`
          }
          <div style="font-size:0.82rem;color:#475569;">หมายเหตุ: ${esc(u.kyc_note || "-")}</div>
          <div class="booking-actions">
            ${
              u.kyc_status !== "approved"
                ? `<button class="btn btn-lime btn-sm admin-kyc-btn" data-id="${u.id}" data-action="approve">✓ อนุมัติ KYC</button>`
                : ""
            }
            ${
              u.kyc_status === "pending"
                ? `<button class="btn btn-danger btn-sm admin-kyc-btn" data-id="${u.id}" data-action="reject">ปฏิเสธ</button>`
                : ""
            }
          </div>
        </div>
      `
        )
        .join("");

      list.querySelectorAll(".admin-kyc-btn").forEach((btn) => {
        btn.onclick = async () => {
          const action = btn.dataset.action;
          try {
            await api(`/api/admin/kyc/${btn.dataset.id}`, {
              method: "POST",
              body: {
                action,
                note: action === "approve" ? "ตรวจสอบบัตรประชาชนถูกต้อง อนุมัติใช้งาน" : "ภาพเอกสารไม่ชัดเจน กรุณาส่งใหม่",
              },
            });
            showToast(action === "approve" ? "อนุมัติ KYC เรียบร้อย" : "ปฏิเสธ KYC แล้ว");
            await loadAdminDashboard();
          } catch (err) {
            showToast(err.message, true);
          }
        };
      });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // ---------- EVENT BINDINGS ----------
  function bindEvents() {
    $("mobileMenuBtn").onclick = () => {
      $("navbar").classList.toggle("open");
    };

    $("modalCloseBtn").onclick = closeModal;
    $("modalBackdrop").onclick = (e) => {
      if (e.target === $("modalBackdrop")) closeModal();
    };

    $("openAuthBtn").onclick = () => openAuthModal("login");

    $("logoutBtn").onclick = async () => {
      try {
        await api("/api/auth/logout", { method: "POST" });
      } catch {
        // ignore
      }
      state.token = "";
      state.user = null;
      localStorage.removeItem(TOKEN_KEY);
      updateAuthUI();
      showToast("ออกจากระบบแล้ว");
      switchView("home");
    };

    $("listGearBtn").onclick = () => {
      if (!state.user) {
        showToast("กรุณาเข้าสู่ระบบหรือสมัครสมาชิกแบบผู้ให้เช่า (Owner)");
        openAuthModal("register");
        return;
      }
      if (["owner", "admin"].includes(state.user.role)) {
        switchView("owner");
        openGearFormModal();
      } else {
        openModal(`
          <h3 style="margin-top:0;">ต้องการลงปล่อยเช่าอุปกรณ์ใช่ไหม?</h3>
          <p style="color:#475569;">บัญชีปัจจุบันของคุณเป็น <strong>ผู้เช่า (Renter)</strong> หากต้องการลงปล่อยเช่าอุปกรณ์ สามารถสมัครบัญชีผู้ให้เช่า หรือทดลองเข้าสู่ระบบด้วยบัญชีตัวอย่าง <code>owner@sharegear.co</code></p>
          <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:16px;">
            <button class="btn btn-lime" id="switchToDemoOwnerBtn">เข้าสู่ระบบผู้ให้เช่าตัวอย่าง (Owner)</button>
            <button class="btn btn-outline-emerald" id="openRegOwnerBtn">สมัครบัญชีผู้ให้เช่าใหม่</button>
          </div>
        `);
        $("switchToDemoOwnerBtn").onclick = () => performLogin("owner@sharegear.co", "owner123");
        $("openRegOwnerBtn").onclick = () => openAuthModal("register");
      }
    };

    document.querySelectorAll("[data-view]").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        switchView(el.dataset.view);
      };
    });

    document.querySelectorAll("[data-scroll]").forEach((el) => {
      el.onclick = async (e) => {
        e.preventDefault();
        const targetId = el.dataset.scroll;
        if (state.view !== "home") {
          await switchView("home");
        }
        $("navbar").classList.remove("open");
        document.getElementById(targetId)?.scrollIntoView({ behavior: "smooth" });
      };
    });

    // Hero Search Bar
    const today = todayISO();
    $("searchStartDate").min = today;
    $("searchEndDate").min = today;

    $("heroSearchForm").onsubmit = async (e) => {
      e.preventDefault();
      state.filters.category = $("searchCategory").value;
      state.filters.location = $("searchLocation").value;
      state.filters.start_date = $("searchStartDate").value;
      state.filters.end_date = $("searchEndDate").value;
      if (state.filters.start_date && !state.filters.end_date) {
        state.filters.end_date = state.filters.start_date;
        $("searchEndDate").value = state.filters.start_date;
      }
      await loadGearCatalog();
      $("catalogSection").scrollIntoView({ behavior: "smooth" });
    };

    // Categories & Pills
    document.querySelectorAll(".category-card, #categoryPills .pill").forEach((btn) => {
      btn.onclick = async () => {
        state.filters.category = btn.dataset.category;
        $("searchCategory").value = btn.dataset.category;
        await loadGearCatalog();
        $("catalogSection").scrollIntoView({ behavior: "smooth" });
      };
    });

    document.querySelectorAll("[data-cat-jump]").forEach((a) => {
      a.onclick = async (e) => {
        e.preventDefault();
        state.filters.category = a.dataset.catJump;
        $("searchCategory").value = a.dataset.catJump;
        await switchView("home");
        $("catalogSection").scrollIntoView({ behavior: "smooth" });
      };
    });

    $("resetFiltersBtn").onclick = async () => {
      state.filters = { category: "all", location: "all", start_date: "", end_date: "", q: "" };
      $("searchCategory").value = "all";
      $("searchLocation").value = "all";
      $("searchStartDate").value = "";
      $("searchEndDate").value = "";
      $("keywordFilter").value = "";
      await loadGearCatalog();
      $("catalogSection").scrollIntoView({ behavior: "smooth" });
    };

    let searchDebounce = null;
    $("keywordFilter").oninput = () => {
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(() => {
        state.filters.q = $("keywordFilter").value.trim();
        loadGearCatalog();
      }, 220);
    };

    // Owner tabs & create button
    $("openCreateGearBtn").onclick = () => openGearFormModal();
    document.querySelectorAll("[data-owner-tab]").forEach((btn) => {
      btn.onclick = () => {
        state.ownerTab = btn.dataset.ownerTab;
        document.querySelectorAll("[data-owner-tab]").forEach((b) =>
          b.classList.toggle("active", b.dataset.ownerTab === state.ownerTab)
        );
        $("ownerInventoryTab").classList.toggle("hidden", state.ownerTab !== "inventory");
        $("ownerBookingsTab").classList.toggle("hidden", state.ownerTab !== "bookings");
      };
    });

    // Admin tabs & filters
    document.querySelectorAll("[data-admin-tab]").forEach((btn) => {
      btn.onclick = () => {
        state.adminTab = btn.dataset.adminTab;
        document.querySelectorAll("[data-admin-tab]").forEach((b) =>
          b.classList.toggle("active", b.dataset.adminTab === state.adminTab)
        );
        $("adminOverviewTab").classList.toggle("hidden", state.adminTab !== "overview");
        $("adminBookingsTab").classList.toggle("hidden", state.adminTab !== "bookings");
        $("adminKycTab").classList.toggle("hidden", state.adminTab !== "kyc");
      };
    });

    $("adminBookingFilter").onchange = loadAdminBookings;
    $("adminKycFilter").onchange = loadAdminKyc;

    document.querySelectorAll(".store-btn").forEach((btn) => {
      btn.onclick = () => {
        showToast(`แอปพลิเคชัน SHAREGEAR บน ${btn.dataset.store} พร้อมให้บริการเร็วๆ นี้!`);
      };
    });
  }

  // ---------- BOOT ----------
  async function init() {
    bindEvents();
    await restoreSession();
    await loadGearCatalog();
  }

  init();
})();
