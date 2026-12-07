"use strict";
// HQ's JOBS tab (moved from hq.js, #1712).
// ---- JOBS (#1336): the running and waiting Gitea Actions jobs, and the picked job's latest log lines --------------
// api/jobs and api/jobs/<id>/log are the PC's read-only replies (scripts/hq_jobs.py behind serve.py). Token-like text is
// hidden on the server and the Gitea token never gets here. Log text only reaches the page through textContent.
const JOB_STATES={running:["active","RUNNING"],queued:["wait","NEEDS A RUNNER"],blocked:["idle","AFTER OTHER JOBS"]};
const JOBS={on:false,timer:0,run:0,ticks:0,data:null,failed:false,lastOk:0,html:"",pick:null,job:null,log:null,logFailed:false,logAt:0,ended:false,jump:false,full:false};
const jobRef=j=>j.number===null||j.number===undefined?"No ticket":(j.kind==="PR"?"PR #":"Ticket #")+num(j.number);
const jobAge=m=>{const n=Math.max(0,Math.floor(num(m)));return n<60?n+" min":Math.floor(n/60)+" h "+n%60+" min"};
const jobWhere=j=>j.runner?j.runner:j.state==="blocked"?"not picked yet":j.wants?"waits for "+j.wants:"no runner yet";
const jobFind=(d,id)=>d?[...d.running,...d.waiting].find(j=>num(j.id)===id)||null:null;
const jobClock=ms=>new Date(ms).toLocaleTimeString();
function jobRowHTML(j,pick){const s=JOB_STATES[j.state]||JOB_STATES.blocked,on=num(j.id)===pick;
 return '<button type="button" class="jb-row'+(on?" on":"")+'" data-job="'+num(j.id)+'" aria-pressed="'+on+'"><b>'+esc(jobRef(j))+'</b><span>'+esc(j.job)+'<small>'+esc(j.workflow)+'</small></span><span>'+esc(jobWhere(j))+'</span><span>'+jobAge(j.minutes)+'</span>'+pill(s[0],s[1])+'</button>'}
function jobsListHTML(d,pick){const c=d.counts||{},head='<div class="jb-head" aria-hidden="true"><span>TICKET / PR</span><span>JOB</span><span>RUNNER</span><span>TIME</span><span></span></div>';
 const part=(title,rows,total,none)=>qsec(title+" ("+num(total)+")",rows.length<num(total)?"The first "+rows.length+" of "+num(total):null)+(rows.length?head+rows.map(j=>jobRowHTML(j,pick)).join(""):'<div class="card m">'+none+'</div>');
 return part("RUNNING NOW",d.running,c.running,"Nothing is running.")+part("WAITING",d.waiting,c.waiting,"Nothing is waiting.")}
function jobsBanner(failed,lastOk){return failed?'<div class="wban" style="margin-top:6px"><i></i><b style="font-size:18px">Can\'t reach the jobs</b><span>HQ\'s server on the PC isn\'t answering. Trying again every few seconds. '+(lastOk?"The list below is from "+esc(jobClock(lastOk))+".":"No list yet.")+'</span></div>':""}
function jobLogNote(s){const lines=s.log?s.log.lines.length:0;
 if(s.pick===null)return "Pick a job to see its latest log lines.";
 if(s.logFailed)return "Can't reach this log. Trying again."+(lines?" These lines are from "+jobClock(s.logAt)+".":"");
 if(!s.log)return "Loading the log...";
 if(s.ended)return lines?"This job has finished. These are its last lines.":"This job ended without a log.";
 if(!s.log.started)return "No log yet: this job hasn't started.";
 return "The last "+lines+" lines, token-like text hidden. Updates every "+TOKENS.jobsLogPollMs/1000+" seconds."}
function jobsRenderList(){$("jb-at").textContent=JOBS.lastOk?"Updated "+jobClock(JOBS.lastOk):"";
 const html=jobsBanner(JOBS.failed,JOBS.lastOk)+(JOBS.data?jobsListHTML(JOBS.data,JOBS.pick):JOBS.failed?"":'<div class="card m">Loading the jobs...</div>');
 if(html===JOBS.html)return;JOBS.html=html;
 const a=document.activeElement,focus=a&&a.dataset?a.dataset.job:null,v=$("v-jobs"),y=v.scrollTop;$("jb-list").innerHTML=html;v.scrollTop=y; // the reader stays where they were, and the keyboard on its row
 if(focus){const b=$("jb-list").querySelector('[data-job="'+num(focus)+'"]');if(b)b.focus({preventScroll:true})}}
function jobsRenderLog(){const j=JOBS.job,pre=$("jb-lines"),lines=JOBS.log?JOBS.log.lines:[];
 $("jb-open").hidden=JOBS.full||JOBS.pick===null; // nothing to expand before a job is picked
 $("jb-lh").textContent=j?"Log: "+jobRef(j)+" · "+j.job+(j.runner?" · "+j.runner:""):"Log";$("jb-ln").textContent=jobLogNote(JOBS);
 pre.hidden=!lines.length;const text=lines.join("\n");if(pre.textContent===text)return;
 const stick=pre.scrollHeight-pre.scrollTop-pre.clientHeight<40;pre.textContent=text;if(stick)pre.scrollTop=pre.scrollHeight} // reading older lines: stay there
async function jobsGet(u){const c=new AbortController(),t=setTimeout(()=>c.abort(),TOKENS.jobsTimeoutMs);
 try{const r=await fetch(u,{cache:"no-store",signal:c.signal});if(!r.ok)throw new Error(u+" "+r.status);return await r.json()}finally{clearTimeout(t)}}
async function jobsLoadList(){
 try{const d=await jobsGet(TOKENS.jobsUrl);if(!d||!d.ok||!Array.isArray(d.running)||!Array.isArray(d.waiting))throw new Error("bad jobs reply");JOBS.data=d;JOBS.failed=false;JOBS.lastOk=Date.now()}catch(e){JOBS.failed=true}
 if(JOBS.pick!==null&&!JOBS.failed){const j=jobFind(JOBS.data,JOBS.pick);if(j)JOBS.job=j} // not in the capped list doesn't mean finished: the log reply's `done` says that
 jobsRenderList()}
async function jobsLoadLog(){const id=JOBS.pick;if(id===null||JOBS.ended)return;
 try{const r=await jobsGet(TOKENS.jobsUrl+"/"+num(id)+"/log");if(id!==JOBS.pick)return; // a slow reply for a job no longer picked
  if(!r||!r.ok||!Array.isArray(r.lines))throw new Error("bad log reply");JOBS.log=r;JOBS.logFailed=false;JOBS.logAt=Date.now();JOBS.ended=!!r.done}
 catch(e){if(id!==JOBS.pick)return;JOBS.logFailed=true}
 jobsRenderLog();if(JOBS.jump){JOBS.jump=false;$("jb-log").scrollIntoView()}} // phones: once the lines are there, so the panel has its height
// An open, unfinished log is read every jobsLogPollMs (#1367); the list keeps its jobsPollMs, so it loads every other tick then.
const jobsLogOpen=()=>JOBS.pick!==null&&!JOBS.ended;
async function jobsTick(){clearTimeout(JOBS.timer);if(!JOBS.on)return;const me=++JOBS.run,every=Math.max(1,Math.round(TOKENS.jobsPollMs/TOKENS.jobsLogPollMs));
 if(!document.hidden){if(!jobsLogOpen()||JOBS.ticks++%every===0)await jobsLoadList();await jobsLoadLog()}
 if(JOBS.on&&me===JOBS.run)JOBS.timer=setTimeout(jobsTick,jobsLogOpen()?TOKENS.jobsLogPollMs:TOKENS.jobsPollMs)}
function jobsStart(){if(JOBS.on)return;JOBS.on=true;jobsTick()}
function jobsStop(){JOBS.on=false;clearTimeout(JOBS.timer);if(JOBS.full)jobsFull(false,false)}
function jobsPick(id){if(id===JOBS.pick)return;Object.assign(JOBS,{pick:id,job:jobFind(JOBS.data,id),log:null,logFailed:false,ended:false,ticks:1,jump:!JOBS.full&&matchMedia("(max-width:999px)").matches});
 jobsRenderList();jobsRenderLog();jobsLoadLog();if(JOBS.on){clearTimeout(JOBS.timer);JOBS.timer=setTimeout(jobsTick,TOKENS.jobsLogPollMs)}} // the 2-second reads start now, not after the list's 4
// Full screen (#1367): one class on the same panel, so the <pre>, its live updates and its scroll position carry on.
function jobsFull(on,focus=true){const pre=$("jb-lines"),stick=pre.scrollHeight-pre.scrollTop-pre.clientHeight<40;JOBS.full=on;
 $("jb-log").classList.toggle("jb-full",on);$("v-jobs").classList.toggle("jb-on",on);$("jb-open").hidden=on||JOBS.pick===null;$("jb-close").hidden=!on;$("jb-open").setAttribute("aria-expanded",String(on));
 if(stick)pre.scrollTop=pre.scrollHeight;if(focus)$(on?"jb-close":"jb-open").focus({preventScroll:true})}
function jobsInit(){$("v-jobs").innerHTML='<div class="jb-at" id="jb-at"></div><div class="jb-grid"><div id="jb-list"></div><section class="card" id="jb-log" aria-label="Job log"><div class="jb-lbar"><h5 id="jb-lh"></h5>'
  +'<button type="button" class="jb-x" id="jb-open" aria-label="Expand log" aria-expanded="false" aria-controls="jb-log">Expand</button><button type="button" class="jb-x" id="jb-close" aria-label="Close full-screen log" hidden>Close</button></div>'
  +'<div class="m" id="jb-ln" role="status"></div><pre id="jb-lines" tabindex="0" aria-label="Log lines" hidden></pre></section></div>';
 $("jb-list").onclick=e=>{const b=e.target.closest("[data-job]");if(b)jobsPick(num(b.dataset.job))};
 $("jb-open").onclick=()=>jobsFull(true);$("jb-close").onclick=()=>jobsFull(false);
 document.addEventListener("keydown",e=>{if(!JOBS.full)return;if(e.key==="Escape"){e.preventDefault();jobsFull(false)}
  else if(e.key==="Tab"){const f=[$("jb-close"),$("jb-lines")].filter(b=>!b.hidden),i=f.indexOf(document.activeElement); // Tab stays in the full-screen panel
   e.preventDefault();f[(i+(e.shiftKey?-1:1)+f.length)%f.length].focus({preventScroll:true})}});
 document.addEventListener("visibilitychange",()=>{if(!document.hidden&&JOBS.on)jobsTick()});jobsRenderList();jobsRenderLog()}
