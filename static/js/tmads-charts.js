/**
 * TMADS — Executive chart presets (ECharts 5)
 */
(function (global) {
  function token(name, fallback) {
    const value = global.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return /^#[0-9a-f]{6}$/i.test(value) ? value : fallback;
  }
  const COLORS = {
    impressions: token("--ga-chart-1", "#2563eb"),
    clicks: token("--ga-chart-3", "#7c3aed"),
    actions: token("--ga-chart-2", "#047857"),
    spent: token("--ga-color-muted", "#526174"),
    ctr: token("--ga-chart-4", "#92400e"),
    grid: token("--ga-color-border", "#e2e8f0"),
    muted: token("--ga-color-muted", "#526174"),
    heading: token("--ga-color-ink", "#0f172a"),
  };
  const FA_FONT = "Vazirmatn, Tahoma, sans-serif";
  const TOOLTIP_PREMIUM_CSS =
    "box-shadow:0 4px 16px rgba(15,23,42,.12);" +
    "direction:rtl;text-align:right;border-radius:8px;padding:8px 12px;";

  function baseGrid(extra) {
    return Object.assign(
      { left: 52, right: 28, top: 36, bottom: 48, containLabel: true },
      extra || {}
    );
  }

  function formatCountAxis(v) {
    const n = Number(v);
    if (Number.isNaN(n)) return "";
    const abs = Math.abs(n);
    try {
      if (abs >= 1000) {
        return new Intl.NumberFormat("fa-IR", {
          notation: "compact",
          maximumFractionDigits: abs >= 10000 ? 0 : 1,
        }).format(n);
      }
      return new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 0 }).format(Math.round(n));
    } catch (_e) {
      if (abs >= 1_000_000) return (n / 1_000_000).toFixed(1).replace(".", "٫") + "م";
      if (abs >= 1_000) return (n / 1_000).toFixed(1).replace(".", "٫") + "ه";
      return String(Math.round(n));
    }
  }

  function formatPct(v) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    if (Number.isNaN(n)) return "—";
    return new Intl.NumberFormat("fa-IR", { maximumFractionDigits: 1 }).format(n) + "٪";
  }

  function formatCountFull(v) {
    if (v === null || v === undefined || v === "") return "—";
    const n = Number(v);
    if (Number.isNaN(n)) return "—";
    try {
      return n.toLocaleString("fa-IR");
    } catch (_e) {
      return formatCountAxis(v);
    }
  }

  function barFill(top, bottom) {
    return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: top },
      { offset: 1, color: bottom },
    ]);
  }

  function areaFill(rgb) {
    return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: `rgba(${rgb}, 0.28)` },
      { offset: 1, color: `rgba(${rgb}, 0.02)` },
    ]);
  }

  function axisSideCount(name, color, position) {
    const isLeft = (position || "left") === "left";
    return {
      type: "value",
      name: name || "",
      position: position || "right",
      nameTextStyle: { color: color || COLORS.muted, fontFamily: FA_FONT, fontSize: 10 },
      alignTicks: false,
      splitLine: {
        show: isLeft,
        lineStyle: { type: "dashed", color: COLORS.grid },
      },
      axisLine: { show: false },
      axisLabel: {
        color: color || COLORS.muted,
        fontFamily: FA_FONT,
        formatter: formatCountAxis,
        margin: isLeft ? 10 : 8,
        hideOverlap: true,
      },
    };
  }

  function axisCategory(labels, opts) {
    const many = labels.length > 12;
    return {
      type: "category",
      data: labels,
      boundaryGap: true,
      axisLine: { lineStyle: { color: COLORS.grid } },
      axisLabel: {
        color: COLORS.muted,
        fontFamily: FA_FONT,
        fontSize: 11,
        hideOverlap: true,
        rotate: many ? 32 : 0,
        interval: many ? Math.max(0, Math.floor(labels.length / 10)) : 0,
      },
      axisTick: { show: false },
    };
  }

  function axisCount(name) {
    return {
      type: "value",
      name: name || "",
      nameTextStyle: { color: COLORS.muted, fontFamily: FA_FONT, fontSize: 11 },
      splitLine: { lineStyle: { type: "dashed", color: COLORS.grid } },
      axisLabel: {
        color: COLORS.muted,
        fontFamily: FA_FONT,
        formatter: formatCountAxis,
        margin: 8,
      },
    };
  }

  function axisCtr() {
    return {
      type: "value",
      min: 0,
      position: "right",
      alignTicks: false,
      splitLine: { show: false },
      axisLabel: {
        color: COLORS.ctr,
        fontFamily: FA_FONT,
        formatter: formatPct,
        margin: 8,
        hideOverlap: true,
      },
    };
  }

  function tooltipAxis(extra) {
    return Object.assign(
      {
        trigger: "axis",
        padding: [10, 14],
        backgroundColor: "rgba(255,255,255,0.94)",
        borderColor: COLORS.grid,
        borderWidth: 1,
        extraCssText: TOOLTIP_PREMIUM_CSS,
        textStyle: { color: COLORS.heading, fontFamily: FA_FONT, fontSize: 12 },
        axisPointer: {
          type: "shadow",
          shadowStyle: { color: "rgba(42, 171, 238, 0.08)" },
          lineStyle: { color: "rgba(23, 125, 199, 0.35)", type: "dashed", width: 1 },
        },
        confine: true,
        triggerOn: "mousemove|click",
        transitionDuration: 0.15,
      },
      extra || {}
    );
  }

  function escapeTooltipText(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function tooltipHeader(label) {
    return `<div style="font-weight:600;margin-bottom:6px;color:${COLORS.heading}">${escapeTooltipText(label)}</div>`;
  }

  function init(el) {
    if (!el || typeof echarts === "undefined") return null;
    const existing = echarts.getInstanceByDom(el);
    if (existing) {
      existing.dispose();
    }
    return echarts.init(el, null, { renderer: "canvas", locale: "FA" });
  }

  function sliceHasSignal(data) {
    if (!data || !Array.isArray(data.dates) || !data.dates.length) {
      return false;
    }
    const keys = ["impressions", "clicks", "actions", "spent"];
    for (const key of keys) {
      const series = data[key] || [];
      for (const v of series) {
        const n = key === "spent" ? Number(v) : Number.parseInt(v, 10);
        if (!Number.isNaN(n) && n > 0) {
          return true;
        }
      }
    }
    return false;
  }

  /** اگر بازهٔ انتخابی فقط صفر باشد (مثلاً کمپین متوقف)، کل دوره را پیشنهاد می‌دهد. */
  function suggestChartRangeDays(data, preferred) {
    if (!data || !Array.isArray(data.dates) || !data.dates.length) {
      return preferred || 30;
    }
    const total = data.dates.length;
    if (total < 7) {
      return 0;
    }
    const pref = preferred && preferred > 0 ? preferred : 30;
    if (pref > 0 && pref < total) {
      const tail = slicePeriodData(data, pref);
      if (sliceHasSignal(tail)) {
        return pref;
      }
    }
    return 0;
  }

  function slicePeriodData(data, days) {
    if (!data || !Array.isArray(data.dates) || !data.dates.length) {
      return data;
    }
    const total = data.dates.length;
    if (!days || days <= 0 || days >= total) {
      return data;
    }
    const start = total - days;
    const tail = (arr) => (Array.isArray(arr) ? arr.slice(start) : arr);
    const lbl = data.date_labels && data.date_labels.length ? data.date_labels : data.dates;
    return {
      dates: data.dates.slice(start),
      date_labels: tail(lbl),
      impressions: tail(data.impressions),
      clicks: tail(data.clicks),
      actions: tail(data.actions),
      spent: tail(data.spent),
      ctr: tail(data.ctr),
      day_count: days,
      from_date: data.dates[start],
      to_date: data.dates[total - 1],
    };
  }

  function labels(data) {
    return (data.date_labels && data.date_labels.length) ? data.date_labels : data.dates;
  }

  function performanceChart(el, data, options) {
    const chart = init(el);
    if (!chart || !data.dates || !data.dates.length) return null;
    const opts = options || {};
    const lbl = labels(data);
    const portfolio = Boolean(opts.portfolio);
    const dashboardHome = Boolean(opts.dashboardHome);
    const reduceMotion = global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const analyticsMode = Boolean(opts.analyticsMode);
    const overviewMini = Boolean(opts.overviewMini);
    const detailReference = Boolean(opts.detailReference);
    const compact = Boolean(opts.compact);
    const useArea = dashboardHome || analyticsMode || (!compact && !portfolio);
    const showCtr = Boolean(opts.showCtr) && !portfolio;
    const legendItems = portfolio ? ["نمایش", "کلیک"] : ["نمایش", "کلیک", "اقدام"];
    if (showCtr) legendItems.push("نرخ کلیک");

    const impressionsSeries = {
      name: "نمایش",
      type: useArea ? "line" : "bar",
      smooth: dashboardHome ? 0.46 : true,
      smoothMonotone: dashboardHome ? "x" : undefined,
      data: data.impressions,
      showSymbol: !portfolio && lbl.length <= 16,
      symbolSize: 7,
      ...(dashboardHome ? {symbol:"circle",emphasis:{focus:"series",scale:true}} : {}),
      yAxisIndex: 0,
      z: 1,
      emphasis: { focus: "series" },
    };

    if (useArea) {
      impressionsSeries.lineStyle = { width: dashboardHome ? 2.3 : analyticsMode ? 2.25 : 2.75, color: dashboardHome ? "#1465f5" : COLORS.impressions };
      impressionsSeries.itemStyle = { color: COLORS.impressions, borderWidth: 2, borderColor: "#fff" };
      impressionsSeries.areaStyle = {
        color: dashboardHome ? new echarts.graphic.LinearGradient(0, 0, 0, 1, [{offset:0,color:"rgba(53,118,255,.32)"},{offset:1,color:"rgba(53,118,255,.025)"}]) : areaFill("37, 99, 235"),
        opacity: analyticsMode ? 0.85 : 1,
      };
    } else {
      impressionsSeries.barMaxWidth = dashboardHome ? 18 : portfolio ? 20 : 24;
      impressionsSeries.barGap = portfolio ? "35%" : "22%";
      impressionsSeries.itemStyle = {
        borderRadius: [6, 6, 2, 2],
        color: COLORS.impressions,
      };
      impressionsSeries.emphasis = {
        itemStyle: {
          color: COLORS.impressions,
        },
      };
    }

    const clicksSeries = {
      name: "کلیک",
      type: "line",
      smooth: dashboardHome ? 0.35 : 0.35,
      smoothMonotone: dashboardHome ? "x" : undefined,
      data: data.clicks,
      showSymbol: !detailReference && (!dashboardHome || lbl.length <= 16),
      symbol: "circle",
      symbolSize: dashboardHome ? 5 : portfolio ? 7 : 6,
      lineStyle: {
        width: dashboardHome ? 1.8 : portfolio ? 2.5 : 2.25,
        color: dashboardHome ? "#8948ef" : COLORS.clicks,
      },
      itemStyle: {
        color: "#fff",
        borderColor: COLORS.clicks,
        borderWidth: 2,
      },
      yAxisIndex: dashboardHome ? 0 : portfolio || analyticsMode ? 1 : 0,
      z: 3,
      emphasis: { focus: "series", scale: analyticsMode },
    };

    if (portfolio || analyticsMode) {
      clicksSeries.areaStyle = analyticsMode || dashboardHome
        ? undefined
        : { color: areaFill("124, 58, 237") };
    }

    const series = [impressionsSeries, clicksSeries];

    if (!portfolio) {
      series.push({
        name: "اقدام",
        type: "line",
        smooth: true,
        data: data.actions,
        showSymbol: lbl.length <= 20,
        symbolSize: 6,
        lineStyle: { width: 1.75, color: COLORS.actions },
        itemStyle: { color: COLORS.actions },
        yAxisIndex: analyticsMode ? 0 : 0,
        z: 2,
      });
    }

    let ctrAxisIndex = 1;
    if (showCtr && data.ctr && data.ctr.length) {
      ctrAxisIndex = analyticsMode ? 2 : showCtr && !portfolio ? 1 : 1;
      series.push({
        name: "نرخ کلیک",
        type: "line",
        smooth: true,
        data: data.ctr,
        showSymbol: false,
        lineStyle: { width: 1.5, type: "dashed", color: COLORS.ctr },
        itemStyle: { color: COLORS.ctr },
        yAxisIndex: ctrAxisIndex,
        z: 4,
      });
    }

    let yAxis;
    if (portfolio) {
      const hideAxisNames = overviewMini || (compact && !opts.showAxisNames);
      yAxis = [
        axisSideCount(hideAxisNames ? "" : "نمایش", COLORS.impressions, "left"),
        axisSideCount(hideAxisNames ? "" : "کلیک", COLORS.clicks, "right"),
      ];
    } else if (analyticsMode) {
      yAxis = [
        axisSideCount("نمایش / اقدام", COLORS.impressions, "left"),
        axisSideCount("کلیک", COLORS.clicks, "right"),
      ];
      if (showCtr && data.ctr && data.ctr.length) {
        const ctrAxis = axisCtr();
        ctrAxis.offset = 48;
        ctrAxis.name = "نرخ کلیک";
        ctrAxis.nameTextStyle = { color: COLORS.ctr, fontFamily: FA_FONT, fontSize: 10 };
        ctrAxis.axisLabel.margin = 6;
        yAxis.push(ctrAxis);
      }
    } else {
      yAxis = [axisCount("تعداد")];
      if (showCtr && data.ctr && data.ctr.length) {
        yAxis.push(axisCtr());
      }
    }

    if (detailReference) {
      yAxis.forEach((axis, index) => {
        axis.name = "";
        axis.axisLabel = {...axis.axisLabel, color: "#66758b", fontSize: 10};
        if (index > 0) { axis.splitLine = {show:false}; axis.axisLabel.color = index === 1 ? COLORS.clicks : COLORS.ctr; }
        else { axis.splitNumber = 4; axis.splitLine = {show:true,lineStyle:{color:"#e5ebf5",type:"solid"}}; }
      });
    }
    if (dashboardHome && portfolio) {
      yAxis[0].axisLabel.color = "#68758a";
      yAxis[0].axisLabel.formatter = formatCountFull;
      // Same count scale for both series, matching the overview reference.
      yAxis = [yAxis[0]];
      yAxis.forEach(axis => { axis.splitNumber = 4; axis.min = 0; axis.minInterval = 1; });
      yAxis[0].splitLine.lineStyle = {color:"#e8eef5", type:"solid"};
    }
    const gridDefaults = {
      containLabel: true,
      left: overviewMini ? 2 : 10,
      right: overviewMini ? 2 : portfolio ? 10 : showCtr ? 10 : 8,
    };
    if (overviewMini) {
      gridDefaults.top = 26;
      gridDefaults.bottom = 30;
    } else if (dashboardHome) {
      gridDefaults.top = 38;
      gridDefaults.bottom = 22;
      gridDefaults.left = 2;
      gridDefaults.right = 2;
    } else if (analyticsMode) {
      gridDefaults.top = 40;
      const hasCtrAxis = showCtr && data.ctr && data.ctr.length;
      gridDefaults.left = 6;
      gridDefaults.right = hasCtrAxis ? 64 : 44;
      gridDefaults.bottom = data.dates.length > 28 ? 52 : 44;
    }
    const grid = baseGrid(Object.assign(gridDefaults, opts.grid || {}));

    chart.setOption({
      color: [COLORS.impressions, COLORS.clicks, COLORS.actions, COLORS.ctr],
      grid,
      animation: !reduceMotion,
      animationDuration: dashboardHome ? 650 : 720,
      animationDurationUpdate: 350,
      animationEasingUpdate: "cubicOut",
      animationEasing: "cubicOut",
      tooltip: tooltipAxis({
        ...(dashboardHome ? {confine:true,backgroundColor:"#fff",borderColor:"#e1e8f4",borderWidth:1,padding:[8,10],extraCssText:"border-radius:11px;box-shadow:0 6px 20px rgba(30,60,110,.12)",axisPointer:{type:"line",lineStyle:{color:"#a1b7d9",type:"dashed",width:1}}} : {}),
        formatter(params) {
          if (!params || !params.length) return "";
          const head = params[0].axisValueLabel || params[0].name;
          let html = tooltipHeader(head);
          params.forEach((p) => {
            const val =
              p.seriesName === "نرخ کلیک"
                ? formatPct(p.data)
                : formatCountFull(p.data);
            html += `<div style="display:flex;align-items:center;gap:8px;margin:3px 0;color:${COLORS.heading}">`;
            html += `<span>${p.marker}</span><span>${escapeTooltipText(p.seriesName)}</span>`;
            html += `<strong style="margin-inline-start:auto;font-variant-numeric:tabular-nums">${val}</strong></div>`;
          });
          return html;
        },
      }),
      legend: dashboardHome
        ? {
            type: "plain",
            data: legendItems.map(name => ({name, icon:"circle"})),
            top: 2,
            left: 48,
            backgroundColor:"#f6f9ff",
            borderColor:"#e8eef8",
            borderWidth:1,
            borderRadius:10,
            padding:[4,9],
            itemGap: 14,
            itemWidth: 9,
            itemHeight: 9,
            textStyle: { color: COLORS.muted, fontFamily: FA_FONT, fontSize: 11 },
            icon: "circle",
          }
        : {
            type: overviewMini || analyticsMode ? "plain" : "scroll",
            data: legendItems,
            top: detailReference ? undefined : analyticsMode ? 0 : overviewMini ? 0 : undefined,
            bottom: detailReference ? 0 : analyticsMode || overviewMini ? undefined : 2,
            left: analyticsMode || overviewMini ? "center" : undefined,
            itemGap: overviewMini ? 12 : analyticsMode ? 14 : 18,
            itemWidth: 18,
            itemHeight: 10,
            textStyle: { color: COLORS.muted, fontFamily: FA_FONT, fontSize: overviewMini ? 10 : 11 },
            icon: "roundRect",
          },
      xAxis: (dashboardHome || detailReference) ? {...axisCategory(lbl, opts), axisLabel:{...axisCategory(lbl, opts).axisLabel, color:COLORS.muted, rotate:0, fontSize:11, hideOverlap:true, interval:Math.max(0,Math.ceil(lbl.length/9)-1)}} : axisCategory(lbl, opts),
      yAxis,
      series,
      dataZoom: (() => {
        const n = data.dates.length;
        if (detailReference) return [];
        if (analyticsMode && n > 28) {
          const tailPct = Math.min(100, Math.max(18, (28 / n) * 100));
          const start = 100 - tailPct;
          return [
            { type: "inside", start, end: 100, zoomOnMouseWheel: true, moveOnMouseMove: true },
            {
              type: "slider",
              height: 16,
              bottom: 4,
              start,
              end: 100,
              borderColor: "transparent",
              backgroundColor: "rgba(227, 234, 241, 0.65)",
              fillerColor: "rgba(42, 171, 238, 0.12)",
              handleStyle: { color: COLORS.impressions, borderColor: COLORS.impressions },
              dataBackground: { lineStyle: { opacity: 0.25 }, areaStyle: { opacity: 0.08 } },
              textStyle: { color: COLORS.muted, fontFamily: FA_FONT, fontSize: 10 },
            },
          ];
        }
        if (n > 16 && !portfolio) {
          return [{ type: "inside", start: Math.max(0, 100 - (14 / n) * 100), end: 100 }];
        }
        if (portfolio && !dashboardHome && n > 12) {
          return [{ type: "inside", start: Math.max(0, 100 - (12 / n) * 100), end: 100 }];
        }
        return undefined;
      })(),
    });
    requestAnimationFrame(() => chart.resize());
    global.addEventListener("resize", () => chart.resize());
    return chart;
  }

  function spendChart(el, data, options) {
    const chart = init(el);
    if (!chart || !data.dates || !data.dates.length) return null;
    const opts = options || {};
    const compact = Boolean(opts.compact);
    const premium = Boolean(opts.premium);
    const luxeSpend =
      (el && el.classList && el.classList.contains("chart-box--spend-luxe")) ||
      (el && el.closest && el.closest(".campaign-analytics-spend"));
    const many = data.dates.length > 20;
    const spentSeries = (data.spent || []).filter((v) => v !== null && v !== undefined && Number.isFinite(Number(v))).map(Number);
    const peakSpent = Math.max(...spentSeries, 0.0001);
    chart.setOption({
      color: [opts.detailReference ? "#247df5" : COLORS.spent],
      grid: baseGrid({
        bottom: compact ? (premium ? 26 : 28) : 40,
        left: premium ? 4 : compact ? 6 : 10,
        right: premium ? 4 : compact ? 6 : 10,
        top: premium ? 4 : compact ? 12 : 36,
      }),
      animation: !(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches),
      animationDuration: 650,
      animationEasing: "cubicOut",
      tooltip: tooltipAxis({
        formatter(params) {
          if (!params || !params.length) return "";
          const p = params[0];
          return (
            tooltipHeader(p.axisValueLabel || p.name) +
            `<div style="color:${COLORS.heading}"><strong>${formatCountFull(p.data)}</strong> گرام</div>`
          );
        },
      }),
      xAxis: opts.detailReference ? {...axisCategory(labels(data), {many}), axisLabel:{...axisCategory(labels(data), {many}).axisLabel, rotate:0, hideOverlap:true, interval:Math.max(0,Math.ceil(data.dates.length/7)-1)}} : axisCategory(labels(data), { many }),
      yAxis: {
        ...axisCount(""),
        min: 0,
        max: opts.detailReference ? undefined : peakSpent * (premium ? 1.08 : 1.15),
        ...(opts.detailReference ? {splitNumber:4,minInterval:0.0001} : {}),
        splitLine: { show: true, lineStyle: { type: opts.detailReference ? "solid" : "dashed", color: COLORS.grid, opacity: premium ? 0.85 : 1 } },
        axisLabel: { show: Boolean(opts.detailReference) || !premium || !compact, color: COLORS.muted, fontFamily: FA_FONT, formatter: opts.detailReference ? (v) => Number(v).toLocaleString("fa-IR",{maximumFractionDigits:4}) : formatCountAxis },
      },
      series: [
        {
          name: "مصرف روزانه",
          type: "bar",
          data: data.spent || [],
          barMaxWidth: compact ? (luxeSpend ? 14 : premium ? 12 : 14) : 22,
          itemStyle: {
            borderRadius: luxeSpend ? [6, 6, 0, 0] : premium ? [5, 5, 0, 0] : [4, 4, 1, 1],
            color: opts.detailReference ? new echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:"#247df5"},{offset:1,color:"#a6c8ff"}]) : COLORS.spent,
          },
          emphasis: {
            itemStyle: {
              color: COLORS.impressions,
            },
          },
        },
      ],
      dataZoom:
        many && compact && !opts.detailReference
          ? [{ type: "inside", start: Math.max(0, 100 - (18 / data.dates.length) * 100), end: 100 }]
          : undefined,
    });
    requestAnimationFrame(() => chart.resize());
    global.addEventListener("resize", () => chart.resize());
    return chart;
  }

  function funnelSegmentGradient(top, bottom) {
    return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: top },
      { offset: 1, color: bottom },
    ]);
  }

  function funnelBandHalf(value, max, minRatio, maxHalf) {
    const ratio = Math.sqrt(Math.max(value, 0) / Math.max(max, 1));
    return maxHalf * Math.max(minRatio, Math.min(1, ratio));
  }

  function renderDomFunnel(el, funnel, options) {
    const opts = options || {};
    const existing = el && global.echarts ? echarts.getInstanceByDom(el) : null;
    if (existing) {
      existing.dispose();
    }
    el.classList.remove("funnel-viz-host--ready");
    const imp = Number(funnel.impressions) || 0;
    const clk = Number(funnel.clicks) || 0;
    const act = Number(funnel.actions) || 0;
    const textless =
      Boolean(opts.textless) ||
      (el && el.classList && el.classList.contains("campaign-analytics-funnel__host--textless"));
    if (!imp && !clk && !act) {
      el.innerHTML = textless
        ? ""
        : '<p class="muted chart-empty analytics-chart-empty">هنوز داده‌ای برای قیف تبدیل نیست.</p>';
      return null;
    }
    const cx = 140;
    const maxHalf = 124;
    let wTop = maxHalf;
    let wMid = funnelBandHalf(clk, imp, 0.4, maxHalf);
    let wBot = funnelBandHalf(act, imp, 0.28, maxHalf);
    wMid = Math.min(wMid, wTop * 0.9);
    wBot = Math.min(wBot, wMid * 0.86);
    const wTip = Math.max(wBot * 0.76, 18);

    const y0 = 0;
    const y1 = 58;
    const y2 = 114;
    const y3 = 168;

    const pImp = `M ${cx - wTop} ${y0} H ${cx + wTop} L ${cx + wMid} ${y1} H ${cx - wMid} Z`;
    const pClk = `M ${cx - wMid} ${y1} H ${cx + wMid} L ${cx + wBot} ${y2} H ${cx - wBot} Z`;
    const pAct = `M ${cx - wBot} ${y2} H ${cx + wBot} L ${cx + wTip} ${y3} H ${cx - wTip} Z`;

    const txt = (label, value, yLab, yVal) =>
      `<text class="funnel-svg__label" x="${cx}" y="${yLab}" text-anchor="middle">${label}</text>` +
      `<text class="funnel-svg__value" x="${cx}" y="${yVal}" text-anchor="middle">${formatCountFull(value)}</text>`;

    el.innerHTML =
      `<div class="funnel-viz" role="img" aria-label="قیف تبدیل: نمایش ${formatCountFull(imp)}، کلیک ${formatCountFull(clk)}، اقدام ${formatCountFull(act)}">` +
      `<svg class="funnel-svg" viewBox="0 0 280 172" xmlns="http://www.w3.org/2000/svg" focusable="false" aria-hidden="true">` +
      `<defs>` +
      `<linearGradient id="tmads-fg-imp" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#5ecdf9"/><stop offset="100%" stop-color="#2aabee"/></linearGradient>` +
      `<linearGradient id="tmads-fg-clk" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#4298cf"/><stop offset="100%" stop-color="#177dc7"/></linearGradient>` +
      `<linearGradient id="tmads-fg-act" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#22a882"/><stop offset="100%" stop-color="#16866a"/></linearGradient>` +
      `<filter id="tmads-fg-shadow" x="-12%" y="-8%" width="124%" height="120%"><feDropShadow dx="0" dy="4" stdDeviation="5" flood-color="#243449" flood-opacity="0.12"/></filter>` +
      `</defs>` +
      `<g filter="url(#tmads-fg-shadow)">` +
      `<path d="${pImp}" fill="${COLORS.impressions}"/>` +
      `<path d="${pClk}" fill="${COLORS.clicks}"/>` +
      `<path d="${pAct}" fill="${COLORS.actions}"/>` +
      `</g>` +
      (textless
        ? ""
        : `<g class="funnel-svg__texts">` +
          txt("نمایش", imp, 26, 46) +
          txt("کلیک", clk, 82, 102) +
          txt("اقدام", act, 138, 158) +
          `</g>`) +
      `</svg></div>`;
    el.classList.add("funnel-viz-host--ready");
    return { el };
  }

  function conversionFunnelChart(el, funnel, options) {
    const opts = options || {};
    const imp = Number(funnel.impressions) || 0;
    const clk = Number(funnel.clicks) || 0;
    const act = Number(funnel.actions) || 0;
    const textless =
      Boolean(opts.textless) ||
      (el && el.classList && el.classList.contains("campaign-analytics-funnel__host--textless"));
    if (!imp && !clk && !act) {
      el.innerHTML = textless
        ? ""
        : '<p class="muted chart-empty analytics-chart-empty">هنوز داده‌ای برای قیف تبدیل نیست.</p>';
      return null;
    }
    if (opts.premium !== false) {
      return renderDomFunnel(el, funnel, opts);
    }

    const chart = init(el);
    if (!chart) return null;
    const maxVal = Math.max(imp, clk, act, 1);
    const shareOfImpressions = (v) => (imp > 0 ? formatPct((v / imp) * 100) : "—");
    const steps = [
      { name: "نمایش", value: imp, itemStyle: { color: COLORS.impressions } },
      { name: "کلیک", value: clk, itemStyle: { color: COLORS.clicks } },
      { name: "اقدام", value: act, itemStyle: { color: COLORS.actions } },
    ];
    chart.setOption({
      animation: !(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches),
      animationDuration: 600,
      animationEasing: "cubicOut",
      tooltip: {
        trigger: "item",
        textStyle: { fontFamily: FA_FONT, color: COLORS.heading, fontSize: 12 },
        backgroundColor: "rgba(255,255,255,0.94)",
        borderColor: COLORS.grid,
        borderWidth: 1,
        extraCssText: TOOLTIP_PREMIUM_CSS,
        formatter(p) {
          return `${p.name}<br/><strong>${formatCountFull(p.value)}</strong><br/><span style="color:${COLORS.muted}">${shareOfImpressions(p.value)} از نمایش</span>`;
        },
      },
      series: [
        {
          type: "funnel",
          left: "6%",
          right: "6%",
          top: 6,
          bottom: 4,
          width: "88%",
          min: 0,
          max: maxVal,
          minSize: "22%",
          maxSize: "100%",
          sort: "descending",
          funnelAlign: "center",
          gap: 3,
          itemStyle: { borderColor: "#fff", borderWidth: 2 },
          label: {
            show: true,
            position: "inside",
            color: "#fff",
            fontFamily: FA_FONT,
            formatter(p) {
              return `{t|${p.name}}\n{v|${formatCountFull(p.value)}}`;
            },
            rich: {
              t: { fontSize: 11, lineHeight: 18 },
              v: { fontSize: 13, fontWeight: 700, lineHeight: 20 },
            },
          },
          data: steps,
        },
      ],
    });
    requestAnimationFrame(() => chart.resize());
    return chart;
  }

  function funnelChart(el, funnel) {
    const chart = init(el);
    if (!chart) return null;
    const imp = funnel.impressions || 0;
    const clk = funnel.clicks || 0;
    const act = funnel.actions || 0;
    if (!imp && !clk && !act) {
      el.innerHTML = '<p class="muted chart-empty">هنوز داده‌ای برای قیف تبدیل نیست.</p>';
      return null;
    }
    const steps = [
      { value: imp, name: "نمایش" },
      { value: clk, name: "کلیک" },
      { value: act, name: "اقدام" },
    ];
    const maxVal = Math.max(imp, clk, act, 1);
    chart.setOption({
      color: [COLORS.impressions, COLORS.clicks, COLORS.actions],
      animationDuration: 600,
      tooltip: {
        trigger: "item",
        textStyle: { fontFamily: FA_FONT, color: COLORS.heading, fontSize: 12 },
        backgroundColor: "rgba(255,255,255,0.94)",
        borderColor: COLORS.grid,
        borderWidth: 1,
        extraCssText: TOOLTIP_PREMIUM_CSS,
        formatter(p) {
          return `${escapeTooltipText(p.name)}<br/><strong>${formatCountFull(p.value)}</strong>`;
        },
      },
      series: [
        {
          type: "funnel",
          left: "10%",
          right: "10%",
          top: 12,
          bottom: 8,
          min: 0,
          max: maxVal,
          sort: "descending",
          gap: 8,
          itemStyle: {
            borderColor: "#fff",
            borderWidth: 2,
          },
          label: {
            show: true,
            position: "inside",
            color: "#fff",
            fontFamily: FA_FONT,
            fontSize: 12,
            formatter(p) {
              return `${p.name}\n${formatCountFull(p.value)}`;
            },
          },
          data: steps,
        },
      ],
    });
    global.addEventListener("resize", () => chart.resize());
    return chart;
  }

  function portfolioChart(el, data, options) {
    const extra = options || {};
    const dashboardHome = Boolean(extra.dashboardHome);
    return performanceChart(el, data, {
      compact: true,
      portfolio: true,
      dashboardHome,
      grid: dashboardHome
        ? { bottom: 22, top: 27, left: 8, right: 8 }
        : { bottom: 48, top: 32, left: 8, right: 8 },
    });
  }

  global.TMADSCharts = {
    performanceChart,
    spendChart,
    funnelChart,
    conversionFunnelChart,
    portfolioChart,
    slicePeriodData,
    sliceHasSignal,
    suggestChartRangeDays,
  };

  /** صف/init بعد از آماده‌شدن echarts + TMADSCharts (بدون وابستگی به defer) */
  global.tmadsRunWhenReady = function tmadsRunWhenReady(fn, maxAttempts) {
    const limit = maxAttempts || 80;
    let attempts = 0;
    function tick() {
      attempts += 1;
      if (global.TMADSCharts && global.echarts) {
        try {
          fn();
        } catch (err) {
          console.error("TMADSCharts init failed", err);
        }
        return;
      }
      if (attempts < limit) {
        setTimeout(tick, 40);
      }
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", tick);
    } else {
      tick();
    }
  };
})(window);
