const _BONDSMITH_CHARTS = {};

function bondsmithApp() {
  return {
    theme: localStorage.getItem('bondsmith_theme') || 'light',
    page: 'pricer',
    loading: false,
    error: null,

    conventions: {
      day_counts: [],
      business_day_conventions: [],
      calendars: [],
      interpolations: [],
      presets: [],
      backends: ['scalar', 'numpy', 'numba'],
      default_valuation_date: '2026-12-04',
    },
    presets: [],
    samples: [],
    systemInfo: null,

    // Pricer state
    pricer: {
      inputFormat: 'form',
      quoteMode: 'ytm',
      backend: 'scalar',
      settlement_date: '2026-12-04',
      selectedSampleIdx: '0',
      ytm_pct: 7.15,
      clean_price: 100.5,
      dirty_price: 102.0,
      spread_bps: 0.0,
      rawJsonText: '',
      form: {
        bond_id: 'IN0020230085',
        instrument_type: 'gsec',
        coupon_type: 'fixed',
        issue_date: '2023-02-06',
        maturity_date: '2033-02-06',
        coupon_rate_pct: 7.26,
        frequency: 2,
        day_count: '30/360_US',
        business_day_convention: 'Following',
        calendar: 'IN_NSE',
        face_value: 100,
        ex_coupon_days: 0,
        record_date_days: 1,
        preset: 'IN_GSEC',
      },
      result: null,
    },

    // Batch Upload state
    batch: {
      dragging: false,
      fileName: '',
      selectedFile: null,
      settle: '2026-12-04',
      default_yield_pct: 7.25,
      backend: 'numba',
      rate_unit: 'auto',
      dayfirst: true,
      preset: '',
      reportOpen: true,
      search: '',
      sortKey: 'bond_id',
      sortAsc: true,
      pageIdx: 0,
      pageSize: 15,
      data: null,
    },

    // Market & Curves state
    curves: {
      as_of_date: '2026-12-04',
      interpolation: 'monotone_convex',
      fit_nss: true,
      useCustomCsv: false,
      customPointsText: '0.5, 6.72\n1.0, 6.80\n2.0, 6.91\n5.0, 7.10\n10.0, 7.28\n15.0, 7.36\n20.0, 7.41\n30.0, 7.45',
      data: null,
      zspreadClean: 99.85,
      zspreadRes: null,
    },

    // Scenarios state
    scenarios: {
      shockSpec: '+100bp',
      sliderBp: 100,
      settlement_date: '2026-12-04',
      interpolation: 'monotone_convex',
      data: null,
    },

    // Demand state
    demand: {
      mode: 'uniform',
      issue_size: null,
      arc_window_bps: '10',
      useCustomCsv: false,
      customBidsText: '',
      uploadedBids: null,
      data: null,
    },

    async init() {
      this.applyTheme();
      try {
        const [convRes, presetRes, verRes] = await Promise.all([
          fetch('/api/v1/conventions'),
          fetch('/api/v1/presets'),
          fetch('/api/v1/version'),
        ]);
        if (convRes.ok) this.conventions = await convRes.json();
        if (presetRes.ok) {
          const pjson = await presetRes.json();
          this.presets = pjson.presets || [];
          this.samples = pjson.samples || [];
          if (this.samples.length > 0) this.loadSampleBond(0, false);
        }
        if (verRes.ok) this.systemInfo = await verRes.json();
      } catch (e) {
        this.error = { title: 'Startup Error', detail: String(e), errors: [] };
      }
      await this.runPricer();
    },

    applyTheme() {
      document.documentElement.setAttribute('data-theme', this.theme);
      localStorage.setItem('bondsmith_theme', this.theme);
    },

    toggleTheme() {
      this.theme = this.theme === 'dark' ? 'light' : 'dark';
      this.applyTheme();
      this.$nextTick(() => requestAnimationFrame(() => this.refreshActiveChart()));
    },

    async switchPage(nextPage) {
      this.page = nextPage;
      this.error = null;
      await this.$nextTick();
      if (nextPage === 'curves' && !this.curves.data) await this.runCurves();
      if (nextPage === 'scenarios' && !this.scenarios.data) await this.runScenarios();
      if (nextPage === 'demand' && !this.demand.data) await this.runDemand();
      if (nextPage === 'system' && !this.systemInfo) await this.refreshSystem();
      await this.$nextTick();
      requestAnimationFrame(() => this.refreshActiveChart());
    },

    refreshActiveChart() {
      if (this.page === 'pricer' && this.pricer.result) this.renderPricerChart();
      if (this.page === 'curves' && this.curves.data) this.renderCurvesChart();
      if (this.page === 'scenarios' && this.scenarios.data) this.renderScenarioChart();
      if (this.page === 'demand' && this.demand.data) this.renderDemandChart();
    },

    async apiPost(url, payload) {
      this.loading = true;
      this.error = null;
      try {
        const resp = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const body = await resp.json();
        if (!resp.ok) {
          this.error = {
            title: body.title || `HTTP ${resp.status}`,
            detail: body.detail || 'Request failed',
            errors: body.errors || [],
          };
          return null;
        }
        return body;
      } catch (e) {
        this.error = { title: 'Network / Parse Error', detail: String(e), errors: [] };
        return null;
      } finally {
        this.loading = false;
      }
    },

    loadSampleBond(idx, runNow = true) {
      const s = this.samples[Number(idx)];
      if (!s) return;
      const b = s.bond;
      this.pricer.settlement_date = s.settlement_date;
      this.pricer.ytm_pct = Number((s.ytm * 100).toFixed(4));
      this.pricer.form = {
        bond_id: b.bond_id,
        instrument_type: b.instrument_type || 'fixed_rate',
        coupon_type: b.coupon_type || 'fixed',
        issue_date: b.issue_date,
        maturity_date: b.maturity_date,
        coupon_rate_pct: Number(((b.coupon_rate || 0) * 100).toFixed(4)),
        frequency: Number(b.frequency ?? 2),
        day_count: b.day_count,
        business_day_convention: b.business_day_convention,
        calendar: b.calendar,
        face_value: Number(b.face_value ?? 100),
        ex_coupon_days: Number(b.ex_coupon_days ?? 0),
        record_date_days: b.record_date_days ?? null,
        preset: b.preset || '',
      };
      this.syncFormToJson();
      if (runNow) this.runPricer();
    },

    applyPresetName(presetName) {
      const p = this.presets.find((x) => x.name === presetName);
      if (!p) return;
      this.pricer.form.preset = p.name;
      this.pricer.form.instrument_type = p.instrument_type;
      this.pricer.form.coupon_type = p.coupon_type;
      this.pricer.form.frequency = p.frequency;
      this.pricer.form.day_count = p.day_count;
      this.pricer.form.business_day_convention = p.business_day_convention;
      this.pricer.form.calendar = p.calendar;
      this.pricer.form.record_date_days = p.record_date_days;
      this.syncFormToJson();
    },

    buildBondPayloadFromForm() {
      const f = this.pricer.form;
      const out = {
        bond_id: f.bond_id,
        instrument_type: f.instrument_type,
        coupon_type: f.coupon_type,
        issue_date: f.issue_date,
        maturity_date: f.maturity_date,
        coupon_rate: Number(f.coupon_rate_pct) / 100.0,
        frequency: Number(f.frequency),
        day_count: f.day_count,
        business_day_convention: f.business_day_convention,
        calendar: f.calendar,
        face_value: Number(f.face_value),
        ex_coupon_days: Number(f.ex_coupon_days || 0),
      };
      if (f.record_date_days !== '' && f.record_date_days !== null) {
        out.record_date_days = Number(f.record_date_days);
      }
      if (f.preset) out.preset = f.preset;
      return out;
    },

    syncFormToJson() {
      this.pricer.rawJsonText = JSON.stringify(this.buildBondPayloadFromForm(), null, 2);
    },

    async runPricer() {
      let bondObj;
      if (this.pricer.inputFormat === 'json') {
        try {
          bondObj = JSON.parse(this.pricer.rawJsonText);
        } catch (e) {
          this.error = { title: 'Invalid TermSheet JSON', detail: String(e), errors: [] };
          return;
        }
      } else {
        bondObj = this.buildBondPayloadFromForm();
      }
      const req = {
        bond: bondObj,
        settlement_date: this.pricer.settlement_date,
        backend: this.pricer.backend,
      };
      if (this.pricer.quoteMode === 'ytm') {
        req.ytm = Number(this.pricer.ytm_pct) / 100.0;
      } else if (this.pricer.quoteMode === 'clean_price') {
        req.clean_price = Number(this.pricer.clean_price);
      } else if (this.pricer.quoteMode === 'dirty_price') {
        req.dirty_price = Number(this.pricer.dirty_price);
      } else if (this.pricer.quoteMode === 'curve') {
        if (!this.curves.data) await this.runCurves();
        if (!this.curves.data) return;
        req.curve_points = this.curves.data.curve.points;
        req.interpolation = this.curves.interpolation;
        req.spread_bps = Number(this.pricer.spread_bps || 0);
      }
      const res = await this.apiPost('/api/v1/price', req);
      if (res) {
        this.pricer.result = res;
        await this.$nextTick();
        this.renderPricerChart();
      }
    },

    async handleBatchFiles(fileList) {
      if (!fileList || !fileList.length) return;
      this.batch.selectedFile = fileList[0];
      this.batch.fileName = fileList[0].name;
      await this.runBatchUpload();
    },

    async runSampleBatchCsv() {
      const csvText = [
        'Security ID,Issue Dt,Maturity Dt,Cpn %,Freq,Basis,Calendar,Yld %,desk_owner',
        'IN_GOI_2033,2023-02-06,2033-02-06,7.26%,Semi-Annual,30/360_US,IN_NSE,7.15%,RatesDesk',
        'IN_GOI_2036,2026-02-01,2036-02-01,7.30%,2,30/360_US,IN_NSE,7.32%,RatesDesk',
        'SEBI_CORP_31,2024-05-15,2031-05-15,8.15%,Annual,ACT/ACT_ICMA,IN_NSE,7.95%,CreditDesk',
        'US_TSY_2034,2024-05-15,2034-05-15,4.25%,Semi-Annual,ACT/ACT_ICMA,US_SIFMA,4.32%,G10Desk',
        'EURO_CORP_29,2024-03-01,2029-03-01,3.50%,1,30E/360,WeekendsOnly,3.70%,EuroDesk',
        'BAD_INV_DATE,2035-01-01,2025-01-01,7.00%,2,30/360_US,IN_NSE,7.00%,RatesDesk',
      ].join('\n');
      const blob = new Blob([csvText], { type: 'text/csv' });
      const file = new File([blob], 'sample_mixed_portfolio.csv', { type: 'text/csv' });
      this.batch.selectedFile = file;
      this.batch.fileName = file.name;
      await this.runBatchUpload();
    },

    async runBatchUpload() {
      if (!this.batch.selectedFile) return;
      this.loading = true;
      this.error = null;
      try {
        const fd = new FormData();
        fd.append('file', this.batch.selectedFile);
        if (this.batch.settle) fd.append('settle', this.batch.settle);
        fd.append('default_yield', String(Number(this.batch.default_yield_pct) / 100.0));
        fd.append('backend', this.batch.backend);
        fd.append('rate_unit', this.batch.rate_unit);
        fd.append('dayfirst', String(this.batch.dayfirst));
        if (this.batch.preset) fd.append('preset', this.batch.preset);
        const resp = await fetch('/api/v1/batch', { method: 'POST', body: fd });
        const body = await resp.json();
        if (!resp.ok) {
          this.error = {
            title: body.title || `HTTP ${resp.status}`,
            detail: body.detail || 'Batch failed',
            errors: body.errors || [],
          };
          return;
        }
        this.batch.data = body;
        this.batch.pageIdx = 0;
      } catch (e) {
        this.error = { title: 'Batch Upload Error', detail: String(e), errors: [] };
      } finally {
        this.loading = false;
      }
    },

    filteredBatchRows() {
      if (!this.batch.data || !this.batch.data.results) return [];
      const q = (this.batch.search || '').trim().toLowerCase();
      let rows = this.batch.data.results;
      if (q) {
        rows = rows.filter((r) => String(r.bond_id).toLowerCase().includes(q));
      }
      const key = this.batch.sortKey;
      const asc = this.batch.sortAsc ? 1 : -1;
      return [...rows].sort((a, b) => {
        const va = a[key];
        const vb = b[key];
        if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * asc;
        return String(va).localeCompare(String(vb)) * asc;
      });
    },

    pagedBatchRows() {
      const rows = this.filteredBatchRows();
      const start = this.batch.pageIdx * this.batch.pageSize;
      return rows.slice(start, start + this.batch.pageSize);
    },

    sortBatchBy(col) {
      if (this.batch.sortKey === col) {
        this.batch.sortAsc = !this.batch.sortAsc;
      } else {
        this.batch.sortKey = col;
        this.batch.sortAsc = true;
      }
    },

    downloadBatch(fmt) {
      if (!this.batch.data || !this.batch.data.results.length) return;
      const rows = this.batch.data.results;
      let content, mime, filename;
      if (fmt === 'json') {
        content = JSON.stringify(this.batch.data, null, 2);
        mime = 'application/json';
        filename = 'bondsmith_results.json';
      } else {
        const cols = Object.keys(rows[0]);
        const lines = [cols.join(',')];
        for (const r of rows) {
          lines.push(cols.map((c) => JSON.stringify(r[c] ?? '')).join(','));
        }
        content = lines.join('\n') + '\n';
        mime = 'text/csv';
        filename = 'bondsmith_results.csv';
      }
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([content], { type: mime }));
      a.download = filename;
      a.click();
    },

    async runCurves() {
      const req = {
        as_of_date: this.curves.as_of_date,
        interpolation: this.curves.interpolation,
        fit_nss: this.curves.fit_nss,
        simulate: !this.curves.useCustomCsv,
      };
      if (this.curves.useCustomCsv) {
        const pts = [];
        for (const line of this.curves.customPointsText.split(/\r?\n/)) {
          const clean = line.trim();
          if (!clean) continue;
          const parts = clean.split(',').map((s) => s.trim());
          if (parts.length < 2) continue;
          const t = Number(parts[0]);
          const y = Number(parts[1]);
          pts.push({
            tenor_years: t,
            par_yield: Math.abs(y) > 0.3 ? y / 100.0 : y,
            as_of_date: this.curves.as_of_date,
          });
        }
        req.points = pts;
        req.simulate = false;
      }
      const res = await this.apiPost('/api/v1/curve/bootstrap', req);
      if (res) {
        this.curves.data = res;
        await this.$nextTick();
        this.renderCurvesChart();
        await this.solveCurveZSpread();
      }
    },

    async solveCurveZSpread() {
      if (!this.curves.data) return;
      const res = await this.apiPost('/api/v1/zspread', {
        bond: this.buildBondPayloadFromForm(),
        settlement_date: this.pricer.settlement_date,
        clean_price: Number(this.curves.zspreadClean),
        curve_points: this.curves.data.curve.points,
        interpolation: this.curves.interpolation,
      });
      if (res) this.curves.zspreadRes = res;
    },

    async runScenarios(presetSpec = null) {
      if (presetSpec !== null) {
        this.scenarios.shockSpec = presetSpec;
        const m = /^([+-]?\d+)bp$/i.exec(presetSpec.trim());
        this.scenarios.sliderBp = m ? Number(m[1]) : 0;
      }
      const res = await this.apiPost('/api/v1/scenario', {
        use_sample: true,
        shock: this.scenarios.shockSpec,
        settlement_date: this.scenarios.settlement_date,
        interpolation: this.scenarios.interpolation,
      });
      if (res) {
        this.scenarios.data = res;
        await this.$nextTick();
        requestAnimationFrame(() => this.renderScenarioChart());
      }
    },

    scenarioParamLabel() {
      const sd = this.scenarios.data?.shock_details;
      if (!sd) return this.scenarios.shockSpec;
      if (sd.kind === 'parallel') {
        const s = sd.magnitude_bps >= 0 ? '+' : '';
        return `parallel (${s}${sd.magnitude_bps} bp across all tenors)`;
      }
      if (sd.kind === 'spread') {
        const s = sd.spread_widening_bps >= 0 ? '+' : '';
        return `spread (${s}${sd.spread_widening_bps} bp credit spread shift)`;
      }
      return `${sd.kind} (${sd.magnitude_bps} bp curve twist, pivot ${sd.pivot_tenor_years}Y)`;
    },

    onScenarioSlider() {
      const v = Number(this.scenarios.sliderBp);
      this.scenarios.shockSpec = (v >= 0 ? '+' : '') + v + 'bp';
      this.runScenarios();
    },

    async runDemand() {
      const payload = {
        simulate: !this.demand.uploadedBids,
        mode: this.demand.mode,
        arc_window_bps: Number(this.demand.arc_window_bps),
      };
      if (this.demand.issue_size !== null && this.demand.issue_size !== '' && Number(this.demand.issue_size) > 0) {
        payload.issue_size = Number(this.demand.issue_size);
      }
      if (this.demand.uploadedBids) {
        payload.bids = this.demand.uploadedBids;
      }
      const res = await this.apiPost('/api/v1/demand', payload);
      if (res) {
        this.demand.data = res;
        this.demand.issue_size = res.issue_size;
        await this.$nextTick();
        requestAnimationFrame(() => this.renderDemandChart());
      }
    },

    async uploadDemandFile(event) {
      const files = event.target.files;
      if (!files || !files.length) return;
      this.loading = true;
      this.error = null;
      try {
        const fd = new FormData();
        fd.append('file', files[0]);
        const prev = await fetch('/api/v1/ingest/preview', { method: 'POST', body: fd });
        const pdata = await prev.json();
        if (!prev.ok) {
          this.error = { title: pdata.title || 'Upload Error', detail: pdata.detail, errors: [] };
          return;
        }
        this.demand.uploadedBids = pdata.sample_records || [];
        await this.runDemand();
      } catch (e) {
        this.error = { title: 'Upload Error', detail: String(e), errors: [] };
      } finally {
        this.loading = false;
      }
    },

    async simulateDemand() {
      this.demand.uploadedBids = null;
      this.demand.issue_size = null;
      await this.runDemand();
    },

    async refreshSystem() {
      const resp = await fetch('/api/v1/version');
      if (resp.ok) this.systemInfo = await resp.json();
    },

    chartColors() {
      const dark = this.theme === 'dark';
      return {
        text: dark ? '#94a3b8' : '#475569',
        grid: dark ? 'rgba(148,163,184,0.12)' : 'rgba(15,23,42,0.08)',
        accent: dark ? '#3b82f6' : '#2563eb',
        secondary: dark ? '#34d399' : '#059669',
        warn: dark ? '#fbbf24' : '#d97706',
      };
    },

    drawChart(canvasId, cfg) {
      const canvas = document.getElementById(canvasId);
      if (!canvas || typeof Chart === 'undefined') return;
      if (_BONDSMITH_CHARTS[canvasId]) {
        _BONDSMITH_CHARTS[canvasId].destroy();
        delete _BONDSMITH_CHARTS[canvasId];
      }
      const existing = Chart.getChart(canvas);
      if (existing) existing.destroy();
      _BONDSMITH_CHARTS[canvasId] = new Chart(canvas, cfg);
    },

    renderPricerChart() {
      const res = this.pricer.result;
      if (!res || !res.price_yield_curve) return;
      const c = this.chartColors();
      const pts = res.price_yield_curve;
      const curY = Number((res.ytm * 100).toFixed(4));
      this.drawChart('pricerChart', {
        type: 'line',
        data: {
          datasets: [
            {
              label: 'Clean Price vs YTM (%)',
              data: pts.map((p) => ({ x: p.ytm_pct, y: p.clean_price })),
              borderColor: c.accent,
              backgroundColor: 'rgba(37,99,235,0.08)',
              tension: 0.25,
              pointRadius: 2,
              fill: true,
            },
            {
              label: 'Current Bond',
              data: [{ x: curY, y: res.clean_price }],
              borderColor: c.warn,
              backgroundColor: c.warn,
              pointRadius: 6,
              showLine: false,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: {
              type: 'linear',
              title: { display: true, text: 'YTM (%)', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
            y: {
              title: { display: true, text: 'Clean Price', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
          },
          plugins: { legend: { labels: { color: c.text } } },
        },
      });
    },

    renderCurvesChart() {
      const d = this.curves.data;
      if (!d) return;
      const c = this.chartColors();
      const datasets = [
        {
          label: 'Par Yield (%)',
          data: d.curve.points
            .filter((p) => p.par_yield !== null)
            .map((p) => ({ x: p.tenor_years, y: p.par_yield * 100 })),
          borderColor: c.warn,
          backgroundColor: c.warn,
          tension: 0.2,
          pointRadius: 3,
        },
        {
          label: 'Bootstrapped Zero (%)',
          data: d.grid.map((g) => ({ x: g.tenor_years, y: g.zero_rate * 100 })),
          borderColor: c.accent,
          backgroundColor: c.accent,
          tension: 0.25,
          pointRadius: 2,
        },
      ];
      if (d.grid.some((g) => g.nss_zero_rate !== null)) {
        datasets.push({
          label: 'NSS Fit Zero (%)',
          data: d.grid
            .filter((g) => g.nss_zero_rate !== null)
            .map((g) => ({ x: g.tenor_years, y: g.nss_zero_rate * 100 })),
          borderColor: c.secondary,
          borderDash: [5, 4],
          tension: 0.25,
          pointRadius: 0,
        });
      }
      this.drawChart('curvesChart', {
        type: 'line',
        data: { datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: {
              type: 'linear',
              title: { display: true, text: 'Tenor (Years)', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
            y: {
              title: { display: true, text: 'Rate (%)', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
          },
          plugins: { legend: { labels: { color: c.text } } },
        },
      });
    },

    renderScenarioChart() {
      const d = this.scenarios.data;
      if (!d || !d.bond_impacts) return;
      const c = this.chartColors();
      this.drawChart('scenarioChart', {
        type: 'bar',
        data: {
          labels: d.bond_impacts.map((b) => b.bond_id),
          datasets: [
            {
              label: 'Full Reval P&L',
              data: d.bond_impacts.map((b) => b.pnl_full_reval),
              backgroundColor: c.accent,
            },
            {
              label: 'Dur+Conv Approx P&L',
              data: d.bond_impacts.map((b) => b.pnl_dur_conv_approx),
              backgroundColor: c.secondary,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: { ticks: { color: c.text }, grid: { color: c.grid } },
            y: {
              title: { display: true, text: 'P&L', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
          },
          plugins: { legend: { labels: { color: c.text } } },
        },
      });
    },

    renderDemandChart() {
      const d = this.demand.data;
      if (!d || !d.demand_curve) return;
      const c = this.chartColors();
      const datasets = [
        {
          label: 'Cumulative Bid Demand',
          data: d.demand_curve.map((pt) => ({ x: pt.price, y: pt.cumulative_quantity })),
          borderColor: c.accent,
          backgroundColor: 'rgba(37,99,235,0.10)',
          fill: true,
          tension: 0.15,
          pointRadius: 2,
        },
      ];
      if (d.clearing_price !== null) {
        datasets.push({
          label: 'Clearing Point',
          data: [{ x: d.clearing_price, y: d.issue_size }],
          borderColor: c.warn,
          backgroundColor: c.warn,
          pointRadius: 7,
          showLine: false,
        });
      }
      this.drawChart('demandChart', {
        type: 'line',
        data: { datasets },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: {
              type: 'linear',
              title: { display: true, text: 'Price', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
            y: {
              title: { display: true, text: 'Cumulative Quantity', color: c.text },
              ticks: { color: c.text },
              grid: { color: c.grid },
            },
          },
          plugins: { legend: { labels: { color: c.text } } },
        },
      });
    },

    fmt(v, dp = 6) {
      if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
      return Number(v).toFixed(dp);
    },
    fmtPct(v, dp = 4) {
      if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
      return (Number(v) * 100).toFixed(dp) + '%';
    },
  };
}
