import {strokeName} from './diagram-layout.mjs'

// World coordinates are independent of the size and zoom of the viewport.
export function inkBox(el) {
  let left=el.x,top=el.y,right=left+el.width,bottom=top+el.height
  if(el.points?.length){
    left=top=Infinity
    right=bottom=-Infinity
    for(const [x,y] of el.points){
      left=Math.min(left,el.x+x);right=Math.max(right,el.x+x)
      top=Math.min(top,el.y+y);bottom=Math.max(bottom,el.y+y)
    }
  }
  if(el.angle){
    const x=(left+right)/2,y=(top+bottom)/2
    const c=Math.abs(Math.cos(el.angle)),s=Math.abs(Math.sin(el.angle))
    const w=(right-left)/2,h=(bottom-top)/2
    left=x-c*w-s*h;right=x+c*w+s*h
    top=y-s*w-c*h;bottom=y+s*w+c*h
  }
  return {left,top,right,bottom}
}

export function union(rects){
  if(!rects.length)return null
  const result={...rects[0]}
  for(const r of rects){
    result.left=Math.min(result.left,r.left);result.right=Math.max(result.right,r.right)
    result.top=Math.min(result.top,r.top);result.bottom=Math.max(result.bottom,r.bottom)
  }
  return result
}

export const center=r=>[(r.left+r.right)/2,(r.top+r.bottom)/2]
const label=el=>el.text?.replace(/\s+/g,' ').trim().slice(0,90)
const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])

// Compare whole labels across scripts. ASCII word boundaries split Indic
// vowels from their consonants, and substring matches select "cat" in "education".
const words=text=>text.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu,' ').trim()

// Preserve the direction of a flow without sending its individual points.
function arrowDirection(el){
  if(el.type!=='arrow'||!el.points?.length||!el.endArrowhead||el.startArrowhead)return
  const [x,y]=el.points[0],[endX,endY]=el.points.at(-1)
  const angle=Math.atan2(endY-y,endX-x)+(el.angle||0)
  return ['right','down-right','down','down-left','left','up-left','up','up-right'][(Math.round(4*angle/Math.PI)+8)%8]
}

// Freeze the actual visible scene, including edits. Only a compact inventory of
// the relevant ink goes to the model. Raw paths, files and images stay local.
export function snapshotBoard(elements,title,question,selection,view){
  if(!elements.length)return null
  const ink=structuredClone(elements)
  const prompt=' '+words(question)+' '
  const match=ink.find(el=>el.id===selection?.id)||
    ink.find(el=>selection?.text&&label(el)===selection.text)||
    ink.filter(el=>{
      if(el.type!=='text'||!el.text)return false
      const term=words(label(el))
      return term.length>=3&&prompt.includes(' '+term+' ')
    })
      .sort((a,b)=>b.text.length-a.text.length)[0]
  const boxes=ink.map(inkBox)
  const bounds=union(boxes)
  const point=center(match?inkBox(match):view||bounds)
  const ids=new Map()
  const marks=ink.map((el,i)=>{
    const r=boxes[i],id='m'+i
    const kind=el.type==='line'&&el.strokeStyle==='dashed'?'dashed':
      el.type==='line'&&el.backgroundColor!=='transparent'?'contour':el.type
    const text=label(el),color=strokeName(el.strokeColor),direction=arrowDirection(el)
    ids.set(id,el)
    const rank=el===match?-Infinity:distance(center(r),point)-(text?350:0)
    return {rank,mark:{id,kind,...(text?{text}:{}),...(color?{color}:{}),...(direction?{direction}:{}),x:Math.round(r.left),y:Math.round(r.top),
      w:Math.round(r.right-r.left),h:Math.round(r.bottom-r.top)}}
  }).sort((a,b)=>a.rank-b.rank).slice(0,90).map(o=>o.mark)
  return {elements:ink,boxes,bounds,ids,view,context:{title:title.slice(0,100),focus:match?marks[0].id:'',marks}}
}

export function overlaps(a,b,pad=0){
  return a.left<b.right+pad&&a.right>b.left-pad&&a.top<b.bottom+pad&&a.bottom>b.top-pad
}

// Position the entire addition as one unit. Never distort geometry or shift
// existing ink to make room. Outer-edge candidates guarantee a free position.
export function placeAddition(base,detail,targets){
  const target=targets[0]||base.ids.get(base.context.focus)
  const anchor=target?inkBox(target):base.bounds
  const [ax,ay]=center(anchor),w=detail.right-detail.left,h=detail.bottom-detail.top
  const gap=44
  // Score how much the camera would have to zoom out. Tall scenes usually
  // have room beside them on a laptop, and a phone often has space below.
  const view=base.view
  const aspect=view?(view.right-view.left)/Math.max(1,view.bottom-view.top):0
  const span=r=>Math.max(r.bottom-r.top,(r.right-r.left)/aspect)
  const originalSpan=aspect?span(base.bounds):0
  let best=Infinity,placement
  function consider(left,top){
    const rect={left,top,right:left+w,bottom:top+h}
    const growth=aspect?span(union([base.bounds,rect]))-originalSpan:0
    const score=distance([ax,ay],center(rect))+Math.abs(top+h/2-ay)*.12+growth*1.8
    if(score>=best||base.boxes.some(b=>overlaps(rect,b,gap)))return
    best=score
    placement={dx:left-detail.left,dy:top-detail.top,rect}
  }
  for(const r of [base.bounds,anchor,...base.boxes]){
    for(const y of [ay-h/2,r.top,r.bottom-h]){
      consider(r.right+gap,y)
      consider(r.left-gap-w,y)
    }
    for(const x of [ax-w/2,r.left,r.right-w]){
      consider(x,r.bottom+gap)
      consider(x,r.top-gap-h)
    }
  }
  return placement
}

// Scene units map to screen pixels through one uniform transform.
const minScale=.001
export function fitView(bounds,width,height){
  const [cx,cy]=center(bounds)
  // Keep strokes, text ascenders and their highlight halos clear of the edges.
  const gutter=Math.min(42,Math.max(18,Math.min(width,height)*.055))
  const scale=Math.min(1.65,Math.max(minScale,Math.min(
    (width-2*gutter)/Math.max(300,bounds.right-bounds.left),
    (height-2*gutter)/Math.max(170,bounds.bottom-bounds.top))))
  return {x:width/2-scale*cx,y:height/2-scale*cy,scale}
}
export function zoomAt(view,factor,x,y){
  const scale=Math.min(8,Math.max(minScale,view.scale*factor))
  return {x:x-(x-view.x)*scale/view.scale,y:y-(y-view.y)*scale/view.scale,scale}
}
export function visibleWorld({x,y,scale},width,height){
  return {left:-x/scale,top:-y/scale,right:(width-x)/scale,bottom:(height-y)/scale}
}
