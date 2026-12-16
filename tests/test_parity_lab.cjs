const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const web = path.join(__dirname, '../web');
const read = p => fs.readFileSync(path.join(web,p), 'utf8');
const markup = read('parity-lab.html');
const script = read('parity_lab.js');

function harness() {
  const events = {}, intervals = new Map(), shapes = [];
  const ids = new Map(Array.from(markup.matchAll(/\bid="([^"]+)"/g), ([, id]) => [id, {
    textContent: '', hidden: markup.includes('id="'+id+'" hidden'),
    classList:{add(){},remove(){}}, click(){this.onclick?.();}, addEventListener(name, cb){ this[name]=cb; },
  }]));
  let time = 0;
  const ctx = {
    document:{getElementById:id=>ids.get(id),addEventListener:(name,fn)=>{events[name]=fn;}},
    window:{addEventListener:(name,fn)=>{events[name]=fn;}},
    performance:{now:()=>time},
    setInterval:(fn,ms)=>{const k=Symbol();intervals.set(k,{fn,ms});return k;},
    clearInterval:k=>intervals.delete(k),
    ParityOverlay:{createOverlay:()=>({setRegion(){},add(shape){shapes.push(shape);},clearAll(){shapes.length=0;},pointer(){}})},
  };
  vm.runInNewContext(script,ctx);
  return {ui:ids,events,shapes,click:id=>ids.get(id).onclick(),time:ms=>{time=ms;},
    tick:ms=>{for(const item of intervals.values()) if(item.ms===ms)item.fn();}};
}

test('parity mock exposes status for frame delivery, minimize, stop and Escape',()=>{
  const h=harness(); h.click('stream'); h.tick(350);
  assert.equal(h.ui.get('frames').textContent,'1');
  h.click('minimize'); h.tick(350);
  assert.equal(h.ui.get('frames').textContent,'2');
  assert.match(h.ui.get('state').textContent,/minimized/);
  h.click('escape'); h.time(500); h.click('escape'); h.tick(350);
  assert.match(h.ui.get('events').textContent,/double Escape/);
  assert.equal(h.ui.get('frames').textContent,'2');
  h.click('stream');h.click('stop');assert.match(h.ui.get('state').textContent,/Stopped/);
});

test('parity mock wires speech, switch, overlay, countdown, takeover and local settings',()=>{
  const h=harness();
  h.click('partial'); assert.match(h.ui.get('voice').textContent,/Partial/);
  h.click('mode'); assert.equal(h.ui.get('voice').textContent,'Input: text');
  h.click('shapes'); assert.equal(h.shapes.length,3);
  h.click('clear'); assert.equal(h.shapes.length,0);
  h.click('confirm'); assert.match(h.ui.get('events').textContent,/3 seconds/);
  h.tick(1000);assert.match(h.ui.get('events').textContent,/2 seconds/);
  h.click('cancel'); assert.match(h.ui.get('events').textContent,/Zero actions/);
  h.click('takeover'); assert.match(h.ui.get('state').textContent,/Paused for owner/);
  h.click('resume'); assert.match(h.ui.get('state').textContent,/Running/);
  h.click('usage'); assert.match(h.ui.get('meter').textContent,/50%/);
  h.ui.get('instructions').input({target:{value:'fixture only'}});
  assert.match(h.ui.get('preference').textContent,/Not sent or stored/);
  h.click('permissions'); assert.equal(h.ui.get('permission-list').hidden,false);
});
