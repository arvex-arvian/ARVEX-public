"use strict";
// ARVEX HQ shared code: the data rules (no page needed, tests/hq_harness.js runs them in node), the data state and
// the v13 string building blocks. Loaded before hq.js; every name stays global, so hq.js and the tab files use them
// unchanged. New shared helpers go here, never into hq.js (docs/engineering-handbook.md).

// ---- data rules (no page needed: tests/hq_harness.js runs these in node) ---------------------------------------
const TOKENS={pollMs:2*60e3,extraPollMs:5*60e3,amberMin:75,redMin:180,earnAmberMin:180,dataUrl:"../office/data.json",historyUrl:"../office/history.json",listMax:12,whoMax:8,prMax:6,usageLine:[13,26,39,52,65,81,99],usageAmber:3,usageRed:6,dayJob:2,dayJobDays:5,officeLine:"11% a weekday, 16% Sat, 15% Sun",jobsUrl:"api/jobs",jobsPollMs:4000,jobsLogPollMs:2000,jobsTimeoutMs:8000,dataTimeoutMs:20000,liveFirst:5,liveStep:40};
const TABS=["todo","map","live","jobs","charts","usage","earn","videos","team","tickets","watch","tree","sum","cards","gallery","drums"];
const TAB_ALIAS={inbox:"todo",summary:"sum",work:"tickets"}; // arvex/skills/hq.py opens #map, #live and #work
const TAB_HASH={todo:"inbox",sum:"summary"};                  // what the address bar shows for a tab
function tabFromHash(h){const k=String(h||"").replace(/^#/,"").toLowerCase(),t=TAB_ALIAS[k]||k;return TABS.includes(t)?t:null}

const ESC={"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"};
const esc=v=>String(v===null||v===undefined?"":v).replace(/[&<>"']/g,c=>ESC[c]);
const num=n=>Number.isFinite(Number(n))?Number(n):0;
// The weekly plan percent comes only from a measured reading (spend.plan_used). The dollars in spend are the
// office's own estimate, so they never become a percent of the plan (#1411).
const planUsed=sp=>{const p=sp&&sp.plan_used;return p&&typeof p.percent==="number"&&Number.isFinite(p.percent)?Math.round(p.percent):null};
const planText=sp=>{const p=planUsed(sp);return p===null?"not checked":p+"%"};
const slug=s=>String(s||"").toLowerCase().replace(/\s+/g,"-");
const ageMin=iso=>{const t=Date.parse(iso);return Number.isFinite(t)?Math.max(0,Math.round((Date.now()-t)/60000)):null};
const agoText=m=>m===null?"unknown":m<1?"just now":m<60?m+" min ago":Math.floor(m/60)+" h "+(m%60)+" min ago";
const ageLevel=m=>m===null||m>=TOKENS.redMin?"red":m>=TOKENS.amberMin?"amber":"";

let DATA=null,HIST=null,failed=false,loadedAt=0,LIT={roles:new Set(),extra:{},extraNames:{}};
let THEME="dark"; // HQ's look, set by LIVE's theme button (#1233); dark is the default

// The two claude.ai pages /office/ linked from its usage section (#1125); only these exact addresses, never the whole host.
const USAGE_LINKS={plan:"https://claude.ai/settings/usage",report:"https://claude.ai/artifact/6RNfg32x9PXWhfhaLyoeWJ"};
// A link only goes to GitHub, the host the data names (https) or a USAGE_LINKS page; anything else shows as plain text.
function safeLink(u){
 try{const url=new URL(u),s=DATA&&(DATA.settings||{}).web||DATA&&DATA.web,web=s?new URL(s).host:"";
  return url.protocol==="https:"&&(url.host==="github.com"||(web&&url.host===web)||Object.values(USAGE_LINKS).includes(url.href))?url.href:null}catch(e){return null}}
const lnk=(u,html)=>{const h=safeLink(u);return h?'<a href="'+esc(h)+'" target="_blank" rel="noopener">'+html+'</a>':html};

// the 37 staff roles from the ARVEX repo (.claude/agents), grouped into 5 departments (v13)
const RG=[["ENGINEERING","code · voice · AI · bugs","#5eead4",["backend-developer","frontend-developer","ios-developer","ai-engineer","ml-engineer","voice-engineer","automation-engineer","integrations-engineer","bug-fix-engineer"]],
 ["QUALITY","tests · review · approval","#9be28b",["qa-tester","mobile-qa-tester","code-reviewer","approver","security-reviewer","accessibility-specialist","performance-engineer"]],
 ["OPERATIONS","release · reliability · delivery","#7cc4ff",["devops-engineer","reliability-engineer","release-manager","delivery-lead","chief-operating-officer","engineering-manager"]],
 ["PRODUCT & DESIGN","plans · design · docs","#b79cff",["product-manager","solution-architect","tech-lead","ui-designer","prototyper","conversation-designer","technical-writer"]],
 ["GROWTH","marketing · sales · money","#f4d35e",["head-of-growth","marketing-manager","content-creator","copywriter","seo-listing-specialist","sales-proposal-writer","finance-pricing-analyst","customer-success"]]];
// office workers that aren't one named role light their department as a whole
const ALIASES={"Developer":"ENGINEERING","Developer (fix round)":"ENGINEERING","Builder":"ENGINEERING","Conflict fixer":"ENGINEERING",
 "Reviewer":"QUALITY","Re-checker":"QUALITY","Designer":"PRODUCT & DESIGN","Lessons writer":"PRODUCT & DESIGN","PM":"PRODUCT & DESIGN",
 "COO":"OPERATIONS","Manager":"OPERATIONS","Merge helper":"OPERATIONS","Triage":"OPERATIONS","Ideas scout":"GROWTH"};
const ROLE_GROUP={};RG.forEach(r=>r[3].forEach(x=>{ROLE_GROUP[x]=r[0]}));
const ALIAS_GROUP={};Object.entries(ALIASES).forEach(([k,v])=>{ALIAS_GROUP[slug(k)]=v});
// the department a worker name belongs to ("QA tester" and "Developer (fix round)" alike), or null when unknown
const roleDept=n=>ROLE_GROUP[slug(n)]||ALIAS_GROUP[slug(n)]||null;

// ONE rule for "working" and "waiting", used by LIVE, MAP, TEAM and CARDS (#1192): a working_now row is working when
// its run is in progress, waiting when it is queued, requested, pending or any other not-finished status, and left
// out once finished. Rows by a name no department knows still count in the totals (under "other").
const RUN_ST=new Set(["in_progress","running"]);
const DONE_ST=new Set(["completed","success","failure","failed","cancelled","canceled","skipped","done","neutral","timed_out","stale"]);
const runState=w=>{const s=String(w&&w.status||"").toLowerCase();return RUN_ST.has(s)?"w":DONE_ST.has(s)?null:"q"};
function officeCounts(D){
 const c={working:0,waiting:0,byRole:{},byDept:{},other:{w:0,q:0}};RG.forEach(r=>{c.byDept[r[0]]={w:0,q:0}});
 ((D&&D.working_now)||[]).forEach(w=>{const k=runState(w);if(!k)return;if(k==="w")c.working++;else c.waiting++;
  const s=slug(w.role),grp=roleDept(w.role);
  if(ROLE_GROUP[s]){const r=c.byRole[s]=c.byRole[s]||{w:0,q:0};r[k]++}
  (grp?c.byDept[grp]:c.other)[k]++});
 return c}
// The office's working and waiting totals on every tab (#1438): job_counts, counted from Gitea's database the way the
// JOBS tab counts, when the data has it. Without it, officeCounts' rows from a capped list of runs, as an estimate.
// The per-group and per-role numbers still come from officeCounts.
function officeTotals(D){const j=D&&D.job_counts,ok=n=>Number.isInteger(n)&&n>=0;
 if(j&&ok(j.running)&&ok(j.waiting))return{working:j.running,waiting:j.waiting,estimate:false};
 const c=officeCounts(D);return{working:c.working,waiting:c.waiting,estimate:true}}
const estTag=t=>t&&t.estimate?qtg("ESTIMATE"):"";

function officeState(){
 if(!DATA)return failed?"offline":"loading";
 if(DATA.settings&&DATA.settings.paused)return"paused";
 return officeTotals(DATA).working?"busy":"running"} // busy = at least one job in progress (#1192)
const FACE_TEXT={paused:"S T A N D I N G  B Y",running:"O N L I N E",busy:"A T  W O R K",offline:"S T A N D I N G  B Y",loading:"S T A N D I N G  B Y"};
// roles lit right now (slugs), and runs by a name that isn't one role, counted per department
function working(){
 const roles=new Set(),extra={},extraNames={};if(!DATA)return{roles,extra,extraNames};
 new Set([...(DATA.working_now||[]).filter(runState).map(w=>w.role),...(DATA.tickets||[]).flatMap(t=>t.working||[])]).forEach(n=>{
  const s=slug(n),k=roleDept(n);if(ROLE_GROUP[s])roles.add(s);else if(k){extra[k]=(extra[k]||0)+1;(extraNames[k]=extraNames[k]||[]).push(n)}});
 return{roles,extra,extraNames}}
// what one role is on: its office runs, then tickets that name it
function roleWork(role){
 if(!DATA)return[];const byNum={},out=[];(DATA.tickets||[]).forEach(t=>{byNum[t.number]=t});
 (DATA.working_now||[]).forEach(w=>{if(slug(w.role)!==role)return;const t=byNum[w.ref];
  out.push({n:w.ref,title:t?t.title:w.title,url:t?t.url:w.url,what:(w.workflow||"run")+" · "+String(w.status||"").replace(/_/g," ")})});
 (DATA.tickets||[]).forEach(t=>{if((t.working||[]).some(n=>slug(n)===role)&&!out.some(o=>o.n===t.number))out.push({n:t.number,title:t.title,url:t.url,what:t.stage})});
 return out}
// history.json -> the last n local days: merged PRs, closed tickets, open tickets (last reading that day), robot jobs
function daySeries(H,n,now){
 const base=new Date(now);base.setHours(0,0,0,0);const days=[];
 for(let i=n-1;i>=0;i--){const d=new Date(base);d.setDate(base.getDate()-i);days.push(d)}
 const key=d=>d.getFullYear()+"-"+d.getMonth()+"-"+d.getDate(),idx={};days.forEach((d,i)=>{idx[key(d)]=i});
 const at=iso=>{const t=Date.parse(iso);return Number.isFinite(t)?idx[key(new Date(t))]:undefined};
 const z=()=>days.map(()=>0),mg=z(),cl=z(),jb=z(),op=days.map(()=>null),ev=(H&&H.events)||{};
 Object.values(ev.pr_merged||{}).forEach(t=>{const i=at(t);if(i!==undefined)mg[i]++});
 Object.values(ev.ticket_done||{}).forEach(t=>{const i=at(t);if(i!==undefined)cl[i]++});
 Object.entries(ev.jobs||{}).forEach(([t,v])=>{const i=at(t);if(i!==undefined)Object.values(v||{}).forEach(x=>{jb[i]+=num(Array.isArray(x)?x[0]:x)})});
 ((H&&H.snapshots)||[]).slice().sort((a,b)=>Date.parse(a.t)-Date.parse(b.t)).forEach(s=>{const i=at(s.t);if(i!==undefined)op[i]=num(s.open_tickets)});
 let last=0;for(let i=0;i<op.length;i++){if(op[i]===null)op[i]=last;else last=op[i]}
 return{labels:days.map(d=>String(d.getDate())),mg,cl,op,jb}}

// ---- v13 building blocks (strings only) -------------------------------------------------------------------------
const LAD={led:"A person does it; Claude gives drafts and checks.",assisted:"Claude does the work and fills the forms; Dilshan reviews and presses Submit.",auto:"Runs by itself from a runsheet, with a VERIFY step at the end."};
const BRAIN=["Standing rules (earning first, tickets always, fill all, he only submits)","Project memory: status, ids, lists","Current laptop and Melbourne time (AEDT)","Brand: ARVEX, British male voice, holographic particle face","Earnings forecasts: worst / likely / best, marked ESTIMATE","Runsheets and VERIFY steps"];
const DEPTS=RG.map(r=>({n:r[0],sub:r[1],c:r[2],jobs:r[3].map(x=>({role:x,name:x.replace(/-/g," ")}))}));
let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
DEPTS.forEach((d,i)=>{d.jobs=d.jobs.map((j,k)=>({name:j.name,role:j.role,dept:d,level:["led","assisted","auto"][(i+k)%3],status:"Not started"}))});

const EX='<span class="ex">EXAMPLE DATA</span>',ME='<span class="ex" style="background:#7cc4ff">MEASURED</span>';const $=id=>document.getElementById(id);
const pill=(k,t)=>'<span class="pill p-'+k+'">'+t+'</span>';
const PK={active:"active",wait:"wait",idle:"idle",block:"block"},PT={active:"ACTIVE",wait:"WAITING ON YOU",idle:"IDLE",block:"BLOCKED"};
const STAFF=[["Engineering","ARVEX particle face: speaking state","active"],["Quality","Reviewing the wake word fix","active"],["Operations","Gitea ticket sync","block"],["Product & Design","Office app tab list","wait"],["Growth","Earning options: Fiverr vs Gumroad","idle"]];
function lineChart(title,meta,series,labels){const w=360,h=190,L=34,R=10,T=12,B=26;let mx=Math.max(0,...[].concat(...series.map(s=>s.v)));if(!(mx>0))mx=1;const st=Math.pow(10,Math.floor(Math.log10(mx)));mx=[1,2,4,8,10].map(k=>k*st).find(v=>v>=mx);
 const X=i=>L+(w-L-R)*i/(labels.length-1),Y=v=>T+(h-T-B)*(1-v/mx);let o='<svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="'+title+'">';
 for(let i=0;i<=4;i++){const v=mx*i/4,y=Y(v);o+='<line x1="'+L+'" x2="'+(w-R)+'" y1="'+y+'" y2="'+y+'" stroke="#ffffff" stroke-opacity=".1"/><text x="'+(L-5)+'" y="'+(y+3)+'" text-anchor="end" font-size="9" fill="#8d8bb8">'+(mx<4?+v.toFixed(2):Math.round(v))+'</text>'}
 labels.forEach((l,i)=>{if(i%Math.ceil(labels.length/6)==0||i==labels.length-1)o+='<text x="'+X(i)+'" y="'+(h-8)+'" text-anchor="middle" font-size="9" fill="#8d8bb8">'+l+'</text>'});
 series.forEach(s=>{const pts=s.v.map((v,i)=>X(i)+","+Y(v)).join(" ");if(s.area)o+='<polygon points="'+X(0)+","+Y(0)+" "+pts+" "+X(s.v.length-1)+","+Y(0)+'" fill="'+s.c+'" fill-opacity=".14"/>';
  o+='<polyline points="'+pts+'" fill="none" stroke="'+s.c+'" stroke-width="2" '+(s.dash?'stroke-dasharray="5 4"':'')+' stroke-linejoin="round"/><circle cx="'+X(s.v.length-1)+'" cy="'+Y(s.v[s.v.length-1])+'" r="3.5" fill="'+s.c+'"/>'});
 o+='</svg><div style="display:flex;gap:14px;flex-wrap:wrap;font-size:11px;margin-top:6px">'+series.map(s=>'<span><i style="display:inline-block;width:10px;height:3px;background:'+s.c+';margin-right:5px;vertical-align:middle"></i>'+s.n+'</span>').join("")+'</div>';
 return '<div class="card chart"><h5>'+title+'</h5><div class="m">'+meta+'</div>'+o+'</div>'}
const d14=["1","2","3","4","5","6","7","8","9","10","11","12","13","14"];
const wvbars=(title,meta,vals,labs,col)=>{const m=Math.max(0,...vals)||1;return '<div class="card"><h5>'+title+'</h5><div class="m">'+meta+'</div><div style="display:flex;align-items:flex-end;gap:3px;height:110px">'+vals.map(v=>'<i style="flex:1;min-width:0;height:'+Math.max(2,100*v/m)+'%;background:'+col+';border-radius:3px 3px 0 0" title="'+v+'"></i>').join("")+'</div><div style="display:flex;gap:3px;font-size:9px;color:var(--dim);margin-top:4px">'+labs.map(l=>'<span style="flex:1;min-width:0;text-align:center;overflow:hidden">'+l+'</span>').join("")+'</div></div>'};
const whbars=(title,meta,rows,col)=>{const m=Math.max(0,...rows.map(r=>r[1]))||1;return '<div class="card"><h5>'+title+'</h5><div class="m">'+meta+'</div>'+rows.map(r=>'<div style="display:flex;align-items:center;gap:8px;font-size:12px;margin-top:6px"><span style="width:96px;color:var(--dim)">'+r[0]+'</span><i style="display:block;height:10px;border-radius:3px;background:'+col+';width:'+(150*r[1]/m)+'px"></i><span>'+r[1]+(r[2]||"")+'</span></div>').join("")+'</div>'};
const HRS=["8","9","10","11","12","13","14","15","16","17","18","19"],WN20=Array.from({length:20},(_,i)=>i+1);
const qtg=k=>'<span class="ex" style="background:'+(k=="MEASURED"?"#7cc4ff":k=="ESTIMATE"?"#ffd27a":"#f9a88a")+';margin-left:6px">'+k+'</span>';
const XT=qtg("EXAMPLE DATA");
const qsec=(t,sub,tags)=>'<h3 style="margin-top:28px">'+t+(tags||"")+'</h3>'+(sub?'<div style="font-size:12px;color:var(--dim);margin:-2px 0 10px">'+sub+'</div>':'');
const qseg=(parts,h)=>{const t=parts.reduce((a,p)=>a+p[1],0)||1;return '<div style="display:flex;height:'+(h||26)+'px;border-radius:6px;overflow:hidden;margin:8px 0">'+parts.map(p=>'<div title="'+p[0]+' '+p[1]+'" style="width:'+(100*p[1]/t)+'%;background:'+p[2]+';min-width:'+(p[1]?2:0)+'px"></div>').join("")+'</div><div style="display:flex;flex-wrap:wrap;gap:6px 14px;font-size:11px;color:var(--dim)">'+parts.map(p=>'<span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;background:'+p[2]+';margin-right:5px"></i>'+p[0]+' '+p[1]+'</span>').join("")+'</div>'};
const qrange=rows=>{const mx=Math.max(...rows.map(r=>r[3]));return rows.map(r=>'<div style="display:flex;align-items:center;gap:8px;font-size:12px;margin-top:10px"><span style="width:96px;flex:none">'+r[0]+'</span><div style="position:relative;flex:1;height:22px;background:rgba(255,255,255,.05);border-radius:4px"><i style="position:absolute;left:0;top:7px;height:8px;border-radius:4px;background:rgba(94,234,212,.3);width:'+(100*r[3]/mx)+'%"></i><b style="position:absolute;top:3px;width:16px;height:16px;border-radius:50%;background:#5eead4;margin-left:-8px;left:'+(100*r[2]/mx)+'%"></b></div><span style="width:86px;text-align:right;color:var(--dim)">$'+r[2]+' (max $'+r[3]+')</span></div>').join("")};
const qtable=(head,rows)=>'<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;font-size:12px"><tr>'+head.map(h=>'<th style="text-align:left;padding:7px 6px;color:var(--dim);font:800 9px/1 inherit;letter-spacing:.1em;border-bottom:1px solid rgba(255,255,255,.12)">'+h+'</th>').join("")+'</tr>'+rows.map(r=>'<tr>'+r.map(c=>'<td style="padding:8px 6px;border-bottom:1px solid rgba(255,255,255,.08);vertical-align:top">'+c+'</td>').join("")+'</tr>').join("")+'</table></div>';
const qrnd=(n,a,b,s)=>Array.from({length:n},(_,i)=>Math.round(a+(b-a)*(.5+.5*Math.sin(i*1.7+s))*(.6+.4*((i*37+s*11)%10)/10)));
const D30=Array.from({length:30},(_,i)=>String(i+1));
const short=s=>String(s||"").split(",")[0];  // "Mon 2 Nov, 2:05pm" -> "Mon 2 Nov"
// A ticket's ETA (#1233): the date data.json worked out, else its ETA line as written ("earliest Wed 25 Nov 6pm, likely
// Thu 26 Nov 6pm" names no YYYY-MM-DD date, so eta stays empty), else "" when the ticket has no ETA line at all.
const etaOf=t=>{const e=t&&t.eta?short(t.eta):String(t&&t.eta_text||"").trim();return e.length>60?e.slice(0,59)+"…":e};
