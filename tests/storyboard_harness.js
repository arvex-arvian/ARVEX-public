// Drives the storyboard part of web/phone/preview.js (#1064) in node with a tiny fake DOM; usage:
// node storyboard_harness.js <path to preview.js>. Opens a storyboard Short, taps OK (the PC answers 409: it changed),
// and prints what was fetched (url, method, auth header, body) and what the page showed, as JSON.
"use strict";
class El { constructor(t){this.tag=t;this.children=[];this.textContent="";this.hidden=false;this.disabled=false;this.className="";this.dataset={};this.attrs={};this.value="";
  this.classList={add:(c)=>{this.className+=" "+c},remove(){},toggle(){}};this.l={};}
 appendChild(k){this.children.push(k);return k} removeChild(k){this.children=this.children.filter(c=>c!==k)} get firstChild(){return this.children[0]}
 addEventListener(e,f){this.l[e]=f} setAttribute(k,v){this.attrs[k]=v} removeAttribute(k){delete this.attrs[k]} }
globalThis.window=globalThis;
for(const part of ["preview-lines.js","preview-view.js","preview-media.js"]) require(require("path").join(require("path").dirname(process.argv[2]),part));  // #1783 parts
require(process.argv[2]);
const els={}; const $=id=>(els[id]||=new El("div"));
const calls=[]; let revoked=0;
const SHORT={id:"2026-10-29-tea",channel:"byte",topic:"tea",choice:null,changes:0,video:false,captions:null,options:null,
 script:{hook:"Hook",point:["One."],end_line:"End."},credits:[],ai_label:"Made with AI help.",
 storyboard:{state:"waiting",fingerprint:"f".repeat(64),shots:[
  {n:1,line:"<b>Hook</b>",prompt:"A cat. Camera: static. It sits. About 8 seconds.",still:true},
  {n:2,line:"One.",prompt:"A desk. Camera: pan. Slowly. About 8 seconds.",still:false}]}};
const p=ArvexPreview.create({byId:$,createElement:t=>new El(t),getToken:()=>"tok",setTimeout:()=>1,
 createObjectURL:()=>"blob:still",revokeObjectURL(){revoked++},
 fetch:async(url,o)=>{ o=o||{}; calls.push({url,method:o.method||"GET",auth:(o.headers||{}).Authorization,body:o.body||null});
   if(url.includes("/stills/")) return {ok:true,status:200,blob:async()=>"png"};
   if(o.method==="POST") return {ok:false,status:409,json:async()=>({ok:false,error:"It changed. Reload and check again."})};
   return {ok:true,status:200,json:async()=>JSON.parse(JSON.stringify(SHORT))}; }});
const tick=()=>new Promise(r=>setTimeout(r,5));
(async()=>{
 p.open("2026-10-29-tea"); await tick(); await tick();
 const box=$("pv-storyboard"); const shots=box.children.filter(c=>c.className==="pv-shot");
 const button=box.children.find(c=>c.tag==="button");
 const shown={strip:$("pv-strip").textContent,options:$("pv-options").children.length,hidden:box.hidden,shots:shots.length,
  line:shots[0].children[1].textContent,prompt:shots[0].children[2].textContent,still:shots[0].children[0].src||"",
  stillHidden:shots[1].children[0].hidden,button:button&&button.textContent};
 button.l.click(); await tick(); await tick();
 shown.after=$("pv-strip").textContent;
 p.close(); shown.revoked=revoked;
 console.log(JSON.stringify({calls,shown}));
})().catch(e=>{console.error("FAIL",e);process.exit(1)});
