"use strict";
// HQ's GALLERY tab, part 1 of 2 (#2013): the rules, no page needed (tests/hq_gallery_harness.js runs them in node).
// A walk-through white room with Dilshan's own photos on the walls, drawn with CSS 3D like the CARDS ring (no 3D
// library). Photos are decoded in the browser into <canvas> frames: no upload, no server route, no storage, and
// nothing is left after a reload. Never log a file name or a photo. The room itself is hq-gallery-room.js.

// Look-and-feel numbers (ui-designer, #2013). Room space is metres: x to the right, z towards the entrance (south),
// y up from the floor; the page draws 1 m as px pixels. fov is across the longer side of the screen (900px of
// perspective on a 1280-wide screen), so a phone held upright still sees the room.
const GAL={room:{w:12,d:8,h:3.2},eye:1.6,frameCentreY:1.55,maxFrameW:1.4,maxFrameH:1.1,gap:0.6,mat:0.08,frame:0.05,
 walk:1.4/* m/s */,turn:90/* °/s */,ramp:0.15/* s, 0 with reduced motion */,turnStepReduced:15/* ° */,wallMargin:0.4,
 fov:70,px:100,maxSide:1600,maxSidePhone:1024,max:24,ghosts:8,start:{x:0,z:3.2,yaw:0},
 maxDt:0.1/* s: a long gap between frames never jumps further than this */,dragPx:90/* px of drag for full speed */,
 inset:0.02/* m: frames hang this far off the wall */,decodeAtOnce:3,hintAfter:4000/* ms */};

// ---- choosing photos: jpg, png and webp only, by type or extension; sorted by name; the first GAL.max are hung
const GAL_TYPE=/^image\/(jpeg|png|webp)$/i,GAL_EXT=/\.(jpe?g|png|webp)$/i;
const galIsPhoto=f=>!!f&&(GAL_TYPE.test(String(f.type||""))||GAL_EXT.test(String(f.name||"")));
const galPath=f=>String(f.webkitRelativePath||f.name||"");
// {keep: the files to hang, in name order; skipped: not a photo; over: photos past the cap; total}
function galAccept(files){
 const all=Array.from(files||[]),ok=all.filter(galIsPhoto);
 ok.sort((a,b)=>galPath(a).localeCompare(galPath(b),undefined,{numeric:true,sensitivity:"base"}));
 return{keep:ok.slice(0,GAL.max),skipped:all.length-ok.length,over:Math.max(0,ok.length-GAL.max),total:all.length}}
// the plaque: the file name without its extension (and without the folder a folder pick adds)
const galName=f=>{const n=String(f&&f.name||"").replace(/\.[^.]*$/,"");return n||"untitled"};

// the HUD line: s = {n photos chosen, done, bad (can't open), skipped (not a photo), over (past the cap)}, or null
function galHudText(s){
 if(!s||!s.n)return"GALLERY · "+(s&&s.skipped?"NO JPG, PNG OR WEBP PHOTOS · "+s.skipped+" SKIPPED":"NO PHOTOS YET");
 const hung=s.n-s.bad,p=["GALLERY",s.done<s.n?"HANGING "+s.done+" OF "+s.n:hung+(hung===1?" PHOTO":" PHOTOS")];
 if(s.bad)p.push(s.bad+" CAN'T OPEN");if(s.skipped)p.push(s.skipped+" SKIPPED");if(s.over)p.push(s.over+" OVER THE "+GAL.max+" LIMIT");
 return p.join(" · ")}

// ---- the room: four walls, walked clockwise from the far (north) wall. along = left to right seen from inside,
// rotY turns a frame's face into the room (CSS rotateY, degrees).
function galWalls(room){const w=room.w,d=room.d;
 return[{len:w,cx:0,cz:-d/2,ax:1,az:0,nx:0,nz:1,rotY:0},{len:d,cx:w/2,cz:0,ax:0,az:1,nx:-1,nz:0,rotY:-90},
  {len:w,cx:0,cz:d/2,ax:-1,az:0,nx:0,nz:-1,rotY:180},{len:d,cx:-w/2,cz:0,ax:0,az:-1,nx:1,nz:0,rotY:90}]}
// n frames shared out by wall length (largest remainder; a tie goes to the earlier wall)
function galShares(n,lens){const all=lens.reduce((a,b)=>a+b,0),raw=lens.map(l=>n*l/all),out=raw.map(Math.floor);
 let left=n-out.reduce((a,b)=>a+b,0);const order=raw.map((r,i)=>[r-out[i],i]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]);
 for(let k=0;left>0;k++,left--)out[order[k][1]]++;return out}
// Slot[] {wall, x, y, z, w, h, rotY, nx, nz}: the centre of each frame and the box its photo fits in. Evenly spaced on
// each wall, half a step from each corner, never wider than a step minus the gap.
function galLayout(n,room){room=room||GAL.room;n=Math.max(0,Math.min(GAL.max,Math.floor(num(n))));
 const walls=galWalls(room),shares=galShares(n,walls.map(w=>w.len)),slots=[];
 walls.forEach((wl,k)=>{const c=shares[k];if(!c)return;const step=wl.len/c;
  const w=Math.min(GAL.maxFrameW,step-GAL.gap),h=Math.min(GAL.maxFrameH,room.h-GAL.frameCentreY-0.5);
  for(let i=0;i<c;i++){const s=-wl.len/2+(i+0.5)*step;
   slots.push({wall:k,x:wl.cx+wl.ax*s,y:GAL.frameCentreY,z:wl.cz+wl.az*s,w,h,rotY:wl.rotY,nx:wl.nx,nz:wl.nz})}});
 return slots}
// a photo of pw x ph pixels in a box of bw x bh metres, aspect ratio kept, leaving room for the mat on every side
function galFit(pw,ph,bw,bh){pw=num(pw);ph=num(ph);if(!(pw>0&&ph>0))return{w:bw/(1+2*GAL.mat),h:bh/(1+2*GAL.mat)};
 const s=Math.min(bw/pw,bh/ph)/(1+2*GAL.mat);return{w:pw*s,h:ph*s}}

// ---- walking: pos {x, z, yaw (degrees, 0 = facing the far wall, clockwise)}, input {fwd, turn, strafe} in -1..1.
// Writes into out (the frame loop passes the same object every frame) and never leaves the walls' margin.
const galClamp=(v,m)=>Math.max(-m,Math.min(m,v));
function galStep(pos,input,dt,room,out){room=room||GAL.room;out=out||{};dt=Math.max(0,Math.min(GAL.maxDt,num(dt)));
 const fwd=galClamp(num(input.fwd),1)*GAL.walk*dt,side=galClamp(num(input.strafe),1)*GAL.walk*dt;
 const yaw=num(pos.yaw)+galClamp(num(input.turn),1)*GAL.turn*dt,r=yaw*Math.PI/180,sin=Math.sin(r),cos=Math.cos(r);
 out.x=galClamp(num(pos.x)+sin*fwd+cos*side,room.w/2-GAL.wallMargin);
 out.z=galClamp(num(pos.z)-cos*fwd+sin*side,room.d/2-GAL.wallMargin);
 out.yaw=(yaw%360+360)%360;return out}
// speed eases towards what the keys or the drag ask for over `ramp` seconds (0: at once)
function galRamp(cur,want,dt,ramp){if(!(ramp>0))return want;const s=Math.max(0,num(dt))/ramp;
 return cur<want?Math.min(want,cur+s):Math.max(want,cur-s)}

// ---- keys: arrows or WASD walk and turn, O chooses photos. Never while typing, never with Ctrl, Alt or Cmd held.
const GAL_KEYS={ArrowUp:"fwd",w:"fwd",ArrowDown:"back",s:"back",ArrowLeft:"left",a:"left",ArrowRight:"right",d:"right",o:"pick"};
const galKeyName=e=>{const k=String(e&&e.key||"");return GAL_KEYS[k.length===1?k.toLowerCase():k]||null};
function galKey(e){if(!e||e.ctrlKey||e.metaKey||e.altKey)return null;const t=e.target||{};
 if(/^(INPUT|TEXTAREA|SELECT)$/.test(String(t.tagName||""))||t.isContentEditable)return null;return galKeyName(e)}

// ---- one photo -> a <canvas> no larger than maxSide, or null when it can't be read. Decoded in this browser only;
// the bitmap is closed once drawn. Where createImageBitmap can't read it (older iPhone Safari) an <img> reads it
// from a blob: URL that is revoked straight after: the only blob: URL the gallery makes.
async function galDecode(file,maxSide){let src=null,url="";
 try{
  if(typeof createImageBitmap==="function")try{src=await createImageBitmap(file)}catch(e){src=null}
  if(!src){url=URL.createObjectURL(file);const img=new Image();img.src=url;await img.decode();src=img}
  const w=src.naturalWidth||src.width,h=src.naturalHeight||src.height;if(!(w>0&&h>0))return null;
  const k=Math.min(1,maxSide/Math.max(w,h)),c=document.createElement("canvas");
  c.width=Math.max(1,Math.round(w*k));c.height=Math.max(1,Math.round(h*k));
  const g=c.getContext("2d");if(!g)return null;g.drawImage(src,0,0,c.width,c.height);return c}
 catch(e){return null} // not a picture after all, or blocked: the frame says it can't open it
 finally{if(src&&typeof src.close==="function")src.close();if(url)URL.revokeObjectURL(url)}}
