// Test actual recognition coordinator with deterministic timers and recorder.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../app/static/recognition-window.js"),"utf8");
async function scenario(behavior) {
  let now=0, next=0, timers=new Map(), captures=0, micStopped=false, requests=[], state, result;
  function schedule(cb, delay, repeat=false) {
    const id=++next; timers.set(id,{at:now+delay,delay,cb,repeat}); return id;
  }
  const clear=id=>timers.delete(id);
  class FakeRecorder {
    constructor() {this.state="inactive"; this.mimeType="audio/webm";}
    start() {this.state="recording"; captures++;}
    stop() {this.state="inactive"; this.ondataavailable?.({data:new Blob(["audio"])});this.onstop?.();}
  }
  const sandbox=vm.createContext({performance:{now:()=>now},MediaRecorder:FakeRecorder,Blob,AbortController,
    setTimeout:(cb,d)=>schedule(cb,d),setInterval:(cb,d)=>schedule(cb,d,true),
    clearTimeout:clear,clearInterval:clear});
  vm.runInContext(source,sandbox);
  const promise=sandbox.recognizeWithin({
    stream:{getTracks:()=>[{stop:()=>{micStopped=true;}}]},
    request:(blob,signal,remaining)=>{
      assert(blob.size>0);requests.push({at:now,signal,remaining});
      return behavior(requests.length, (cb,d)=>schedule(cb,d));
    }
  });
  promise.then(x=>{state="resolved";result=x;},x=>{state="rejected";result=x;});
  async function advance(to) {
    while (true) {
      const first=[...timers].sort((a,b)=>a[1].at-b[1].at||a[0]-b[0])[0];
      if (!first||first[1].at>to) break;
      const [id,t]=first;now=t.at;
      if(t.repeat)t.at+=t.delay;else timers.delete(id);
      t.cb();
      for(let i=0;i<8;i++)await Promise.resolve();
    }
    now=to;
    for(let i=0;i<8;i++)await Promise.resolve();
  }
  return {advance, snapshot:()=>({state,result,captures,micStopped,requests})};
}
(async()=>{
  let s=await scenario((n,after)=>new Promise(r=>after(()=>r({matched:true,title:"First match"}),500)));
  await s.advance(8500);
  let v=s.snapshot();assert.equal(v.result.title,"First match");assert(v.micStopped);assert(v.requests[0].signal.aborted);
  await s.advance(35000);assert.equal(s.snapshot().requests.length,1);

  s=await scenario((n,after)=>new Promise(r=>after(()=>r({matched:n===2,title:"Second match"}),500)));
  await s.advance(16500);v=s.snapshot();assert.equal(v.result.title,"Second match");assert.equal(v.requests.length,2);assert(v.micStopped);

  s=await scenario(()=>Promise.resolve({matched:false}));
  await s.advance(29999);assert.equal(s.snapshot().state,undefined);
  await s.advance(30000);v=s.snapshot();assert.equal(v.result.matched,false);assert.equal(v.result.completed,3);assert(v.micStopped);assert.equal(v.requests.length,3);

  s=await scenario((n,after)=>new Promise(r=>after(()=>r({matched:true,title:"Late"}),40000)));
  await s.advance(30000);v=s.snapshot();assert.equal(v.result.matched,false);assert(v.requests.every(x=>x.signal.aborted));
  await s.advance(80000);assert.equal(s.snapshot().result.matched,false);

  s=await scenario(()=>Promise.reject(Error("network error")));
  await s.advance(30000);v=s.snapshot();assert.equal(v.result.errors,3);assert.equal(v.result.matched,false);
  console.log("5 recognition tests passed: fast match, retry, deadline, late response and network failure");
})().catch(e=>{console.error(e);process.exitCode=1;});
