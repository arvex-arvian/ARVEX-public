// Drives web/phone/quick.js (#115) in node with a tiny fake DOM; usage: node quick_harness.js <path to quick.js>
// Taps Lock PC, then an app while the PC is busy, then pauses; prints the POST bodies as JSON.
"use strict";
class El { constructor(t){this.tag=t;this.children=[];this.textContent="";this.hidden=false;this.disabled=false;this.className="";this.dataset={};this.classList={add(){},remove(){},toggle(){}};this.l={};this.style={};}
 append(...k){this.children.push(...k)} replaceChildren(...k){this.children=[...k]} insertBefore(n){this.children.unshift(n)}
 addEventListener(e,f){this.l[e]=f} setAttribute(){} click(){this.l.click&&this.l.click()}
 all(){return this.children.flatMap(c=>[c,...c.all()])} querySelectorAll(s){const cls=s.replace(/^.*\./,"").split(" ")[0];return this.all().filter(c=>s==="button"?c.tag==="button":s==="img"?c.tag==="img":(c.className||"").includes(cls))} querySelector(s){return this.querySelectorAll(s)[0]} }
globalThis.window=globalThis;
for(const part of ["quick-lines.js","quick-views.js"]) require(require("path").join(require("path").dirname(process.argv[2]),part));  // #1783 parts
require(process.argv[2]);
const els={}; const $=id=>(els[id]||=new El("div"));
const posts=[]; let replies=[];
const q=ArvexQuick.create({byId:$,createElement:t=>new El(t),getToken:()=>"t",now:()=>0,
 fetch:async(url,o)=>{ if(o&&o.method==="POST"){posts.push(JSON.parse(o.body)); return replies.shift();}
   if(url==="/api/quick") return {ok:true,status:200,json:async()=>({paused:false,apps:["Spotify"],commands:[{id:"git status",label:"git status"}],projects:["ARVEX"]})};
   return {ok:true,status:200,blob:async()=>"blob"}; },
 setTimeout:()=>1,clearTimeout(){},setInterval:()=>7,clearInterval(){},createObjectURL:()=>"blob:x",revokeObjectURL(){}});
(async()=>{
 await q.open();
 const tiles=$("quick-body").children; if(tiles.length!==5) throw "tiles "+tiles.length;
 replies.push({ok:true,status:200,json:async()=>({status:"done",message:"Locking the PC."})});
 await tiles[4].l.click(); await new Promise(r=>setTimeout(r,5));
 if($("quick-strip").textContent!=="Locking the PC.") throw "strip "+$("quick-strip").textContent;
 $("quick-body").children[0].l.click(); // open app picker
 const row=$("quick-body").all().find(c=>c.className==="quick-row"); replies.push({ok:false,status:409});
 await row.l.click(); await new Promise(r=>setTimeout(r,5));
 if(!$("quick-strip").textContent.includes("busy")) throw "busy";
 q.setPaused(true); if($("quick-strip").textContent!==ArvexQuick.PAUSED_TEXT) throw "paused";
 console.log(JSON.stringify(posts));
})().catch(e=>{console.error("FAIL",e);process.exit(1)});
