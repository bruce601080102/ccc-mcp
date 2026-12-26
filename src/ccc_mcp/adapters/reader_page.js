async number => {
  const page = await doc.getPage(number);
  const natural = page.getViewport({scale:1});
  const view = page.getViewport({scale:1440/Math.max(natural.width, natural.height)});
  const canvas = document.createElement("canvas");
  const w = canvas.width = Math.round(view.width), h = canvas.height = Math.round(view.height);
  const ctx = canvas.getContext("2d", {willReadFrequently:true});
  const bg = new Map(), images = [], icons = [];
  let hasBitmap = false;
  const position = (x,y) => new DOMPoint(x,y).matrixTransform(ctx.getTransform());
  const draw = ctx.drawImage.bind(ctx), fill = ctx.fillText.bind(ctx);
  ctx.drawImage = (img,...args) => {
    const [x,y,dx=img.width,dy=img.height] = args.length===8 ? args.slice(4) : args;
    const a=position(x,y), b=position(x+dx,y+dy);
    if (Math.abs(a.x-b.x)>40 && Math.abs(a.y-b.y)>40) hasBitmap = true;
    if (Math.abs(a.x-b.x)>40 && Math.abs(a.y-b.y)>40 &&
        (Math.min(a.x,b.x)<-3 || Math.max(a.x,b.x)>w+3 || Math.min(a.y,b.y)<-3 || Math.max(a.y,b.y)>h+3))
      images.push([Math.min(a.x,b.x)/w,Math.min(a.y,b.y)/h,Math.max(a.x,b.x)/w,Math.max(a.y,b.y)/h]);
    const size=Math.max(Math.abs(a.x-b.x)/w,Math.abs(a.y-b.y)/h);
    if (size>.008 && size<.09 && icons.length<300) icons.push([(a.x+b.x)/(2*w),(a.y+b.y)/(2*h)]);
    draw(img,...args);
  };
  // Sample the actual background underneath glyphs before painting, including parent fills.
  const edge=8;
  const recordInk = (x,y) => {
    const p=position(x,y);
    if (bg.size<6000 && p.x>=0 && p.y>0 && p.x<w && p.y<=h && /^#[0-9a-f]{6}$/i.test(ctx.fillStyle)) {
      const k=Math.round(p.x)+":"+Math.round(p.y);
      // A chart line may touch the origin without running behind the label.
      // Save a small patch before painting. Text extraction supplies glyph scale later.
      bg.set(k,[ctx.fillStyle,ctx.getImageData(Math.floor(p.x),Math.floor(p.y)-edge,edge,edge).data]);
    }
  };
  ctx.fillText = (s,x,y,...args) => {
    if (s.trim()) recordInk(x,y);
    fill(s,x,y,...args);
  };
  // Embedded fonts often render as glyph outlines instead of canvas text.
  const outline = ctx.fill.bind(ctx);
  ctx.fill = (...args) => {
    if (args[0] instanceof Path2D) recordInk(0,0);
    outline(...args);
  };
  await page.render({canvas,canvasContext:ctx,viewport:view}).promise;
  const luminance = a => a.slice(0,3).reduce((sum,c,i)=>{
    c/=255;
    return sum+[.2126,.7152,.0722][i]*(c<=.04045?c/12.92:((c+.055)/1.055)**2.4);
  },0);
  const background = (patch, extent) => {
    const width = Math.min(edge, Math.max(1, Math.floor(extent)));
    const colors = new Map();
    // Look just inside the start of the word. Accept a solid majority,
    // otherwise preserve the original baseline sample on mixed backgrounds.
    for (let y=0; y<width; y++) {
      for (let x=0; x<width; x++) {
        const i=((edge-1-y)*edge+x)*4;
        if (patch[i+3]!==255) continue;
        const key=(patch[i]<<16)|(patch[i+1]<<8)|patch[i+2];
        const count=(colors.get(key)||0)+1;
        if (count>width*width/2) return Array.from(patch.subarray(i,i+4));
        colors.set(key,count);
      }
    }
    const origin=(edge-1)*edge*4;
    return Array.from(patch.subarray(origin,origin+4));
  };
  const marked=new Map();
  const visit=(node,level=0)=>{
    if (!node) return;
    if (/^H[1-6]$/.test(node.role)) level=Number(node.role[1]);
    if (level && node.id) marked.set(node.id,level);
    for (const child of node.children||[]) visit(child,level);
  };
  if (page.getStructTree) visit(await page.getStructTree().catch(()=>null));
  const stack=[], text=[];
  for(const t of (await page.getTextContent({includeMarkedContent:true})).items) {
    if (t.type==="endMarkedContent") { stack.pop(); continue; }
    if (t.type?.startsWith("beginMarkedContent")) {stack.push(marked.get(t.id)||stack.at(-1)||0);continue;}
    if (!t.str?.trim() || text.length>=8000) continue;
    const m=pdfjs.Util.transform(view.transform,t.transform), [x,y]=m.slice(4);
    let ratio=null;
    const sample=bg.get(Math.round(x)+":"+Math.round(y));
    const paper=sample && background(sample[1],m[0]>0 && Math.abs(m[1])<.01 ?
      Math.min(t.width,t.height*.4)*view.scale : 1);
    if (paper && paper[3]===255) {
      const f=luminance(sample[0].slice(1).match(/../g).map(hex=>parseInt(hex,16)));
      const b=luminance(paper);
      ratio=(Math.max(f,b)+.05)/(Math.min(f,b)+.05);
    }
    const font=page.commonObjs?.has(t.fontName) ? page.commonObjs.get(t.fontName) : null;
    const family=font?.name||"";
    const bold=!!(font?.bold || font?.black || /bold|black|heavy/i.test(family));
    text.push({family,bold,ink:sample?.[0],level:stack.at(-1)||0,text:t.str.slice(0,500),x:x/w,y:y/h,top:(y-t.height*view.scale)/h,end:(x+t.width*view.scale)/w,
      upright:Math.abs(m[1])<.01 && m[0]>0, size:t.height,ratio});
  }
  const pixels=ctx.getImageData(0,0,w,h).data;
  let blank=true;
  for(let i=0;i<pixels.length;i+=4) {
    if (Math.min(pixels[i],pixels[i+1],pixels[i+2])<245) {blank=false;break;}
  }
  page.cleanup();
  return {png:canvas.toDataURL().split(",")[1],text,images,icons,blank,hasBitmap};
}
