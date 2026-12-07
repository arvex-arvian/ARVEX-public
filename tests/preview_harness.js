// Drives web/phone/preview.js (#1052) in node with a tiny fake DOM; usage: node preview_harness.js <path to preview.js>
// Opens a Short, taps B, sends a note, and prints what was fetched (url, method, auth header, body) as JSON.
"use strict";
class El { constructor(t){this.tag=t;this.children=[];this.textContent="";this.hidden=false;this.disabled=false;this.className="";this.dataset={};this.attrs={};this.value="";
  this.classList={add:(c)=>{this.className+=" "+c},remove(){},toggle(){}};this.l={};}
 appendChild(k){this.children.push(k);return k} removeChild(k){this.children=this.children.filter(c=>c!==k)} get firstChild(){return this.children[0]}
 addEventListener(e,f){this.l[e]=f} setAttribute(k,v){this.attrs[k]=v} removeAttribute(k){delete this.attrs[k]} }
globalThis.window=globalThis;
for(const part of ["preview-lines.js","preview-view.js","preview-media.js"]) require(require("path").join(require("path").dirname(process.argv[2]),part));  // #1783 parts
require(process.argv[2]);
const els={}; const $=id=>(els[id]||=new El("div"));
const calls=[];
const SHORT={id:"2026-10-28-tea",channel:"no channel",topic:"tea",choice:null,changes:0,video:true,captions:null,
 options:{A:{hook:"Hook A",title:"Title A"},B:{hook:"Hook B",title:"Title B"},C:{hook:"<b>x</b>",title:"Title C"}},
 script:{hook:"Hook A",point:["One."],end_line:"End."},credits:[],ai_label:"Made with AI help.",
 full_video:{link:"https://youtu.be/dQw4w9WgXcQ",long_at:"Sat 07 Nov, 11:00",blocker:null},
 pinned_comment:"Which one?\nComment GUIDE for the free step-by-step."};
const timers=[]; const runTimers=()=>timers.splice(0).forEach(f=>f());
const p=ArvexPreview.create({byId:$,createElement:t=>new El(t),getToken:()=>"tok",setTimeout:(f)=>{timers.push(f);return 1},
 createObjectURL:()=>"blob:x",revokeObjectURL(){},
 fetch:async(url,o)=>{ o=o||{}; calls.push({url,method:o.method||"GET",auth:(o.headers||{}).Authorization,body:o.body||null});
   if(url.endsWith("/video")) return {ok:true,status:200,blob:async()=>"blob"};
   if(o.method==="POST"){ if(url.endsWith("/choice")) SHORT.choice=JSON.parse(o.body).choice;
     return {ok:true,status:200,json:async()=>({ok:true,said:"Option B it is."})}; }
   return {ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(SHORT))}; }});
const tick=()=>new Promise(r=>setTimeout(r,5));
(async()=>{
 if(ArvexPreview.idFromHash("#short=../x")!==""||ArvexPreview.idFromHash("#short=2026-10-28-tea")!=="2026-10-28-tea") throw "hash";
 if(p.open("../../etc")) throw "bad id opened";
 p.open("2026-10-28-tea"); await tick(); await tick();
 const tiles=$("pv-options").children; if(tiles.length!==3) throw "tiles "+tiles.length;
 if(tiles[2].children[1].children[1].textContent!=="<b>x</b>") throw "text";
 if($("pv-strip").textContent!=="Pick A, B or C") throw "strip "+$("pv-strip").textContent;
 if($("pv-player").src!=="blob:x"||$("pv-player").muted!==true||$("pv-player").autoplay!==false) throw "video";
 if($("pv-full").hidden!==false||$("pv-full-text").textContent!=="Full video: https://youtu.be/dQw4w9WgXcQ · long video public Sat 07 Nov, 11:00") throw "full video "+$("pv-full-text").textContent;
 for(const [full,hidden,text] of [[{link:null,long_at:"",blocker:"upload the long video first"},false,"Can't be approved yet: upload the long video first."],[null,true,null]]){
   const other={}; const $2=id=>(other[id]||=new El("div"));  // a second page, so the calls above stay as they were
   const q=ArvexPreview.create({byId:$2,createElement:t=>new El(t),getToken:()=>"tok",setTimeout(){return 1},createObjectURL:()=>"blob:y",revokeObjectURL(){},
     fetch:async(url)=>url.endsWith("/video")?{ok:true,status:200,blob:async()=>"b"}:{ok:true,status:200,json:async()=>({...SHORT,full_video:full})}});
   q.open("2026-10-28-tea"); await tick(); await tick();
   if($2("pv-full").hidden!==hidden||(text&&$2("pv-full-text").textContent!==text)||(text&&$2("pv-full-copy").hidden!==true)) throw "full video state "+$2("pv-full-text").textContent;
   // #1123: any other Short shows its whole pinned comment, GUIDE line and all; a cut shows only its own box
   if($2("pv-pin").hidden!==!hidden||(hidden&&$2("pv-pin-text").textContent!==SHORT.pinned_comment)) throw "pinned comment "+$2("pv-pin-text").textContent;
 }
 if($("pv-pin").hidden!==true) throw "a cut also showed the pinned comment box";
 tiles[1].l.click(); await tick(); await tick();
 if($("pv-strip").textContent!=="Picked B · not approved yet") throw "picked "+$("pv-strip").textContent;
 $("pv-note").value="funnier please"; if(await p.sendNote()!==null) throw "a note within 2 s of a pick was sent";
 runTimers();  // the 2 s gap is over
 $("pv-note").value="x".repeat(501); await p.sendNote();
 $("pv-note").value="funnier please"; await p.sendNote(); await tick();
 console.log(JSON.stringify(calls));
})().catch(e=>{console.error("FAIL",e);process.exit(1)});
