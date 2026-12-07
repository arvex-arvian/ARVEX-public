"use strict";
// HQ's TICKETS tab (moved from hq.js, #1712).
// ---- TICKETS ----------------------------------------------------------------------------------------------------
const TK=[["Open",[["#1122","Every Short also to Instagram + TikTok","ETA 2 days","feature"],["#1130","Office map app","ETA 1 day","feature"],["#1133","Wake word misses \"ARVEX\" in a noisy room","ETA 2 days","bug","high"],["#1131","Earnings forecast chart page","ETA 3 days","feature"]]],["In progress",[["#1118","ARVEX speaking state on the face","ETA today","feature"],["#1125","Veo batch 3 look previews","ETA today","feature"],["#1134","Mouth does not close after speaking","ETA today","bug","medium"]]],["Done",[["#1110","Wake word hotkey","merged","feature"],["#1115","Edge TTS British voice","merged","feature"],["#1127","Pinned comment missed on one Short","fixed","bug","high"]]]];
const TK_EX=TK.map(c=>[c[0],c[1].map(t=>({n:t[0],title:t[1],eta:t[2],kind:t[3],sev:t[4]||"",url:""}))]);
// A late ticket says how late it is, never a past date (#1525): whole days past eta_iso, "overdue today" under a day.
const overdueText=(iso,nowMs)=>{const t=Date.parse(iso);if(!Number.isFinite(t))return"overdue";const d=Math.floor((nowMs-t)/864e5);return d<1?"overdue today":"overdue by "+d+(d===1?" day":" days")};
function ticketCols(D,nowMs){
 if(!D)return TK_EX;const tk=D.tickets||[],now=nowMs===undefined?Date.now():nowMs;
 const row=t=>({n:"#"+num(t.number),title:t.title,eta:t.overdue?overdueText(t.eta_iso,now):etaOf(t)?"ETA "+etaOf(t):"ETA not set",late:!!t.overdue,kind:String(t.kind||"feature").toLowerCase(),sev:t.priority?"high":"",url:t.url});
 // Done: tickets closed in the last 7 days, newest day first (#1525); an older data.json has only today's merges.
 const cr=Array.isArray(D.closed_recent)?D.closed_recent.filter(c=>c&&typeof c==="object"):null;
 return[["Open",tk.filter(t=>t.stage==="Waiting"||t.stage==="Blocked"||t.stage==="Failed").map(row)],["In progress",tk.filter(t=>t.stage==="Working now"||t.stage==="In review").map(row)],
  ["Done",cr?cr.map(c=>({n:"#"+num(c.number),title:c.title,eta:"closed "+String(c.closed||"").split(", ").pop(),kind:String(c.kind||"feature").toLowerCase(),sev:"",url:c.url,day:String(c.day||"")}))
   :(D.merged_today||[]).map(p=>({n:"#"+num(p.number),title:p.title,eta:"merged "+String(p.when||"").split(", ").pop(),kind:"merged",sev:"",url:p.url}))]]}
// Real milestones from Gitea (#1260); v13's example rows only before data.json has them.
function milestonesHTML(D,x){const ms=D&&Array.isArray(D.milestones)?D.milestones.filter(m=>m&&typeof m==="object"):null;
 if(ms)return qsec("MILESTONES","Open milestones on Gitea",qtg("MEASURED"))+(ms.length?qtable(["MILESTONE","DUE","OPEN","DONE","COMPLETE"],ms.map(m=>{const o=num(m.open),c=num(m.closed);return[esc(m.title),esc(m.due||"not set"),o,c,(o+c?Math.round(100*c/(o+c)):0)+"%"]})):'<div class="m">No open milestones.</div>');
 return qsec("MILESTONES",null,x)+qtable(["MILESTONE","TARGET","TODAY'S PACE","WITH FIXES"],[["v0.1.0 Phase 2","Wed 4 Nov","Thu 6 Nov","Wed 4 Nov"],["Phase 3 offline brain","after #274","later","later"],["Earning kit round 2 and 3","Mon 2 Nov","Mon 2 Nov","Mon 2 Nov"]])}
function ticketsHTML(D,f,nowMs){const SV={high:"block",medium:"wait"},x=D?XT:"";
 return (D?ME:EX)+'<div style="display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 0">'+[["all","ALL"],["bug","BUGS"],["feature","FEATURES"]].map(b=>'<button class="chipb'+(f===b[0]?" on":"")+'" data-f="'+b[0]+'">'+b[1]+'</button>').join("")
 +(D?'<span class="tk-asof">as of '+esc(D.generated||"an unknown time")+'</span>':"")+'</div><div class="cols" style="margin-top:12px">'
 +ticketCols(D,nowMs).map(c=>{const its=c[1].filter(t=>f==="all"||t.kind===f);return '<div class="card"><h5>'+c[0].toUpperCase()+' · '+its.length+'</h5>'+its.slice(0,TOKENS.listMax).map((t,i,a)=>(t.day&&(!i||a[i-1].day!==t.day)?'<div class="tk-day">'+esc(t.day)+'</div>':"")+'<div class="tk"><b'+(t.late?' class="late"':"")+'>'+esc(t.n)+' · '+esc(t.eta)+'</b> '+(t.kind==="bug"?pill(SV[t.sev]||"wait","BUG"+(t.sev?" · "+t.sev.toUpperCase():"")):"")+'<br>'+lnk(t.url,esc(t.title))+'</div>').join("")
  +(its.length>TOKENS.listMax?'<div class="tk" style="color:var(--dim)">and '+(its.length-TOKENS.listMax)+' more</div>':"")+'</div>'}).join("")+'</div>'
 +milestonesHTML(D,x)}
