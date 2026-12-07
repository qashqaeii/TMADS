(function () {
  "use strict";
  const root = document.getElementById("portfolio-report");
  const source = document.getElementById("portfolio-report-data");
  if (!root || !source) return;
  const data = JSON.parse(source.textContent);
  const el = root.querySelector("#portfolio-chart");
  const num = new Intl.NumberFormat("fa-IR", {maximumFractionDigits: 4});
  const percent = new Intl.NumberFormat("fa-IR", {maximumFractionDigits: 2});
  const names = {impressions:"نمایش",clicks:"کلیک",ctr:"نرخ کلیک",spent:"مصرف"};
  const colors = {impressions:"--ga-chart-1",clicks:"--ga-chart-3",ctr:"--ga-chart-4",spent:"--ga-chart-2"};
  let days = 30, metric = "impressions", chart;
  const valid = v => typeof v === "number" && Number.isFinite(v);
  const format = (v,k) => valid(v) ? (k==="ctr"?percent:num).format(v)+(k==="ctr"?"٪":"") : "—";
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
    const combined=metric==="impressions";
    const line=(k,c,fill)=>({name:names[k],type:"line",data:series[k],connectNulls:false,smooth:.36,smoothMonotone:"x",showSymbol:false,symbol:"circle",symbolSize:6,itemStyle:{color:c,borderColor:"#fff",borderWidth:1.5},lineStyle:{color:c,width:k==="clicks"?1.7:2.3},areaStyle:fill?{color:new echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:"rgba(45,115,255,.28)"},{offset:1,color:"rgba(45,115,255,.015)"}])}:undefined});
    chart.setOption({
      animation:!matchMedia("(prefers-reduced-motion: reduce)").matches,
      textStyle:{fontFamily:"Vazirmatn, Tahoma, sans-serif",color:"#596780",fontSize:11},
      grid:{left:8,right:12,top:combined?30:12,bottom:days>30?43:18,containLabel:true},
      legend:combined?{data:[{name:names.impressions,icon:"circle"},{name:names.clicks,icon:"circle"}],left:42,top:0,itemWidth:9,itemHeight:9,itemGap:14,textStyle:{fontSize:11}}:{show:false},
      tooltip:{trigger:"axis",confine:true,renderMode:"richText",backgroundColor:"#fff",borderColor:"#dfe6f2",borderWidth:1,padding:9,axisPointer:{type:"line",lineStyle:{color:"#a1b7d9",type:"dashed"}},formatter:p=>p.length?labels[p[0].dataIndex]+"\n"+(combined?["impressions","clicks"].map(k=>names[k]+": "+format(series[k][p[0].dataIndex],k)).join("\n"):names[metric]+": "+format(values[p[0].dataIndex],metric)):""},
      xAxis:{type:"category",boundaryGap:false,data:labels,axisLabel:{hideOverlap:true,interval:"auto",fontSize:10},axisTick:{show:false},axisLine:{lineStyle:{color:"#e5ebf5"}}},
      yAxis:{type:"value",min:0,splitNumber:4,minInterval:metric==="impressions"||metric==="clicks"?1:0,axisLabel:{formatter:v=>format(v,metric),fontSize:10},splitLine:{lineStyle:{color:"#e8eef6",type:"solid"}}},
      dataZoom:days>30?[{type:"slider",bottom:3,height:15,start:0,end:100,showDetail:false}]:[],
      series:combined?[line("impressions","#1264ef",true),line("clicks","#8948ef",false)]:[line(metric,color,metric==="clicks")],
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
