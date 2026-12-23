// Deterministic tests of production save-dialog logic with a minimal DOM/timer
// double. A real browser smoke test is separate.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
class Element {
  get classList() {
    this._classes ??= new Set();
    return {
      add: name => this._classes.add(name),
      remove: name => this._classes.delete(name),
      contains: name => this._classes.has(name)
    };
  }
  constructor() { this.handlers = {}; this.hidden = true; this.open = false; this.children = []; }
  addEventListener(event, cb) { this.handlers[event] = cb; }
  fire(event) { this.handlers[event]?.({preventDefault(){}}); }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  setCustomValidity() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() {}
  click() { clicks.push({href:this.href, download:this.download}); }
}
const elements = new Map();
const get = id => { if (!elements.has(id)) elements.set(id,new Element()); return elements.get(id); };
let clock = 0, id = 0;
const timers = new Map(), timeouts = new Map(), clicks = [];
const ctx = vm.createContext({
  console, TextEncoder, URLSearchParams, performance:{now:()=>clock},
  document:{getElementById:get,createElement:()=>new Element(),createTextNode:t=>t},
  setInterval:cb=>{timers.set(++id,cb);return id;},clearInterval:key=>timers.delete(key),
  setTimeout:(cb,ms)=>{timeouts.set(++id,{cb,at:clock+ms});return id;},
  clearTimeout:key=>timeouts.delete(key)
});
const js = fs.readFileSync(path.join(__dirname,"../app/static/app.js"),"utf8");
vm.runInContext(js.split("function showTrack(")[0],ctx);
const evalJS = code => vm.runInContext(code,ctx);
const tick = ms => { clock+=ms; for (const cb of [...timers.values()]) cb();
  for (const [key,timer] of [...timeouts]) {
    if (timer.at<=clock) {timeouts.delete(key);timer.cb();}
  }
};
const open = ()=>evalJS('openSave({artist:"Artist",title:"Track",url:"/api/library/abc/download"})');
open();
evalJS('displayedDownload = activeSave.file');
get("result").hidden = false;
assert.equal(get("saveFilename").value,"Artist - Track.mp3");
tick(4900); assert.equal(clicks.length,0);
tick(100); assert.equal(clicks.length,1);
assert.equal(clicks[0].download,"Artist - Track.mp3");
assert.equal(timers.size,0);
assert.equal(get("result").hidden,true);
assert.equal(get("saveNotice").hidden,false);
tick(7999); assert.equal(get("saveNotice").hidden,false);
tick(1); assert.equal(get("saveNotice").hidden,true);
open();
get("saveFilename").value="שיר שלי";
get("saveFilename").fire("input");
tick(10000); assert.equal(clicks.length,1);
assert.equal(get("saveDialog").open,true);
get("saveForm").fire("submit");
assert.equal(clicks[1].download,"שיר שלי.mp3");
assert.equal(new URL(clicks[1].href,"https://localhost").searchParams.get("filename"),"שיר שלי.mp3");
open();
get("cancelSave").fire("click");
tick(10000); assert.equal(clicks.length,2);
assert.equal(get("saveDialog").open,false);
open();
get("saveFilename").value="../bad";
get("saveFilename").fire("input");
get("saveForm").fire("submit");
assert.equal(clicks.length,2);
assert.equal(get("saveDialog").open,true);
get("cancelSave").fire("click");
evalJS('openSave({artist:"Artist",title:"Track",url:"/api/library/abc/download?v=test-token",expires_at:Date.now()/1000+3600,retention_hours:36})');
assert.match(get("saveExpiry").textContent,/36 hours/);
get("saveForm").fire("submit");
assert.equal(clicks.length,3);
assert.equal(new URL(clicks[2].href,"https://localhost").searchParams.get("v"),"test-token");
evalJS('openSave({artist:"Artist",title:"Track",url:"/api/library/abc/download?v=old",expires_at:Date.now()/1000-1,retention_hours:24})');
assert.equal(get("saveDialog").open,false);
assert.equal(clicks.length,3);
console.log("6 save-dialog tests passed (timeout, edit, cancel, invalid name, valid expiry URL, expired URL)");

// Personal settings and cancellation regression test.
evalJS('personalMode = true; personalPreferences = {auto_download:true, download_delay:12, filename_format:"title_artist"}');

const downloadsBeforeCancel = clicks.length;

open();

evalJS('displayedDownload = activeSave.file');
get("result").hidden = false;

assert.equal(get("saveFilename").value, "Track - Artist.mp3");
assert.match(get("saveCountdown").textContent, /12 seconds/);

get("cancelSave").fire("click");

assert.equal(get("result").hidden, true);
assert.equal(clicks.length, downloadsBeforeCancel);
assert.equal(get("saveNotice").hidden, false);
assert.equal(get("saveNotice").classList.contains("download-cancelled"), true);

tick(8000);

assert.equal(get("saveNotice").hidden, true);

console.log("PASS: personal settings and cancellation notification");
