"use strict";
// HQ's INBOX tab and the hq-extra.json loader it shares with CARDS (moved from hq.js, #1712).
// INBOX, VIDEOS and TREE have no office data yet: v13's example content, labelled EXAMPLE DATA
// INBOX (#1185) now reads the open Gitea tickets labelled waiting-on-dilshan from ../office/hq-extra.json
// (scripts/hq_data.py); without that file it keeps v13's example items and the tag. A tick only hides an item here.
let TD={},EXTRA=null;
const EXTRA_URL="../office/hq-extra.json";
const INB_GROUPS=["PRESS SUBMIT","APPROVE LOOKS","TYPE PASSWORD-CODE","DECIDE","DISCUSS LATER"];
const INB=[["PRESS SUBMIT","Account signup is filled in. Press Submit in tab X.","laptop · signup tab"],["APPROVE LOOKS","Profile image options (2-3 choices)","preview page"],["APPROVE LOOKS","Veo video batch 3 looks","preview page"],["TYPE A PASSWORD OR CODE","Enter the verification code when the signup asks","laptop · signup tab"],["DECIDE","Pick the domain name for the ARVEX site","discuss"],["DISCUSS LATER","Decide a second earning channel","later"],["DISCUSS LATER","Upgrade the face to the full ARVEX particle code","later"]];
// the repo's web address from data.json (settings.web and repo), never a fixed host; "" before the office data
function repoWeb(){const D=DATA||{},s=D.settings||{},web=String(s.web||D.web||"").replace(/\/+$/,""),repo=String(D.repo||s.repo||"");return web&&repo?web+"/"+repo:""}
// hq-extra.json's inbox -> rows to draw, or null when there is no real inbox (file missing, or Gitea was down)
function inboxRows(X){
 if(!X||!Array.isArray(X.inbox))return null;const base=repoWeb();
 return X.inbox.filter(t=>t&&Number.isInteger(Number(t.number))&&Number(t.number)>0).map(t=>({k:"g"+Number(t.number),group:INB_GROUPS.includes(t.group)?t.group:"DECIDE",
  text:lnk(base?base+"/issues/"+Number(t.number):"",'#'+esc(Number(t.number))+' '+esc(t.title)),sub:"Gitea ticket"+(ageMin(t.updated_at)===null?"":" · updated "+esc(agoText(ageMin(t.updated_at))))}))}
// hq-extra.json's answered_waiting (#1484): tickets still labelled waiting-on-dilshan that Dilshan already answered.
// They are not "waiting on you", so they sit under their own heading and never count in the badge.
const ANSWERED_HEAD="ANSWERED – NOT PASSED ON";
function answeredView(X){
 if(!X||!Array.isArray(X.inbox)||!Array.isArray(X.answered_waiting))return"";const base=repoWeb();
 const rows=X.answered_waiting.filter(t=>t&&Number.isInteger(Number(t.number))&&Number(t.number)>0);if(!rows.length)return"";
 return '<h3>'+esc(ANSWERED_HEAD)+'</h3>'+rows.map(t=>'<div class="row"><div class="n">'+lnk(base?base+"/issues/"+Number(t.number):"",'#'+esc(Number(t.number))+' '+esc(t.title))
  +'<small style="display:block;color:var(--dim);font-size:11px;margin-top:2px">You answered'+(ageMin(t.answered_at)===null?"":" "+esc(agoText(ageMin(t.answered_at))))+' · not passed to its thread yet</small></div></div>').join("")}
function todoView(X,td){
 const real=inboxRows(X),rows=real||INB.map((t,i)=>({k:"i"+i,group:t[0],text:t[1],sub:t[2]})),open=rows.filter(r=>!td[r.k]).length;
 const groups=real?INB_GROUPS.filter(g=>rows.some(r=>r.group===g)):[...new Set(rows.map(r=>r.group))];
 const down=real&&X.inbox_error,lastOk=down?ageMin(X.inbox_last_ok):null; // Gitea is down: these rows are the last real inbox
 const head=real?'<span class="ex" style="background:#7cc4ff">GITEA</span><div style="font-size:13px;color:var(--dim);margin:8px 0 0">'+(down?"Can't reach Gitea · last seen "+(lastOk===null?"a while ago":esc(agoText(lastOk)))+" · ":"")+open+' waiting on you · tickets labelled waiting-on-dilshan'+(down?"":' · updated '+esc(agoText(ageMin(X.updated_at))))+'</div>'
  :EX+'<div style="font-size:13px;color:var(--dim);margin:8px 0 0">'+(X&&X.inbox_error?"Can't reach Gitea right now. ":"")+open+' waiting on you</div>';
 return{open,html:head+(real&&!rows.length?'<div class="row"><div class="n">Nothing is waiting on you.</div></div>':"")+groups.map(g=>'<h3>'+esc(g)+'</h3>'+rows.filter(r=>r.group===g).map(r=>'<label class="td'+(td[r.k]?" done":"")+'"><input type="checkbox" data-k="'+esc(r.k)+'" '+(td[r.k]?"checked":"")+'><span>'+r.text+'<small style="display:block;color:var(--dim);font-size:11px;margin-top:2px">'+r.sub+'</small></span></label>').join("")).join("")+answeredView(X)}}
// A tick belongs to one stay in the inbox: when a real, fresh list no longer holds a g<n> item, forget its key, so the
// ticket shows unticked if it comes back (#1190). Example items (i<n>) and a stale copy (Gitea down) never clear.
function pruneTicks(X,td){
 const rows=inboxRows(X);if(!rows||X.inbox_error)return false;const keep=new Set(rows.map(r=>r.k));let changed=false;
 for(const k of Object.keys(td))if(/^g\d+$/.test(k)&&!keep.has(k)){delete td[k];changed=true}
 return changed}
function renderTodo(){const v=todoView(EXTRA,TD),bt=document.querySelector('#tabs button[data-t=todo]');bt.innerHTML='INBOX'+(v.open?' <span class="pill p-wait" style="margin-left:4px">'+v.open+'</span>':'');
 $("v-todo").innerHTML=v.html;renderEarn(); // EARN lists the same rows (#1125)
 $("v-todo").querySelectorAll("input").forEach(i=>i.onchange=()=>{TD[i.dataset.k]=i.checked;try{localStorage.setItem("todo",JSON.stringify(TD))}catch(e){}renderTodo()})}
async function loadExtra(){try{const x=await getJSON(EXTRA_URL);if(x&&typeof x==="object"&&x.cards){EXTRA=x;renderUsage();OFF=offGroups(x);if(pruneTicks(x,TD)){try{localStorage.setItem("todo",JSON.stringify(TD))}catch(e){}}}}catch(e){/* missing: keep the last copy, or the examples */}
 mapStates();mapHud();kick();renderTodo();renderCards()}
