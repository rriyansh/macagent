/* Local drawing only. Never reads pixels, persists content, or accesses the network. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ParityOverlay = factory();
})(globalThis, function () {
  "use strict";
  const kinds = new Set(["circle", "rectangle", "arrow", "freehand", "text", "flowchart"]);
  const color = (v, fallback) => typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v) ? v : fallback;
  const number = (v, low, high) => typeof v === "number" && Number.isFinite(v) && low <= v && v <= high;
  const point = p => Array.isArray(p) && p.length === 2 && Array.from(p).every(v => number(v, 0, 1));
  const label = s => typeof s === "string" && s.length <= 160 && !/[\u0000-\u001f\u007f]/.test(s);
  function createOverlay(canvas, config = {}) {
    const enabled = config.enabled === true;
    const ctx = enabled ? canvas.getContext("2d") : null;
    let items = [], nextId = 1, hover = null;
    let region = {x: 0, y: 0, width: 1, height: 1};
    const dimensions = () => [canvas.width, canvas.height];
    const pixel = ([x,y]) => {
      const [w,h] = dimensions();
      return [(region.x+x*region.width)*w, (region.y+y*region.height)*h];
    };
    const bounds = points => {
      const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
      return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    };
    const closeAt = item => {
      const [x1,y1,x2] = bounds(item.points.map(pixel));
      const [w,h] = dimensions();
      return [Math.max(10,Math.min(w-10,x2)),Math.max(10,Math.min(h-10,y1))];
    };
    const outline = pts => {
      ctx.beginPath(); ctx.moveTo(...pts[0]); pts.slice(1).forEach(p => ctx.lineTo(...p)); ctx.stroke();
    };
    const arrow = (a,b) => {
      outline([a,b]);
      const angle = Math.atan2(b[1]-a[1], b[0]-a[0]);
      const size = Math.min(12,Math.hypot(b[0]-a[0], b[1]-a[1])/2);
      outline([[b[0]-size*Math.cos(angle-.55),b[1]-size*Math.sin(angle-.55)], b,
        [b[0]-size*Math.cos(angle+.55),b[1]-size*Math.sin(angle+.55)]]);
    };
    function redraw() {
      if (!ctx) return;
      const [w,h] = dimensions();
      ctx.save();
      ctx.clearRect(0,0,w,h);
      ctx.beginPath();
      ctx.rect(region.x*w,region.y*h,region.width*w,region.height*h);
      ctx.clip();
      for (const item of items) {
        const p = item.points.map(pixel);
        const [a,b,c,d] = bounds(p);
        const {stroke,text,background,size,width} = item.style;
        ctx.strokeStyle = stroke;
        ctx.fillStyle = background;
        ctx.lineWidth = width;
        ctx.font = `${size}px sans-serif`;
        ctx.textBaseline = "top";
        if (item.kind === "circle") {
          const r = Math.min(c-a,d-b)/2;
          ctx.beginPath(); ctx.arc((a+c)/2,(b+d)/2,r,0,2*Math.PI); ctx.stroke();
        } else if (item.kind === "rectangle") ctx.strokeRect(a,b,c-a,d-b);
        else if (item.kind === "arrow") arrow(...p);
        else if (item.kind === "freehand") outline(p);
        else if (item.kind === "text") {
          ctx.fillRect(a,b,ctx.measureText(item.text).width+8,size+6);
          ctx.fillStyle = text;
          ctx.fillText(item.text,a+4,b+3);
        } else {
          for (let i=1;i<p.length;i++) arrow(p[i-1],p[i]);
          p.forEach(([x,y], i) => {
            const s = item.labels[i], nw = ctx.measureText(s).width+8;
            ctx.fillStyle = background; ctx.fillRect(x-nw/2,y-size/2-3,nw,size+6);
            ctx.strokeRect(x-nw/2,y-size/2-3,nw,size+6);
            ctx.fillStyle = text; ctx.fillText(s,x-nw/2+4,y-size/2);
          });
        }
      }
      ctx.restore();
      const selected = items.find(i => i.id === hover);
      if (selected) {
        const [x,y] = closeAt(selected);
        ctx.save(); ctx.fillStyle = "#202124"; ctx.fillRect(x-9,y-9,18,18);
        ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 2;
        outline([[x-4,y-4],[x+4,y+4]]); outline([[x-4,y+4],[x+4,y-4]]);
        ctx.restore();
      }
    }
    function setRegion(r) {
      if (!ctx || !r || !["x","y","width","height"].every(k => number(r[k],0,1)) ||
          !r.width || !r.height || r.x+r.width > 1 || r.y+r.height > 1) return false;
      region = {x:r.x,y:r.y,width:r.width,height:r.height};
      clearAll(); // coordinates from a prior scope must never carry into the next scope
      return true;
    }
    function add(spec) {
      if (!ctx || !spec || !kinds.has(spec.kind) || items.length >= 128) return null;
      const {kind,points,text,labels,style={}} = spec;
      const limit = kind === "freehand" ? 512 : kind === "flowchart" ? 8 : kind === "text" ? 1 : 2;
      if (!Array.isArray(points) || points.length < (kind === "text" ? 1 : 2) || points.length > limit ||
          !Array.from(points).every(point) || (kind === "text" && !label(text)) ||
          (kind === "flowchart" && (!Array.isArray(labels) || labels.length !== points.length ||
           !Array.from(labels).every(label)))) return null;
      const s = style && typeof style === "object" ? style : {};
      const item = {id:nextId++,kind,points:points.map(p=>p.slice()),text:kind==="text"?text:"",
        labels:kind==="flowchart"?labels.slice():[],style:{
          stroke:color(s.stroke,"#ef653b"),text:color(s.text,"#ffffff"),
          background:color(s.background,"#202124"),size:number(s.size,10,48)?s.size:16,
          width:number(s.width,1,12)?s.width:3
        }};
      items.push(item); redraw(); return item.id;
    }
    function clearOne(id) {
      const previous = items.length;
      items = items.filter(i => i.id !== id);
      if (hover === id) hover = null;
      if (previous !== items.length) redraw();
      return previous !== items.length;
    }
    function clearAll() { items = []; hover = null; redraw(); }
    function pointer(type, pos) {
      if (!ctx || !point(pos)) return false;
      const [w,h] = dimensions(), x = pos[0]*w, y = pos[1]*h;
      if (type === "click") {
        const item = items.find(i => i.id === hover);
        if (!item) return false;
        const [cx,cy] = closeAt(item);
        return Math.abs(x-cx)<=9 && Math.abs(y-cy)<=9 && clearOne(item.id);
      }
      if (type !== "move") return false;
      const hit = items.slice().reverse().find(i => {
        const [x1,y1,x2,y2] = bounds(i.points.map(pixel));
        const margin = i.kind === "text" || i.kind === "flowchart" ? 18 : 10;
        return x>=x1-margin && x<=x2+margin && y>=y1-margin && y<=y2+margin;
      });
      hover = hit ? hit.id : null; redraw(); return Boolean(hit);
    }
    function destroy() { clearAll(); }
    return Object.freeze({enabled:Boolean(ctx),add,clearOne,clearAll,setRegion,pointer,redraw,destroy});
  }
  return Object.freeze({createOverlay});
});
