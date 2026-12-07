(function () {
  "use strict";
  const root = document.getElementById("portfolio-report");
  const source = document.getElementById("portfolio-report-data");
  if (!root || !source) return;
  const data = JSON.parse(source.textContent);
  const el = root.querySelector("#portfolio-chart");
  const num = new Intl.NumberFormat("fa-IR", {maximumFractionDigits: 4});
  const names = {impressions:"نمایش",clicks:"کلیک",ctr:"نرخ کلیک",spent:"مصرف"};
  const colors = {impressions:"--ga-chart-1",clicks:"--ga-chart-3",ctr:"--ga-chart-4",spent:"--ga-chart-2"};
  let days = 30, metric = "impressions", chart;
  const valid = v => typeof v === "number" && Number.isFinite(v);
  const format = (v,k) => valid(v) ? num.format(v)+(k==="ctr"?"٪":"") : "—";
  const sum = values => values.some(valid) ? values.filter(valid).reduce((a,b)=>a+b,0) : null;
  function render() {
    const dates = data.dates.slice(-days), labels = data.date_labels.slice(-days);
    const series = Object.fromEntries(Object.keys(names).map(k=>[k,data[k].slice(-days)]));
    const paired = series.impressions.map((v,i)=>valid(v)&&valid(series.clicks[i])?i:-1).filter(i=>i>=0);
    const denominator = paired.reduce((s,i)=>s+series.impressions[i],0);
    const totals = {impressions:sum(series.impressions),clicks:sum(series.clicks),spent:sum(series.spent),
      ctr:denominator>0?paired.reduce((s,i)=>s+series.clicks[i],0)*100/denominator:null};
    Object.keys(names).forEach(k=>root.querySelector('[data-total="'+k+'"]').textContent=format(totals[k],k));
    root.querySelectorAll("[data-days]").forEach(b=>b.setAttribute("aria-pressed",String(Number(b.dataset.days)===days)));
    root.querySelectorAll("[data-metric]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.metric===metric)));
    root.querySelector("[data-chart-title]").textContent="روند روزانه "+names[metric];
    const count=series[metric].filter(valid).length;
    root.querySelector("[data-coverage]").textContent=num.format(count)+" از "+num.format(days)+" روز دارای داده";
    const rows = dates.map((date,i)=>{
      const tr=document.createElement("tr");
      [labels[i],...Object.keys(names).map(k=>format(series[k][i],k))].forEach((value,j)=>{
        const cell=document.createElement(j===0?"th":"td");
        if(j===0){cell.scope="row";const time=document.createElement("time");time.dateTime=date;time.textContent=value;cell.append(time);}
        else cell.textContent=value;
        tr.append(cell);
      });
      return tr;
    });
    root.querySelector("[data-daily-rows]").replaceChildren(...rows);
    if (!window.echarts) {el.textContent="نمودار در دسترس نیست؛ جدول روزانه را بررسی کنید.";return;}
    if (!chart) chart=window.echarts.init(el);
    const color=getComputedStyle(document.documentElement).getPropertyValue(colors[metric]).trim()||"#2563eb";
    const values=series[metric];
    chart.setOption({
      animation:!matchMedia("(prefers-reduced-motion: reduce)").matches,
      textStyle:{fontFamily:"Vazirmatn, Tahoma, sans-serif",color:"#526174"},
      grid:{left:12,right:16,top:24,bottom:days>30?58:24,containLabel:true},
      tooltip:{trigger:"axis",confine:true,renderMode:"richText",formatter:p=>p.length?labels[p[0].dataIndex]+"\n"+names[metric]+": "+format(values[p[0].dataIndex],metric):""},
      xAxis:{type:"category",data:labels,axisLabel:{hideOverlap:true,interval:"auto"},axisTick:{show:false}},
      yAxis:{type:"value",min:0,minInterval:metric==="impressions"||metric==="clicks"?1:0,axisLabel:{formatter:v=>format(v,metric)},splitLine:{lineStyle:{color:"#e2e8f0",type:"dashed"}}},
      dataZoom:days>30?[{type:"slider",bottom:8,height:18,start:0,end:100,showDetail:false}]:[],
      series:[{name:names[metric],type:metric==="ctr"?"line":"bar",data:values,connectNulls:false,smooth:false,showSymbol:true,symbolSize:5,barMaxWidth:22,itemStyle:{color,borderRadius:metric==="ctr"?0:[4,4,0,0]},lineStyle:{color,width:2}}],
      graphic:count?[]:[{type:"text",left:"center",top:"middle",style:{text:"داده معتبر برای این معیار موجود نیست",fill:"#526174",font:"14px Vazirmatn"}}]
    },true);
  }
  root.addEventListener("click",event=>{
    const button=event.target.closest("button[data-days],button[data-metric]");
    if(!button)return;
    if(button.dataset.days)days=Number(button.dataset.days);
    if(button.dataset.metric)metric=button.dataset.metric;
    render();
  });
  (window.tmadsRunWhenReady||function(cb){cb();})(render);
  if(window.ResizeObserver)new ResizeObserver(()=>{if(chart)chart.resize();}).observe(el);
  else window.addEventListener("resize",()=>{if(chart)chart.resize();});
})();
