// Drives the Short preview's script lines (#1108) in node with a tiny fake DOM; usage: node preview_speakers_harness.js
// <path to preview.js>. Opens one dialogue Short with labels, one with none and one with too few, and prints each
// line's own text and its children (tag, text) as JSON.
"use strict";
class El { constructor(t){this.tag=t;this.children=[];this.textContent="";this.hidden=false;this.className="";this.dataset={};this.attrs={};
  this.classList={add(){},remove(){},toggle(){}};this.l={};}
 appendChild(k){this.children.push(k);return k} removeChild(k){this.children=this.children.filter(c=>c!==k)} get firstChild(){return this.children[0]}
 addEventListener(e,f){this.l[e]=f} setAttribute(k,v){this.attrs[k]=v} removeAttribute(k){delete this.attrs[k]} }
globalThis.window=globalThis;
const path=require("path");
for(const part of ["preview-lines.js","preview-view.js","preview-media.js"]) require(path.join(path.dirname(process.argv[2]),part));
require(process.argv[2]);
const SHORT={id:"2026-10-28-tea",channel:"byte",topic:"phishing",choice:null,changes:0,video:false,captions:null,
 options:null,credits:[],ai_label:"Made with AI tools.",full_video:null,pinned_comment:null,
 script:{hook:"Got a parcel text?",point:["<i>Click</i>"],end_line:"Stay safe.",speakers:null}};
const tick=()=>new Promise(r=>setTimeout(r,5));
async function shown(speakers){
  const els={}; const $=id=>(els[id]||=new El("div"));
  const page=ArvexPreview.create({byId:$,createElement:t=>new El(t),getToken:()=>"tok",setTimeout(){return 1},
    createObjectURL:()=>"blob:x",revokeObjectURL(){},
    fetch:async()=>({ok:true,status:200,json:async()=>({...SHORT,script:{...SHORT.script,speakers}})})});
  page.open("2026-10-28-tea"); await tick(); await tick();
  return $("pv-script").children.map(p=>({text:p.textContent,kids:p.children.map(k=>[k.tag,k.textContent])}));
}
(async()=>{
  const out={labelled:await shown(["BYTE","<b>","BYTE"]),none:await shown(null),short:await shown(["BYTE","HACKER"])};
  console.log(JSON.stringify(out));
})().catch(e=>{console.error("FAIL",e);process.exit(1)});
