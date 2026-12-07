"use strict";
// HQ's LIVE tab: the ticket list and the page it draws (moved from hq.js, #1712). Its list state stays in hq.js.
const QT=[[1064,"Handover: ARVEX makes the Veo/Flow videos","In review","Ava","3 Nov","Feature",1.6,1],[1071,"Round 2 earning kit import","Blocked","","Mon","Feature",3,0],[1089,"Upwork proposal helper fix","Failed","Ben","Mon","Bug",2.2,0],[1097,"ARVEX auto-restart + port check","Waiting","","Mon","Feature",1,0],[1099,"Phone diagnostics","Waiting","","Mon","Feature",1,0],[1121,"Faster laptop control","Waiting","","Tue","Feature",.5,1],[1122,"Cross-post Shorts to Instagram + TikTok","Waiting","","Mon","Feature",1,1],[1125,"ARVEX HQ: one app for all dashboards","Waiting","","Mon","Feature",.2,1]];
// what search looks in (#1233): number, title, developer, owner, the roles on it and kind, in lower case
const findText=parts=>parts.filter(p=>p!==null&&p!==undefined).join(" ").toLowerCase();
const QROWS=QT.map(t=>({n:t[0],title:t[1],stage:t[2],who:t[3],due:t[4],kind:t[5],age:t[6],prio:!!t[7],late:false,url:"",find:findText(["#"+t[0],t[1],t[3],t[5]])}));
const QST={"In review":"wait","Failed":"block","Blocked":"block","Waiting":"idle","Working now":"active"};
const ticketRows=D=>(D.tickets||[]).map(t=>({n:num(t.number),title:t.title,stage:t.stage,who:t.dev||t.owner||(t.working||[])[0]||"",due:short(etaOf(t))||"not set",
 kind:t.kind||"Ticket",age:Math.round(num(t.age_days)*10)/10,prio:!!t.priority,late:!!t.overdue,url:t.url,
 find:findText(["#"+num(t.number),t.title,t.dev,t.owner,...(Array.isArray(t.working)?t.working:[]),t.kind])}));
// the chips over the list (#1233): All, one per stage that has tickets (data.json's stages first, then any other the
// tickets have), Priority and Late. Each count is what its list shows. A stage with no tickets has no chip, unless it is
// the one picked: then it stays, so the list's "No tickets match." still says which chip is on.
function chipList(rows,stages,f){const names=[...new Set([...Object.keys(stages||{}),...rows.map(t=>t.stage)])].filter(s=>s);
 return[["All",rows.length],...names.map(s=>[s,rows.filter(t=>t.stage===s).length]).filter(c=>c[1]||c[0]===f),
  ["Priority",rows.filter(t=>t.prio).length],["Late",rows.filter(t=>t.late).length]]}
const chipHas=(t,f)=>f==="All"||(f==="Priority"?t.prio:f==="Late"?t.late:t.stage===f);
// the first `shown` rows that match the chip and the search; more says some are still hidden
function qTicketsHTML(rows,f,q,shown){q=String(q||"").trim().toLowerCase();shown=Math.max(TOKENS.liveFirst,num(shown));
 let L=rows.filter(t=>chipHas(t,f)&&(!q||String(t.find||"").includes(q)));
 const all=L.length;L=L.slice(0,shown);
 return{html:L.map(t=>'<div class="row"><div class="n"><b>#'+esc(t.n)+'</b> '+lnk(t.url,esc(t.title))+(t.prio?' <span style="color:#ffd27a">★</span>':'')+'<small>'+esc(t.kind)+' · '+esc(t.who||"no developer yet")+' · due '+esc(t.due)+' · '+esc(t.age)+' days old</small></div>'+pill(QST[t.stage]||"idle",esc(String(t.stage||"").toUpperCase()))+'</div>').join("")||'<div class="row"><div class="n">No tickets match.</div></div>',
  more:all>shown}}
const liveChips=(chips,f)=>'<div style="display:flex;gap:8px;flex-wrap:wrap;margin:12px 0" id="q-chips">'+chips.map(c=>'<button class="chipb'+(c[0]===f?" on":"")+'" data-c="'+esc(c[0])+'">'+esc(String(c[0]).toUpperCase())+' '+num(c[1])+'</button>').join("")+'</div>'
 +'<input id="q-s" placeholder="Search tickets" style="width:100%;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.15);border-radius:8px;padding:10px;color:var(--ink);font:inherit;margin-bottom:6px"><div class="card" style="padding:4px 14px"><div id="q-tl"></div></div><button id="q-more" class="chipb" style="margin-top:8px">SHOW MORE</button>';
function liveExample(f){return EX+'<div class="wban" style="margin-top:6px;border-left-color:#ffd27a"><i style="background:#ffd27a"></i><b style="color:#ffd27a;font-size:22px">Paused</b><span>Office paused to save usage · resumes Mon 2 Nov, 10:15 am · refreshed hourly · updated 2:53 pm</span></div>'
 +'<div class="card" style="margin-top:12px"><h5>In plain words</h5><div style="font-size:13px;line-height:1.5">Nobody is working right now because the office is paused on purpose. 14 pull requests wait for review (the oldest 76 hours), 5 tickets are blocked and 1 failed. Weekly usage is at 82%. Earning work still runs in its own threads.</div></div>'
 +'<div class="kp" style="margin-top:12px"><div><b>0</b><span>WORKING NOW</span></div><div><b>0</b><span>ROBOTS RUNNING</span></div><div><b>168</b><span>OPEN TICKETS</span></div><div><b>13</b><span>IN REVIEW</span></div><div><b>1</b><span>FAILED</span></div><div><b>5</b><span>BLOCKED</span></div><div><b>14</b><span>PRS WAITING</span></div><div><b>0</b><span>MERGED TODAY</span></div></div>'
 +qsec("WHO IS WORKING RIGHT NOW","People on tickets and robot runs")+'<div class="card"><div class="row" style="border:0;padding:0"><div class="n">Nobody is on a ticket right now.<small>When the office runs, each developer shows with their ticket and how long they have been on it.</small></div>'+pill("idle","PAUSED")+'</div>'
 +[["Ava","#1064 Handover: ARVEX makes the Veo/Flow videos","18 min"],["Ben","#1089 Upwork proposal helper fix","7 min"]].map(w=>'<div class="row"><div class="n"><b>'+w[0]+'</b> · '+w[1]+'<small>working for '+w[2]+' · example of a busy day</small></div>'+pill("active","WORKING")+'</div>').join("")+'</div>'
 +qsec("WHAT'S SLOWING THE OFFICE DOWN","Roles that have nothing to do or are held up")+'<div class="card">'+[["Approver","review","14 PRs waiting for review, the oldest 76 h: builders wait on the review queue."],["Developer","failed","#1089: the last run failed, so it waits for a retry."],["Developer","blocked","#1071 is blocked: it needs an answer or another ticket first."],["Merge helper","paused","Stopped on purpose until Monday."],["Reviewers","idle","No PR to review while the office is paused."]].map(s=>'<div class="row"><div class="n"><b>'+s[0]+'</b><small>'+s[2]+'</small></div>'+pill(s[1]=="failed"||s[1]=="blocked"?"block":s[1]=="review"?"wait":"idle",s[1].toUpperCase())+'</div>').join("")+'</div>'
 +qsec("TICKETS: WHO IS ON IT AND WHEN IT IS DUE","168 open")+qseg([["In review",13,"#ffd27a"],["Failed",1,"#ff7a8a"],["Blocked",5,"#ff8a65"],["Waiting",149,"#7cc4ff"]])
 +liveChips([["All",168],["In review",13],["Failed",1],["Blocked",5],["Waiting",149],["Priority",4],["Late",0]],f)
 +qsec("REVIEW QUEUE (OPEN PRS)","14 waiting")+qseg([["Waiting for review",11,"#ffd27a"],["Changes requested",2,"#ff8a65"],["Ready to merge",1,"#9be28b"]])
 +'<div class="card" style="padding:4px 14px">'+[["#883","Owner lock: ARVEX starts only with Dilshan's signed licence","on hold","76 h"],["#1029","Release 0.0.12","waits for Monday","40 h"],["#1078","Earning: Fiverr gig update","waiting for review","30 h"],["#1081","Earning: Gumroad bundle","waiting for review","29 h"]].map(p=>'<div class="row"><div class="n"><b>'+p[0]+'</b> '+p[1]+'<small>open '+p[3]+'</small></div>'+pill("wait",p[2].toUpperCase())+'</div>').join("")+'</div>'
 +qsec("FINISHED WORK","Pull requests merged and tickets closed")+'<div class="grid2">'+wvbars("Merged per day","last 7 days (Sun 25 to Sat 31)",[0,0,0,61,35,5,0],["25","26","27","28","29","30","31"],"#9be28b")+wvbars("Tickets closed per day","last 7 days",[0,0,0,54,21,8,0],["25","26","27","28","29","30","31"],"#7cc4ff")+'</div><div class="card"><h5>Merged today</h5><div style="font-size:13px;color:var(--dim)">Nothing merged today (office paused). Each merge shows with its time, role and title.</div></div>'
 +qsec("OFFICE ACTIVITY, LAST 24 HOURS","Robot runs per hour (Melbourne)")+wvbars("Jobs per hour","robots that ran each hour",[3,2,0,0,0,0,0,1,4,6,5,3,2,0,0,0,0,0,0,0,0,0,0,0],["15","","","18","","","21","","","0","","","3","","","6","","","9","","","12","",""],"#b79cff")
 +qsec("PROBLEMS TO LOOK AT")+'<div class="card">'+[["Failed run","#1089 the last run failed","block","FAILED"],["Stuck","#1071 needs an answer","block","BLOCKED"],["Stuck","#1072 needs files","block","BLOCKED"],["Stuck","#1073 needs files","block","BLOCKED"],["Stuck","#1088 needs files","block","BLOCKED"]].map(p=>'<div class="row"><div class="n"><b>'+p[0]+'</b><small>'+p[1]+'</small></div>'+pill(p[2],p[3])+'</div>').join("")+'</div>'
 +'<div style="margin-top:14px;font-size:12px;color:var(--dim)">Repo: arvex/ARVEX on Gitea · board · milestones (links come from the real feed)</div>'}

const SC={"Working now":"#9be28b","In review":"#ffd27a","Failed":"#ff7a8a","Blocked":"#ff8a65","Waiting":"#7cc4ff"};
const PSC={"Waiting for review":"#ffd27a","Fixing review comments":"#ff8a65","Changes requested":"#ff8a65","Ready to merge":"#9be28b"};
// a per-day list as liveBars rows (#1125): "27" under the bar, "Tue 27: 31 PRs merged" on hover or tap
const dayBars=(days,what)=>(days||[]).map(d=>({v:num(d.count),lab:String(d.day||"").split(" ").pop(),tip:String(d.day||"")+": "+num(d.count)+" "+what}));
// LIVE catches up with the old /office/ page (#1446): its money format, warnings, tiles with a sub-line, lists that
// open in full, the stacked activity chart and the stuck list that includes late tickets.
const money=v=>{const n=num(v);return "US$"+(n>=100?Math.round(n).toLocaleString("en-US"):n.toFixed(2))};
// the spend tiles to the cent (#1125), like CHARTS' usage figures: the tile is where the exact estimate is read
const cents=v=>"US$"+num(v).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
// data.json's warnings (a cost scan cut short, ...): one banner each, so a low total never passes as complete
const warnHTML=D=>(Array.isArray(D&&D.warnings)?D.warnings:[]).filter(w=>w).map(w=>'<div class="wban warn"><i></i><span><b>Some numbers may be low:</b> '+esc(w)+'</span></div>').join("");
const stuckTickets=tk=>tk.filter(t=>t.stage==="Blocked"||t.stage==="Failed"||t.overdue);
const kpHTML=kp=>'<div class="kp" style="margin-top:12px">'+kp.map(k=>'<div><b>'+k[0]+'</b><span>'+k[1]+'</span>'+(k[2]?'<small>'+esc(k[2])+'</small>':'')+'</div>').join("")+'</div>';
// rows past `max` stay behind a SHOW MORE button (data-more names the list); open lists show every row
const moreRows=(rows,max,key,open,what)=>rows.slice(0,open?rows.length:max).join("")
 +(!open&&rows.length>max?'<div class="row"><div class="n"><small>and '+(rows.length-max)+' more '+what+'</small></div><button class="chipb" data-more="'+key+'">SHOW MORE</button></div>':"");
const JOB_KINDS=[["Building","#b79cff"],["Checking","#7cc4ff"],["Planning","#ffd27a"]];
// wvbars with each bar split into parts, like the old page's stacked activity chart; the hover text names each part
const wvstack=(title,meta,rows,kinds,labs)=>{const tot=r=>kinds.reduce((a,k)=>a+num(r[k[0]]),0),m=Math.max(0,...rows.map(tot))||1;
 return '<div class="card"><h5>'+title+'</h5><div class="m">'+meta+'</div><div style="display:flex;align-items:flex-end;gap:3px;height:110px">'
 +rows.map(r=>'<div style="flex:1;min-width:0;height:'+Math.max(2,100*tot(r)/m)+'%;display:flex;flex-direction:column-reverse;border-radius:3px 3px 0 0;overflow:hidden" data-tip="'+esc((r.hour!==undefined?r.hour+":00 · ":"")+kinds.map(k=>k[0]+' '+num(r[k[0]])).join(", ")+" · "+tot(r)+" jobs")+'">'
  +kinds.map(k=>num(r[k[0]])?'<i style="display:block;flex:'+num(r[k[0]])+';background:'+k[1]+'"></i>':"").join("")+'</div>').join("")
 +'</div><div style="display:flex;gap:3px;font-size:9px;color:var(--dim);margin-top:4px">'+labs.map(l=>'<span style="flex:1;min-width:0;text-align:center;overflow:hidden">'+l+'</span>').join("")+'</div>'
 +'<div style="display:flex;gap:14px;flex-wrap:wrap;font-size:11px;margin-top:6px">'+kinds.map(k=>'<span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;background:'+k[1]+';margin-right:5px"></i>'+k[0]+' '+rows.reduce((a,r)=>a+num(r[k[0]]),0)+'</span>').join("")+'</div></div>'};
function liveReal(D,f,more){more=more||{};
 const st=officeState(),s=D.stages||{},prs=D.prs||[],tk=D.tickets||[],wn=D.working_now||[],mt=D.merged_today||[],m=ageMin(D.generated_at),lvl=ageLevel(m),late=tk.filter(t=>t.overdue);
 const BC={paused:"#ffd27a",running:"#7cc4ff",busy:"#4ade80"}[st]||"#ff7a8a",BT={paused:"Paused",running:"Running",busy:"Working"}[st]||"Offline";
 const sp=D.spend||{},pct=planUsed(sp);
 const oc=officeTotals(D),est=estTag(oc),oldest=Math.round(Math.max(0,...prs.map(p=>num(p.age_hours))));
 const byNum={};tk.forEach(t=>{byNum[t.number]=t});
 const nowText=oc.working+" working, "+oc.waiting+" waiting for a free runner";
 const banner=(st==="paused"?"Office paused: no new work starts until it is resumed":oc.working||oc.waiting?nowText:"Office running, nobody on a ticket right now")
  +" · refreshed every 10 minutes · updated "+esc(D.generated||"")+" ("+agoText(m)+")"+(lvl==="red"?" · the 10-minute update may have stopped":"");
 const plain=(st==="paused"?"Nobody starts new work because the office is paused. ":oc.working||oc.waiting?oc.working+(oc.working===1?" job is":" jobs are")+" working right now and "+oc.waiting+(oc.waiting===1?" is":" are")+" waiting for a free runner. ":"Nobody is working right now. ")
  +prs.length+" pull requests wait for review"+(prs.length?" (the oldest "+oldest+" hours)":"")+", "+num(s.Blocked)+" tickets are blocked and "+num(s.Failed)+" failed."+(pct===null?" Weekly plan usage is not checked"+(num(sp.since_reset)?"; the office's own estimate is about US$"+Math.round(num(sp.since_reset))+" this week.":"."):" Weekly usage is at "+pct+"% (checked "+esc(sp.plan_used.checked||"")+").")
  // the old page's extra lines: Claude today, the 7-day budget and late tickets. The budget stays in dollars: an
  // estimate is never turned into a percent (#1411).
  +" The office estimates about "+money(sp.today)+" of Claude today"+(num(sp.budget_week)&&Number.isFinite(sp.rolling_7d)?", and "+money(sp.rolling_7d)+" of its "+money(sp.budget_week)+" budget in the last 7 days (an estimate, not your plan usage).":".")
  +(late.length?" "+late.length+(late.length===1?" ticket is":" tickets are")+" past the ETA.":"");
 const bl=D.baseline&&typeof D.baseline==="object"?D.baseline:null,cl=(D.closed_by_day||[]).slice(-1)[0],now=new Date(),
  clDone=!cl?"0 done":cl.day===DAYN[now.getDay()]+" "+now.getDate()?num(cl.count)+" done":num(cl.count)+" done on "+String(cl.day); // just after midnight the last day is still yesterday
 const kp=[[oc.working,"WORKING NOW"+est,"AI workers busy"],[oc.waiting,"WAITING"+est,"for a free runner"],[num(D.robots_running),"ROBOTS RUNNING","office jobs not on a ticket"],
  [tk.length,"OPEN TICKETS",num(s.Waiting)+" waiting"],[num(s["In review"]),"IN REVIEW","tickets with a PR"],[num(s.Failed),"FAILED","last run failed"],[num(s.Blocked),"BLOCKED","need an answer or another ticket"],
  [prs.length,"PRS WAITING",prs.filter(p=>p.state==="Waiting for review").length+" waiting for review"],[mt.length,"MERGED TODAY","PRs joined ARVEX"],
  [cents(sp.today),"SPENT TODAY (EST.)",money(sp.last_5h)+" in the last 5 h"],[cents(sp.since_reset),"WEEK SO FAR (EST.)","since "+String(sp.week_reset||"the last reset")],
  ...(bl?[[num(bl.prs_merged)+" / "+num(bl.tickets_done),"GITHUB BASELINE","PRs merged / tickets done, "+String(bl.when||"")+"; about "+num(bl.tickets_per_day)+" tickets a day "+String(bl.per_day_when||"")+". Today: "+mt.length+" merged, "+clDone]]:[])];
 const runs=wn.filter(runState).sort((a,b)=>(runState(b)==="w")-(runState(a)==="w"));
 const who=runs.length?moreRows(runs.map(w=>{const t=byNum[w.ref],on=runState(w)==="w",mins=num(w.minutes);
   return '<div class="row"><div class="n"><b>'+esc(w.role)+'</b> · '+lnk(t?t.url:w.url,'#'+esc(w.ref)+' '+esc(t?t.title:w.title))+'<small>'+esc(w.group||"office")+' · '+(on&&mins<1440?'working for '+mins+' min':esc(String(w.status||"").replace(/_/g," ")))+'</small></div>'+pill(on?"active":"wait",on?"WORKING":"QUEUED")+'</div>'}),TOKENS.whoMax,"who",more.who,"runs going or waiting for a free runner")
  :'<div class="row" style="border:0;padding:0"><div class="n">Nobody is on a ticket right now.<small>When the office runs, each role shows with its ticket and how long it has been on it.</small></div>'+pill("idle",st==="paused"?"PAUSED":"IDLE")+'</div>';
 const sl=[];(D.slowdowns||[]).forEach(x=>{const k=x.kind+"|"+x.why,y=sl.find(z=>z.k===k);if(y){if(!y.roles.includes(x.role))y.roles.push(x.role)}else sl.push({k,kind:String(x.kind||""),why:x.why,roles:[x.role]})});
 const SK=k=>k=="failed"||k=="blocked"?"block":k=="review"||k=="queue"?"wait":"idle";
 const roleList=r=>r.slice(0,4).join(", ")+(r.length>4?" and "+(r.length-4)+" more":"");
 // two lists like the old page, so failed runs never push stuck tickets out: failed runs, then every failed, blocked or late ticket
 const fails=(D.failures||[]).map(x=>'<div class="row"><div class="n"><b>Failed run</b><small>'+lnk(x.url,esc(x.title+" · "+(x.workflows||[]).join(", ")+" · "+(x.when||"")))+'</small></div>'+pill("block","FAILED")+'</div>');
 const stuck=stuckTickets(tk).map(t=>{const hard=t.stage==="Blocked"||t.stage==="Failed";
  return '<div class="row"><div class="n">'+lnk(t.url,esc("#"+num(t.number)+" "+t.title))+(t.overdue?'<small>late, ETA '+esc(t.eta_text||t.eta||"not set")+'</small>':"")+'</div>'+pill(hard?"block":"wait",hard?esc(String(t.stage).toUpperCase()):"LATE")+'</div>'});
 const none=t=>'<div class="row" style="border:0;padding:0"><div class="n">'+t+'</div></div>';
 const web=(D.settings||{}).web||D.web||"",repo=D.repo||"",jb=D.jobs_by_hour||[];
 return ME+(failed?'<div class="wban" style="margin-top:6px"><i></i><b style="font-size:22px">Offline</b><span>Can\'t reach the office data right now. Showing the last copy.</span></div>':"")
 +'<div class="wban" style="margin-top:6px;border-left-color:'+BC+'"><i style="background:'+BC+'"></i><b style="color:'+BC+';font-size:22px">'+BT+'</b><span>'+banner+'</span></div>'
 +warnHTML(D)
 +'<div class="lv-tools"><button class="chipb" id="hq-refresh" type="button">REFRESH</button><button class="chipb" id="hq-theme" type="button">'+(THEME==="light"?"DARK":"LIGHT")+' THEME</button><span id="live-next">'+liveNextText()+'</span></div>'+liveJumpLinks()
 +'<div class="card" style="margin-top:12px"><h5>In plain words</h5><div style="font-size:13px;line-height:1.5">'+plain+'</div></div>'
 +kpHTML(kp)
 +liveAnchor("now")+qsec("WHO IS WORKING RIGHT NOW",'<span id="live-who">'+nowText+'</span>'+est)+'<div class="card">'+who+'</div>'
 +liveAnchor("slow")+qsec("WHAT'S SLOWING THE OFFICE DOWN","Roles that have nothing to do or are held up")+'<div class="card">'+(sl.length?sl.map(x=>'<div class="row"><div class="n"><b>'+esc(roleList(x.roles))+'</b><small>'+esc(x.why)+'</small></div>'+pill(SK(x.kind),esc(x.kind.toUpperCase()))+'</div>').join(""):'<div class="row" style="border:0;padding:0"><div class="n">Nothing is holding the office up.</div></div>')+'</div>'
 +liveAnchor("tickets")+qsec("TICKETS: WHO IS ON IT AND WHEN IT IS DUE",tk.length+" open")+qseg(Object.entries(s).map(([k,v])=>[esc(k),num(v),SC[k]||"#8d8bb8"]))
 +liveChips(chipList(ticketRows(D),s,f),f)
 +liveAnchor("prs")+qsec("REVIEW QUEUE (OPEN PRS)",prs.length+" waiting")+qseg(Object.entries(prs.reduce((a,p)=>{a[p.state]=(a[p.state]||0)+1;return a},{})).map(([k,v])=>[esc(k),v,PSC[k]||"#ffd27a"]))
 +'<div class="card" style="padding:4px 14px">'+(prs.length?moreRows(prs.slice().sort((a,b)=>num(b.age_hours)-num(a.age_hours)).map(p=>'<div class="row"><div class="n"><b>#'+esc(p.number)+'</b> '+lnk(p.url,esc(p.title))+'<small>open '+Math.round(num(p.age_hours))+' h</small></div>'+pill("wait",esc(String(p.state||"").toUpperCase()))+'</div>'),TOKENS.prMax,"pr",more.pr,"pull requests")
  :'<div class="row"><div class="n">No pull requests waiting.</div></div>')+'</div>'
 +liveAnchor("done")+qsec("FINISHED WORK","Pull requests merged and tickets closed")+'<div class="grid2">'
  +liveBars("Merged per day","last "+(D.merged_by_day||[]).length+" days",dayBars(D.merged_by_day,"PRs merged"),"#9be28b")
  +liveBars("Tickets closed per day","last "+(D.closed_by_day||[]).length+" days",dayBars(D.closed_by_day,"tickets closed"),"#7cc4ff")+'</div>'
 +'<div class="card"><h5>Merged today</h5>'+(mt.length?mt.map(p=>'<div class="row"><div class="n"><b>#'+esc(p.number)+'</b> '+lnk(p.url,esc(p.title))+'<small>'+esc(p.when)+'</small></div></div>').join(""):'<div style="font-size:13px;color:var(--dim)">Nothing merged today yet.</div>')+'</div>'
 +liveAnchor("activity")+qsec("OFFICE ACTIVITY, LAST 24 HOURS","Robot runs per hour")+wvstack("Jobs per hour","robots that ran each hour, by kind",jb,JOB_KINDS,jb.map((h,i)=>i%3?"":esc(h.hour)))
 +liveAnchor("problems")+qsec("PROBLEMS TO LOOK AT")
 +'<div class="card"><h5>Failed runs · '+fails.length+'</h5>'+(fails.length?moreRows(fails,TOKENS.listMax,"fail",more.fail,"failed runs"):none("No failed runs."))+'</div>'
 +'<div class="card"><h5>Failed, blocked or late tickets · '+stuck.length+'</h5>'+(stuck.length?moreRows(stuck,TOKENS.listMax,"stuck",more.stuck,"tickets"):none("Nothing stuck."))+'</div>'
 +'<div style="margin-top:14px;font-size:12px;color:var(--dim)">Repo: '+(web&&repo?lnk(web+"/"+repo,esc(repo))+' on Gitea · '+lnk(web+"/"+repo+"/projects","board")+' · '+lnk(web+"/"+repo+"/milestones","milestones")+' · '+lnk(web+"/"+repo+"/pulls","All PRs")+' · '+lnk(web+"/"+repo+"/actions","Actions"):esc(repo||"not named"))+'</div>'}
