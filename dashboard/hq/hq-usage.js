"use strict";
// HQ's USAGE tab (moved from hq.js, #1712).
// ---- USAGE (#1168) ----------------------------------------------------------------------------------------------
// How this week's Claude plan usage compares with the plan line (#1166). The day, the gap and the light are worked out
// here from the clock, so they stay right between refreshes; hq-extra.json's `usage` block (scripts/hq_data.py)
// only supplies each pool's latest reading. Nothing here is example data: no reading shows "no reading yet", never 0%.
// Which 10 am to 10 am day of the plan week it is (Mon 10 am starts day 1), and the line for the end of that day.
// melParts and melText (Melbourne time) are the VIDEOS tab's, further down.
function usageDay(ms){const p=melParts(ms);
 let m=((p.wd+6)%7)*1440+p.h*60+p.mi-600;if(m<0)m+=7*1440;  // minutes since Monday 10 am
 const i=Math.min(6,Math.floor(m/1440));
 return{day:i+1,line:TOKENS.usageLine[i],endsMs:ms+((i+1)*1440-m)*60000,endsName:DAYN[(i+2)%7]+" 10 am"}}
const melTime=ms=>Number.isFinite(ms)?melText(ms):"—";
const usageGapText=g=>g>0?"+"+g.toFixed(1)+" over":g<0?Math.abs(g).toFixed(1)+" under":"on the line";
// green: at most 3 points over the line; amber: more than 3; red: more than 6, or 100% forecast before the pool resets
function usageDrift(pct,line,forecastMs,resetMs,nowMs){
 if(!Number.isFinite(pct))return{level:"none",gap:null,reason:"No reading yet, so no light."};
 const gap=Math.round((pct-line)*10)/10;
 if(Number.isFinite(forecastMs)&&Number.isFinite(resetMs)&&forecastMs<resetMs&&!(forecastMs<nowMs)) // a forecast already past is stale
  return{level:"red",gap,reason:"At this pace it reaches 100% around "+melTime(forecastMs)+", before the pool resets."};
 if(gap>TOKENS.usageRed)return{level:"red",gap,reason:"More than "+TOKENS.usageRed+" points over the line ("+usageGapText(gap)+")."};
 if(gap>TOKENS.usageAmber)return{level:"amber",gap,reason:"Drifting: more than "+TOKENS.usageAmber+" points over the line ("+usageGapText(gap)+")."};
 return{level:"green",gap,reason:"On track: "+usageGapText(gap)+", within "+TOKENS.usageAmber+" points of the line."}}
// One pool of the usage block, or null when it is missing or odd (wrong type, outside 0 to 100, unknown source).
function usagePool(p){
 if(!p||typeof p!=="object"||typeof p.pct!=="number"||!(p.pct>=0&&p.pct<=100))return null;
 if(!["plan","screenshot","estimate"].includes(p.source))return null;
 const t=v=>typeof v==="string"&&Number.isFinite(Date.parse(v))?Date.parse(v):null;
 return{pct:p.pct,source:p.source,readMs:t(p.read_at),resetMs:t(p.reset_at),forecastMs:t(p.forecast_at)}}
const USAGE_FROM={plan:"from the plan",screenshot:"from screenshot",estimate:"office runs only, not your real usage"};
function usagePoolCard(name,sub,pool,nowMs){
 const head='<h5>'+name+(pool&&pool.source==="estimate"?qtg("ESTIMATE"):"")+'</h5><div class="m">'+sub+'</div>';
 if(!pool)return'<div class="card us-pool">'+head+'<div class="us-big us-none">no reading yet</div><div class="us-line">Reset —</div></div>';
 const age=pool.readMs===null?"unknown":agoText(Math.max(0,Math.round((nowMs-pool.readMs)/60000)));
 return'<div class="card us-pool">'+head+'<div class="us-big">'+pool.pct.toFixed(1)+'%<small> used</small></div>'
  +'<div class="us-bar"><i style="width:'+pool.pct+'%"></i></div>'
  +'<div class="us-line">Resets '+esc(melTime(pool.resetMs))+(pool.resetMs===null?"":" Melbourne time")+'</div>'
  +'<div class="us-line">'+esc(USAGE_FROM[pool.source])+(pool.readMs===null?", ":", ")+esc(age)+'</div></div>'}
// The week-plan rules the usage watch last applied (#1169): scripts/usage_watch.py's `plan_rules`. Only the known modes
// and plain numbers get through, so odd data shows as "no check yet", never as markup.
const RULE_MODES={normal:"NORMAL",
 "no-ideas":"NO NEW IDEAS OR RESEARCH",essential:"ONLY HQ, STALL ALERT, SECURITY, EARNING",boost:"PULLING MORE WORK, FABLE OVERFLOW ON",off:"OFF, DOING NOTHING"};
function usageRulesCard(R){
 const ok=R&&typeof R==="object"&&Object.prototype.hasOwnProperty.call(RULE_MODES,R.mode);
 if(!ok)return'<div class="card"><h5>Plan rules</h5><div class="m">No check yet</div><div class="us-line">The 10 am and 9 pm checks have not recorded a result.</div></div>';
 const n=v=>typeof v==="number"&&Number.isFinite(v)?v.toFixed(1)+"%":"—";
 const why=R.mode==="off"&&typeof R.reason==="string"?'<div class="us-line">Why: '+esc(R.reason.slice(0,80))+'</div>':"";
 return'<div class="card"><h5>Plan rules</h5><div class="m">'+esc(RULE_MODES[R.mode])+(typeof R.checked_at==="string"?' · checked '+esc(R.checked_at.slice(0,16)):"")+'</div>'
  +'<div class="us-pair"><div><b>'+n(R.actual)+'</b><span>ACTUAL</span></div><div><b>'+n(R.line)+'</b><span>LINE</span></div><div><b>'+(typeof R.drift==="number"&&Number.isFinite(R.drift)?esc(usageGapText(R.drift)):"—")+'</b><span>DRIFT</span></div></div>'+why+'</div>'}
// The weekly usage pacer (#2289): scripts/usage_pacer.py's view, the real reading against the straight line to 98% at
// the reset. Off (estimate or stale reading) shows why. Only plain numbers and known sources get through.
const PACER_FROM={plan:"plan",screenshot:"screenshot"};
const PACER_GUARDS=new Set(["burn guard","office-paused","disk watch","battery guard","PRIVATE in use","memory"]);
function usagePacerCard(P){
 const head='<h5>Usage pacer</h5>',n=v=>typeof v==="number"&&Number.isFinite(v)?v.toFixed(1):null;
 if(!P||typeof P!=="object")return'<div class="card">'+head+'<div class="m">No pacer data yet</div></div>';
 const target=n(P.target_pct),end=Number.isFinite(P.end_pct)?P.end_pct:98,s=P.step;
 // the Delivery Lead's ladder step: 2 changes nothing (PRIVATE's runners aren't wired), 3 opens DILSHAN's runners; a
 // guard holding a step up is named (known names only), and it holds the ladder only, not yet the usage watch's boost
 const step=(Number.isInteger(s)&&s>=0&&s<=3?s+(s===2?" (PRIVATE not wired)":""):"?")
  +(PACER_GUARDS.has(P.held_by)?" · held by "+esc(P.held_by)+" (the boost isn't held by it yet)":"");
 const line='<div class="us-line">Straight line to '+end+'% at '+esc(melTime(typeof P.reset_at==="string"?Date.parse(P.reset_at):NaN))+' Melbourne time'
  +(P.anchor&&typeof P.anchor==="object"&&n(P.anchor.pct)!==null?', from '+n(P.anchor.pct)+'% at '+esc(melTime(Date.parse(String(P.anchor.at)))):"")+'.</div>';
 if(P.on!==true||n(P.reading_pct)===null||n(P.gap)===null)return'<div class="card">'+head+'<div class="m">OFF · step '+step+'</div>'
  +'<div class="us-pair"><div><b>—</b><span>READING</span></div><div><b>'+(target===null?"—":target+"%")+'</b><span>TARGET NOW</span></div><div><b>—</b><span>GAP</span></div></div>'
  +'<div class="us-line">'+esc(typeof P.note==="string"&&P.note?P.note.slice(0,120):"pacer off: no real reading")+'</div>'+line+'</div>';
 const g=P.gap,gap=g<0?Math.abs(g).toFixed(1)+" behind":g>0?g.toFixed(1)+" ahead":"on the line";
 const from=PACER_FROM[P.source]||"?",at=typeof P.read_at==="string"?melTime(Date.parse(P.read_at)):"—";
 return'<div class="card">'+head+'<div class="m">ON · step '+step+' · '+esc(from)+' reading, '+esc(at)+'</div>'
  +'<div class="us-pair"><div><b>'+n(P.reading_pct)+'%</b><span>READING</span></div><div><b>'+(target===null?"—":target+"%")+'</b><span>TARGET NOW</span></div><div><b>'+esc(gap)+'</b><span>GAP (POINTS)</span></div></div>'+line+'</div>'}
function usageHTML(U,nowMs){
 const d=usageDay(nowMs),P=U&&typeof U==="object"&&U.pools&&typeof U.pools==="object"?U.pools:{},all=usagePool(P.all),fable=usagePool(P.fable);
 const dr=usageDrift(all?all.pct:NaN,d.line,all?all.forecastMs:null,all?all.resetMs:null,nowMs);
 const jobDays=Math.min(d.day,TOKENS.dayJobDays),job=jobDays*TOKENS.dayJob;
 const light='<div class="card us-light us-'+dr.level+'" role="status"><i class="us-dot" aria-hidden="true"></i><div><b>'
  +(dr.level==="none"?"NO LIGHT":dr.level==="green"?"GREEN · ON TRACK":dr.level==="amber"?"AMBER · DRIFTING":"RED · WILL RUN OUT EARLY")+'</b><span>'+esc(dr.reason)+'</span></div></div>';
 const ration='<div class="card"><h5>Today\'s ration vs the line</h5><div class="m">Day '+d.day+' of 7, ends '+esc(d.endsName)+' Melbourne time</div>'
  +'<div class="us-pair"><div><b>'+(all?all.pct.toFixed(1)+"%":"—")+'</b><span>USED NOW</span></div><div><b>'+d.line+'%</b><span>LINE FOR END OF TODAY</span></div><div><b>'+(dr.gap===null?"—":esc(usageGapText(dr.gap)))+'</b><span>GAP</span></div></div>'
  +'<div class="us-bar us-ruler"><i style="width:'+(all?all.pct:0)+'%"></i><u style="left:'+d.line+'%" title="line '+d.line+'%"></u></div>'
  +'<div class="us-line">'+(all?"":"No all-models reading yet, so there is no gap to show. ")+'The line is the straight run to the weekly limit: 13, 26, 39, 52, 65, 81, 99.</div></div>';
 const jobCard='<div class="card"><h5>Day-job share</h5><div class="m">Kept for your job, never used by the office</div>'
  +'<div class="us-pair"><div><b>'+TOKENS.dayJob+'%</b><span>PER WEEKDAY</span></div><div><b>'+job+'%</b><span>RESERVED SO FAR ('+jobDays+' of '+TOKENS.dayJobDays+' WEEKDAYS)</span></div></div>'
  +'<div class="us-line"><b>Reserved, not for the office.</b> The office\'s own line is separate: '+esc(TOKENS.officeLine)+'.</div></div>';
 return'<h3 style="margin-top:6px">USAGE · THIS WEEK\'S PLAN</h3>'+light+'<div class="grid2">'+ration+jobCard+'</div>'
  +'<div class="grid2" style="margin-top:12px">'+usageRulesCard(U&&typeof U==="object"?U.rules:null)+usagePacerCard(U&&typeof U==="object"?U.pacer:null)+'</div>'
  +'<h3>BOTH POOLS</h3><div class="grid2">'+usagePoolCard("All models","The weekly pool the line is for",all,nowMs)+usagePoolCard("Fable","Its own weekly pool, read from screenshots",fable,nowMs)+'</div>'}
function renderUsage(){const v=$("v-usage");if(!v)return;
 let h;try{h=usageHTML(EXTRA&&EXTRA.usage,Date.now())}catch(e){h=usageHTML(null,Date.now())} // odd data never blanks the tab
 v.innerHTML=h}
