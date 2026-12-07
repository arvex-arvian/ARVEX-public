"use strict";
// HQ's EARN tab, the parts drawn from hq-extra.json (#1125): the real earning tracks (cards.earnings) and platforms
// (cards.accounts) that scripts/hq_data_cards.py reads from the earning docs, and INBOX's waiting-on-you rows.
// Every name goes through esc(); hq-earn.js puts these sections between v13's forecast ones.
// hq-extra.json's earning parts, or null when the file hasn't loaded (EARN then shows v13's examples, tagged)
function earnReal(X){
 const c=X&&X.cards,e=c&&c.earnings;if(!e||typeof e!=="object")return null;
 const a=c.accounts&&typeof c.accounts==="object"?c.accounts:{},m=ageMin(X.updated_at);
 const tracks=(Array.isArray(e.track_names)?e.track_names:[]).filter(n=>typeof n==="string"&&n.trim());
 const platforms=(Array.isArray(a.platforms)?a.platforms:[]).filter(p=>p&&typeof p.name==="string"&&p.name.trim());
 return{usd:num(e.usd),measured:e.measured===true,tracks,platforms,live:platforms.filter(p=>p.status==="LIVE").length,
  age:m,old:m===null||m>=TOKENS.earnAmberMin}}
// "updated 12 min ago", amber once the file is over 3 hours old (or has no time)
const earnAge=r=>'<span class="earn-age" style="color:'+(r.old?"#ffb86b":"var(--dim)")+'">updated '+esc(agoText(r.age))+(r.old?" · old data":"")+'</span>';
// a section heading with its age under it
const earnSec=(t,r,sub,tags)=>qsec(t,(sub?sub+" · ":"")+earnAge(r),tags);
// what was earned: MEASURED only when the sales feed says so; until then NOT CONNECTED, and never blank or NaN
function earnedTile(r){
 const v=r?Math.round(r.usd*100)/100:0;
 return'<div><b>US$'+esc(v.toLocaleString("en-US"))+'</b><span>EARNED SO FAR</span>'+qtg(r&&r.measured?"MEASURED":"NOT CONNECTED")+'</div>'}
// the tiles only real data has: tracks, platforms live and what waits on Dilshan
function earnKpis(r,wait){
 return'<div><b>'+r.tracks.length+'</b><span>EARNING TRACKS</span></div><div><b>'+r.live+' of '+r.platforms.length+'</b><span>PLATFORMS LIVE</span></div>'
  +(wait?'<div><b>'+wait.length+'</b><span>WAITING ON YOU</span></div>':"")}
function earnTracks(r){
 return earnSec("YOUR EARNING TRACKS",r,"From the earning proposal")+'<div class="card">'+(r.tracks.length?r.tracks.map(n=>'<div class="row"><div class="n"><b>'+esc(n)+'</b></div></div>').join("")
  :'<div style="font-size:13px;color:var(--dim)">No earning tracks in the earning docs.</div>')+'</div>'}
function earnAccounts(r){
 return earnSec("ACCOUNT PROGRESS",r,r.live+" of "+r.platforms.length+" live")+'<div class="card">'+(r.platforms.length?r.platforms.map(p=>'<div class="row"><div class="n"><b>'+esc(p.name)+'</b></div>'+(p.status==="LIVE"?pill("active","LIVE"):pill("wait","IN PLAN"))+'</div>').join("")
  :'<div style="font-size:13px;color:var(--dim)">No platforms in the earning docs.</div>')+'</div>'}
// INBOX's own rows (inboxRows), less the ones ticked there; null when there is no real inbox
function earnWaitRows(X,td){const rows=inboxRows(X);return rows?rows.filter(r=>!(td&&td[r.k])):null}
function earnWaiting(X,r,rows){
 const sub="Tickets labelled waiting-on-dilshan, as on INBOX",head=r?earnSec("WAITING ON YOU",r,sub):qsec("WAITING ON YOU",rows?sub:null,rows?"":qtg("NOT CONNECTED"));
 if(!rows)return head+'<div class="card" style="font-size:13px;color:var(--dim)">'+(X&&X.inbox_error?"Can't reach Gitea right now.":"The inbox isn't connected yet.")+' INBOX has the full list.</div>';
 return head+'<div class="card">'+(X.inbox_error?'<div style="font-size:12px;color:#ffb86b">Can\'t reach Gitea: these are the last ones seen.</div>':"")
  +(rows.length?rows.map(w=>'<div class="row"><div class="n">'+w.text+'<small>'+esc(w.group)+'</small></div></div>').join(""):'<div style="font-size:13px;color:var(--dim)">Nothing is waiting on you.</div>')+'</div>'}
