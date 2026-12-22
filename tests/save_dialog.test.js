// Deterministic tests of production save-dialog logic with a minimal DOM/timer
// double. A real browser smoke test is separate.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
class Element {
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
const timers = new Map(), clicks = [];
const ctx = vm.createContext({
  console, TextEncoder, URLSearchParams, performance:{now:()=>clock},
  document:{getElementById:get,createElement:()=>new Element(),createTextNode:t=>t},
  setInterval:cb=>{timers.set(++id,cb);return id;},clearInterval:key=>timers.delete(key)
});
const js = fs.readFileSync(path.join(__dirname,"../app/static/app.js"),"utf8");
vm.runInContext(js.split("function showTrack(")[0],ctx);
const evalJS = code => vm.runInContext(code,ctx);
const tick = ms => { clock+=ms; for (const cb of [...timers.values()]) cb(); };
const open = ()=>evalJS('openSave({artist:"Artist",title:"Track",url:"/api/library/abc/download"})');
open();
assert.equal(get("saveFilename").value,"Artist - Track.mp3");
tick(4900); assert.equal(clicks.length,0);
tick(100); assert.equal(clicks.length,1);
assert.equal(clicks[0].download,"Artist - Track.mp3");
assert.equal(timers.size,0);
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
console.log("4 save-dialog logic tests passed (timeout, edit, cancel, invalid name)");
