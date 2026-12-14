/**
 * ==========================================================================
 * ADMIN DASHBOARD CONTROLLER (ES6 Modular Standard + Chart.js)
 * Features: Clean SaaS Overview, Chart.js Interactive Analytics, Filters,
 *           Sidebar Search, Section Navigation, Theme Switcher, Modals
 * ==========================================================================
 */

(function () {
  'use strict';

  const MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const WEEK_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  const AdminDashboard = {
    chartPayload: null,
    trafficChart: null,
    reportsEventChart: null,
    reportsCategoryChart: null,
    state: {
      timeframe: 'month',
      metric: 'bookings',
      monthFilter: 'all',
      statusFilter: 'all'
    },

    init() {
      this.loadChartPayload();
      this.bindThemeToggle();
      this.bindSidebarToggle();
      this.bindSidebarSearch();
      this.bindSectionNavigation();
      this.bindTableSearches();
      this.bindBookingFilters();
      this.bindOverviewControls();
      this.bindAdminProfileForm();
      this.bindDatePickers();
      this.checkEditModal();
      this.restoreActiveSection();
      this.initCharts();
    },

    loadChartPayload() {
      const el = document.getElementById('dashboardChartData');
      if (!el) return;
      try {
        this.chartPayload = JSON.parse(el.textContent || '{}');
      } catch (e) {
        this.chartPayload = { bookings: [], categories: [], eventsPerformance: [] };
      }
    },

    getThemePalette() {
      const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
      return {
        isDark,
        text: isDark ? '#94A3B8' : '#667085',
        titleText: isDark ? '#F8FAFC' : '#101828',
        grid: isDark ? 'rgba(255, 255, 255, 0.08)' : 'rgba(234, 236, 240, 0.9)',
        barBg: isDark ? 'rgba(240, 116, 56, 0.58)' : 'rgba(246, 206, 178, 0.95)',
        barHover: isDark ? '#F07438' : '#E86428',
        tooltipBg: isDark ? '#1E2430' : '#101828',
        doughnutPalette: isDark
          ? ['#F07438', '#F59E0B', '#10B981', '#6366F1', '#EC4899', '#14B8A6']
          : ['#E86428', '#F59E0B', '#10B981', '#3B82F6', '#EC4899', '#8B5CF6']
      };
    },

    bindThemeToggle() {
      const toggleBtn = document.getElementById('dashboardThemeToggleBtn');
      const icon = document.getElementById('dashboardThemeIcon');
      const text = document.getElementById('dashboardThemeText');

      const applyTheme = (theme) => {
        document.documentElement.setAttribute('data-theme', theme);
        document.body.setAttribute('data-theme', theme);
        if (theme === 'dark') document.documentElement.classList.add('dark');
        else document.documentElement.classList.remove('dark');
        try {
          localStorage.setItem('ke_theme_v2', theme);
        } catch (e) {}

        if (icon) {
          icon.className = theme === 'dark' ? 'fa-solid fa-sun' : 'fa-solid fa-moon';
        }
        if (text) {
          text.textContent = theme === 'dark' ? 'Light' : 'Dark';
        }
        this.updateChartThemes();
      };

      const currentTheme =
        localStorage.getItem('ke_theme_v2') ||
        document.documentElement.getAttribute('data-theme') ||
        'light';
      applyTheme(currentTheme);

      window.addEventListener('pageshow', () => {
        const persisted = localStorage.getItem('ke_theme_v2') || 'light';
        applyTheme(persisted);
      });

      if (toggleBtn) {
        toggleBtn.addEventListener('click', () => {
          const active = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
          applyTheme(active);
        });
      }
    },

    bindSidebarToggle() {
      const toggleBtn = document.getElementById('sidebarToggle');
      const sidebar = document.getElementById('sidebar');
      const backdrop = document.getElementById('sidebarBackdrop');
      const closeBtn = document.getElementById('sidebarCloseBtn');

      const setSidebarState = (isOpen) => {
        if (!sidebar) return;
        sidebar.classList.toggle('active', isOpen);
        sidebar.classList.toggle('show', isOpen);
        if (backdrop) backdrop.classList.toggle('active', isOpen);
        document.body.classList.toggle('sidebar-open', isOpen);
      };

      if (toggleBtn && sidebar) {
        toggleBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          const willOpen = !sidebar.classList.contains('active') && !sidebar.classList.contains('show');
          setSidebarState(willOpen);
        });
      }

      if (closeBtn) {
        closeBtn.addEventListener('click', () => setSidebarState(false));
      }

      if (backdrop) {
        backdrop.addEventListener('click', () => setSidebarState(false));
      }

      document.querySelectorAll('#sidebar nav a, #sidebar .sidebar-bottom a').forEach((link) => {
        link.addEventListener('click', () => {
          if (window.innerWidth <= 991) {
            setSidebarState(false);
          }
        });
      });
    },

    bindSidebarSearch() {
      const searchInput = document.getElementById('sidebarSearch');
      const navLinks = document.querySelectorAll('#sidebarNav .nav-link');
      if (!searchInput || !navLinks.length) return;

      searchInput.addEventListener('input', () => {
        const q = searchInput.value.toLowerCase().trim();
        navLinks.forEach((link) => {
          const label = link.textContent.toLowerCase();
          link.style.display = !q || label.includes(q) ? 'flex' : 'none';
        });
      });
    },

    bindSectionNavigation() {
      document.querySelectorAll('[data-section]').forEach((link) => {
        link.addEventListener('click', (e) => {
          e.preventDefault();
          const sectionId = link.getAttribute('data-section');
          this.showSection(sectionId);
        });
      });

      document.querySelectorAll('[data-section-button]').forEach((btn) => {
        btn.addEventListener('click', (e) => {
          e.preventDefault();
          const sectionId = btn.getAttribute('data-section-button');
          this.showSection(sectionId);
        });
      });
    },

    showSection(sectionId) {
      const sections = document.querySelectorAll('.page-section');
      const navLinks = document.querySelectorAll('.sidebar nav a');
      const topTitle = document.getElementById('topTitle');

      sections.forEach((sec) => sec.classList.remove('active'));
      navLinks.forEach((link) => link.classList.remove('active'));

      const targetSection = document.getElementById(sectionId);
      if (targetSection) {
        targetSection.classList.add('active');
      }

      const activeLink = document.querySelector(`.sidebar nav a[data-section="${sectionId}"]`);
      if (activeLink) {
        activeLink.classList.add('active');
      }

      const titles = {
        dashboard: 'Overview',
        events: 'Browse Events',
        categories: 'Categories',
        bookings: 'Booking Records',
        customers: 'Customer Accounts',
        contacts: 'Inbox & Inquiries',
        subscribers: 'Newsletter Subscribers',
        reports: 'Analytics & Reports'
      };

      if (topTitle && titles[sectionId]) {
        topTitle.textContent = titles[sectionId];
      }

      // Ensure Chart.js canvases resize properly when becoming visible
      requestAnimationFrame(() => {
        if (sectionId === 'dashboard' && this.trafficChart) {
          this.trafficChart.resize();
        }
        if (sectionId === 'reports') {
          if (this.reportsEventChart) this.reportsEventChart.resize();
          if (this.reportsCategoryChart) this.reportsCategoryChart.resize();
        }
      });

      const newUrl = new URL(window.location);
      newUrl.searchParams.set('section', sectionId);
      window.history.pushState({}, '', newUrl);
    },

    restoreActiveSection() {
      const params = new URLSearchParams(window.location.search);
      const section = params.get('section') || 'dashboard';
      this.showSection(section);
    },

    bindOverviewControls() {
      // Segmented view tabs (Default Bookings vs Revenue View)
      document.querySelectorAll('.segmented-tab-btn[data-chart-metric]').forEach((btn) => {
        btn.addEventListener('click', () => {
          document.querySelectorAll('.segmented-tab-btn[data-chart-metric]').forEach((b) => {
            b.classList.remove('active');
          });
          btn.classList.add('active');
          this.state.metric = btn.getAttribute('data-chart-metric') || 'bookings';

          const titleEl = document.getElementById('trafficChartTitle');
          if (titleEl) {
            titleEl.textContent = this.state.metric === 'revenue' ? 'Revenue Traffic (₹)' : 'Booking Traffic';
          }
          this.renderTrafficChart();
        });
      });

      // Timeframe pills (Year / Month / Week)
      document.querySelectorAll('#chartTimeframePills .timeframe-pill-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          document.querySelectorAll('#chartTimeframePills .timeframe-pill-btn').forEach((b) => {
            b.classList.remove('active');
          });
          btn.classList.add('active');
          this.state.timeframe = btn.getAttribute('data-timeframe') || 'month';
          this.renderTrafficChart();
        });
      });

      // Month & Status filters
      const monthSelect = document.getElementById('overviewMonthFilter');
      if (monthSelect) {
        monthSelect.addEventListener('change', () => {
          this.state.monthFilter = monthSelect.value || 'all';
          this.applyOverviewFilters();
        });
      }

      const statusSelect = document.getElementById('overviewStatusFilter');
      if (statusSelect) {
        statusSelect.addEventListener('change', () => {
          this.state.statusFilter = statusSelect.value || 'all';
          this.applyOverviewFilters();
        });
      }

      // Header Refresh button (reloads latest server counts)
      const refreshBtn = document.getElementById('dashboardRefreshBtn');
      if (refreshBtn) {
        refreshBtn.addEventListener('click', () => {
          refreshBtn.classList.add('spinning');
          window.location.reload();
        });
      }

      // Chart Refresh button (re-animates Chart.js smoothly)
      const chartRefreshBtn = document.getElementById('chartRefreshBtn');
      if (chartRefreshBtn) {
        chartRefreshBtn.addEventListener('click', () => {
          chartRefreshBtn.classList.add('spinning');
          this.renderTrafficChart();
          setTimeout(() => chartRefreshBtn.classList.remove('spinning'), 500);
        });
      }
    },

    getFilteredBookings(ignoreMonthForMonthlyChart = false) {
      const allBookings = (this.chartPayload && this.chartPayload.bookings) || [];
      return allBookings.filter((b) => {
        if (this.state.statusFilter !== 'all' && b.status !== this.state.statusFilter) {
          return false;
        }
        if (!ignoreMonthForMonthlyChart && this.state.monthFilter !== 'all' && b.monthKey !== this.state.monthFilter) {
          return false;
        }
        return true;
      });
    },

    applyOverviewFilters() {
      const filtered = this.getFilteredBookings(false);

      // Update KPI Cards
      const totalBookingsEl = document.getElementById('kpiTotalBookings');
      const bookingsPeriodEl = document.getElementById('kpiBookingsPeriod');
      const bookingsBadgeEl = document.getElementById('kpiBookingsBadge');
      const totalRevenueEl = document.getElementById('kpiTotalRevenue');
      const revenuePeriodEl = document.getElementById('kpiRevenuePeriod');
      const revenueBadgeEl = document.getElementById('kpiRevenueBadge');

      const monthSelect = document.getElementById('overviewMonthFilter');
      const periodText =
        monthSelect && this.state.monthFilter !== 'all'
          ? monthSelect.options[monthSelect.selectedIndex].text
          : 'All Time';

      const count = filtered.length;
      const confirmedCount = filtered.filter((b) => b.status === 'Confirmed').length;
      const confirmedPct = count > 0 ? Math.round((confirmedCount / count) * 100) : 0;
      const totalRev = filtered.reduce((acc, b) => acc + (Number(b.revenue) || 0), 0);
      const totalPasses = filtered
        .filter((b) => b.status !== 'Cancelled')
        .reduce((acc, b) => acc + (Number(b.quantity) || 1), 0);

      if (totalBookingsEl) totalBookingsEl.textContent = String(count);
      if (bookingsPeriodEl) bookingsPeriodEl.textContent = periodText;
      if (bookingsBadgeEl) {
        bookingsBadgeEl.innerHTML = `<i class="fa-solid fa-arrow-up"></i> ${confirmedPct}% Confirmed`;
      }

      if (totalRevenueEl) {
        totalRevenueEl.textContent = `₹${Math.round(totalRev).toLocaleString('en-IN')}`;
      }
      if (revenuePeriodEl) revenuePeriodEl.textContent = periodText;
      if (revenueBadgeEl) {
        revenueBadgeEl.innerHTML = `<i class="fa-solid fa-arrow-up"></i> ${totalPasses} Passes`;
      }

      // Filter Activity feed items
      document.querySelectorAll('#dashboardActivityList .activity-item').forEach((item) => {
        const mKey = item.getAttribute('data-month-key');
        const st = item.getAttribute('data-status');
        const matchMonth = this.state.monthFilter === 'all' || mKey === this.state.monthFilter;
        const matchStatus = this.state.statusFilter === 'all' || st === this.state.statusFilter;
        item.style.display = matchMonth && matchStatus ? 'flex' : 'none';
      });

      this.renderTrafficChart();
    },

    buildTrafficSeries() {
      const isRevenue = this.state.metric === 'revenue';
      const tf = this.state.timeframe;
      const valueOf = (b) => (isRevenue ? Number(b.revenue) || 0 : Number(b.quantity) || 1);

      if (tf === 'year') {
        const list = this.getFilteredBookings(false);
        const defaultYr = (this.chartPayload && this.chartPayload.defaultYear) || new Date().getFullYear();
        const yearsSet = new Set([defaultYr - 2, defaultYr - 1, defaultYr]);
        list.forEach((b) => {
          const yr = Number(String(b.date || '').slice(0, 4));
          if (yr) yearsSet.add(yr);
        });
        const sortedYears = Array.from(yearsSet).sort((a, b) => a - b);
        const sums = sortedYears.map((yr) =>
          list.reduce((acc, b) => (Number(String(b.date || '').slice(0, 4)) === yr ? acc + valueOf(b) : acc), 0)
        );
        return { labels: sortedYears.map(String), data: sums };
      }

      if (tf === 'week') {
        const list = this.getFilteredBookings(false);
        const sums = new Array(7).fill(0);
        list.forEach((b) => {
          if (!b.date) return;
          const dt = new Date(`${b.date}T00:00:00`);
          if (Number.isNaN(dt.getTime())) return;
          // Convert Sunday=0..Saturday=6 into Mon=0..Sun=6
          const dayIdx = (dt.getDay() + 6) % 7;
          sums[dayIdx] += valueOf(b);
        });
        return { labels: WEEK_LABELS, data: sums };
      }

      // Default: 'month' -> Jan..Dec monthly breakdown
      const list = this.getFilteredBookings(true);
      const selectedYr =
        this.state.monthFilter !== 'all'
          ? Number(this.state.monthFilter.slice(0, 4))
          : (this.chartPayload && this.chartPayload.defaultYear) || new Date().getFullYear();

      const sums = new Array(12).fill(0);
      list.forEach((b) => {
        if (!b.date) return;
        const yr = Number(b.date.slice(0, 4));
        const mo = Number(b.date.slice(5, 7)) - 1;
        if (yr === selectedYr && mo >= 0 && mo < 12) {
          sums[mo] += valueOf(b);
        }
      });

      return { labels: MONTH_LABELS, data: sums };
    },

    initCharts() {
      if (typeof Chart === 'undefined') return;
      this.renderTrafficChart();
      this.renderReportsCharts();
    },

    renderTrafficChart() {
      if (typeof Chart === 'undefined') return;
      const canvas = document.getElementById('bookingTrafficChart');
      if (!canvas) return;

      const palette = this.getThemePalette();
      const series = this.buildTrafficSeries();
      const isRevenue = this.state.metric === 'revenue';

      // Highlight active filtered month bar if month filter is chosen
      const activeMonthIdx =
        this.state.timeframe === 'month' && this.state.monthFilter !== 'all'
          ? Number(this.state.monthFilter.slice(5, 7)) - 1
          : -1;

      const bgColors = series.labels.map((_, idx) =>
        idx === activeMonthIdx ? palette.barHover : palette.barBg
      );

      if (this.trafficChart) {
        this.trafficChart.data.labels = series.labels;
        this.trafficChart.data.datasets[0].data = series.data;
        this.trafficChart.data.datasets[0].label = isRevenue ? 'Revenue (₹)' : 'Passes Booked';
        this.trafficChart.data.datasets[0].backgroundColor = bgColors;
        this.trafficChart.data.datasets[0].hoverBackgroundColor = palette.barHover;
        this.trafficChart.options.scales.x.ticks.color = palette.text;
        this.trafficChart.options.scales.y.ticks.color = palette.text;
        this.trafficChart.options.scales.y.grid.color = palette.grid;
        this.trafficChart.update();
        return;
      }

      this.trafficChart = new Chart(canvas, {
        type: 'bar',
        data: {
          labels: series.labels,
          datasets: [
            {
              label: isRevenue ? 'Revenue (₹)' : 'Passes Booked',
              data: series.data,
              backgroundColor: bgColors,
              hoverBackgroundColor: palette.barHover,
              borderRadius: { topLeft: 8, topRight: 8, bottomLeft: 0, bottomRight: 0 },
              borderSkipped: false,
              barPercentage: 0.62,
              categoryPercentage: 0.78
            }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: palette.tooltipBg,
              padding: 10,
              cornerRadius: 8,
              displayColors: false,
              callbacks: {
                label: (ctx) => {
                  const val = ctx.parsed.y || 0;
                  return isRevenue
                    ? `Revenue: ₹${Math.round(val).toLocaleString('en-IN')}`
                    : `Passes Booked: ${val}`;
                }
              }
            }
          },
          scales: {
            x: {
              grid: { display: false },
              border: { display: false },
              ticks: {
                color: palette.text,
                font: { family: 'Inter, sans-serif', size: 12, weight: '500' }
              }
            },
            y: {
              beginAtZero: true,
              border: { display: false },
              grid: {
                color: palette.grid,
                drawTicks: false
              },
              ticks: {
                color: palette.text,
                precision: 0,
                font: { family: 'Inter, sans-serif', size: 11 },
                callback: (value) =>
                  isRevenue ? `₹${Number(value).toLocaleString('en-IN')}` : value
              }
            }
          }
        }
      });
    },

    renderReportsCharts() {
      if (typeof Chart === 'undefined' || !this.chartPayload) return;
      const palette = this.getThemePalette();

      // 1. Bookings by Event (Bar Chart)
      const eventCanvas = document.getElementById('reportsEventChart');
      const perf = this.chartPayload.eventsPerformance || [];
      if (eventCanvas && perf.length) {
        const labels = perf.map((item) =>
          item.title.length > 18 ? `${item.title.slice(0, 16)}…` : item.title
        );
        const counts = perf.map((item) => item.bookings);

        if (this.reportsEventChart) this.reportsEventChart.destroy();
        this.reportsEventChart = new Chart(eventCanvas, {
          type: 'bar',
          data: {
            labels,
            datasets: [
              {
                label: 'Bookings',
                data: counts,
                backgroundColor: palette.barHover,
                hoverBackgroundColor: '#D4531A',
                borderRadius: 8,
                barPercentage: 0.55
              }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
              legend: { display: false },
              tooltip: {
                backgroundColor: palette.tooltipBg,
                padding: 10,
                cornerRadius: 8,
                displayColors: false
              }
            },
            scales: {
              x: {
                grid: { display: false },
                border: { display: false },
                ticks: { color: palette.text, font: { size: 11 } }
              },
              y: {
                beginAtZero: true,
                border: { display: false },
                grid: { color: palette.grid },
                ticks: { color: palette.text, stepSize: 1, precision: 0 }
              }
            }
          }
        });
      }

      // 2. Events by Category (Doughnut Chart)
      const catCanvas = document.getElementById('reportsCategoryChart');
      const cats = (this.chartPayload.categories || []).filter((c) => c.count > 0);
      const displayCats = cats.length ? cats : this.chartPayload.categories || [];
      if (catCanvas && displayCats.length) {
        if (this.reportsCategoryChart) this.reportsCategoryChart.destroy();
        this.reportsCategoryChart = new Chart(catCanvas, {
          type: 'doughnut',
          data: {
            labels: displayCats.map((c) => c.name),
            datasets: [
              {
                data: displayCats.map((c) => c.count),
                backgroundColor: palette.doughnutPalette,
                borderWidth: 2,
                borderColor: palette.isDark ? '#161A24' : '#FFFFFF',
                hoverOffset: 6
              }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            cutout: '66%',
            plugins: {
              legend: {
                position: 'bottom',
                labels: {
                  color: palette.text,
                  usePointStyle: true,
                  padding: 14,
                  font: { family: 'Inter, sans-serif', size: 12 }
                }
              },
              tooltip: {
                backgroundColor: palette.tooltipBg,
                padding: 10,
                cornerRadius: 8
              }
            }
          }
        });
      }
    },

    updateChartThemes() {
      if (typeof Chart === 'undefined') return;
      if (this.trafficChart) {
        const palette = this.getThemePalette();
        const activeMonthIdx =
          this.state.timeframe === 'month' && this.state.monthFilter !== 'all'
            ? Number(this.state.monthFilter.slice(5, 7)) - 1
            : -1;
        this.trafficChart.data.datasets[0].backgroundColor = this.trafficChart.data.labels.map((_, idx) =>
          idx === activeMonthIdx ? palette.barHover : palette.barBg
        );
        this.trafficChart.data.datasets[0].hoverBackgroundColor = palette.barHover;
        this.trafficChart.options.scales.x.ticks.color = palette.text;
        this.trafficChart.options.scales.y.ticks.color = palette.text;
        this.trafficChart.options.scales.y.grid.color = palette.grid;
        this.trafficChart.update();
      }
      if (this.reportsEventChart || this.reportsCategoryChart) {
        this.renderReportsCharts();
      }
    },

    bindTableSearches() {
      const eventSearch = document.getElementById('eventSearch');
      const eventDateFilter = document.getElementById('eventDateFilter');
      const eventCategoryFilter = document.getElementById('eventCategoryFilter');
      const eventCards = document.querySelectorAll('#browseEventsGrid .browse-event-col');
      const noMatchEl = document.getElementById('browseEventsNoMatch');

      const filterBrowseEvents = () => {
        if (!eventCards.length) return;
        const query = (eventSearch ? eventSearch.value : '').toLowerCase().trim();
        const dateVal = eventDateFilter ? eventDateFilter.value : 'all';
        const catVal = eventCategoryFilter ? eventCategoryFilter.value : 'all';
        let visibleCount = 0;

        eventCards.forEach((card) => {
          const title = card.dataset.title || '';
          const venue = card.dataset.venue || '';
          const cat = card.dataset.category || '';
          const month = card.dataset.month || '';
          const status = card.dataset.status || '';

          const matchesSearch =
            !query ||
            title.includes(query) ||
            venue.includes(query) ||
            cat.toLowerCase().includes(query);
          const matchesDate =
            dateVal === 'all' ||
            (dateVal === 'upcoming' && status === 'upcoming') ||
            (dateVal === 'past' && status === 'past') ||
            month === dateVal;
          const matchesCategory = catVal === 'all' || cat === catVal;

          const show = matchesSearch && matchesDate && matchesCategory;
          card.style.display = show ? '' : 'none';
          if (show) visibleCount += 1;
        });

        if (noMatchEl) {
          noMatchEl.classList.toggle('d-none', visibleCount > 0);
        }
      };

      if (eventSearch) eventSearch.addEventListener('input', filterBrowseEvents);
      if (eventDateFilter) eventDateFilter.addEventListener('change', filterBrowseEvents);
      if (eventCategoryFilter) eventCategoryFilter.addEventListener('change', filterBrowseEvents);

      const bindRowSearch = (inputId, tbodyId, rowSelector, noMatchRowId, termSpanId) => {
        const searchInput = document.getElementById(inputId);
        const tbody = document.getElementById(tbodyId);
        const noMatchRow = document.getElementById(noMatchRowId);
        const termSpan = document.getElementById(termSpanId);
        if (!searchInput || !tbody) return;

        searchInput.addEventListener('input', () => {
          const rawQuery = searchInput.value.trim();
          const query = rawQuery.toLowerCase();
          const rows = tbody.querySelectorAll(rowSelector);
          let visibleCount = 0;

          rows.forEach((row) => {
            const text = row.textContent.toLowerCase();
            const show = !query || text.includes(query);
            row.style.display = show ? '' : 'none';
            if (show) visibleCount += 1;
          });

          if (noMatchRow) {
            const showNoMatch = rows.length > 0 && visibleCount === 0;
            noMatchRow.classList.toggle('d-none', !showNoMatch);
            if (termSpan) termSpan.textContent = rawQuery;
          }
        });
      };

      bindRowSearch('customerSearch', 'customerTableBody', 'tr.customer-row', 'customerNoMatchRow', 'customerSearchTerm');
      bindRowSearch('subscriberSearch', 'subscriberTableBody', 'tr.subscriber-row', 'subscriberNoMatchRow', 'subscriberSearchTerm');
    },

    bindBookingFilters() {
      const statusFilter = document.getElementById('bookingStatusFilter');
      if (!statusFilter) return;

      const bookingRows = document.querySelectorAll('.booking-row');
      statusFilter.addEventListener('change', () => {
        const selected = statusFilter.value;
        bookingRows.forEach((row) => {
          const rowStatus = row.dataset.status;
          row.style.display = selected === 'All Status' || rowStatus === selected ? '' : 'none';
        });
      });
    },

    checkEditModal() {
      const editModalElem = document.getElementById('editEventModal');
      if (editModalElem && typeof bootstrap !== 'undefined') {
        const modal = new bootstrap.Modal(editModalElem);
        modal.show();
      }
    },

    bindAdminProfileForm() {
      const modalEl = document.getElementById('adminProfileModal');
      const form = document.getElementById('adminProfileForm');
      const alertBox = document.getElementById('adminProfileAlert');
      const saveBtn = document.getElementById('saveAdminProfileBtn');
      const usernameInput = document.getElementById('adminNewUsername');
      const currentPwInput = document.getElementById('adminCurrentPassword');
      const newPwInput = document.getElementById('adminNewPassword');
      const confirmPwInput = document.getElementById('adminConfirmPassword');

      const showAlert = (type, message) => {
        if (!alertBox) return;
        alertBox.className = `alert alert-${type} py-2 px-3 small mb-3`;
        alertBox.textContent = message;
      };

      // Password eye toggles
      document.querySelectorAll('.password-eye-btn[data-toggle-pw]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const targetId = btn.getAttribute('data-toggle-pw');
          const input = document.getElementById(targetId);
          const icon = btn.querySelector('i');
          if (!input) return;
          const isPassword = input.type === 'password';
          input.type = isPassword ? 'text' : 'password';
          if (icon) {
            icon.className = isPassword ? 'fa-regular fa-eye-slash' : 'fa-regular fa-eye';
          }
        });
      });

      if (modalEl) {
        modalEl.addEventListener('show.bs.modal', () => {
          if (alertBox) {
            alertBox.className = 'alert d-none mb-3';
            alertBox.textContent = '';
          }
          if (currentPwInput) currentPwInput.value = '';
          if (newPwInput) newPwInput.value = '';
          if (confirmPwInput) confirmPwInput.value = '';
        });
      }

      if (!form) return;

      form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const newUsername = usernameInput ? usernameInput.value.trim() : '';
        const currentPw = currentPwInput ? currentPwInput.value.trim() : '';
        const newPw = newPwInput ? newPwInput.value.trim() : '';
        const confirmPw = confirmPwInput ? confirmPwInput.value.trim() : '';

        if (!newUsername || newUsername.length < 3 || newUsername.length > 50) {
          showAlert('danger', 'Admin username must be between 3 and 50 characters.');
          return;
        }
        if (!/^[A-Za-z0-9_. -]+$/.test(newUsername) || !/[A-Za-z0-9]/.test(newUsername)) {
          showAlert('danger', 'Username can only contain letters, numbers, spaces, dots, hyphens, or underscores.');
          return;
        }
        if (!currentPw) {
          showAlert('danger', 'Please enter your current password to confirm changes.');
          return;
        }
        if (newPw || confirmPw) {
          if (newPw.length < 6) {
            showAlert('danger', 'New password must be at least 6 characters long.');
            return;
          }
          if (newPw !== confirmPw) {
            showAlert('danger', 'New password and confirm password do not match.');
            return;
          }
        }

        const originalHtml = saveBtn ? saveBtn.innerHTML : '';
        if (saveBtn) {
          saveBtn.disabled = true;
          saveBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-2"></i>Saving...';
        }

        try {
          const resp = await fetch(form.action, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: new FormData(form)
          });
          const data = await resp.json();

          if (!resp.ok || !data.success) {
            showAlert('danger', (data && data.error) || 'Could not update admin credentials.');
            return;
          }

          showAlert('success', data.message || 'Admin credentials updated successfully.');
          const updatedName = data.admin_name || newUsername;
          const sidebarNameEl = document.getElementById('sidebarAdminName');
          const welcomeNameEl = document.getElementById('welcomeAdminName');
          const avatarEl = document.getElementById('sidebarAdminAvatar');

          if (sidebarNameEl) sidebarNameEl.textContent = updatedName;
          if (welcomeNameEl) welcomeNameEl.textContent = updatedName;
          if (avatarEl) avatarEl.textContent = updatedName.slice(0, 2).toUpperCase();

          if (currentPwInput) currentPwInput.value = '';
          if (newPwInput) newPwInput.value = '';
          if (confirmPwInput) confirmPwInput.value = '';
        } catch (err) {
          showAlert('danger', 'Network error while updating credentials. Please try again.');
        } finally {
          if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.innerHTML = originalHtml;
          }
        }
      });
    },

    bindDatePickers() {
      document.querySelectorAll('input[type="date"]').forEach((input) => {
        input.addEventListener('click', () => {
          try {
            if (typeof input.showPicker === 'function') {
              input.showPicker();
            }
          } catch (e) {}
        });
      });
    }
  };

  window.confirmDelete = function (type) {
    return confirm(`Are you sure you want to delete this ${type}? This action cannot be undone.`);
  };

  window.showSection = function (sectionId) {
    AdminDashboard.showSection(sectionId);
  };

  window.viewBookingDetails = function (btn) {
    if (!btn) return;
    const target = btn.getAttribute('data-bs-target');
    if (target) {
      const modalEl = document.querySelector(target);
      if (modalEl && typeof bootstrap !== 'undefined') {
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();
      }
    }
  };

  document.addEventListener('DOMContentLoaded', () => {
    AdminDashboard.init();
  });

  window.AdminDashboard = AdminDashboard;
})();
