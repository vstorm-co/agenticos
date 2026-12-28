/** The published player runs only in the App sandbox. The console renders typed data separately. */
export const deckStart = `<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
*{box-sizing:border-box}
html{scroll-snap-type:y mandatory;background:#101114;color:#eee;font:14px Arial,sans-serif}
body{margin:0}
section{display:grid;place-items:center;height:100dvh;scroll-snap-align:start}
article{width:min(100vw,177.77778dvh);aspect-ratio:16/9;position:relative;overflow:hidden;container-type:inline-size}
.object{position:absolute;overflow:hidden;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.13}
img{display:block;width:100%;height:100%}
.plot{display:flex;gap:1%;align-items:stretch}
.series{flex:1;min-width:0;display:grid;grid-template-rows:auto 1fr auto;text-align:center;gap:.45cqw}
.series span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:1.65cqw;line-height:1.2}
.bar{position:relative;min-height:0}
.bar i{position:absolute;inset-inline:12%;border-radius:.3cqw}
nav{position:fixed;bottom:12px;left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:8px;
background:#19191ee8;border:1px solid #ffffff24;border-radius:22px;color:white;font-variant-numeric:tabular-nums}
button{color:inherit;background:none;border:none;cursor:pointer;width:40px;height:40px;font-size:18px;border-radius:50%}
button:disabled{opacity:.35}nav[hidden]{display:none}
@page{size:13.333333in 7.5in;margin:0}
@media print{html{scroll-snap-type:none;print-color-adjust:exact;-webkit-print-color-adjust:exact}section{break-after:page;height:auto}article{width:100%}nav{display:none}}
</style></head>
<body><main></main><nav><button id="prev">←</button><span id="counter"></span><button id="next">→</button></nav>
<script id="agenticos-slides" type="application/json">`;

const player = (attachments: string, textStyle = "", charts = "") => `</script>
<script>
const pages=JSON.parse(document.getElementById('agenticos-slides').textContent).slides;
function add(parent,tag,cls){
 const node=document.createElement(tag); if(cls)node.className=cls;
 parent.append(node);return node;
}
function plot(node,item){
 const values=item.points.map(p=>typeof p.value==="number"?p.value:0);
 const max=Math.max(...values,0),min=Math.min(...values,0),span=max-min||1;
 node.classList.add("plot"); node.style.color=item.color;${charts}
 for(const [index,p] of item.points.entries()){
  const column=add(node,"div","series"),value=values[index];
  add(column,"span").textContent=typeof p.value==="number"?p.value:"–";
  const bar=add(add(column,"div","bar"),"i");
  Object.assign(bar.style,{height:Math.abs(value)*100/span+"%",bottom:(Math.min(value,0)-min)*100/span+"%",background:item.color});
  add(column,"span").textContent=p.label;
 }
}
const main=document.querySelector("main");
for(const slide of pages){
 const canvas=add(add(main,"section"),"article");canvas.style.background=slide.background;
 for(const item of slide.items){
  const node=add(canvas,"div","object");
  Object.assign(node.style,{left:item.x/9.6+"%",top:item.y/5.4+"%",width:item.w/9.6+"%",height:item.h/5.4+"%"});
  if(item.kind==="text"){
   Object.assign(node.style,{fontSize:item.size/9.6+"cqw",fontWeight:item.bold?700:400,color:item.color});
   node.textContent=item.text;${textStyle}
  }else if(item.kind==="image"){
   const picture=add(node,"img");picture.src=item.src;picture.alt=item.alt;
  }${attachments}else plot(node,item);
 }
}
const prev=document.querySelector("#prev"),next=document.querySelector("#next"),counter=document.querySelector("#counter");
let index=0;
function update(){
 index=Math.max(0,Math.min(pages.length-1,Math.round(scrollY/main.firstChild.offsetHeight)));
 prev.disabled=index===0;next.disabled=index===pages.length-1;
 counter.textContent=(index+1)+" / "+pages.length;
}
function step(n){main.children[index+n]?.scrollIntoView()}
prev.onclick=()=>step(-1);next.onclick=()=>step(1);
addEventListener("keydown",event=>{
 if(["ArrowLeft","ArrowRight"].includes(event.key))step(event.key==="ArrowLeft"?-1:1);
});
addEventListener("scroll",update);addEventListener("resize",update);
document.querySelector("nav").hidden=pages.length===1;
update();
</script></body></html>`;

// The player is the file signature. Keep the earlier shell byte-for-byte compatible.
export const deckEnd = player("");
const media = `else if(item.kind==="file"){
   const figure=add(node,"figure");
   const file=item.file;
   Object.assign(figure.dataset,{appFile:file.src,name:file.name,mime:file.mime,size:String(file.size),display:file.display,width:"100"});
  }`;

export const mediaDeckEnd = player(media);
export const styledDeckEnd = player(
  media +
    `else if(item.kind==="shape"){
   node.style.background=item.color;
   if(item.shape==="ellipse")node.style.borderRadius="50%";
   if(item.shape==="arrow")node.style.clipPath="polygon(0 30%,65% 30%,65% 0,100% 50%,65% 100%,65% 70%,0 70%)";
  }`,
  `
   Object.assign(node.style,{fontFamily:(item.font||"Arial")+", sans-serif",fontStyle:item.italic?"italic":"normal",textDecoration:item.underline?"underline":"none",textAlign:item.align||"left"});`,
  `
 if(item.plot==="bar"){
  node.style.flexDirection="column";
  for(const [index,p] of item.points.entries()){
   const row=add(node,"div","series"),value=values[index];
   Object.assign(row.style,{gridTemplateRows:"1fr",gridTemplateColumns:"22% 1fr 16%",minHeight:"0",alignItems:"center"});
   add(row,"span").textContent=p.label;
   const lane=add(row,"div","bar");lane.style.height="72%";
   Object.assign(add(lane,"i").style,{insetInline:"auto",height:"100%",width:Math.abs(value)*100/span+"%",left:(Math.min(value,0)-min)*100/span+"%",background:item.color});
   add(row,"span").textContent=typeof p.value==="number"?value:"–";
  }
  return;
 }
 if(item.plot==="line"||item.plot==="area"){
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 100 100");
  svg.setAttribute("preserveAspectRatio","none");
  Object.assign(svg.style,{position:"absolute",left:"0",top:"2.43cqw",width:"100%",height:"calc(100% - 4.86cqw)",overflow:"visible"});
  node.style.gap="0";
  node.append(svg);
  function draw(name,attrs){
   const el=document.createElementNS(svg.namespaceURI,name);
   for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value);
   svg.append(el);
  }
  const dx=100/values.length,base=max*100/span;
  const points=values.map((v,i)=>((i+.5)*dx)+","+((max-v)*100/span)).join(" ");
  if(item.plot==="area")draw("polygon",{points:(dx/2)+","+base+" "+points+" "+(100-dx/2)+","+base,fill:item.color,opacity:".18"});
  draw("polyline",{points,stroke:item.color,"stroke-width":".7",fill:"none"});
  for(const [i,p] of item.points.entries()){
   const column=add(node,"div","series");
   add(column,"span").textContent=typeof p.value==="number"?p.value:"–";
   add(column,"div");
   add(column,"span").textContent=p.label;
   draw("ellipse",{cx:(i+.5)*dx,cy:(max-values[i])*100/span,rx:".8",ry:"1.5",fill:item.color});
  }
  return;
 }`,
);
