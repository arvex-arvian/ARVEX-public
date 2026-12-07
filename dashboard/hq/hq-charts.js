"use strict";
// HQ's CHARTS tab (moved from hq.js, #1712). The shared time range itself lives in hq-range.js.
// ---- CHARTS -----------------------------------------------------------------------------------------------------
function trendHTML(n,H){
 let L,mg,cl,op,jb,tag="MEASURED · last "+n+" days";
 if(H){const s=daySeries(H,n,Date.now());L=s.labels;mg=s.mg;cl=s.cl;op=s.op;jb=s.jb}
 else{L=D30.slice(30-n);mg=qrnd(30,4,60,1).slice(30-n);cl=qrnd(30,3,52,2).slice(30-n);op=Array.from({length:30},(_,i)=>150+Math.round(i*.9+10*Math.sin(i))).slice(30-n);jb=qrnd(30,20,160,3).slice(30-n)}
 return '<div class="grid2">'+lineChart("Pull requests merged per day",tag,[{n:"Merged",c:"#9be28b",v:mg,area:1}],L)+lineChart("Tickets closed per day","MEASURED",[{n:"Closed",c:"#7cc4ff",v:cl,area:1}],L)+lineChart("Open tickets","MEASURED",[{n:"Open",c:"#ffb86b",v:op,area:1}],L)+lineChart("Robot jobs per day","MEASURED",[{n:"Jobs",c:"#b79cff",v:jb,area:1}],L)+'</div><details style="margin-top:8px;font-size:12px;color:var(--dim)"><summary style="cursor:pointer">Show these numbers as a table</summary>'+qtable(["DAY","MERGED","CLOSED","OPEN","JOBS"],L.slice(-7).map((d,i)=>[d,mg.slice(-7)[i],cl.slice(-7)[i],op.slice(-7)[i],jb.slice(-7)[i]]))+'</details>'}
const QRD=[38,43,49,53,56,69,71,75,78,82];
// the two links /office/ had under its usage section (#1125); lnk() lets only these claude.ai pages through
const usageLinks=()=>'<div style="font-size:12px;color:var(--dim);margin-top:8px">Your real Claude plan meter is at '+lnk(USAGE_LINKS.plan,"claude.ai usage settings")+'. The detailed usage report is '+lnk(USAGE_LINKS.report,"here")+'.</div>';
const usageExample=()=>qsec("CLAUDE USAGE AND COST","Week since Mon 26 Oct 10:00 am · resets Mon 2 Nov 10:00 am",qtg("MEASURED"))
 +'<div class="kp"><div><b>82%</b><span>OF WEEKLY PLAN USED</span></div><div><b>US$146</b><span>SPENT SINCE RESET</span></div><div><b>US$0</b><span>LAST 5 HOURS</span></div><div><b>US$0</b><span>TODAY (PAUSED)</span></div></div>'+usageLinks()
 +'<div class="grid2" style="margin-top:12px">'+lineChart("Weekly plan used (%)","MEASURED · readings from your /usage screenshots · 70% warn, 90% stop",[{n:"Used",c:"#ffb86b",v:QRD,area:1},{n:"70% warn",c:"#ffd27a",v:QRD.map(()=>70),dash:1},{n:"90% stop",c:"#ff7a8a",v:QRD.map(()=>90),dash:1}],["W1","","","","","","","","","Now"])
 +wvbars("Spend by hour","US dollars per hour, last 24 h",qrnd(24,0,9,4),Array.from({length:24},(_,i)=>i%3?"":String(i)),"#ffb86b")+wvbars("Spend by day","US dollars per day, this week",[12,58,32,26,14,4,0],["Mon","Tue","Wed","Thu","Fri","Sat","Sun"],"#ffb86b")+whbars("Spend by group, last 24 h","US dollars",[["Office",0],["Earning",6],["Reports",2],["ARVEX brain",1]],"#ffb86b")+whbars("Spend by role, last 24 h","US dollars",[["Developer",0],["Approver",0],["Coordinator",3],["Earning threads",5]],"#ffb86b")+'</div>';
function usageReal(D){
 const sp=D.spend||{},usd=v=>"US$"+Math.round(num(v)*100)/100;
 const bd=sp.by_day||[],bh=sp.by_hour||[];
 let run=0;const cum=bd.map(d=>Math.round((run+=num(d.usd))*100)/100),cv2=cum.length>1?cum:[0,0],labs=bd.length>1?bd.map(d=>esc(String(d.day).split(" ")[0])):["",""];
 const rows=x=>Array.isArray(x)?x.map(r=>[esc(r.role||r.group||r.name),Math.round(num(r.usd)*100)/100]):Object.entries(x||{}).map(([k,v])=>[esc(k),Math.round(num(v)*100)/100]);
 const hb=(t,r)=>r.length?whbars(t,"US dollars",r,"#ffb86b"):'<div class="card"><h5>'+t+'</h5><div class="m">US dollars</div><div style="font-size:13px;color:var(--dim)">Nothing spent in the last 24 hours.</div></div>';
 return qsec("CLAUDE USAGE AND COST","Week since "+esc(sp.week_reset||"the last reset")+" · resets "+esc(sp.next_reset||"next week")+" · dollars are the office's own estimate, not your plan usage",qtg("ESTIMATE"))
 +warnHTML(D)
 +'<div class="kp"><div><b>'+esc(planText(sp))+'</b><span>OF WEEKLY PLAN USED'+(planUsed(sp)===null?"":" · CHECKED "+esc(String(sp.plan_used.checked||"").toUpperCase()))+'</span></div><div><b>'+usd(sp.since_reset)+'</b><span>ESTIMATED SINCE RESET</span></div><div><b>'+usd(sp.last_5h)+'</b><span>ESTIMATED LAST 5 HOURS</span></div><div><b>'+usd(sp.today)+'</b><span>ESTIMATED TODAY</span></div></div>'+usageLinks()
 +'<div class="grid2" style="margin-top:12px">'+lineChart("Last 7 days, running total (US dollars)","ESTIMATE · the office's own cost log, not your plan usage",[{n:"Estimated spend",c:"#ffb86b",v:cv2,area:1}],labs)
 +wvbars("Spend by hour","US dollars per hour, last 24 h",bh.map(h=>Math.round(num(h.usd)*100)/100),bh.map((h,i)=>i%3?"":esc(h.hour)),"#ffb86b")
 +wvbars("Spend by day","US dollars per day, last 7 days",bd.map(d=>Math.round(num(d.usd)*100)/100),bd.map(d=>esc(String(d.day).split(" ")[0])),"#ffb86b")
 +hb("Spend by group, last 24 h",rows(sp.by_group_24h))+hb("Spend by role, last 24 h",rows(sp.by_role_24h))+'</div>'}
function chartsHTML(D,H){const x=k=>D?XT:(k?qtg(k):"");
 return (D?"":EX)
 +qsec("THE OFFICE OVER TIME",H?"Pick a range: buttons, From / To, or drag across any chart":"Pick a range",H?qtg("MEASURED"):D?XT:"")
 // with history: one shared range like the old live page (hq-range.js, #1233); without it, v13's day buttons on example data
 +(H&&globalThis.HQ_RANGE?'<div id="hr-root"></div>':'<div id="q-rg" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">'+[7,14,30].map(r=>'<button class="chipb" data-r="'+r+'">LAST '+r+' DAYS</button>').join("")+'</div><div id="q-tr"></div>')
 +(D?usageReal(D):usageExample())
 +qsec("WHAT ATE OUR CLAUDE USAGE IN OCTOBER","Ranked, share of a day we could avoid. An old estimate, not live",x("ESTIMATE"))+whbars("Avoidable usage per day","percent of weekly plan per day",[["PR clashes",3.0],["Email check redraw",1.1],["Long threads",.8],["Relay hops",.7],["Niche scan",.6],["Office watch",.6],["Duplicate reviews",.6],["Screenshots",.5]],"#ff7a8a")
 +qsec("THE WORKFORCE, 25 TO 31 OCT","An old snapshot, not live",x("MEASURED"))+'<div class="kp"><div><b>~470</b><span>PRS MERGED</span></div><div><b>11</b><span>RELEASES SHIPPED</span></div><div><b>117</b><span>THREADS STARTED</span></div><div><b>59</b><span>TICKETS BY CLOUD BUILDERS</span></div></div>'
 +'<div class="grid2" style="margin-top:12px">'+wvbars("Work merged per day","record day Mon 26 Oct",[70,158,96,104,40,5,0],["25","26","27","28","29","30","31"],"#9be28b")+wvbars("Wednesday 28 Oct, hour by hour","gap 7 to 9 am when GitHub stopped",[2,1,3,4,2,0,0,0,1,3,5,6,7,6,5,3,4,5,4,3,2,1,1,0],["0","","","3","","","6","","","9","","","12","","","15","","","18","","","21","",""],"#7cc4ff")+wvbars("Releases per day","v0.0.1 to v0.0.11",[3,5,0,3,0,0,0],["25","26","27","28","29","30","31"],"#b79cff")+wvbars("Threads started per day","Tue 27 was earning launch day",[14,22,41,28,12,0,0],["25","26","27","28","29","30","31"],"#5eead4")+'</div>'
 +qsec("WHAT WENT WRONG, AND WHAT WE DID",null,x(""))+qtable(["WHEN","WHAT HAPPENED","LOST","FIX"],[["Mon 26, 1:53 am","Usage limit hit, office did not restart","~1.7 h","Hidden character in a setting fixed"],["Wed 28, 8:10 am","GitHub suspended the account","~2 h","Own Gitea server on the laptop"],["Wed 28, 2:45 pm","Test queue jammed on 1 slot","2.6 h","PRIVATE laptop joined as a 2nd runner"],["Wed 28, 7:40 pm","33 approved PRs clashed with new code","0.8 h","Rebased; README lines split"]])}
