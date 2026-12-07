const DATA=[
 ["EARNINGS","$0.00","to date · goal $500",[2,3,2,4,3,5,4]],
 ["VIDEOS","14","Shorts posted",[3,4,6,5,7,6,8]],
 ["TICKETS","38","open in Gitea",[8,7,7,6,5,6,4]],
 ["USAGE","12%","weekly · plan 8%",[1,2,3,4,5,6,7]],
 ["CALENDAR","3","today",[2,5,3,2,4,3,1]],
 ["RUNNERS","2 / 2","online",[5,5,6,5,6,6,6]],
 ["REPORTS","2 Nov","latest daily",[3,3,4,4,5,5,6]],
 ["ACCOUNTS","9","linked",[4,4,4,5,5,5,5]],
 ["OFFICE","ON","Sonnet · slow",[6,5,4,4,3,3,2]]
];
const N=DATA.length;
function spark(vals){const m=Math.max(...vals);return vals.map(v=>`<i style="height:${(v/m)*100}%"></i>`).join("")}

class Stage{
  constructor(sec){
    this.sec=sec;this.el=sec.querySelector(".stage");this.mode=this.el.dataset.mode;
    this.pos=0;this.sel=false;this.exp=false;this.timers=[];
    this.el.innerHTML=`<div class="hud"><img alt="" src="${K.swipe}"><span>ready</span></div><div class="track"></div>
      <div class="big"></div><div class="dot"></div>
      <svg class="ringp" viewBox="0 0 64 64"><circle cx="32" cy="32" r="28"/></svg><div class="hint">← → swipe · S select · E expand</div>`;
    this.track=this.el.querySelector(".track");this.big=this.el.querySelector(".big");
    this.hud=this.el.querySelector(".hud");this.dot=this.el.querySelector(".dot");this.ring=this.el.querySelector(".ringp");
    this.cards=DATA.map(d=>{const c=document.createElement("div");c.className="card";
      c.innerHTML=`<span class="k">${d[0]}</span><span class="v">${d[1]}</span><span class="s">${d[2]}</span><span class="bars">${spark(d[3])}</span>`;
      this.track.append(c);return c});
    const pads=sec.querySelector(".pads");
    const P=[["swipe","Swipe left","←",()=>this.swipe(-1)],["swipe","Swipe right","→",()=>this.swipe(1)],
      [this.mode==="C"?"swipe":"pinch",this.mode==="C"?"Hold still":"Pinch","S",()=>this.select()],
      ["open",this.mode==="C"?"Push open hand":"Open hand","E",()=>this.expand()]];
    P.forEach(([img,label,key,fn])=>{const b=document.createElement("button");b.type="button";b.className="pad";
      b.innerHTML=`<img alt="" src="${K[img]}">${label} <kbd>${key}</kbd>`;b.onclick=()=>{this.stopDemo();fn()};pads.append(b)});
    const play=document.createElement("button");play.type="button";play.className="pad play";play.textContent="▶ Play demo";
    play.onclick=()=>this.demo();pads.append(play);
    this.el.tabIndex=0;
    this.el.addEventListener("keydown",e=>{const m={ArrowLeft:()=>this.swipe(-1),ArrowRight:()=>this.swipe(1),s:()=>this.select(),e:()=>this.expand(),Escape:()=>this.reset()}[e.key];if(m){e.preventDefault();this.stopDemo();m()}});
    this.drag();
    if(this.mode==="B"){this.range=sec.querySelector("#handB");this.range.max=(N-1)*100;
      this.range.oninput=()=>{this.stopDemo();this.follow(this.range.value/100)};this.range.onchange=()=>this.snap()}
    this.layout();
  }
  say(img,text){this.hud.querySelector("img").src=K[img];this.hud.querySelector("span").textContent=text}
  layout(live){
    const narrow=this.el.clientWidth<520, gap=narrow?92:130;
    this.cards.forEach((c,i)=>{const o=i-this.pos,a=Math.abs(o);
      let t;
      if(this.mode==="B") t=`translateX(${o*gap}px) translateZ(${-a*60}px) rotateY(${-o*18}deg)`;
      else t=`translateX(${o*gap}px) translateZ(${-a*90}px) rotateY(${Math.max(-50,Math.min(50,-o*32))}deg)`;
      if(this.sel&&i===Math.round(this.pos)) t+=` translateZ(90px) translateY(-6px)`;
      c.style.transform=t;c.style.opacity=a>3.2?0:1;c.style.zIndex=100-Math.round(a*10);
      c.style.transition=live?"none":"";
      c.classList.toggle("sel",this.sel&&i===Math.round(this.pos))});
    this.el.classList.toggle("dimmed",this.sel);
  }
  swipe(d){
    if(this.exp){return}
    if(this.sel){this.sel=false}
    const n=Math.max(0,Math.min(N-1,Math.round(this.pos)+d));
    this.pos=n;this.say("swipe",d<0?"swipe left":"swipe right");
    if(this.range)this.range.value=n*100;
    this.layout();
  }
  follow(p){if(this.exp)return;this.sel=false;this.pos=p;this.say("swipe","following hand");
    this.dot.style.opacity=1;this.dot.style.left=(10+80*p/(N-1))+"%";this.layout(true)}
  snap(){this.pos=Math.round(this.pos);if(this.range)this.range.value=this.pos*100;this.dot.style.opacity=0;this.layout()}
  select(){
    if(this.exp){if(this.mode!=="C"){this.collapse()}return}
    this.pos=Math.round(this.pos);
    if(this.mode==="C"){
      this.say("swipe","holding still…");this.ring.style.opacity=1;const c=this.ring.querySelector("circle");
      c.style.transition="none";c.style.strokeDashoffset=176;c.getBoundingClientRect();
      c.style.transition="stroke-dashoffset 1s linear";c.style.strokeDashoffset=0;
      this.later(()=>{this.ring.style.opacity=0;this.sel=true;this.say("swipe","selected");this.layout()},1000);
      return;
    }
    this.sel=!this.sel;this.say("pinch",this.sel?"pinch · selected":"pinch · released");this.layout();
  }
  expand(){
    if(this.exp)return;
    if(!this.sel){this.sel=true;this.layout()}
    const d=DATA[this.pos];
    this.big.innerHTML=`<span class="eyebrow">${d[0]}</span><h3>${d[1]} <span class="muted" style="font-size:14px;font-family:var(--body)">${d[2]}</span></h3>
      <div class="row"><div><small>today</small><b>${d[3][6]}</b></div><div><small>7-day high</small><b>${Math.max(...d[3])}</b></div><div><small>7-day low</small><b>${Math.min(...d[3])}</b></div></div>
      <svg viewBox="0 0 300 70" preserveAspectRatio="none" aria-hidden="true"><polyline fill="none" stroke="#43e0ff" stroke-width="2" points="${d[3].map((v,i)=>`${i*50},${64-v/Math.max(...d[3])*56}`).join(" ")}"/></svg>`;
    this.exp=true;this.say("open",this.mode==="C"?"push · expanded":"open hand · expanded");
    if(this.mode==="C"){this.el.classList.add("zooming");this.later(()=>this.big.classList.add("on"),300)}
    else this.big.classList.add("on");
  }
  collapse(){this.exp=false;this.big.classList.remove("on");this.el.classList.remove("zooming");this.sel=false;
    this.say("pinch","closed");this.layout()}
  reset(){if(this.exp)this.collapse();this.sel=false;this.layout()}
  drag(){
    let x0=null,p0=0;
    this.el.addEventListener("pointerdown",e=>{if(this.exp){if(e.target.closest(".big")){this.stopDemo();this.mode==="C"?(this.collapse(),this.say("swipe","pulled back · closed")):this.collapse()}return}
      this.stopDemo();x0=e.clientX;p0=this.pos;this.el.setPointerCapture(e.pointerId)});
    this.el.addEventListener("pointermove",e=>{if(x0===null)return;const dx=e.clientX-x0;
      if(this.mode==="B"){this.follow(Math.max(0,Math.min(N-1,p0-dx/110)))}});
    this.el.addEventListener("pointerup",e=>{if(x0===null)return;const dx=e.clientX-x0;x0=null;
      if(this.mode==="B"){this.snap();return}
      if(Math.abs(dx)>40)this.swipe(dx<0?1:-1);else this.select()});
  }
  later(f,ms){this.timers.push(setTimeout(f,ms))}
  stopDemo(){this.timers.forEach(clearTimeout);this.timers=[]}
  demo(){
    this.stopDemo();this.reset();this.pos=0;if(this.range)this.range.value=0;this.layout();
    let t=500;const at=(ms,f)=>{t+=ms;this.later(f,t)};
    if(this.mode==="B"){for(let k=1;k<=24;k++)at(55,()=>this.follow(k*3/24));at(250,()=>this.snap())}
    else{at(0,()=>this.swipe(1));at(700,()=>this.swipe(1));at(700,()=>this.swipe(1))}
    at(900,()=>this.select());
    at(this.mode==="C"?1600:900,()=>this.expand());
    at(2200,()=>this.collapse());
  }
}
const stages=[...document.querySelectorAll(".opt")].map(s=>new Stage(s));
addEventListener("resize",()=>stages.forEach(s=>s.layout()));
setTimeout(()=>stages[0].demo(),600);
