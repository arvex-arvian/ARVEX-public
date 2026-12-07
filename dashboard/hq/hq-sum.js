"use strict";
// HQ's SUMMARY tab (moved from hq.js, #1712).
// SUMMARY (#1187): per department, from the office data's tickets and runs. Working and waiting are jobs from
// officeCounts, the same numbers MAP and TEAM show (#1192).
function sumCounts(D){const out={};RG.forEach(r=>{out[r[0]]={roles:r[3].length,w:0,q:0,runs:0,active:0,tickets:0}});if(!D)return out;
 const oc=officeCounts(D);RG.forEach(r=>{out[r[0]].w=oc.byDept[r[0]].w;out[r[0]].q=oc.byDept[r[0]].q});
 (D.working_now||[]).forEach(w=>{const g=w&&runState(w)&&roleDept(w.role);if(g){out[g].runs++;if(runState(w)==="w")out[g].active++}});
 (D.tickets||[]).forEach(t=>{new Set((t.working||[]).map(roleDept).filter(Boolean)).forEach(g=>{out[g].tickets++})});
 return out}
function sumHTML(D){const c=sumCounts(D),t=officeTotals(D);
 return '<div style="font-size:12px;color:var(--dim);margin:0 0 10px">'+(D?'From the office data, '+esc(agoText(ageMin(D.generated_at)))+' · '+(D.tickets||[]).length+' open tickets · '+(t.working+t.waiting)+' runs ('+t.working+' in progress)'+estTag(t)
  :(failed?"Can't reach the office data.":"Loading the office data…")+' The counts show once it loads.')+'</div><div class="g">'+DEPTS.map(d=>{const x=c[d.n];
  return '<div class="c" style="--c:'+d.c+'"><b style="letter-spacing:.14em">'+esc(d.n)+'</b><div style="color:var(--dim);font-size:12px;margin-top:4px">'+x.roles+' roles · '+x.w+' working · '+x.q+' waiting</div><div style="color:var(--dim);font-size:12px;margin-top:2px">'+x.runs+' runs ('+x.active+' in progress) · '+x.tickets+' tickets</div><div class="bar"><i style="width:'+Math.min(100,Math.round(100*(x.w+x.q)/x.roles))+'%"></i></div></div>'}).join("")+'</div>'}
function renderSum(){SUM.innerHTML=sumHTML(DATA)}
