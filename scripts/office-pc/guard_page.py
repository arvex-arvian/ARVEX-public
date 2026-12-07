"""The guard status page's files (#1515), moved out of guard_status.py (#1778).

`gs` is guard_status.py's globals (module_view.ModuleView), read when used. guard_status.write() runs write() here,
and guard_status.PAGE is PAGE.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import time

import private_report  # sits next to this file (#1665)


def find_running() -> list[str] | None:
    """The runners with an act_runner process (#1687). None when that can't be told."""
    try:
        import runner_windows  # sits next to this file; not copied to office-tools means unknown
    except ImportError:
        return None
    return runner_windows.running()


def find_disabled() -> list[str] | None:
    """The runners whose task is disabled (#2211). None when that can't be told."""
    try:
        import runner_windows  # sits next to this file; not copied to office-tools means unknown
    except ImportError:
        return None
    return runner_windows.disabled()


def write(gs, state: dict, log_path: pathlib.Path, offset: int, out_dir: pathlib.Path,
          now: float | None, docker_state: pathlib.Path,
          disk_state: pathlib.Path | None, free: float | None,
          speed_state: pathlib.Path | None, battery_state: pathlib.Path | None,
          milestone_state: pathlib.Path | None, mode_state: pathlib.Path | None, find_running, find_disabled) -> None:
    """`offset` is the log file's size when this round began, so only this round's lines are read."""
    now = time.time() if now is None else now
    try:
        docker = json.loads(docker_state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        docker = {}  # no file: nothing is paused
    running = find_running() if docker.get("paused_by") else ()  # processes are listed only while paused
    disabled = () if docker.get("paused_by") else find_disabled()  # #2211: a task left disabled with no pause
    try:
        disk = json.loads((disk_state or gs.DISK_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        disk = None  # ARVEX's disk guard has not run here yet
    try:
        speed = json.loads((speed_state or gs.SPEED_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        speed = None  # the speed guard has not run yet
    try:
        battery = json.loads((battery_state or gs.BATTERY_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        battery = None  # the battery guard has not run yet
    try:
        milestones = json.loads((milestone_state or gs.MILESTONE_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        milestones = None  # the milestone guard has not run yet
    try:
        mode = json.loads((mode_state or gs.MODE_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mode = None  # no mode has been set yet
    if free is None:
        try:
            free = shutil.disk_usage("C:\\").free / 2**30
        except OSError:
            free = None
    try:
        with log_path.open("rb") as f:
            f.seek(offset)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        lines = []
    data = {"epoch": int(now), "at": time.strftime("%a %d %b, %I:%M%p", time.localtime(now)),
            "rows": gs.rows(state, lines, now, docker, disk, free, speed, battery, milestones, mode, running,
                            disabled, private_report.load()),
            "tickets": gs.red_numbers(state), "ticket_url": gs.TICKET_URL}
    tmp = out_dir / "guards.tmp"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(out_dir / "guards.json")
    history_path = out_dir / "guards-history.json"
    try:
        history = json.loads(history_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        history = []
    history = gs.remember(history, data["rows"], now)
    tmp.write_text(json.dumps(history, separators=(",", ":")), encoding="utf-8")
    tmp.replace(history_path)
    page = out_dir / "guards.html"
    if not page.exists() or page.read_text(encoding="utf-8") != gs.PAGE:
        page.write_text(gs.PAGE, encoding="utf-8")


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Office guards</title>
<style>
:root{--bg:#0d0b1e;--card:#17143a;--text:#eceaff;--dim:#9a97c4;--ok:#7ddc8a;--alert:#ff7a7a;--skip:#ffd27a;--info:#7ab8ff}
*{box-sizing:border-box}body{margin:0;padding:16px;background:var(--bg);color:var(--text);font:16px/1.45 system-ui,sans-serif}
h1{font-size:20px;margin:0 0 4px}#asof{color:var(--dim);font-size:14px;margin-bottom:14px}
#stale{display:none;background:var(--alert);color:#1a0505;padding:10px 12px;border-radius:10px;margin-bottom:14px;font-weight:600}
.row{background:var(--card);border-radius:12px;padding:12px 14px;margin-bottom:10px;display:flex;gap:12px;align-items:flex-start}
.dot{flex:none;width:14px;height:14px;border-radius:50%;margin-top:5px}
.ok{background:var(--ok)}.alert{background:var(--alert)}.skipped{background:var(--skip)}.info{background:var(--info)}
.name{font-weight:600}.detail{color:var(--dim);font-size:14px}.tag{font-size:12px;color:var(--dim)}
main{max-width:640px;margin:0 auto}.body{flex:1;min-width:0}
.pick{display:flex;gap:8px;margin-bottom:12px}.pick button{flex:1;padding:10px;border-radius:10px;border:1px solid #3a3670;
background:var(--card);color:var(--text);font:inherit}.pick button.on{background:#3a3670;font-weight:600}
.strip{display:flex;gap:1px;margin-top:8px;height:14px}.strip i{flex:1;border-radius:2px;background:#2a2750}
.strip i.o{background:var(--ok)}.strip i.a{background:var(--alert)}.strip i.s{background:var(--skip)}
.ends{display:flex;justify-content:space-between;font-size:11px;color:var(--dim);margin-top:2px}
.key{font-size:12px;color:var(--dim);margin:0 0 12px}.key b{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 4px 0 10px}
</style></head><body><main>
<h1>Office health check</h1><div id="asof">Loading...</div>
<div class="pick"><button id="p24" class="on">Last 24 hours</button><button id="p7">Last 7 days</button></div>
<div class="key">History:<b style="background:var(--ok)"></b>ok<b style="background:var(--alert)"></b>needs a look<b style="background:var(--skip)"></b>did not run<b style="background:#2a2750"></b>no round (office guard was down)</div>
<div id="stale">The Delivery Lead has not run for over 25 minutes. Nothing below can be trusted until it runs again.</div>
<div id="rows"></div>
</main><script>
const WORD={ok:"OK",alert:"NEEDS A LOOK",skipped:"DID NOT RUN",info:"INFO"};
const RANK={a:3,s:2,o:1};
let hours=24;
try{if(localStorage.getItem("guards-range")==="168")hours=168;}catch(e){}
const mark=()=>{document.getElementById("p24").className=hours===24?"on":"";document.getElementById("p7").className=hours===168?"on":"";};
function strip(hist,name,now){
 const n=hours===24?48:84,span=hours*3600,step=span/n,cells=new Array(n).fill("");
 for(const h of hist){const i=Math.floor((h.t-(now-span))/step);if(i<0||i>=n)continue;
  const s=(h.s||{})[name];if(s&&(RANK[s]||0)>(RANK[cells[i]]||0))cells[i]=s;}
 const wrap=document.createElement("div");
 const bar=document.createElement("div");bar.className="strip";
 for(const c of cells){const b=document.createElement("i");if(c)b.className=c;bar.append(b);}
 const ends=document.createElement("div");ends.className="ends";
 const a=document.createElement("span");a.textContent=hours===24?"24 hours ago":"7 days ago";
 const z=document.createElement("span");z.textContent="now";ends.append(a,z);wrap.append(bar,ends);return wrap;
}
for(const [id,h] of [["p24",24],["p7",168]])document.getElementById(id).onclick=()=>{hours=h;
 try{localStorage.setItem("guards-range",String(h));}catch(e){}mark();load();};
mark();
async function load(){
 try{
  const d=await (await fetch("guards.json?"+Date.now(),{cache:"no-store"})).json();
  let hist=[];try{hist=await (await fetch("guards-history.json?"+Date.now(),{cache:"no-store"})).json();}catch(e){}
  const age=Math.round((Date.now()/1000-d.epoch)/60);
  document.getElementById("asof").textContent="Last round: "+d.at+" ("+age+" min ago). This page refreshes every minute.";
  document.getElementById("stale").style.display=age>25?"block":"none";
  const box=document.getElementById("rows");box.textContent="";
  if((d.tickets||[]).length){const t=document.createElement("div");t.className="key";t.append("Tickets for what is red: ");
   for(const n of d.tickets){const a=document.createElement("a");a.href=d.ticket_url+n;a.textContent="#"+n;a.style.color="#7ab8ff";a.style.marginRight="10px";t.append(a);}
   box.append(t);}
  for(const r of d.rows){
   const row=document.createElement("div");row.className="row";
   const dot=document.createElement("div");dot.className="dot "+r.state;
   const body=document.createElement("div");body.className="body";
   const name=document.createElement("div");name.className="name";name.textContent=r.name;
   const tag=document.createElement("div");tag.className="tag";tag.textContent=(WORD[r.state]||r.state)+(r.last_run?" · last run "+r.last_run:"");
   const det=document.createElement("div");det.className="detail";det.textContent=r.detail;
   body.append(name,tag,det);if(r.state!=="info")body.append(strip(hist,r.name,Date.now()/1000));
   row.append(dot,body);box.append(row);
  }
 }catch(e){document.getElementById("asof").textContent="Could not load the guard status.";document.getElementById("stale").style.display="block";}
}
load();setInterval(load,60000);
</script></body></html>
"""
