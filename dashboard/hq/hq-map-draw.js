"use strict";
// HQ's MAP tab, part 2 of 3: drawing a group, its worker swarms and the ARVEX face (moved from hq.js, #1712).
function drawHub(h){
 const dim=focus>=0&&focus!==h.i?.25:1,hot=(hover&&hover.hub===h)||focus===h.i,c=h.d.c,big=focus===h.i;
 const[hx,hy]=T(h.x,h.y);
 // branches as light beams with travelling light pulses (working brighter and faster, waiting gold)
 nodes.filter(n=>n.hub===h).forEach(n=>{const p=n.par?T(n.par.x,n.par.y):[hx,hy],[x,y]=T(n.x,n.y),st=(n.j||n.par.j).st||"d",sat=!n.j;
  const base=st==="w"?"200,245,255":st==="q"?"255,215,150":"127,228,255",la=(st==="d"?(hot?.4:.2):(hot?.75:.5))*(sat?.6:1)*dim;
  g.globalCompositeOperation="lighter";
  g.strokeStyle="rgba("+base+","+la*.22+")";g.lineWidth=(big&&!sat?7:4.5);g.beginPath();g.moveTo(p[0],p[1]);g.lineTo(x,y);g.stroke();
  g.strokeStyle="rgba("+base+","+la+")";g.lineWidth=big&&!sat?1.6:1;g.stroke();
  const sp=st==="w"?.7:.25,f=(FT*sp+n.ph)%1,tl=st==="w"?.22:.14,f0=Math.max(0,f-tl);
  const px=p[0]+(x-p[0])*f,py=p[1]+(y-p[1])*f,qx=p[0]+(x-p[0])*f0,qy=p[1]+(y-p[1])*f0;
  const cg=g.createLinearGradient(qx,qy,px,py);cg.addColorStop(0,"rgba("+base+",0)");cg.addColorStop(1,st==="d"?col(c,.85*dim):"rgba(255,255,255,"+(.95*dim)+")");
  g.strokeStyle=cg;g.lineWidth=st==="w"?2.4:1.8;g.lineCap="round";g.beginPath();g.moveTo(qx,qy);g.lineTo(px,py);g.stroke();g.lineCap="butt";
  g.globalCompositeOperation="source-over";
  const r=n.j?(big?15:3.6):2.2;
  if(n.j){orb(x,y,r*(hot&&!big?1.15:1),st,dim,n.ph,big);
   if(big){g.textAlign="center";g.fillStyle="#04203a";g.font="700 11px sans-serif";g.fillText(n.j.name[0].toUpperCase(),x,y+4);
    g.fillStyle="#eefbff";g.font="600 11px 'Segoe UI',sans-serif";g.fillText(n.j.name,x,y+r+14);
    g.fillStyle=st==="w"?"#bff6ff":st==="q"?"#ffc96b":"rgba(159,243,255,.55)";g.font="9px Consolas,monospace";g.fillText(ST[st],x,y+r+26);
    if(n.j.status!=="Not started"){g.fillStyle=n.j.status==="Live"?"#9be28b":"#f9a88a";g.beginPath();g.arc(x+r+3,y-r+3,3.5,0,6.28);g.fill()}}
   drawSwarm(n,h,x,y,r,dim);
   if(hiRole===n.j){const pr=reduce?.5:.5+.5*Math.sin(FT*5);g.strokeStyle="rgba(255,225,160,"+(.95*Math.max(dim,.6))+")";g.lineWidth=2;g.shadowColor="#ffe1a0";g.shadowBlur=12;
    g.beginPath();g.arc(x,y,r+6+pr*4,0,6.283);g.stroke();g.shadowBlur=0}}
  else{g.fillStyle="rgba(190,235,255,"+((hot?.7:.45)*dim*(st==="d"?.7:1))+")";g.beginPath();g.arc(x,y,r,0,6.28);g.fill()}
  n.sx=x;n.sy=y;n.sr=Math.max(r,9)});
 // group hub: glass ring with a slow light sweep and a dashed outer ring
 const rr=14*Math.min(zoom,1.4);
 g.globalCompositeOperation="lighter";
 const hg=g.createRadialGradient(hx,hy,2,hx,hy,rr*2.6);hg.addColorStop(0,col(c,.35*dim));hg.addColorStop(1,col(c,0));g.fillStyle=hg;g.beginPath();g.arc(hx,hy,rr*2.6,0,6.283);g.fill();
 g.globalCompositeOperation="source-over";
 const gb=g.createRadialGradient(hx-rr*.4,hy-rr*.5,1,hx,hy,rr);gb.addColorStop(0,"rgba(200,240,255,"+.28*dim+")");gb.addColorStop(.6,col(c,.12*dim));gb.addColorStop(1,"rgba(8,35,80,"+.55*dim+")");
 g.fillStyle=gb;g.beginPath();g.arc(hx,hy,rr,0,6.283);g.fill();
 g.strokeStyle=col(c,.9*dim);g.lineWidth=1.5;g.stroke();
 g.strokeStyle="rgba(220,245,255,"+.35*dim+")";g.lineWidth=1;g.beginPath();g.arc(hx,hy,rr-3,0,6.283);g.stroke();
 g.setLineDash([2,5]);g.strokeStyle="rgba(127,228,255,"+.3*dim+")";g.beginPath();g.arc(hx,hy,rr+7,FT*.15,FT*.15+6.283);g.stroke();g.setLineDash([]);
 const sa=reduce?-.8:FT*.9+h.i*1.3;g.lineCap="round";
 for(let s=0;s<8;s++){g.strokeStyle="rgba(240,252,255,"+(.75*(s+1)/8*dim)+")";g.lineWidth=2;g.beginPath();g.arc(hx,hy,rr+3,sa+s*.1,sa+s*.1+.11);g.stroke()}
 g.lineCap="butt";
 g.fillStyle=col(c,dim);g.beginPath();g.arc(hx,hy,4,0,6.28);g.fill();
 g.fillStyle="rgba(255,255,255,"+.8*dim+")";g.beginPath();g.arc(hx,hy,1.6,0,6.28);g.fill();
 // labels (v13 positions and font) with an icy glow, and the group's working / waiting / idle counts
 const[lx,ly]=T(h.lx,h.ly);g.textAlign="center";
 g.font=(hot?"600 ":"500 ")+Math.max(13,Math.min(W,H)*.022)*Math.min(zoom,1.3)+"px Cinzel,Georgia,serif";
 g.shadowColor=hot?c:"rgba(120,220,255,.9)";g.shadowBlur=14*dim;g.fillStyle=hot?c:col("#eefbff",.9*dim);g.fillText(h.d.n.split("").join(" "),lx,ly);g.shadowBlur=0;
 g.fillStyle="rgba(159,243,255,"+.6*dim+")";g.font="10px Consolas,monospace";
 if(W>=600)g.fillText(h.d.sub,lx,ly+16);
 const cn=h.d.cnt,nar=W<600,yy=ly+(nar?15:30);g.font="9px Consolas,monospace";
 const parts=[[nar?"●"+cn.w:cn.w+" WORKING","rgba(200,245,255,"+dim+")"],[nar?"●"+cn.q:cn.q+" WAITING","rgba(255,201,107,"+dim+")"],[nar?"●"+cn.d:cn.d+" IDLE","rgba(159,243,255,"+.5*dim+")"]];
 const gap=g.measureText("  ").width,wd=parts.map(p=>g.measureText(p[0]).width),ow=h.d.off?gap+g.measureText("OFF").width:0;let xx=lx-(wd.reduce((a,b)=>a+b,0)+gap*2+ow)/2;g.textAlign="left";
 parts.forEach((p,k)=>{g.fillStyle=p[1];g.fillText(p[0],xx,yy);xx+=wd[k]+gap});
 if(h.d.off){g.fillStyle="rgba(255,138,122,"+dim+")";g.fillText("OFF",xx,yy);
  if(hot){g.textAlign="center";g.fillStyle="rgba(255,201,107,"+dim+")";g.fillText("turned off on Gitea: Dilshan turns it on",lx,yy+13);g.fillStyle="rgba(159,243,255,"+.7*dim+")";g.fillText(h.d.off.join(", "),lx,yy+25)}}
 g.textAlign="center";
 h.sx=hx;h.sy=hy;h.slx=lx;h.sly=ly}

// Option A, Swarm (#1193): every job on a role is a particle orbiting its orb, working bright and fast, waiting dim
// amber and slow; tight around the orb in the overview, spread out (one after another) when its group is open.
// Swarms slow down near the mouse. Reduced motion: still, and spread at once.
const SHELL=[6,10,14,18,22,26,30,34];
function shellOf(k){let s=0,c=0;while(s<SHELL.length-1&&k>=c+SHELL[s]){c+=SHELL[s];s++}return[s,k-c,SHELL[s]]}
const EX_MS=560,clamp01=v=>v<0?0:v>1?1:(v||0);
function exP(h,k,m){if(reduce)return h.exW;const t=performance.now()-h.exT0,st=Math.min(40,700/Math.max(1,m));
 return h.exW?ease(clamp01((t-k*st)/EX_MS)):1-ease(clamp01((t-(m-1-k)*st*.5)/(EX_MS*.75)))}
function drawSwarm(n,h,x,y,r,dim){const w=n.j.work||[],m=w.length;if(!m)return;
 g.globalCompositeOperation="lighter";
 w.forEach((it,k)=>{const p=exP(h,k,m),[s,ks,cap]=shellOf(k),wk=it.st==="w";
  const rad=r+(4+s*3)*(1-p)+(12+s*9)*p,sp=(wk?1.25:.22)*(s%2?-1:1)*(nearRole===n.j?.1:1);it.ang=(it.ang||0)+DT*sp;
  const a=(it.i*.618%1)*.6+ks/cap*6.283+it.ang,px=x+Math.cos(a)*rad,py=y+Math.sin(a)*rad*(.8+.2*p);
  const pr=(wk?2.1:1.25)*(1+p*.7),al=Math.min(1,(wk?.95:.5)*dim*(hiTip===it?1.4:1)),gr=pr*(wk?5:3.5);
  const gl=g.createRadialGradient(px,py,0,px,py,gr);gl.addColorStop(0,wk?"rgba(220,250,255,"+.55*al+")":"rgba(255,201,107,"+.4*al+")");gl.addColorStop(1,"rgba(0,0,0,0)");
  g.fillStyle=gl;g.beginPath();g.arc(px,py,gr,0,6.283);g.fill();
  g.fillStyle=wk?"rgba(255,255,255,"+al+")":"rgba(255,215,150,"+al+")";g.beginPath();g.arc(px,py,pr,0,6.283);g.fill();
  if(hiTip===it){g.strokeStyle="rgba(255,225,160,.95)";g.lineWidth=1.2;g.beginPath();g.arc(px,py,pr+4,0,6.283);g.stroke()}
  it.sx=px;it.sy=py;PICK.push({it,x:px,y:py,r:Math.max(7,pr+4)})});
 g.globalCompositeOperation="source-over"}

// ARVEX face: v13's drawing; its clock is FT so reduced motion holds it still
let faceXY=[0,0];
const BLUE="74,168,255",ORG="255,155,61",MIST=[];for(let i=0;i<110;i++)MIST.push({x:(Math.random()-.5)*.5,p:Math.random(),s:.05+Math.random()*.08});
function drawFace(cx,cy,R){
 const hw=.36*R,top=cy-.62*R,hh=.9*R,hc=top+hh*.5,t2=FT;
 const half=v=>hw*Math.sqrt(Math.max(0,1-v*v))*(v>0?1-.22*v:1);
 g.save();g.lineCap="round";
 g.setLineDash([3,5]);g.lineWidth=1;for(let i=0;i<7;i++){g.strokeStyle="rgba("+BLUE+","+(.2-i*.02)+")";g.beginPath();g.arc(cx,hc+.1*R,R*(.52+i*.1)+Math.sin(t2*.8+i)*2,0,6.283);g.stroke()}g.setLineDash([]);
 MIST.forEach(m=>{if(!reduce)m.p=(m.p+m.s*.016)%1;const y=top-m.p*.55*R,x=cx+m.x*R*(1-m.p*.4)+Math.sin(t2+m.x*9)*2;g.fillStyle="rgba(150,210,255,"+(1-m.p)*.8+")";g.fillRect(x,y,1.6,1.6)});
 g.save();g.beginPath();for(let i=0;i<=60;i++){const v=-1+2*i/60,y=hc+v*hh/2;g.lineTo(cx+half(v),y)}for(let i=60;i>=0;i--){const v=-1+2*i/60,y=hc+v*hh/2;g.lineTo(cx-half(v),y)}g.closePath();g.clip();
 for(let i=0;i<30;i++){const v=-.95+i*.062,y=hc+v*hh/2,w=half(v),face=v>-.18&&v<.55;g.beginPath();
  for(let k=0;k<=24;k++){const u=-1+2*k/24,x=cx+u*w;let off=Math.sin(u*5+t2*1.4+v*9)*(face?1.8:.9)*R/90;if(face)off-=Math.exp(-(u*u)/.03)*Math.exp(-((v-.12)*(v-.12))/.02)*R*.09;k?g.lineTo(x,y+off):g.moveTo(x,y+off)}
  g.strokeStyle=face?"rgba("+ORG+","+(.75-Math.abs(v-.2)*.5)+")":"rgba("+BLUE+",.5)";g.lineWidth=1;g.stroke()}
 g.restore();
 g.shadowColor="rgba("+BLUE+",1)";g.shadowBlur=12;g.strokeStyle="rgba(110,190,255,.95)";g.lineWidth=2.2;g.beginPath();
 for(let i=0;i<=60;i++){const v=-1+2*i/60;const x=cx+half(v),y=hc+v*hh/2;i?g.lineTo(x,y):g.moveTo(x,y)}g.stroke();g.beginPath();
 for(let i=0;i<=60;i++){const v=-1+2*i/60;const x=cx-half(v),y=hc+v*hh/2;i?g.lineTo(x,y):g.moveTo(x,y)}g.stroke();g.shadowBlur=0;
 const ch=hc+hh/2,sh=cy+.8*R;g.strokeStyle="rgba("+BLUE+",.8)";g.lineWidth=1.8;
 [-1,1].forEach(sd=>{g.beginPath();g.moveTo(cx+sd*.17*R,ch-.03*R);g.quadraticCurveTo(cx+sd*.17*R,ch+.18*R,cx+sd*.5*R,ch+.24*R);g.quadraticCurveTo(cx+sd*.8*R,ch+.3*R,cx+sd*.9*R,sh);g.stroke()});
 for(let i=1;i<7;i++){g.strokeStyle="rgba("+BLUE+","+(.28-i*.03)+")";g.beginPath();g.moveTo(cx-.3*R-i*.08*R,ch+.3*R+i*.07*R);g.quadraticCurveTo(cx,ch+.18*R+i*.1*R,cx+.3*R+i*.08*R,ch+.3*R+i*.07*R);g.stroke()}
 const oy=ch+.34*R;g.strokeStyle="rgba(255,190,90,.9)";g.lineWidth=1.3;g.beginPath();g.moveTo(cx,ch+.02*R);
 for(let i=1;i<=6;i++)g.lineTo(cx+(i%2?1:-1)*(3+Math.sin(t2*5+i)*3)*R/90,ch+.02*R+i*(oy-ch-.02*R)/6);g.stroke();
 for(let i=0;i<70;i++){const a=i*2.4,r=Math.sqrt(i/70)*.07*R;g.fillStyle="rgba(255,225,170,"+(.5+.4*Math.sin(t2*3+i))+")";g.fillRect(cx+Math.cos(a+t2*.4)*r,oy+Math.sin(a+t2*.4)*r,1.6,1.6)}
 g.textAlign="center";g.fillStyle="rgba("+BLUE+",.9)";g.font="600 "+Math.max(8,R*.075)+"px monospace";g.fillText("A R V E X  ·  "+FACE_TEXT[officeState()],cx,cy+R*.98);
 g.restore()}
