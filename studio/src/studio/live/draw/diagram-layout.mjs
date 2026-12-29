// Coordinates are in Excalidraw scene units. Ink and labels can extend in
// every direction. The camera, never the geometry, scales to fit the screen.
const colors = {
  ink: ['#292640', '#f4f3fa'], blue: ['#2058aa', '#cce8ff'],
  red: ['#bf3047', '#ffd5cf'], green: ['#097352', '#c1f1d8'],
  gold: ['#955907', '#ffe697'], violet: ['#603ab9', '#e2d9ff'],
  gray: ['#49586d', '#e1e6ec']
}
const paletteNames = new Map(Object.entries(colors).map(([name,[stroke]])=>[stroke,name]))
// The compact wire palette names this color "violet", older saved steps "purple".
colors.purple=colors.violet
export const strokeName = stroke => paletteNames.get(stroke)
const segmenter=new Intl.Segmenter(undefined,{granularity:'grapheme'})
const graphemes=text=>Array.from(segmenter.segment(text),s=>s.segment)
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x))
const dist = (p, q) => Math.hypot(q[0] - p[0], q[1] - p[1])
const center = r => [r.x + r.width / 2, r.y + r.height / 2]
const inside = (r, x, y) => {
  const u = (x - r.x) / r.width - .5, v = (y - r.y) / r.height - .5
  return r.type === 'ellipse' ? u*u + v*v < .25 : Math.abs(u) < .5 && Math.abs(v) < .5
}

// Use the distance to each landmark as the spline parameter. The harmonic
// mean of the two slopes gives one tangent on both sides of a join, and
// becomes zero at a local extremum, preventing overshoot in either axis.
function tangent(a,b,c,h0,h1) {
  const incoming=(b-a)/h0, outgoing=(c-b)/h1
  if(incoming*outgoing<=0)return 0
  const w0=2*h1+h0,w1=h1+2*h0
  return (w0+w1)/(w0/incoming+w1/outgoing)
}

const mid=(a,b)=>[(a[0]+b[0])/2,(a[1]+b[1])/2]
function flatten(a,b,c,d,out,depth=0){
  // The cubic stays inside its control hull. A flat interval needs only one
  // chord; refine the bends, with an absolute bound for very large coordinates.
  const dx=d[0]-a[0],dy=d[1]-a[1],length=Math.hypot(dx,dy)
  const deviation=p=>Math.abs(dx*(p[1]-a[1])-dy*(p[0]-a[0]))
  if(depth>=7 || (deviation(b)<=length*.26&&deviation(c)<=length*.26)){
    out.push(a)
    return
  }
  const ab=mid(a,b),bc=mid(b,c),cd=mid(c,d),abc=mid(ab,bc),bcd=mid(bc,cd)
  const split=mid(abc,bcd)
  flatten(a,ab,abc,split,out,depth+1)
  flatten(split,bcd,cd,d,out,depth+1)
}

export function smooth(points,closed){
  const n=points.length
  if(n<3)return points
  const at=i=>points[closed?(i+n)%n:clamp(i,0,n-1)]
  const intervals=points.map((p,i)=>Math.max(.001,dist(p,at(i+1))))
  const slopes=points.map((p,i)=>{
    const a=at(i-1),b=at(i+1),before=intervals[(i+n-1)%n],after=intervals[i]
    return p.map((v,k)=>{
      if(!closed&&i===0)return (b[k]-v)/after
      if(!closed&&i===n-1)return (v-a[k])/before
      return tangent(a[k],v,b[k],before,after)
    })
  })
  const out=[]
  for(let i=0;i<n-(closed?0:1);i++){
    const a=at(i),b=at(i+1),scale=intervals[i]/3
    const u=a.map((v,k)=>v+slopes[i][k]*scale)
    const v=b.map((w,k)=>w-slopes[(i+1)%n][k]*scale)
    flatten(a,u,v,b,out)
  }
  if(!closed)out.push(points.at(-1))
  return out
}

// Look for proper crossings, including the implicit edge back to landmark 0.
// Shared endpoints and tangencies are not crossings. Skip disjoint x ranges
// so the same check stays inexpensive on subdivided curves.
const side=(a,b,p)=>(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
function crossing(points) {
  const edges=points.map((a,i)=>{
    const b=points[(i+1)%points.length]
    return {i,a,b,left:Math.min(a[0],b[0]),right:Math.max(a[0],b[0])}
  }).sort((a,b)=>a.left-b.left)
  for(let i=0;i<edges.length;i++){
    const {a,b,right}=edges[i]
    for(let j=i+1;j<edges.length&&edges[j].left<=right;j++){
      const {a:c,b:d}=edges[j]
      if(a===d||b===c)continue
      if(side(a,b,c)*side(a,b,d)<0&&side(c,d,a)*side(c,d,b)<0){
        return [Math.min(edges[i].i,edges[j].i),Math.max(edges[i].i,edges[j].i)]
      }
    }
  }
}

function contourPath(points){
  // A 2-opt reversal removes two crossing edges without moving a landmark
  // or changing the starting point. Bound repairs for malformed model output.
  let pair=crossing(points)
  for(let n=0;pair&&n<points.length*4;n++){
    const [i,j]=pair
    points.splice(i+1,j-i,...points.slice(i+1,j+1).reverse())
    pair=crossing(points)
  }
  const path=smooth(points,true)
  // Interpolating a very narrow bend can also introduce a crossing.
  return crossing(path)?points:path
}

// Earlier saved lessons use corner pairs for both boxes and ovals.
// Convert only those steps, leaving native board commands untouched.
function legacyCommand({kind,color,points,text}) {
  const [x,y,right,bottom]=points
  if(kind==='text')return [kind,x,y,text,color]
  if(kind==='box')return [kind,x,y,right-x,bottom-y,color]
  if(kind==='oval')return [kind,(x+right)/2,(y+bottom)/2,(right-x)/2,(bottom-y)/2,color]
  return [kind,color,...points]
}

function skeleton(command) {
  if(Array.isArray(command?.points))command=legacyCommand(command)
  if (!Array.isArray(command)) return
  const [kind,x,y,w,h,c]=command
  const shape=kind==='box'||kind==='oval'
  const color=kind==='text'?h:shape?c:x
  const [strokeColor,bg]=colors[color]||colors.ink
  const base={strokeColor,strokeWidth:2.5,roughness:0,fillStyle:'solid'}
  if (kind==='text') {
    if (!Number.isFinite(x)||!Number.isFinite(y)||typeof w!=='string'||!w.trim()) return
    return {...base,type:'text',x,y,text:w.trim().replace(/\s+/g,' '),fontFamily:1}
  }
  if (shape) {
    if (![x,y,w,h].every(Number.isFinite)||w<=0||h<=0) return
    return kind==='box'
      ? {...base,type:'rectangle',x,y,width:w,height:h,backgroundColor:bg}
      : {...base,type:'ellipse',x:x-w,y:y-h,width:w*2,height:h*2,backgroundColor:bg}
  }
  if (!['line','dashed','arrow','curve','shape','contour'].includes(kind)) return
  if (kind==='dashed') base.strokeStyle='dashed'
  let points=[]
  for (let i=2;i<command.length;i+=2) {
    if (!Number.isFinite(command[i])||!Number.isFinite(command[i+1])) return
    const p=[command[i]-y,command[i+1]-w]
    if (!points.length||dist(p,points.at(-1))>.01) points.push(p)
  }
  if (points.length<2) return
  const closed=kind==='shape'||kind==='contour'
  if (closed&&dist(points[0],points.at(-1))<.01) points.pop()
  if (closed&&points.length<3) return
  if (kind==='contour') points=contourPath(points)
  if (kind==='curve') points=smooth(points,false)
  if (closed) points.push([0,0])
  return {...base,type:kind==='arrow'?'arrow':'line',x:y,y:w,points,
    backgroundColor:closed?bg:'transparent',endArrowhead:kind==='arrow'?'arrow':null}
}

function outline(el) {
  if (el.points) return el.points.map(([dx,dy])=>[el.x+dx,el.y+dy])
  const {x,y,width:w,height:h}=el
  return [[x,y],[x+w,y],[x+w,y+h],[x,y+h],[x,y]]
}

// For a flowchart arrow drawn between two labeled node centers, leave the
// interiors for the labels. A vector or pointer with one free end is untouched.
function clipConnector(el, nodes) {
  if (el.type!=='arrow'||el.points.length!==2) return
  const [a,b]=outline(el)
  const nodeAt=pt=>nodes.find(n=>dist(center(n),pt)<.18*Math.min(n.width,n.height))
  const source=nodeAt(a),target=nodeAt(b)
  if (!source||!target||source===target) return
  const len=dist(a,b), ux=(b[0]-a[0])/len, uy=(b[1]-a[1])/len
  const inset=(n,pt,sign)=>{
    let low=0,high=len
    for(let i=0;i<12;i++) {
      const t=(low+high)/2
      if (inside(n,pt[0]+ux*t*sign,pt[1]+uy*t*sign)) low=t
      else high=t
    }
    return high+5
  }
  const from=inset(source,a,1),to=inset(target,b,-1)
  if (from+to+18>len) return
  el.x+=from*ux
  el.y+=from*uy
  el.points[1]=[ux*(len-from-to),uy*(len-from-to)]
}

const blankBounds=()=>({left:Infinity,top:Infinity,right:-Infinity,bottom:-Infinity})
function expand(bounds,left,top,right,bottom,pad=0){
  bounds.left=Math.min(bounds.left,left-pad)
  bounds.top=Math.min(bounds.top,top-pad)
  bounds.right=Math.max(bounds.right,right+pad)
  bounds.bottom=Math.max(bounds.bottom,bottom+pad)
}

// Test an ellipse's actual boundary, including the case of a label sitting
// entirely inside a cell. A polygon approximation can miss its edge at scale.
function crossesEllipse(el,r){
  const [x,y]=center(el),rx=el.width/2,ry=el.height/2
  const u=Math.abs(r.x+r.width/2-x),v=Math.abs(r.y+r.height/2-y)
  const w=r.width/2,h=r.height/2
  return (Math.max(0,u-w)/rx)**2+(Math.max(0,v-h)/ry)**2<=1 &&
    ((u+w)/rx)**2+((v+h)/ry)**2>=1
}

// Index ink by its bounding boxes, with memory proportional to segment count
// instead of distance between objects. Each leaf performs exact intersections.
function tree(entries){
  if(!entries.length)return null
  const bounds=blankBounds()
  for(const e of entries)expand(bounds,e.left,e.top,e.right,e.bottom)
  if(entries.length<=8)return {...bounds,entries}
  const horizontal=bounds.right-bounds.left>=bounds.bottom-bounds.top
  const middle=horizontal?e=>e.left+e.right:e=>e.top+e.bottom
  entries.sort((a,b)=>middle(a)-middle(b))
  const split=entries.length>>1
  return {...bounds,first:tree(entries.slice(0,split)),second:tree(entries.slice(split))}
}
function intersects(node,r){
  if(!node||r.x>node.right||r.x+r.width<node.left||r.y>node.bottom||r.y+r.height<node.top)return false
  if(!node.entries)return intersects(node.first,r)||intersects(node.second,r)
  for(const entry of node.entries){
    if(entry.ellipse?crossesEllipse(entry.ellipse,r):crosses(entry.a,entry.b,r,0))return true
  }
  return false
}

function strokeIndex(strokes){
  const entries=[]
  const segment=(a,b)=>entries.push({a,b,
    left:Math.min(a[0],b[0]),top:Math.min(a[1],b[1]),
    right:Math.max(a[0],b[0]),bottom:Math.max(a[1],b[1])})
  for(const el of strokes){
    if(el.type==='ellipse'){
      entries.push({ellipse:el,left:el.x,top:el.y,right:el.x+el.width,bottom:el.y+el.height})
      continue
    }
    const path=outline(el)
    for(let i=1;i<path.length;i++)segment(path[i-1],path[i])
    if(el.type==='arrow'){
      const a=path.at(-2),b=path.at(-1),len=dist(a,b)
      const size=Math.min(32,len*.55),dx=(b[0]-a[0])*size/len,dy=(b[1]-a[1])*size/len
      for(const sign of [-1,1])segment(b,[b[0]-dx+sign*dy*.42,b[1]-dy-sign*dx*.42])
    }
  }
  const root=tree(entries)
  const bounds=blankBounds()
  if(root)expand(bounds,root.left,root.top,root.right,root.bottom,2)
  return {bounds,hits:(x,y,w,h)=>intersects(root,{x:x-8,y:y-8,width:w+16,height:h+16})}
}

const overlaps=(a,b,gap=10)=>a.x<b.x+b.width+gap&&a.x+a.width+gap>b.x&&a.y<b.y+b.height+gap&&a.y+a.height+gap>b.y

// Slab intersection, including the label's breathing room. Sampling a finite
// number of points along a leader can miss intersections on diagonals.
function crosses(a,b,r,gap=6){
  let start=0,end=1
  for(let axis=0;axis<2;axis++){
    const min=(axis?r.y:r.x)-gap, max=min+(axis?r.height:r.width)+2*gap
    const d=b[axis]-a[axis]
    if(!d){
      if(a[axis]<min||a[axis]>max)return false
      continue
    }
    const u=(min-a[axis])/d,v=(max-a[axis])/d
    start=Math.max(start,Math.min(u,v))
    end=Math.min(end,Math.max(u,v))
    if(start>end)return false
  }
  return true
}

function leaderFor(el,loc,labels){
  const x=clamp(el.x,loc.x,loc.x+loc.width),y=clamp(el.y,loc.y,loc.y+loc.height)
  const dx=el.x-x,dy=el.y-y,len=Math.hypot(dx,dy)
  if(len<26)return
  const a=[x+dx*7/len,y+dy*7/len],b=[el.x,el.y]
  if(labels.some(l=>crosses(a,b,l)))return
  return {type:'line',x:a[0],y:a[1],points:[[0,0],[b[0]-a[0],b[1]-a[1]]],
    strokeStyle:'dashed',strokeColor:el.strokeColor,strokeWidth:1.4,roughness:0}
}

function textVariants(label,measure,font) {
  // Wrap at word boundaries before reducing type size. Preserve complete names
  // and formulas, including unbroken mathematical or non-Latin strings.
  const variants=[]
  for(const size of [font,Math.round(font*.88),Math.round(font*.76)]) {
    const lines=[]
    let line=''
    for(const word of label.split(' ')){
      const candidate=line?line+' '+word:word
      if(line&&measure(candidate,size).width>320){lines.push(line);line=''}
      if(measure(word,size).width>350){
        for(const char of graphemes(word)){
          if(measure(line+char,size).width>340){lines.push(line);line=''}
          line+=char
        }
      }else line=line?line+' '+word:word
    }
    if(line)lines.push(line)
    const text=lines.join('\n')
    const m=measure(text,size)
    variants.push({text,fontSize:size,width:Math.ceil(m.width*1.04)+4,height:Math.ceil(m.height)+3})
  }
  return variants
}

function placeText(groups,measure,font) {
  const elements=groups.flat(),strokes=elements.filter(el=>el.type!=='text')
  const labels=elements.filter(el=>el.type==='text')
  const solids=strokes.filter(el=>el.type==='rectangle'||el.type==='ellipse')
    .sort((a,b)=>a.width*a.height-b.width*b.height)
  const nodes=solids.filter(el=>labels.some(l=>inside(el,l.x,l.y)))
  strokes.forEach(el=>clipConnector(el,nodes))
  const {bounds,hits}=strokeIndex(strokes)
  const placed=new Map(),leaders=new Map(),paths=[]
  const owner=(x,y)=>solids.find(s=>inside(s,x,y))
  const candidates=labels.map(el=>({el,variants:textVariants(el.text,measure,font)}))
  // Keep streamed labels stable by processing in drawing order. Reconsider them
  // if an incoming stroke passes through the previous placement.
  for(const {el,variants} of candidates){
    const anchor=owner(el.x,el.y)
    let best=Infinity,loc
    const occupied=[...placed.values()]
    for(const v of variants){
      const {width:w,height:h}=v
      const consider=(cx,cy)=>{
        const x=cx-w/2,y=cy-h/2
        let cost=Math.hypot(x+w/2-el.x,y+h/2-el.y)+(font-v.fontSize)*6
        if(cost>=best||hits(x,y,w,h))return
        const r={x,y,width:w,height:h}
        if(occupied.some(l=>overlaps(r,l))||paths.some(([a,b])=>crosses(a,b,r)))return
        const container=owner(x+w/2,y+h/2)
        if(container!==anchor){
          if(container)return
          cost+=60
        }
        if(cost<best){best=cost;loc={...el,...v,x,y}}
      }
      if(anchor)consider(...center(anchor))
      for(let radius=0;radius<Math.min(270,best);radius+=10){
        const steps=radius?Math.ceil(radius*.62):1
        for(let i=0;i<steps;i++){
          const angle=i*2*Math.PI/steps
          consider(el.x+radius*Math.cos(angle),el.y+radius*Math.sin(angle))
        }
      }
      if(!loc&&v===variants.at(-1)){
        // If the immediate area is fully occupied, search all four directions
        // before extending the bounds. At least one candidate beyond the
        // current ink is always clear, even for a wall of repeated labels.
        for(let radius=280;radius<Math.min(best,1200);radius+=40){
          consider(el.x,el.y-radius);consider(el.x,el.y+radius)
          consider(el.x-radius,el.y);consider(el.x+radius,el.y)
        }
        consider(el.x,bounds.top-16-h/2);consider(el.x,bounds.bottom+16+h/2)
        consider(bounds.left-16-w/2,el.y);consider(bounds.right+16+w/2,el.y)
      }
      if(best<24)break
    }
    const leader=leaderFor(el,loc,occupied)
    if(leader){
      leaders.set(el,leader)
      const path=outline(leader)
      paths.push(path)
      for(const [x,y] of path)expand(bounds,x,y,x,y,1)
    }
    placed.set(el,loc)
    expand(bounds,loc.x,loc.y,loc.x+loc.width,loc.y+loc.height)
  }
  return {
    groups:groups.map(group=>group.flatMap(el=>el.type==='text'?[leaders.get(el),placed.get(el)].filter(Boolean):[el])),
    bounds:elements.length?bounds:{left:0,top:0,right:0,bottom:0}
  }
}

export function layoutDiagram(steps,measure,font=27) {
  const groups=steps.map(s=>(s.draw||[]).map(skeleton).filter(Boolean))
  return placeText(groups,measure,font)
}

// Arc length, rather than point count, drives the pen. Reuse per-path lengths
// between frames so dense curves and short straight strokes move consistently.
const lengths=new WeakMap()
function distances(points){
  if(!lengths.has(points)){
    const sums=[0]
    for(let i=1;i<points.length;i++)sums.push(sums.at(-1)+dist(points[i-1],points[i]))
    lengths.set(points,sums)
  }
  return lengths.get(points)
}
export function reveal(el,f){
  if(f>=1)return el
  const partial={...el,version:el.version+Math.ceil(f*1000)+1,versionNonce:Math.floor(f*1000000)}
  if(el.points){
    const sums=distances(el.points),target=f*sums.at(-1)
    let i=0
    while(i<sums.length-2&&sums[i+1]<target)i++
    const p=el.points[i],q=el.points[i+1],t=(target-sums[i])/(sums[i+1]-sums[i]||1)
    partial.points=[...el.points.slice(0,i+1),p.map((v,k)=>v+(q[k]-v)*t)]
    partial.backgroundColor='transparent'
    partial.endArrowhead=null
  }else if(el.type==='text'){
    const letters=graphemes(el.text)
    partial.text=letters.slice(0,Math.ceil(f*letters.length)).join('')
  }else{
    // Keep borders clear of labels during animation as well as at the end.
    partial.opacity=Math.ceil(100*f)
  }
  return partial
}
