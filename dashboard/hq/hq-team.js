"use strict";
// HQ's TEAM tab (moved from hq.js, #1712).
// ---- TEAM -------------------------------------------------------------------------------------------------------
function teamNow(i){
 if(!DATA){const s=STAFF[i];return{text:s[1],pill:pill(PK[s[2]],PT[s[2]])}}
 const g=RG[i][0],lit=RG[i][3].filter(r=>LIT.roles.has(r)).map(r=>r.replace(/-/g," ")),more=LIT.extraNames[g]||[],names=lit.concat(more);
 const n=officeCounts(DATA).byDept[g],jobs=n.w||n.q,list=names.length?(jobs?" · ":": ")+names.slice(0,5).join(", ")+(names.length>5?" and "+(names.length-5)+" more":""):"";
 return jobs?{text:esc(n.w+" working, "+n.q+" waiting"+list),pill:n.w?pill("active","ACTIVE"):pill("wait","WAITING")}
  :names.length?{text:esc("on tickets"+list),pill:pill("wait","ON TICKETS")}
  :{text:"nobody is working",pill:pill("idle",officeState()==="paused"?"PAUSED":"IDLE")}}
function teamHTML(D){const x=D?XT:"",o=officeCounts(D).other,t=officeTotals(D);
 return (D?ME:EX)+(D?'<div id="team-now" style="font-size:13px;margin-top:8px">Office now: '+t.working+' working, '+t.waiting+' waiting'+estTag(t)+(o.w||o.q?' ('+o.w+' working and '+o.q+' waiting under names no group knows)':'')+'</div>':'')
 +'<div class="grid2" style="margin-top:8px">'+DEPTS.map((d,i)=>{const c={led:0,assisted:0,auto:0};d.jobs.forEach(j=>c[j.level]++);const s=teamNow(i);
 return '<div class="card" style="border-top:3px solid '+d.c+'"><h5>'+d.n+'</h5><div class="m">'+d.sub+'</div><div style="font-size:12px;margin-bottom:8px">Now: '+s.text+'</div>'+s.pill
 +'<div class="m" style="margin-top:10px">'+d.jobs.length+' jobs · '+c.led+' human-led · '+c.assisted+' assisted · '+c.auto+' autonomous</div></div>'}).join("")+'</div>'
 +qsec("WHO IS ON THE TEAM",null,x)+qtable(["GROUP","WHAT THEY DO","NOW"],[["Office on Gitea (DILSHAN laptop)","Manager hands out tickets; developers build; approver and reviewers check; merge helper merges",D&&D.settings?(D.settings.paused?"paused":"running"):"not known"],["Office roles",Object.keys(ROLE_GROUP).length+" roles, from product manager to release manager","COO off to save usage"],["Test runners",D&&D.runners?esc((D.runners.names||[]).join(", "))||"none online":"not connected yet",D&&D.runners?num(D.runners.online)+" of "+num(D.runners.total)+" online":"not known"],["Cloud builders","Built 21, 23 and 15 tickets while GitHub was down","on call"],["Coordinator","Talks with you, starts threads, hourly office watch","on"],["Earning threads","Upwork, Fiverr, Gumroad, other sites, email watch, niche scan, AI channels","9 open"],["Scheduled jobs","Summaries 10 am + 5 pm, email check every 2 h, niche scan 2x a day","running"]])
 +qsec("EARNING TRACKS LAUNCHED",null,x)+qtable(["TRACK","LIVE SINCE","STATUS"],[["Fiverr, 7 gigs","Tue 27 Oct","live, intro prices from 3 Nov"],["Upwork, 9 projects","Tue 27 Oct","proposals need Connects"],["Gumroad, 11 products + $29 bundle","27 to 28 Oct","live"],["YouTube Engine in 30 (Revo)","Wed 28 Oct","live"],["Cloud & Cyber, AI in 30 Seconds","29 Oct","live"]])}
