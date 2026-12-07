"use strict";
// HQ's GALLERY tab, part 2 of 2 (#2013): the room on the page, the photo picker, and walking by keys or drag.
// Only #gal-cam's transform changes per frame. The loop runs only while someone walks, and keys and drags count only
// while GALLERY is shown (galStart/galStop from showTab). Names go on plaques with textContent, never as HTML.
let galOn=false,galRaf=0,galLast=0,galGen=0,galSeen=false,galHintT=0,galDrag=null,galP=900,galCam=null,galMQ=null,galFrames=[];
const galPos={x:0,z:0,yaw:0},galVel={fwd:0,turn:0,strafe:0},galWant={fwd:0,turn:0,strafe:0},galHeld=new Set();
const galReduce=()=>!!(galMQ&&galMQ.matches);
const galCoarse=()=>typeof matchMedia==="function"&&matchMedia("(pointer: coarse)").matches;
const galEl=(tag,cls,parent)=>{const e=document.createElement(tag);if(cls)e.className=cls;parent.appendChild(e);return e};
const galBox=(e,w,h)=>{const W=w*GAL.px,H=h*GAL.px;e.style.width=W+"px";e.style.height=H+"px";e.style.marginLeft=-W/2+"px";e.style.marginTop=-H/2+"px"};
const galPlace=(e,x,y,z,rot)=>{e.style.transform="translate3d("+x*GAL.px+"px,"+-y*GAL.px+"px,"+z*GAL.px+"px) rotateY("+rot+"deg)"};

function galInit(){const v=$("v-gallery"),st=$("gal-stage"),R=GAL.room;galCam=$("gal-cam");
 galMQ=typeof matchMedia==="function"?matchMedia("(prefers-reduced-motion: reduce)"):null;
 galWalls(R).forEach(wl=>{const e=galEl("div","gal-wall",galCam);galBox(e,wl.len,R.h);galPlace(e,wl.cx,R.h/2,wl.cz,wl.rotY)});
 const fl=galEl("div","gal-floor",galCam);galBox(fl,R.w,R.d);fl.style.transform="rotateX(90deg)";
 const ce=galEl("div","gal-ceil",galCam);galBox(ce,R.w,R.d);ce.style.transform="translate3d(0,"+-R.h*GAL.px+"px,0) rotateX(-90deg)";
 Object.assign(galPos,GAL.start);galGhosts();galHud(null);galState("empty");
 const ua=String(navigator.userAgent||""),ios=/iPhone|iPad|iPod/.test(ua)||(navigator.maxTouchPoints>1&&/Macintosh/.test(ua));
 $("gal-pick-dir").hidden=!("webkitdirectory" in $("gal-dir"))||ios; // a whole folder on desktop Chrome; iPhone picks photos
 $("gal-pick").onclick=()=>$("gal-files").click();$("gal-pick-dir").onclick=()=>$("gal-dir").click();
 ["gal-files","gal-dir"].forEach(id=>{const i=$(id);i.onchange=()=>{const f=Array.from(i.files||[]);i.value="";
  galLoad(f).catch(e=>console.error("HQ gallery: hanging the photos failed:",e&&e.name))}}); // never the names
 $("gal-hint").textContent=galCoarse()?"drag to walk and turn":"↑↓ / W S walk · ← → / A D turn · O choose photos";
 st.addEventListener("pointerdown",galDown);st.addEventListener("pointermove",galMove);st.addEventListener("pointerup",galUp);st.addEventListener("pointercancel",galUp);
 addEventListener("keydown",galKeyDown);addEventListener("keyup",galKeyUp);addEventListener("blur",galLetGo);addEventListener("resize",galResize);
 document.addEventListener("visibilitychange",()=>{if(document.hidden)galLetGo()});
 addEventListener("pagehide",galReset); // the decoded photos go with the page; a restored page starts empty (#2202)
 v.addEventListener("animationend",e=>{if(e.target===st)v.classList.remove("gal-in")})}

// ---- the frames: a ghost outline, then a matte card while it decodes, then the photo in its frame and mat
function galFrame(slot,name,cls){const g=galEl("div","gal-hang "+cls,galCam),sp=galEl("i","gal-spot",g),pic=galEl("div","gal-pic",g),pl=galEl("div","gal-plaque",g);
 if(cls==="load")galEl("i","gal-sheen",pic);if(name===null)pl.hidden=true;else pl.textContent=name;
 galPlace(g,slot.x+slot.nx*GAL.inset,slot.y,slot.z+slot.nz*GAL.inset,slot.rotY);
 const f={g,sp,pic,pl,slot};const fit=galFit(4,3,slot.w,slot.h);galSize(f,fit.w,fit.h);galFrames.push(f);return f}
// the photo is pw x ph metres; the mat and the frame go round it, the spot of light on the wall above it
function galSize(f,pw,ph){const px=GAL.px,m=GAL.mat*Math.min(pw,ph),W=(pw+2*m+2*GAL.frame)*px,H=(ph+2*m+2*GAL.frame)*px,s=f.pic.style,l=f.sp.style;
 s.width=W+"px";s.height=H+"px";s.left=-W/2+"px";s.top=-H/2+"px";s.padding=m*px+"px";s.borderWidth=GAL.frame*px+"px";f.pl.style.top=H/2+"px";
 l.width=1.7*W+"px";l.left=-0.85*W+"px";l.top=-1.1*H+"px";l.height=1.2*H+"px"}
function galShow(f,c){const sh=f.pic.querySelector(".gal-sheen");if(sh)sh.remove();
 if(!c){f.g.className="gal-hang bad";return}
 const fit=galFit(c.width,c.height,f.slot.w,f.slot.h);c.className="gal-photo";f.pic.appendChild(c);galSize(f,fit.w,fit.h);f.g.className="gal-hang hung"}
// Leaving the page (#2202): photos still decoding are dropped, and a page restored from the back/forward cache shows the
// empty room with its ghost frames and choose buttons, not a blank room with an old count.
function galReset(){galGen++;galGhosts();galState("empty");galHud(null)}
function galClear(){galFrames.forEach(f=>{const c=f.pic.querySelector("canvas");if(c)c.width=c.height=0;f.g.remove()});galFrames=[]}
function galGhosts(){galClear();galLayout(GAL.ghosts).forEach(s=>galFrame(s,null,"ghost"))}
function galHud(s){$("gal-hud").textContent=galHudText(s)}
function galState(s){$("v-gallery").dataset.state=s}

// Choosing again starts over: the old frames go, and photos still decoding for the old choice are dropped.
async function galLoad(files){const pick=galAccept(files),gen=++galGen,max=galCoarse()?GAL.maxSidePhone:GAL.maxSide;
 const s={n:pick.keep.length,done:0,bad:0,skipped:pick.skipped,over:pick.over};
 if(!s.n){galGhosts();galState("empty");galHud(s);return}
 galClear();const frames=galLayout(s.n).map((slot,i)=>galFrame(slot,galName(pick.keep[i]),"load"));galState("loading");galHud(s);
 let next=0;const worker=async()=>{while(next<frames.length){const i=next++,c=await galDecode(pick.keep[i],max);
  if(gen!==galGen){if(c)c.width=c.height=0;return}
  galShow(frames[i],c);s.done++;if(!c)s.bad++;galHud(s)}};
 await Promise.all(Array.from({length:Math.min(GAL.decodeAtOnce,frames.length)},worker));
 if(gen===galGen)galState("room")}

// ---- walking
function galPaint(){if(galCam)galCam.style.transform="translateZ("+galP+"px) rotateY("+galPos.yaw+"deg) translate3d("+-galPos.x*GAL.px+"px,"+GAL.eye*GAL.px+"px,"+-galPos.z*GAL.px+"px)"}
function galResize(){if(!galOn)return;galP=Math.round(Math.max(innerWidth,innerHeight)/2/Math.tan(GAL.fov*Math.PI/360));$("gal-stage").style.perspective=galP+"px";galPaint()}
function galInputs(){const h=galHeld,d=galDrag;
 galWant.fwd=(h.has("fwd")?1:0)-(h.has("back")?1:0);galWant.turn=galReduce()?0:(h.has("right")?1:0)-(h.has("left")?1:0);
 if(d){galWant.fwd=galClamp(galWant.fwd-d.dy/GAL.dragPx,1);if(!galReduce())galWant.turn=galClamp(galWant.turn+d.dx/GAL.dragPx,1)}}
function galTick(now){galRaf=0;const dt=galLast?(now-galLast)/1000:0;galLast=now;galInputs();const r=galReduce()?0:GAL.ramp;
 galVel.fwd=galRamp(galVel.fwd,galWant.fwd,dt,r);galVel.turn=galRamp(galVel.turn,galWant.turn,dt,r);
 galStep(galPos,galVel,dt,GAL.room,galPos);galPaint();
 if(galOn&&(galVel.fwd||galVel.turn||galWant.fwd||galWant.turn))galRaf=requestAnimationFrame(galTick);else galLast=0}
function galKick(){if(galOn&&!galRaf)galRaf=requestAnimationFrame(galTick)}
function galNudge(){const h=$("gal-hint");h.classList.remove("dim");clearTimeout(galHintT);galHintT=setTimeout(()=>h.classList.add("dim"),GAL.hintAfter)}
function galLetGo(){galHeld.clear();galDrag=null;galKick()} // a key let go while the window was away doesn't keep walking
function galKeyDown(e){if(!galOn)return;const k=galKey(e);if(!k)return;e.preventDefault();galNudge();
 if(k==="pick"){if(!e.repeat)$("gal-files").click();return} // a key press counts as the user's own, so the picker opens
 if(galReduce()&&(k==="left"||k==="right")){if(!e.repeat){galPos.yaw=((galPos.yaw+(k==="right"?1:-1)*GAL.turnStepReduced)%360+360)%360;galPaint()}return}
 galHeld.add(k);galKick()}
function galKeyUp(e){const k=galKeyName(e);if(k&&galHeld.delete(k))galKick()}
// drag: up and down walk, left and right turn, more the further from where it started
function galDown(e){if(!galOn||e.button>0)return;galDrag={id:e.pointerId,x:e.clientX,y:e.clientY,dx:0,dy:0};
 try{e.currentTarget.setPointerCapture(e.pointerId)}catch(err){/* capture is optional */}galNudge()}
function galMove(e){const d=galDrag;if(!d||e.pointerId!==d.id)return;d.dx=e.clientX-d.x;d.dy=e.clientY-d.y;galKick()}
// with reduced motion a sideways drag turns one step when it ends, as the arrow keys do, never smoothly (#2202)
function galUp(e){const d=galDrag;if(!d||e.pointerId!==d.id)return;galDrag=null;
 if(galReduce()&&Math.abs(d.dx)>=GAL.dragPx/2){galPos.yaw=((galPos.yaw+Math.sign(d.dx)*GAL.turnStepReduced)%360+360)%360;galPaint()}
 galKick()}

function galStart(){galOn=true;galResize();if(!galSeen){galSeen=true;$("v-gallery").classList.add("gal-in")}galNudge()}
function galStop(){galOn=false;cancelAnimationFrame(galRaf);galRaf=0;galLast=0;galHeld.clear();galDrag=null;galVel.fwd=galVel.turn=0;clearTimeout(galHintT)}
