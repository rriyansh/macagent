const assert = require("node:assert/strict");
const {test} = require("node:test");
const {createOverlay} = require("../web/parity_overlay.js");
function mock() {
  const calls = [];
  const ctx = new Proxy({}, {
    get: (target, name) => target[name] ?? ((...args) => {
      calls.push([name, ...args]); if (name === "measureText") return {width: args[0].length * 8};
    }),
    set: (target,name,value) => {calls.push([name,value]); target[name] = value; return true;}
  });
  return {calls,canvas:{width:200,height:100,getContext:()=>ctx}};
}
test("default-off never initializes the canvas", () => {
  const o = createOverlay({getContext(){throw Error("must not initialize");}});
  assert.equal(o.enabled,false);
  assert.equal(o.add({kind:"circle",points:[[0,0],[1,1]]}),null);
  assert.equal(o.setRegion({x:0,y:0,width:1,height:1}),false);
});
test("renders all six annotation forms locally, treats text literally and sanitizes styles", () => {
  const {canvas,calls} = mock();
  const overlay = createOverlay(canvas,{enabled:true});
  for (const kind of ["circle","rectangle","arrow","freehand","text","flowchart"]) {
    assert.ok(overlay.add({kind,points:kind==="text"?[[.2,.3]]:[[.2,.3],[.7,.6]],
      text:"<b>local</b>",labels:["Source","Result"],style:{text:"#123ABC",size:24,
        background:"#ffffff",stroke:"url(example.invalid)",width:999}}));
  }
  assert.ok(calls.some(c=>c[0]==="arc"));
  assert.ok(calls.some(c=>c[0]==="strokeRect"));
  assert.ok(calls.some(c=>c[0]==="lineTo"));
  assert.ok(calls.some(c=>c[0]==="fillText" && c[1]==="<b>local</b>"));
  assert.ok(calls.some(c=>c[0]==="fillText" && c[1]==="Result"));
  assert.ok(calls.some(c=>c[0]==="font" && c[1]==="24px sans-serif"));
  assert.ok(calls.some(c=>c[0]==="fillStyle" && c[1]==="#123ABC"));
  assert.ok(!calls.some(c=>c.includes("url(example.invalid)") || c.includes(999)));
});
test("scopes normalized coordinates and clears stale drawings on region changes", () => {
  const {canvas,calls} = mock();
  const overlay = createOverlay(canvas,{enabled:true});
  assert.equal(overlay.setRegion({x:.25,y:.5,width:.5,height:.25}),true);
  const id = overlay.add({kind:"rectangle",points:[[0,0],[1,1]]});
  assert.ok(calls.some(c=>c.join()==="strokeRect,50,50,100,25"));
  assert.ok(calls.some(c=>c.join()==="rect,50,50,100,25"));
  assert.equal(overlay.setRegion({x:.25,y:.5,width:1,height:.25}),false);
  assert.equal(overlay.setRegion({x:0,y:0,width:.5,height:.5}),true);
  assert.equal(overlay.clearOne(id),false);
});
test("hover X, individual clear, and all clear remove only intended items", () => {
  const {canvas,calls}=mock(), o=createOverlay(canvas,{enabled:true});
  const a=o.add({kind:"rectangle",points:[[.2,.3],[.4,.5]]});
  const b=o.add({kind:"circle",points:[[.6,.6],[.8,.8]]});
  assert.equal(o.pointer("move",[.3,.4]),true);
  assert.ok(calls.some(c=>c.join()==="fillRect,71,21,18,18"));
  assert.equal(o.pointer("click",[.3,.4]),false);
  assert.equal(o.pointer("click",[.4,.3]),true);
  assert.equal(o.clearOne(a),false);
  assert.equal(o.clearOne(b),true);
  const last=o.add({kind:"text",points:[[.2,.2]],text:"clear me"});
  o.clearAll();
  assert.equal(o.clearOne(last),false);
});
test("invalid inputs and unbounded drawing sets are rejected", () => {
  const {canvas}=mock(), o=createOverlay(canvas,{enabled:true});
  assert.equal(o.add({kind:"rectangle",points:[[0,0],[NaN,1]]}),null);
  assert.equal(o.add({kind:"rectangle",points:[[0,,],[1,1]]}),null);
  assert.equal(o.add({kind:"text",points:[[0,0]],text:"a".repeat(161)}),null);
  assert.equal(o.add({kind:"freehand",points:Array(513).fill([0,0])}),null);
  for(let i=0;i<128;i++) assert.ok(o.add({kind:"arrow",points:[[0,0],[1,1]]}));
  assert.equal(o.add({kind:"arrow",points:[[0,0],[1,1]]}),null);
});
