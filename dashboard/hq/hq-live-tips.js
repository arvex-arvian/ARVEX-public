"use strict";
// Exact numbers on LIVE's bars (#1125), as the old /office/ page had: each bar names its number in data-tip, and one
// box (hq-tabs.css's .hr-tip look) shows it, following a mouse or after a tap on a phone until the next tap elsewhere.
// liveBars: hq-core's wvbars with that tip on each bar. rows: [{v, lab, tip}]; lab and tip are plain text.
const liveBars=(title,meta,rows,col)=>{const m=Math.max(0,...rows.map(r=>num(r.v)))||1;
 return '<div class="card"><h5>'+title+'</h5><div class="m">'+meta+'</div><div style="display:flex;align-items:flex-end;gap:3px;height:110px">'
 +rows.map(r=>'<i role="img" aria-label="'+esc(r.tip)+'" data-tip="'+esc(r.tip)+'" style="flex:1;min-width:0;height:'+Math.max(2,100*num(r.v)/m)+'%;background:'+col+';border-radius:3px 3px 0 0"></i>').join("")
 +'</div><div style="display:flex;gap:3px;font-size:9px;color:var(--dim);margin-top:4px">'+rows.map(r=>'<span style="flex:1;min-width:0;text-align:center;overflow:hidden">'+esc(r.lab)+'</span>').join("")+'</div></div>'};
let liveTipEl=null;
function liveTip(e,text){
 if(!liveTipEl){if(!text)return;liveTipEl=document.createElement("div");liveTipEl.className="hr-tip lv-tip";document.body.appendChild(liveTipEl)}
 if(!e||!text){liveTipEl.style.display="none";return}
 liveTipEl.textContent=text;liveTipEl.style.display="block";
 const w=liveTipEl.offsetWidth,h=liveTipEl.offsetHeight;
 liveTipEl.style.left=Math.max(8,Math.min(innerWidth-w-8,e.clientX+14))+"px";
 liveTipEl.style.top=Math.max(8,Math.min(innerHeight-h-8,e.clientY-h-10))+"px"}
// set up once on #v-live: its bars are redrawn on each reload, the listeners stay
function liveTipsInit(root){
 const bar=e=>{const b=e.target&&e.target.closest?e.target.closest("[data-tip]"):null;return b&&root.contains(b)?b:null};
 root.addEventListener("pointermove",e=>{if(e.pointerType==="mouse"){const b=bar(e);liveTip(e,b&&b.dataset.tip)}});
 root.addEventListener("pointerleave",e=>{if(e.pointerType==="mouse")liveTip(null)});
 root.addEventListener("scroll",()=>liveTip(null),{passive:true});
 document.addEventListener("pointerdown",e=>{const b=bar(e);liveTip(e,b&&b.dataset.tip)})}
