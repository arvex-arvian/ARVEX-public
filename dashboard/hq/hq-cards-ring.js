"use strict";
// HQ's CARDS tab, part 2 of 2: the ring's motion, drag, keys and panel (moved from hq.js, #1712).
// ---- CARDS ring motion (#1194): drag or swipe with momentum, snap to the nearest card, click or keys to step.
// crPos is a float: card i sits at s=i-crPos (wrapped round the ring), s=0 is the front, s<0 the right side.
let crCards=[],crCam=null,crRaf=0,crPos=8,crLast=8,crMode="rest",crAnim=null,crDrag=null,crMoved=0,crRestAt=-1e9,crPanel=-1,crPanelFrom=null;
const CR={STEP:26,R:820,STEPS:6,MOVE:560,HOLD:200,LEAD:1300,FROM:8,FADE:900};CR.END=CR.LEAD+CR.STEPS*(CR.MOVE+CR.HOLD);
const crReduce=()=>typeof matchMedia==="function"&&matchMedia("(prefers-reduced-motion: reduce)").matches;
const crEase=r=>r<.5?4*r*r*r:1-Math.pow(-2*r+2,3)/2;   // the ring's own easing
const crEaseOut=r=>1-Math.pow(1-r,3);                   // after a fling, so the momentum carries on smoothly
const crN=()=>crCards.length||MODS.length;
const crWrap=s=>{const N=crN();return((s+N/2)%N+N)%N-N/2};
function crFront(){const N=crN();return((Math.round(crPos)%N)+N)%N}
const crPx=()=>Math.max(120,Math.min(260,(typeof innerWidth==="number"?innerWidth:1200)*.42)); // pixels dragged per card
function crInit(){const ring=$("cr-ring"),st=$("cr-stage");crCam=$("cr-cam");
 crCards=MODS.map((m,i)=>{const c=document.createElement("div");c.className="cr-card";c.dataset.i=String(i);ring.appendChild(c);return c});
 $("cr-rp").onclick=crStart;$("cr-prev").onclick=()=>crStep(1);$("cr-next").onclick=()=>crStep(-1);
 $("cr-x").onclick=crClose;$("cr-scrim").onclick=e=>{if(e.target===$("cr-scrim"))crClose()};
 st.addEventListener("pointerdown",crDown);st.addEventListener("pointermove",crMove);st.addEventListener("pointerup",crUp);st.addEventListener("pointercancel",crUp);
 ring.addEventListener("click",crClick);addEventListener("keydown",crKey);
 // hand gestures (hq-hand.js, #1218): swipe steps the ring, a five-finger pinch picks the front card, an open hand expands it
 globalThis.HQ_CARDS={on:()=>$("v-cards").style.display==="block",step:crStep,isOpen:()=>crPanel>=0,close:crClose,
  pick:on=>{const f=crFront();crCards.forEach((c,i)=>c.classList.toggle("hand-pick",!!on&&i===f))},
  open:()=>crOpen(crFront())}}
function renderCards(){if(EXTRA)renderTodo(); // the inbox links need data.json's web address, which may come later
 if(!crCards.length)return;const ms=cardMods(DATA,EXTRA),live=ms.filter(m=>m[9]===true).length;ms.forEach((m,i)=>{crCards[i].innerHTML=cardHTML(m)});
 $("cr-hud").innerHTML='HQ<br><b>STATUS</b> '+(DATA&&{paused:"PAUSED",busy:"WORKING"}[officeState()]||"OPERATIONAL")+'<br><b>OFFICE</b> '+Object.keys(ROLE_GROUP).length+' ROLES<br><b>DATA</b> '+(live?(DATA?"OFFICE":"REPO")+" · "+live+" OF "+MODS.length+" CARDS LIVE":"PLACEHOLDER");
 if(crPanel>=0)$("cr-pc").innerHTML=crPanelHTML(crPanel);
 crPaint(performance.now(),0,crMode!=="rest")} // the new faces get their styles now, even when the ring is at rest
function crAt(ms){if(crReduce())return CR.STEPS;if(ms<CR.LEAD)return 0;const t=ms-CR.LEAD,k=Math.floor(t/(CR.MOVE+CR.HOLD));if(k>=CR.STEPS)return CR.STEPS;
 return k+crEase(Math.min(1,(t-k*(CR.MOVE+CR.HOLD))/CR.MOVE))}
// One frame. Blur only while moving (and at most 1px on side cards at rest); the settled front card has no filter at
// all, so its text is drawn sharp. The camera drift fades out once the ring rests, then the loop stops.
function crPaint(now,amp,moving){if(!crCam)return;const v=Math.abs(crPos-crLast);crLast=crPos;
 crCam.style.transform='translateZ(-'+(CR.R-120)+'px) rotateX(-10deg) rotateY('+(Math.sin(now/2600)*3*amp).toFixed(3)+'deg)';
 crCards.forEach((c,i)=>{const s=crWrap(i-crPos),as=Math.abs(s),vis=as<3.4;c.style.display=vis?"block":"none";if(!vis)return;
  const front=Math.max(0,1-as),settled=!moving&&as<.15;
  c.style.transform='rotateY('+(-s*CR.STEP).toFixed(3)+'deg) translateZ('+CR.R+'px) scale('+(1+.12*front).toFixed(4)+')';c.style.zIndex=Math.round(100-as*10);
  const face=c.querySelector(".cr-face");if(!face)return;
  const blur=(as<.5?0:Math.min(1,(as-.5)*.4))+(moving?Math.min(2,v*40):0),br=1+.25*front;
  face.style.opacity=(1-Math.min(1,as/3.4)*.7).toFixed(3);
  face.style.filter=settled||(blur<.05&&br<1.005)?"none":((blur>=.05?"blur("+blur.toFixed(2)+"px) ":"")+(br>=1.005?"brightness("+br.toFixed(2)+")":"")).trim();
  face.style.setProperty("--sh",(-60+120*(((-crPos)%1+1)%1)).toFixed(1)+"%");
  c.classList.toggle("sel",settled)})}
function crRest(now){crMode="rest";crAnim=null;crRestAt=now}
function crFrame(now){crRaf=0;
 if(crMode==="intro"){const ms=now-crAnim.t0;if(crReduce()||ms>=CR.END){crPos=CR.FROM-CR.STEPS;crRest(now)}else crPos=CR.FROM-crAt(ms)}
 else if(crMode==="tween"){const r=crAnim.dur>0?Math.min(1,(now-crAnim.t0)/crAnim.dur):1;crPos=crAnim.a+(crAnim.b-crAnim.a)*crAnim.f(r);if(r>=1){crPos=crAnim.b;crRest(now)}}
 const moving=crMode!=="rest",amp=crReduce()?0:moving?1:Math.max(0,1-(now-crRestAt)/CR.FADE);
 crPaint(now,amp,moving);
 if(moving||amp>0)crRaf=requestAnimationFrame(crFrame)}
function crKick(){if(!crRaf)crRaf=requestAnimationFrame(crFrame)}
function crGo(b,fling){if(crMode==="drag")return;const d=Math.abs(b-crPos);
 crMode="tween";crAnim={a:crPos,b,t0:performance.now(),f:fling?crEaseOut:crEase,dur:crReduce()||d<1e-3?0:Math.min(1000,CR.MOVE*(.6+.4*Math.min(3,d)))};crKick()}
const crGoal=()=>Math.round(crMode==="tween"?crAnim.b:crPos);
function crStep(d){if(crPanel<0)crGo(crGoal()+d)}   // d=-1 brings the right-hand card to the front
function crTo(i){const g=crGoal();crGo(g+Math.round(crWrap(i-g)))}
function crDown(e){if(crPanel>=0||e.button>0)return;if(e.pointerType==="mouse"&&e.preventDefault)e.preventDefault(); // no text selection or link drag
 crMoved=0;crDrag={id:e.pointerId,x:e.clientX,y:e.clientY,p0:crPos,on:false,hist:[]}}
function crMove(e){const d=crDrag;if(!d||e.pointerId!==d.id)return;const dx=e.clientX-d.x,dy=e.clientY-d.y,t=e.timeStamp||performance.now();
 if(!d.on){if(Math.abs(dy)>10&&Math.abs(dy)>Math.abs(dx)){crDrag=null;return} // an up/down move: leave it to the page
  if(Math.abs(dx)<8)return;
  d.on=true;crMoved=1;d.x=e.clientX;d.p0=crPos;crMode="drag";crAnim=null;
  try{e.currentTarget&&e.currentTarget.setPointerCapture&&e.currentTarget.setPointerCapture(e.pointerId)}catch(err){/* capture is optional */}}
 crPos=d.p0+(e.clientX-d.x)/crPx();d.hist.push([t,e.clientX]);if(d.hist.length>6)d.hist.shift();crKick()}
function crUp(e){const d=crDrag;if(!d||e.pointerId!==d.id)return;crDrag=null;if(!d.on)return;
 const h=d.hist,a=h[0],b=h[h.length-1],t=e.timeStamp||performance.now(),dt=a&&b?b[0]-a[0]:0;
 const raw=dt>=8&&t-b[0]<120&&e.type!=="pointercancel"?(b[1]-a[1])/dt/crPx():0,vel=Math.max(-.008,Math.min(.008,raw)); // cards per ms
 const proj=crPos+(crReduce()?0:vel*300),tgt=Math.round(Math.max(d.p0-4,Math.min(d.p0+4,proj)));
 crMode="rest";crGo(tgt,true)}
function crClick(e){if(crMoved){crMoved=0;if(e.preventDefault)e.preventDefault();return}
 const c=e.target&&e.target.closest?e.target.closest(".cr-card"):null;if(!c)return;const i=+c.dataset.i,a=e.target.closest("a");
 const atFront=i===crFront()&&(crMode==="rest"||Math.abs(crGoal()-crPos)<.5);
 if(atFront){if(!a)crOpen(i);return}          // a link on the front card just opens
 if(a&&e.preventDefault)e.preventDefault();crTo(i)}
function crKey(e){if($("v-cards").style.display!=="block")return;
 if(crPanel>=0){if(e.key==="Escape"){e.preventDefault();crClose()}return}
 const tag=e.target&&e.target.tagName;if(/^(INPUT|TEXTAREA|SELECT)$/.test(tag||""))return;
 if(e.key==="ArrowRight"){e.preventDefault();crStep(-1)}else if(e.key==="ArrowLeft"){e.preventDefault();crStep(1)}
 else if((e.key==="Enter"||e.key===" ")&&tag!=="BUTTON"&&tag!=="A"){e.preventDefault();crOpen(crFront())}}
function crOpen(i){if(i<0||i>=crN())return;crPanel=i;crCards.forEach(c=>c.classList.remove("hand-pick"));crPanelFrom=document.activeElement;$("cr-pc").innerHTML=crPanelHTML(i);
 const p=$("cr-panel"),s=$("cr-scrim");s.hidden=false;p.scrollTop=0;p.classList.remove("open");void p.offsetWidth;p.classList.add("open");$("cr-x").focus({preventScroll:true})}
function crClose(){if(crPanel<0)return;crPanel=-1;$("cr-scrim").hidden=true;$("cr-panel").classList.remove("open");
 if(crPanelFrom&&crPanelFrom.focus)crPanelFrom.focus({preventScroll:true});crPanelFrom=null}
function crStart(){cancelAnimationFrame(crRaf);crRaf=0;crDrag=null;crMode="intro";crAnim={t0:performance.now()};crPos=crLast=CR.FROM;crKick()}
function crStop(){cancelAnimationFrame(crRaf);crRaf=0;crDrag=null;crClose()}
