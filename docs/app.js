// Interactive previews for FinanceTracker promotional website

(function () {
  // 1. Hero interactive widget (Light/Dark toggle & Pin toggle)
  const heroWidget = document.getElementById("heroWidget");
  const heroThemeBtn = document.getElementById("heroThemeBtn");
  const heroPinBtn = document.getElementById("heroPinBtn");
  const heroStatusHint = document.getElementById("heroStatusHint");

  if (heroThemeBtn && heroWidget) {
    heroThemeBtn.addEventListener("click", () => {
      const isLight = heroWidget.classList.toggle("light-mode");
      heroStatusHint.textContent = isLight
        ? "Minimal Açık tema aktif"
        : "Saf Obsidyen tema aktif";
    });
  }

  if (heroPinBtn) {
    heroPinBtn.addEventListener("click", () => {
      const pinned = heroPinBtn.classList.toggle("active");
      heroStatusHint.textContent = pinned
        ? "Masaüstüne sabitlendi · Daima en altta ve kilitli"
        : "Serbest mod · Sürüklenebilir ve boyutlandırılabilir";
    });
  }

  // 2. Asset category tabs (Döviz / Altın / Değerli Madenler)
  const assetData = {
    doviz: [
      { code: "USD", name: "ABD Doları" },
      { code: "EUR", name: "Euro" },
      { code: "GBP", name: "İngiliz Sterlini" },
      { code: "CHF", name: "İsviçre Frangı" },
      { code: "CAD", name: "Kanada Doları" },
      { code: "AUD", name: "Avustralya Doları" },
      { code: "SAR", name: "Suudi Riyali" },
      { code: "JPY", name: "Japon Yeni" },
      { code: "CNY", name: "Çin Yuanı" },
      { code: "AED", name: "BAE Dirhemi" },
    ],
    altin: [
      { code: "GA", name: "Gram Altın" },
      { code: "HAS", name: "Has Altın" },
      { code: "ÇA", name: "Çeyrek Altın" },
      { code: "YA", name: "Yarım Altın" },
      { code: "TA", name: "Tam Altın" },
      { code: "CA", name: "Cumhuriyet Altını" },
      { code: "ATA", name: "Ata Altın" },
      { code: "22A", name: "22 Ayar Bilezik" },
      { code: "18A", name: "18 Ayar Altın" },
      { code: "ONS", name: "Ons Altın ($)" },
    ],
    maden: [
      { code: "XAG", name: "Gram Gümüş" },
      { code: "XPT", name: "Gram Platin" },
      { code: "XPD", name: "Gram Paladyum" },
      { code: "14A", name: "14 Ayar Altın" },
    ],
  };

  const assetGrid = document.getElementById("assetChipGrid");
  const assetTabs = document.querySelectorAll(".asset-tab");

  function renderAssets(key) {
    if (!assetGrid || !assetData[key]) return;
    assetGrid.innerHTML = assetData[key]
      .map(
        (item) =>
          `<div class="asset-chip"><span>${item.name}</span><span class="asset-chip-code">${item.code}</span></div>`
      )
      .join("");
  }

  assetTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      assetTabs.forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      renderAssets(tab.dataset.cat);
    });
  });
  renderAssets("altin");

  // 3. Interactive Theme Palette Studio
  const palettes = {
    saf_obsidyen: { bg: "#0B0C0E", surf: "#131519", border: "#22252C", text: "#F3F4F6", muted: "#848B98", accent: "#DEB853", up: "#30C87D", down: "#EA5F5F" },
    antrasit:     { bg: "#111215", surf: "#181A1F", border: "#262932", text: "#F2F4F7", muted: "#8A919E", accent: "#D8B454", up: "#2EC47A", down: "#E85D5D" },
    koyu_gri:     { bg: "#1C1E24", surf: "#24272F", border: "#343945", text: "#EEF1F5", muted: "#959DAC", accent: "#D4B363", up: "#34C77E", down: "#EC6464" },
    arduvaz:      { bg: "#161B22", surf: "#1E252F", border: "#2D3644", text: "#ECF0F5", muted: "#8C98AA", accent: "#D4B15B", up: "#32C47F", down: "#E86161" },
    minimal_acik: { bg: "#F8F9FA", surf: "#EFF1F4", border: "#DCE0E7", text: "#16181D", muted: "#676F7D", accent: "#A68228", up: "#178F54", down: "#CF4040" },
    sisli_gri:    { bg: "#ECEFF3", surf: "#E2E6EC", border: "#CDD3DC", text: "#1B1F26", muted: "#667080", accent: "#9E7A26", up: "#168E53", down: "#CC4242" },
    sicak_kagit:  { bg: "#F6F4EF", surf: "#ECE8DF", border: "#DBD5C8", text: "#1E1C18", muted: "#726B5F", accent: "#9F7726", up: "#1B8C52", down: "#C9443F" },
    tas_grisi:    { bg: "#F1F2F4", surf: "#E6E8EC", border: "#D1D5DC", text: "#191C21", muted: "#656D7A", accent: "#9B7A2C", up: "#178C54", down: "#CC4343" },
  };

  const themePreview = document.getElementById("themePreviewWidget");
  const paletteBtns = document.querySelectorAll(".palette-btn");

  paletteBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = palettes[btn.dataset.palette];
      if (!p || !themePreview) return;
      paletteBtns.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      themePreview.style.setProperty("--w-bg", p.bg);
      themePreview.style.setProperty("--w-surf", p.surf);
      themePreview.style.setProperty("--w-border", p.border);
      themePreview.style.setProperty("--w-text", p.text);
      themePreview.style.setProperty("--w-muted", p.muted);
      themePreview.style.setProperty("--w-accent", p.accent);
      themePreview.style.setProperty("--w-up", p.up);
      themePreview.style.setProperty("--w-down", p.down);
    });
  });
})();
