"use strict";
// HQ's CARDS tab, part 1 of 2: the cards and their details panel (moved from hq.js, #1712). The ring is hq-cards-ring.js.
// ---- CARDS: the frozen ring design (prototype-cards-ring.html, option A). No ARVEX face on this tab. -------------
// [title, tag, status, text, value 1, value 2, label 1, label 2, sparkline path]
const MODS=[
 ["EARNINGS","H-01","ONLINE","Forecast and real income, month by month.","$--","+0.0%","ESTIMATE","TREND","M0,50 L15,44 L30,47 L45,30 L60,34 L80,16 L100,10"],
 ["VIDEOS","H-02","LIVE","Shorts queue, uploads and checks.","12","3 TODAY","QUEUED","PUBLISHED","M0,40 L15,30 L30,38 L45,20 L60,34 L80,22 L100,26"],
 ["TICKETS","H-03","LIVE","Open Gitea tickets and PRs.","07","3 PRS","OPEN","CHECKS","M0,48 L12,30 L24,42 L38,14 L52,36 L68,22 L82,40 L100,18"],
 ["USAGE","H-04","ONLINE","Tokens and model split, saved today.","42%","OPUS","LOAD","MODEL","M0,30 L20,34 L40,22 L60,28 L80,14 L100,18"],
 ["CALENDAR","H-05","SCHEDULED","Next post and next deadline.","01","22H 18M","TODAY","NEXT","M0,52 L22,52 L22,26 L48,26 L48,40 L100,40"],
 ["RUNNERS","H-06","ONLINE","Build runners and office jobs.","2","IDLE","UP","JOBS","M0,46 L18,38 L36,42 L56,22 L78,30 L100,14"],
 ["REPORTS","H-07","SYNC","Daily reports and charts.","09","NEW 1","TOTAL","LATEST","M0,50 L25,18 L50,46 L75,12 L100,36"],
 ["ACCOUNTS","H-08","ONLINE","YouTube, Instagram, TikTok status.","3","ALL OK","LINKED","ISSUES","M0,32 L8,14 L16,48 L26,8 L36,52 L46,22 L58,44 L70,26 L84,38 L100,30"],
 ["OFFICE","H-09","READY","Team roles and who is working.","7","ROLES","STAFF","BUSY","M0,40 L20,40 L30,16 L40,52 L55,24 L70,40 L100,40"]
];
const CR_ICON='<circle cx="17" cy="17" r="3" fill="#7fe4ff"/><ellipse cx="17" cy="17" rx="14" ry="6" fill="none" stroke="#7fe4ff" stroke-width="1.5"/><ellipse cx="17" cy="17" rx="14" ry="6" transform="rotate(60 17 17)" fill="none" stroke="#7fe4ff" stroke-width="1.5"/><ellipse cx="17" cy="17" rx="14" ry="6" transform="rotate(120 17 17)" fill="none" stroke="#7fe4ff" stroke-width="1.5"/>';
const pad2=n=>String(num(n)).padStart(2,"0");
function sparkPath(vals){const v=vals.map(num);if(v.length<2)return"M0,40 L100,40";const mx=Math.max(...v),mn=Math.min(...v),sp=mx-mn||1;
 return v.map((x,i)=>(i?"L":"M")+Math.round(100*i/(v.length-1))+","+Math.round(54-48*(x-mn)/sp)).join(" ")}
const MON=["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"];
const shortDate=s=>{const m=/^(\d{4})-(\d{2})-(\d{2})/.exec(String(s||""));return m&&MON[+m[2]-1]?(+m[3])+" "+MON[+m[2]-1]:"--"};
const hoursLeft=iso=>{const t=Date.parse(iso);if(!Number.isFinite(t))return"--";const m=Math.max(0,Math.round((t-Date.now())/60000));return Math.floor(m/60)+"H "+pad2(m%60)+"M"};
const updated=iso=>" Updated "+agoText(ageMin(iso))+".";
// The five cards hq-extra.json (scripts/hq_data.py) fills; a card it lacks stays null (the design's example).
function extraCards(X,D){
 const c=X&&X.cards||{},out={},up=updated(X&&X.updated_at),list=a=>Array.isArray(a)?a:[];
 const e=c.earnings;if(e)out.EARNINGS=["EARNINGS","H-01",e.measured?"MEASURED":"NOT CONNECTED","US$"+num(e.usd)+" recorded so far"+(e.measured?" (measured). ":" (sales aren't connected yet, so this isn't a real reading). ")+num(e.tracks)+" earning tracks: "+list(e.track_names).map(String).join(", ")+"."+up,
  "$"+num(e.usd),num(e.tracks)+" TRACKS","EARNED","TRACKS","M0,54 L100,54"];
 const v=c.videos;if(v){const on=!!v.stats_connected,ch=list(v.channels),nx=v.next||{};
  out.VIDEOS=["VIDEOS","H-02",on?"LIVE":"NO STATS",ch.map(x=>String(x.name)+" "+list(x.days).map(String).join("/")).join(", ")+"."+(on?" "+num(v.published)+" Shorts uploaded, last "+agoText(ageMin(v.last_upload))+".":" Stats not connected.")+up,
   on?pad2(v.published):num(v.per_week)+"/WK",nx.channel?String(nx.channel+" "+nx.day).toUpperCase():"--",on?"PUBLISHED":"PLANNED","NEXT",on?sparkPath(ch.map(x=>x.published)):"M0,54 L100,54"]}
 const k=c.calendar;if(k){const u=k.usage||{},nx=k.next_post||{},now=D?planText(D.spend):null;
  out.CALENDAR=["CALENDAR","H-05","SCHEDULED","Today "+String(k.today||"")+": "+(list(k.posts_today).map(String).join(", ")||"no Short")+". Usage line "+num(u.line_pct)+"% by "+String(u.ends||"10 am")+(now===null?"":", now "+now)+". Next: "+String(nx.channel||"none")+" "+String(nx.day||"")+"."+up,
   num(u.line_pct)+"%",nx.at?hoursLeft(nx.at):"--","LINE","NEXT POST",sparkPath(list(u.line))]}
 const r=c.reports;if(r){const l=r.latest||null,base=repoWeb();
  out.REPORTS=["REPORTS","H-07","SYNC",(l?"Latest: "+String(l.name)+", "+String(l.date)+".":"No daily report yet.")+up,pad2(r.count),l?shortDate(l.date):"--","TOTAL","LATEST","M0,50 L25,18 L50,46 L75,12 L100,36",
   l&&base&&/^[\w./-]+$/.test(String(l.path))?base+"/src/branch/main/"+String(l.path):""]}
 const a=c.accounts;if(a){const p=list(a.platforms);
  out.ACCOUNTS=["ACCOUNTS","H-08","ONLINE",(p.map(x=>String(x.name)+" "+String(x.status).toLowerCase()).join(", ")||"No platforms in the docs.")+". From the earning docs."+up,String(num(a.count)),num(a.live)+" LIVE","PLATFORMS","LIVE",sparkPath(p.map(x=>x.status==="LIVE"?1:0))]}
 return out}
// Every card: [title, tag, status, text, value 1, value 2, label 1, label 2, sparkline, real (true/false, or null before
// any data), link]. Office cards come from data.json, five from hq-extra.json; the rest keep the design's values.
// The page no longer asks for ../office/cards.json: nothing on the PC writes it, so every load logged a 404 (#1446).
function cardMods(D,X){
 const ex=extraCards(X,D),any=!!(D||X);
 const real={};if(D){const tk=D.tickets||[],prs=D.prs||[],wn=D.working_now||[],sp=D.spend||{},st=officeState(),up=updated(D.generated_at);
 const oc=officeTotals(D),jobs=(D.jobs_by_hour||[]).map(h=>num(h.Building)+num(h.Checking)+num(h.Planning));
  real.TICKETS=["TICKETS","H-03","LIVE",tk.length+" open tickets, "+prs.length+" PRs waiting, "+(D.merged_today||[]).length+" merged today."+up,pad2(tk.length),prs.length+" PRS","OPEN","WAITING",sparkPath((D.merged_by_day||[]).map(d=>d.count))];
  real.USAGE=["USAGE","H-04","ONLINE","Estimated Claude spend this week, from the office's own log, not your plan usage."+up,planText(sp).toUpperCase(),"US$"+Math.round(num(sp.today)*100)/100,"PLAN USED","EST. TODAY",sparkPath((sp.by_day||[]).map(d=>d.usd))];
  const ru=D.runners;real.RUNNERS=["RUNNERS","H-06",!ru?"NO DATA":num(ru.online)?"ONLINE":"DOWN",(ru?num(ru.online)+" of "+num(ru.total)+" runners online"+(ru.names&&ru.names.length?": "+esc(ru.names.join(", ")):"")+".":"Runner counts aren't connected yet.")+up,ru?num(ru.online)+"/"+num(ru.total):"—",wn.length+" RUNS","UP","JOBS",sparkPath(jobs)];
  real.OFFICE=["OFFICE","H-09",{paused:"PAUSED",running:"READY",busy:"WORKING"}[st]||"READY","Team roles and who is working: "+oc.working+" working, "+oc.waiting+" waiting"+(oc.estimate?" (estimate)":"")+"."+up,String(Object.keys(ROLE_GROUP).length),oc.working+" WORKING","STAFF","NOW",sparkPath((D.closed_by_day||[]).map(d=>d.count))]}
 return MODS.map(m=>{const r=real[m[0]]||ex[m[0]];return r?r.slice(0,9).concat([true,r[9]||""]):m.concat([any?false:null,""])})}
const cardHTML=m=>'<div class="cr-back"></div><div class="cr-edge l"></div><div class="cr-edge r"></div><div class="cr-face"><span class="cr-tg">'+esc(m[1])+'</span>'
 +(m[9]===false?'<span class="cr-st ex">EXAMPLE DATA</span>':'<span class="cr-st">● '+esc(m[2])+'</span>')
 +'<svg class="cr-ic" viewBox="0 0 34 34">'+CR_ICON+'</svg><h2>'+esc(m[0])+'</h2><p>'+lnk(m[10],esc(m[3]))+'</p><span class="cr-tl">TELEMETRY</span><svg class="cr-ch" viewBox="0 0 100 60" preserveAspectRatio="none"><path d="'+esc(m[8])+'" fill="none" stroke="#5ee8c9" stroke-width="1.6"/></svg><div class="cr-ft"><span><i>'+esc(m[6])+'</i>'+esc(m[4])+'</span><span><i>'+esc(m[7])+'</i>'+esc(m[5])+'</span></div></div><div class="cr-br"></div>';
// ---- CARDS details panel (#1194): a click on the front card shows that card's full data. Every value goes through
// esc() or num(); links go through lnk() (safeLink). A card without its data file shows the example, tagged.
const crList=a=>Array.isArray(a)?a:[];
const crKp=a=>'<div class="cr-kp">'+a.map(x=>'<span><i>'+esc(x[0])+'</i>'+esc(x[1])+'</span>').join("")+'</div>';
const crH=t=>'<h4>'+esc(t)+'</h4>';
const crRow=(main,sub,pill)=>'<div class="cr-row"><div>'+main+(sub?'<small>'+sub+'</small>':'')+'</div>'+(pill?'<span class="cr-pill">'+esc(pill)+'</span>':'')+'</div>';
const crNone=t=>'<div class="cr-row"><div>'+esc(t)+'</div></div>';
const crUsd=v=>"US$"+Math.round(num(v)*100)/100;
const crBars=(rows,fmt,top)=>{const mx=top||Math.max(1e-9,...rows.map(r=>num(r[1])));return rows.map(r=>'<div class="cr-bar"><span>'+esc(r[0])+'</span><i><b style="width:'+Math.round(100*Math.max(0,num(r[1]))/mx)+'%"></b></i><em>'+esc(fmt(r[1]))+'</em></div>').join("")};
const repoFile=p=>{const b=repoWeb(),s=String(p||"");return b&&/^[\w./-]+$/.test(s)&&!s.includes("..")?b+"/src/branch/main/"+s:""};
const crSource=p=>p?crH("SOURCE")+crRow(lnk(repoFile(p),esc(p)),"",""):"";
const CR_STAGE={"Working now":0,"In review":1,"Blocked":2,"Failed":3,"Waiting":4};
function crDetail(m){
 const D=DATA||{},X=EXTRA&&EXTRA.cards||{},k=m[0];
 if(m[9]!==true)return crKp([[m[6],m[4]],[m[7],m[5]]])+crH("WHERE THIS COMES FROM")+crNone(["TICKETS","USAGE","RUNNERS","OFFICE"].includes(k)
  ?"The office data (data.json) isn't loaded, so this card shows the design's example values."
  :"The CARDS extras (hq-extra.json) don't have this card yet, so it shows the design's example values.");
 if(k==="TICKETS"){const tk=crList(D.tickets),prs=crList(D.prs),mt=crList(D.merged_today),st={};tk.forEach(t=>{const s=String(t.stage||"Waiting");st[s]=(st[s]||0)+1});
  const prog=tk.filter(t=>t.stage==="Working now"||t.stage==="In review").length,rank=t=>(t.priority?0:10)+(CR_STAGE[t.stage]===undefined?5:CR_STAGE[t.stage]);
  const top=tk.slice().sort((a,b)=>rank(a)-rank(b)||num(b.number)-num(a.number)).slice(0,8);
  return crKp([["OPEN",tk.length],["IN PROGRESS",prog],["DONE TODAY",mt.length],["PRS WAITING",prs.length]])
   +crH("BY STAGE")+'<div>'+Object.keys(st).map(s=>'<span class="cr-chip">'+esc(s)+' · '+st[s]+'</span>').join("")+'</div>'
   +crH("TOP TICKETS")+(top.map(t=>crRow('<b>#'+esc(num(t.number))+'</b> '+(t.priority?'<span class="cr-star">★</span> ':'')+lnk(t.url,esc(t.title)),esc(t.kind||"")+' · '+esc(t.dev||t.owner||"no developer yet")+(t.eta?' · ETA '+esc(t.eta):''),String(t.stage||"").toUpperCase())).join("")||crNone("No open tickets."))
   +crH("PRS WAITING")+(prs.slice().sort((a,b)=>num(b.age_hours)-num(a.age_hours)).slice(0,5).map(p=>crRow('<b>#'+esc(num(p.number))+'</b> '+lnk(p.url,esc(p.title)),'open '+Math.round(num(p.age_hours))+' h',String(p.state||"").toUpperCase())).join("")||crNone("No PRs waiting."))
   +crH("DONE TODAY")+(mt.slice(0,6).map(p=>crRow('<b>#'+esc(num(p.number))+'</b> '+lnk(p.url,esc(p.title)),esc(p.when||""),"MERGED")).join("")||crNone("Nothing merged yet today."))}
 if(k==="USAGE"){const sp=D.spend||{},bw=num(sp.budget_week),roles=crList(sp.by_role_24h);
  return crKp([["PLAN USED",planText(sp)],["EST. THIS WEEK",crUsd(sp.since_reset)],["EST. TODAY",crUsd(sp.today)],["EST. LAST 5 H",crUsd(sp.last_5h)]])
   +crKp([["EST. BUDGET",crUsd(bw)],["EST. LAST 7 DAYS",crUsd(sp.rolling_7d)],["EST. STOPS AT",bw&&sp.stop_at?crUsd(bw*num(sp.stop_at)):"--"]])
   +'<small class="cr-note">'+(planUsed(sp)===null?"Plan usage is not checked. ":"Plan usage checked "+esc(sp.plan_used.checked||"")+". ")+'Dollars are the office\'s own estimate, not your plan usage.</small>'
   +crH("THIS WEEK")+crRow("Started "+esc(sp.week_reset||"--"),"Next reset "+esc(sp.next_reset||"--"),"")
   +crH("SPEND BY DAY")+(crList(sp.by_day).length?crBars(crList(sp.by_day).map(d=>[d.day,d.usd]),crUsd):crNone("No spend logged yet."))
   +crH("TOP ROLES, LAST 24 H")+(roles.slice(0,6).map(r=>crRow(esc(r.role),"",crUsd(r.usd))).join("")||crNone("No role spend in the last 24 hours."))}
 if(k==="RUNNERS"){const wn=crList(D.working_now),on=wn.filter(w=>/^(in_progress|running)$/.test(String(w.status))).length;
  return crKp([["RUNNERS UP",D.runners?num(D.runners.online)+" of "+num(D.runners.total):"—"],["JOBS",wn.length],["RUNNING",on],["WAITING",wn.length-on]])
   +crH("WHO IS RUNNING")+(wn.slice(0,12).map(w=>crRow('<b>'+esc(w.role)+'</b> · '+lnk(w.url,'#'+esc(w.ref)+' '+esc(w.title)),esc(w.workflow||"run")+' · '+esc(w.group||"office"),String(w.status||"").replace(/_/g," ").toUpperCase())).join("")||crNone("No office jobs running."))}
 if(k==="OFFICE"){const w=working(),st=officeState(),busy=w.roles.size+Object.values(w.extra).reduce((a,b)=>a+b,0);
  const names=[...w.roles].sort().concat(...Object.values(w.extraNames));
  return crKp([["STATE",{paused:"PAUSED",running:"READY",busy:"WORKING"}[st]||"READY"],["ROLES",Object.keys(ROLE_GROUP).length],["BUSY",busy]])
   +crH("WORKING NOW")+(names.length?'<div>'+names.map(n=>'<span class="cr-chip">'+esc(String(n).replace(/-/g," "))+'</span>').join("")+'</div>':crNone("Nobody is working right now."))
   +crH("GROUPS")+RG.map(r=>crRow('<b>'+esc(r[0])+'</b>',esc(r[1]),(r[3].filter(x=>w.roles.has(x)).length+(w.extra[r[0]]||0))+" BUSY")).join("")
   +(crList(D.slowdowns).length?crH("SLOWDOWNS")+crList(D.slowdowns).slice(0,5).map(s=>crRow(esc(s.role),esc(s.why),String(s.kind||""))).join(""):"")}
 if(k==="EARNINGS"){const e=X.earnings||{};
  return crKp([["EARNED",crUsd(e.usd)],["MEASURED",e.measured?"YES":"NO"],["TRACKS",num(e.tracks)]])
   +crH("EARNING TRACKS")+(crList(e.track_names).map(n=>crRow(esc(n),"","")).join("")||crNone("No earning tracks in the docs."))+crSource(e.source)}
 if(k==="VIDEOS"){const v=X.videos||{},on=!!v.stats_connected,nx=v.next||{};
  return crKp([["PER WEEK",num(v.per_week)],["UPLOADED",on?num(v.published):"--"],["LAST UPLOAD",on?agoText(ageMin(v.last_upload)):"--"],["STATS",on?"CONNECTED":"NOT CONNECTED"]])
   +crH("NEXT POST")+(nx.channel?crRow('<b>'+esc(nx.channel)+'</b> · '+esc(nx.day),nx.at?"in "+esc(hoursLeft(nx.at).toLowerCase()):"",""):crNone("No post planned."))
   +crH("SCHEDULE")+(crList(v.channels).map(c=>crRow('<b>'+esc(c.name)+'</b>',esc(crList(c.days).map(String).join(" / "))+(c.slot?' at '+esc(c.slot):''),on?num(c.published)+" UP":"")).join("")||crNone("No channels planned."))}
 if(k==="CALENDAR"){const c=X.calendar||{},u=c.usage||{},nx=c.next_post||{},sp=D.spend||{},wk=c.week||{};
  return crKp([["TODAY",c.today||"--"],["USAGE LINE",num(u.line_pct)+"%"],["NOW",DATA?planText(sp):"--"],["NEXT POST",nx.at?hoursLeft(nx.at):"--"]])
   +crH("POSTS TODAY")+crRow(esc(crList(c.posts_today).map(String).join(", ")||"No Short today"),"","")
   +crH("NEXT POST")+(nx.channel?crRow('<b>'+esc(nx.channel)+'</b> · '+esc(nx.day),"",""):crNone("No post planned."))
   +crH("THIS WEEK")+(Object.keys(wk).map(d=>crRow('<b>'+esc(d)+'</b>',esc(crList(wk[d]).map(String).join(", ")||"no Short"),"")).join("")||crNone("No week plan."))
   +crH("USAGE LINE, DAY BY DAY")+'<small class="cr-note">Where weekly usage should be by the end of each day; this day ends '+esc(u.ends||"10 am")+'.</small>'
   +crBars(crList(u.line).map((x,i)=>["Day "+(i+1)+(i+1===num(u.day)?" (today)":""),x]),x=>num(x)+"%",100)}
 if(k==="REPORTS"){const r=X.reports||{},l=r.latest,rec=crList(r.recent).length?crList(r.recent):l?[l]:[];
  return crKp([["REPORTS",num(r.count)],["LATEST",l?shortDate(l.date):"--"]])
   +crH("RECENT REPORTS")+(rec.slice(0,10).map(p=>crRow(lnk(repoFile(p.path),esc(p.name)),esc(p.date),"")).join("")||crNone("No daily report yet."))
   +crH("FOLDER")+crRow(lnk(repoFile("dilshans-requests/daily-reports"),"dilshans-requests/daily-reports"),"","")}
 if(k==="ACCOUNTS"){const a=X.accounts||{},p=crList(a.platforms);
  return crKp([["PLATFORMS",num(a.count)],["LIVE",num(a.live)],["IN PLAN",Math.max(0,num(a.count)-num(a.live))]])
   +crH("PLATFORMS")+(p.map(x=>crRow('<b>'+esc(x.name)+'</b>',"",String(x.status||""))).join("")||crNone("No platforms in the docs."))+crSource(a.source)}
 return crKp([[m[6],m[4]],[m[7],m[5]]])}
function crPanelHTML(i){const m=cardMods(DATA,EXTRA)[i];if(!m)return"";const real=m[9]===true;
 return '<div class="cr-ptag">'+esc(m[1])+(real?' · <span>● '+esc(m[2])+'</span>':'')+'</div>'+(real?'':'<span class="cr-st ex">EXAMPLE DATA</span>')
  +'<h2 id="cr-ph">'+esc(m[0])+'</h2><div class="cr-sub">'+esc(m[3])+'</div>'+crDetail(m)}
