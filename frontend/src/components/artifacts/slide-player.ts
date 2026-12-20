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

const player = (attachments: string) => `</script>
<script>
const pages=JSON.parse(document.getElementById('agenticos-slides').textContent).slides;
function add(parent,tag,cls){
 const node=document.createElement(tag); if(cls)node.className=cls;
 parent.append(node);return node;
}
function plot(node,item){
 const values=item.points.map(p=>typeof p.value==="number"?p.value:0);
 const max=Math.max(...values,0),min=Math.min(...values,0),span=max-min||1;
 node.classList.add("plot"); node.style.color=item.color;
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
   node.textContent=item.text;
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
export const mediaDeckEnd = player(`else if(item.kind==="file"){
   const figure=add(node,"figure");
   const file=item.file;
   Object.assign(figure.dataset,{appFile:file.src,name:file.name,mime:file.mime,size:String(file.size),display:file.display,width:"100"});
  }`);
