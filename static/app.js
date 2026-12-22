"use strict";
const $=id=>document.getElementById(id);
const state={status:null,history:[],events:[],metric:"temp",busy:false,loading:false};
const labels={temp:"CPU 溫度",cpu:"CPU 使用率",ram:"記憶體使用率",disk:"磁碟使用率",ping:"平均 Ping"};
const thresholds={temp:65,cpu:80,ram:80,disk:80,ping:150};
const units={temp:"°C",cpu:"%",ram:"%",disk:"%",ping:"ms"};
const levelNames={normal:"正常",warning:"警告",critical:"嚴重告警",unknown:"資料不足／待確認"};
function element(tag,text,className){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(className)n.className=className;return n}
function badge(node,text,kind){node.textContent=text;node.className="tag "+kind}
function fmt(value,digits=1){return value===null||value===undefined||!Number.isFinite(value)?"—":Number(value).toFixed(digits)}
function dateTime(value){if(!value)return "—";const d=new Date(value);return Number.isNaN(d.valueOf())?"—":d.toLocaleString("zh-TW",{timeZone:"Asia/Taipei",hour12:false,month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit"})}
function duration(n){n=Math.max(0,Math.floor(n));const d=Math.floor(n/86400),h=Math.floor(n%86400/3600),m=Math.floor(n%3600/60),s=n%60;return (d?d+" 天 ":"")+(h?h+" 時 ":"")+(m?m+" 分 ":"")+s+" 秒"}
async function api(path,method="GET",data){
  const headers={"X-NOC-Request":"1"};
  if(data!==undefined)headers["Content-Type"]="application/json";
  const res=await fetch(path,{method,headers,credentials:"same-origin",body:data===undefined?undefined:JSON.stringify(data),cache:"no-store"});
  let val;try{val=await res.json()}catch{throw new Error("伺服器回應異常："+res.status)}
  if(!res.ok)throw new Error(val.error||"操作失敗："+res.status);
  return val
}
function notice(text){$("notice").textContent=text||"";$("notice").classList.toggle("hidden",!text)}
function metric(key,val,rules){
  const value=$("".concat(key,"Val"));
  value.replaceChildren(document.createTextNode(fmt(val)));
  if(val!==null&&val!==undefined)value.append(element("small",units[key]));
  const limits=rules?.[key],severity=val==null?"neutral":val>=limits[2]?"critical":val>=limits[1]?"warning":"normal";
  badge($(key+"State"),val==null?"無資料":levelNames[severity],severity);
  const meter=$(key+"Bar");
  meter.style.width=val==null?"0%":Math.min(100,Math.max(0,val))+"%";
  meter.style.background=severity==="critical"?"var(--red)":severity==="warning"?"var(--amber)":"var(--accent)";
}
function renderStatus(s){
  state.status=s;
  badge($("apiStatus"),s.error?"資料收集異常":s.at?"連線正常":"等待資料",s.error?"warning":s.at?"normal":"neutral");
  $("sideDot").style.background=s.error?"var(--amber)":s.at?"var(--green)":"#8696a7";
  $("sideState").textContent=s.error?"資料收集異常":s.at?"監控中":"等待資料";
  $("updated").textContent=s.at?"資料時間 "+dateTime(s.at):"等待首筆資料";
  notice(s.error?"監控異常："+s.error:"");
  for(const k of ["temp","cpu","ram","disk"])metric(k,s.metrics[k],s.rules);
  $("uptime").textContent=s.metrics.uptime==null?"運作時間 —":"運作時間 "+duration(s.metrics.uptime);
  const hw=s.hardware;
  badge($("hwMode"),hw.mode==="hardware"?"實體 GPIO":"模擬 GPIO",hw.mode==="hardware"?"normal":"neutral");
  $("hwReason").textContent=hw.reason;
  $("overallLight").className="overall-light "+hw.level;
  $("alarmLevel").textContent=levelNames[hw.level]||hw.level;
  $("activeCount").textContent=s.active.length;
  $("ledVisual").className="led "+(hw.level==="normal"?"on":hw.level==="warning"?"slow":hw.level==="critical"?"fast":"");
  $("soundIcon").classList.toggle("active",!hw.muted&&["warning","critical"].includes(hw.level));
  $("ledText").textContent="PIN "+hw.led_pin+" · "+levelNames[hw.level];
  $("buzzerText").textContent="PIN "+hw.buzzer_pin+(hw.muted?" · 已靜音":hw.level==="normal"?" · 靜音":" · 告警模式");
  $("muteBtn").textContent=hw.muted?"解除靜音（剩餘 "+s.mute_remaining+" 秒）":"靜音 120 秒";
  $("demoBanner").classList.toggle("hidden",!s.demo);
  if(s.demo)$("demoDetail").textContent=s.demo.detail+" · 剩餘 "+s.demo.remaining+" 秒";
  badge($("aiState"),s.ai_configured?"Gemini 已設定":"尚未設定 API Key",s.ai_configured?"normal":"neutral");
  renderTargets(s.targets);
}
function renderTargets(targets){
  $("targetCount").textContent=targets.length+" / 8 台";
  const stats={online:0,slow:0,pending:0,offline:0,error:0};
  const tbody=$("targetRows");tbody.replaceChildren();
  if(!targets.length){const tr=element("tr"),td=element("td","尚無監控目標。請新增你有權監控的 IPv4 位址。","empty");td.colSpan=5;tr.append(td);tbody.append(tr)}
  const statusMap={online:["Online","normal"],slow:["高延遲","warning"],pending:["待確認","warning"],offline:["無回應","critical"],error:["測量失敗","neutral"]};
  for(const t of targets){
    stats[t.status]=(stats[t.status]||0)+1;
    const tr=element("tr"),name=element("td");
    name.append(element("strong",t.name),element("small",t.host));
    const status=element("td"),b=element("span");const mapping=statusMap[t.status]||["未知","neutral"];badge(b,...mapping);status.append(b);
    if(t.error)status.append(element("small",t.error));
    const latency=element("td",t.latency==null?"—":fmt(t.latency)+" ms"),fail=element("td",String(t.failures??0));
    const action=element("td"),btn=element("button","移除","button quiet");
    btn.addEventListener("click",async()=>{if(!confirm("移除 "+t.name+" 的監控？"))return;await mutate("/api/targets/"+t.id,"DELETE")});
    action.append(btn);tr.append(name,status,latency,fail,action);tbody.append(tr);
  }
  $("onlineCount").textContent=stats.online;$("pendingCount").textContent=stats.pending+stats.slow;$("offlineCount").textContent=stats.offline;$("errorCount").textContent=stats.error;
}
function renderEvents(){
  const type=$("eventFilter").value;
  const rows=state.events.filter(e=>type==="all"||(type==="active"?!e.ended:e.source===type));
  const tbody=$("eventRows");tbody.replaceChildren();
  if(!rows.length){const tr=element("tr"),td=element("td","尚無符合條件的告警事件","empty");td.colSpan=5;tr.append(td);tbody.append(tr);return}
  for(const e of rows){
    const tr=element("tr"),severity=element("td"),b=element("span");
    badge(b,e.severity==="critical"?"嚴重":"警告",e.severity);
    severity.append(b,element("small",e.source==="demo"?"展示事件":"實際監控"));
    const name=element("td");name.append(element("strong",e.name),element("small",e.detail));
    const end=element("td");end.append(element("span",e.ended?dateTime(e.ended):"作用中"));
    if(e.ending_reason)end.append(element("small",e.ending_reason));
    const seconds=((e.ended?new Date(e.ended).valueOf():Date.now())-new Date(e.started).valueOf())/1000;
    tr.append(severity,name,element("td",dateTime(e.started)),end,element("td",Number.isFinite(seconds)?duration(seconds):"—"));tbody.append(tr)
  }
}
function drawChart(){
  const canvas=$("trend"),rect=canvas.getBoundingClientRect(),ratio=window.devicePixelRatio||1;
  if(!rect.width||!rect.height)return;
  canvas.width=Math.round(rect.width*ratio);canvas.height=Math.round(rect.height*ratio);
  const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);
  const width=rect.width,height=rect.height,m={l:47,r:15,t:15,b:29},w=width-m.l-m.r,h=height-m.t-m.b;
  const key=state.metric,rows=state.history,valid=rows.map(r=>r[key]).filter(Number.isFinite);
  $("chartName").textContent=labels[key];$("chartSummary").textContent=valid.length?("最新 "+fmt(valid.at(-1))+" "+units[key]+" · "+valid.length+" 筆有效值"):"尚無有效樣本";
  ctx.font="11px system-ui, sans-serif";ctx.textBaseline="middle";
  const cap=key==="ping"?Math.max(200,Math.ceil(Math.max(...valid,0)/50)*50):Math.max(100,Math.ceil(Math.max(...valid,0)/25)*25);
  const y=v=>m.t+h-h*v/cap,x=i=>m.l+w*(rows.length<=1?.5:i/(rows.length-1));
  for(let i=0;i<=4;i++){let v=cap*i/4,yy=y(v);ctx.strokeStyle="#2a3e52";ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(m.l,yy);ctx.lineTo(width-m.r,yy);ctx.stroke();ctx.fillStyle="#9badbf";ctx.textAlign="right";ctx.fillText(String(Math.round(v)),m.l-8,yy)}
  ctx.strokeStyle="#e5b66d";ctx.lineWidth=1;ctx.setLineDash([5,5]);ctx.beginPath();ctx.moveTo(m.l,y(thresholds[key]));ctx.lineTo(width-m.r,y(thresholds[key]));ctx.stroke();ctx.setLineDash([]);
  if(!valid.length){ctx.textAlign="center";ctx.fillStyle="#9badbf";ctx.fillText("等待有效量測資料",m.l+w/2,m.t+h/2);return}
  ctx.strokeStyle="#41c8bf";ctx.lineWidth=2;ctx.beginPath();let previous=false;
  rows.forEach((r,i)=>{let v=r[key];if(!Number.isFinite(v)){previous=false;return}if(previous)ctx.lineTo(x(i),y(v));else ctx.moveTo(x(i),y(v));previous=true});ctx.stroke();
  ctx.fillStyle="#41c8bf";
  rows.forEach((r,i)=>{if(Number.isFinite(r[key])&&(rows.length<40||i===rows.length-1)){ctx.beginPath();ctx.arc(x(i),y(r[key]),2.6,0,Math.PI*2);ctx.fill()}});
  if(rows.length){const ix=[...new Set([0,Math.floor((rows.length-1)/2),rows.length-1])];ctx.fillStyle="#9badbf";ctx.textAlign="center";ix.forEach(i=>{const d=new Date(rows[i].at);ctx.fillText(d.toLocaleTimeString("zh-TW",{timeZone:"Asia/Taipei",hour12:false,hour:"2-digit",minute:"2-digit"}),x(i),height-10)})}
}
async function refresh(){
  if(state.loading)return;state.loading=true;
  try{const [status,history,events]=await Promise.all([api("/api/status"),api("/api/history?limit="+$("historyCount").value),api("/api/events")]);
    renderStatus(status);state.history=history.samples;state.events=events.events;drawChart();renderEvents()
  }catch(e){notice("連線中斷或更新失敗："+e.message+"。畫面可能為舊資料。");badge($("apiStatus"),"連線異常","critical");$("sideDot").style.background="var(--red)";$("sideState").textContent="連線異常"}
  finally{state.loading=false}
}
async function mutate(path,method="POST",data){
  try{await api(path,method,data);await refresh();return true}catch(e){notice(e.message);return false}
}
$("targetForm").addEventListener("submit",async e=>{e.preventDefault();if(await mutate("/api/targets","POST",{name:$("targetName").value,host:$("targetHost").value}))e.target.reset()});
$("demoOffline").addEventListener("click",()=>mutate("/api/demo","POST",{scenario:"offline"}));
$("demoTemp").addEventListener("click",()=>mutate("/api/demo","POST",{scenario:"temperature"}));
for(const id of ["clearDemo","clearDemoTop"])$(id).addEventListener("click",()=>mutate("/api/demo","POST",{scenario:"clear"}));
$("muteBtn").addEventListener("click",()=>mutate("/api/mute","POST",{enabled:!state.status?.hardware.muted}));
$("eventFilter").addEventListener("change",renderEvents);$("refresh").addEventListener("click",refresh);$("historyCount").addEventListener("change",refresh);
for(const b of document.querySelectorAll("#chartTabs button"))b.addEventListener("click",()=>{state.metric=b.dataset.metric;for(const other of document.querySelectorAll("#chartTabs button"))other.classList.toggle("active",other===b);drawChart()});
function chatMessage(who,content,tools=[]){const n=element("div",undefined,"message "+who);n.append(element("strong",who==="user"?"你":"維運助理"),element("p",content));if(tools.length)n.append(element("small","工具呼叫："+tools.join(" → ")));$("chatLog").append(n);$("chatLog").scrollTop=$("chatLog").scrollHeight;return n}
async function chat(question){
  if(state.busy||!question.trim())return;
  state.busy=true;$("send").disabled=true;$("send").textContent="分析中…";
  chatMessage("user",question);const wait=chatMessage("assistant","正在查詢…");
  try{const response=await api("/api/assistant","POST",{question});wait.remove();chatMessage("assistant",response.reply,response.tools||[])}
  catch(e){wait.remove();chatMessage("assistant","查詢失敗："+e.message)}
  finally{state.busy=false;$("send").disabled=false;$("send").textContent="送出 →";$("question").focus()}
}
$("chatForm").addEventListener("submit",e=>{e.preventDefault();const q=$("question").value;if(!state.busy){$("question").value="";chat(q)}});
for(const b of document.querySelectorAll("[data-question]"))b.addEventListener("click",()=>chat(b.dataset.question));
for(const a of document.querySelectorAll(".sidebar nav a"))a.addEventListener("click",()=>{for(const other of document.querySelectorAll(".sidebar nav a"))other.classList.toggle("selected",a===other)});
function clock(){$("clock").textContent=new Date().toLocaleTimeString("zh-TW",{timeZone:"Asia/Taipei",hour12:false});}
clock();setInterval(clock,1000);window.addEventListener("resize",drawChart);refresh();setInterval(refresh,5000);
