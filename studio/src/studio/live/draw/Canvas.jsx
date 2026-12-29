import React,{useLayoutEffect,useImperativeHandle,useMemo,useRef,useState} from 'react'
import {Excalidraw,convertToExcalidrawElements,CaptureUpdateAction} from '@excalidraw/excalidraw'
import '@excalidraw/excalidraw/index.css'
import './canvas.css'
import {layoutDiagram,reveal} from './diagram-layout.mjs'
import {inkBox,placeAddition,snapshotBoard,union} from './board-world.mjs'
import BoardCamera from './BoardCamera'

function measureLabel(text,size){
  const ctx=measureLabel.context??=document.createElement('canvas').getContext('2d')
  ctx.font=size+'px Virgil, sans-serif'
  const lines=text.split('\n')
  // Virgil falls back to a system face for Indic writing systems. Include
  // the overhang of vowel signs and marks when placing labels and callouts.
  const metrics=lines.map(line=>ctx.measureText(line))
  return {
    width:Math.max(...metrics.map(m=>Math.max(m.width,m.actualBoundingBoxLeft+m.actualBoundingBoxRight))),
    height:lines.length*Math.max(size*1.25,...metrics.map(m=>m.actualBoundingBoxAscent+m.actualBoundingBoxDescent))
  }
}

// Only newly generated ink enters the solver. A previous board is a frozen
// Excalidraw snapshot, so even streamed follow-ups cannot move old labels.
function sceneFor(plan,fontSize){
  if(!plan)return null
  const {base,still}=plan
  if(still)return {steps:[],targets:[],bounds:still.bounds,focus:still.view||still.bounds,prior:still.elements}
  const {groups,bounds:local}=layoutDiagram(plan.steps,measureLabel,fontSize)
  const targets=plan.steps.map(s=>(s.targets||[]).map(id=>base?.ids.get(id)).filter(Boolean))
  const hasInk=groups.some(group=>group.length)
  const addition=base&&hasInk?placeAddition(base,local,targets.flat()):null
  const shapes=groups.flat()
  if(addition)for(const el of shapes){el.x+=addition.dx;el.y+=addition.dy}
  const converted=shapes.length?convertToExcalidrawElements(shapes):[]
  let offset=0
  const steps=groups.map(group=>{
    const result=converted.slice(offset,offset+group.length)
    offset+=group.length
    return result
  })
  const detail=addition?.rect||(hasInk?local:null)
  const bounds=union([base?.bounds,detail].filter(Boolean))
  let focus
  if(base){
    // Keep a single diagram in context. On an extensive board use just the
    // referenced neighborhood and the new detail, leaving Fit for the overview.
    const near=union([...targets.flat().map(inkBox),detail].filter(Boolean))
    const wide=bounds.right-bounds.left>1900||bounds.bottom-bounds.top>1350
    focus=wide&&near?near:bounds
  }
  return {steps,targets,bounds,focus,prior:base?.elements||[]}
}

function visibleElements(scene,frame){
  if(!scene)return []
  const {index,f}=frame
  if(index<0)return scene.prior
  const elements=scene.steps.slice(0,index).flat()
  const group=scene.steps[index]||[]
  group.forEach((el,i)=>{
    const ratio=Math.min(1,f*group.length-i)
    if(ratio>0)elements.push(reveal(el,ratio))
  })
  const layer=el=>el.type==='text'?2:el.backgroundColor==='transparent'?1:0
  return scene.prior.concat(elements.sort((a,b)=>layer(a)-layer(b)))
}

// Ink emphasis lives in an overlay so it can follow speech and disappear at
// the next cue without baking highlight marks into the student's scene.
function Trace({el,f}){
  const {left,top,right,bottom}=inkBox(el)
  const w=right-left,h=bottom-top
  const text=el.type==='text'
  const props={pathLength:1,strokeDasharray:'1 1',strokeDashoffset:1-Math.min(1,.04+f*2.3)}
  const path=el.points&&!el.angle?el.points.map(([x,y])=>(x+el.x)+','+(y+el.y)).join(' '):null
  return <g className="boardTrace" data-mark={el.id}>
    {text?<rect x={left-6} y={top-3} rx={6} width={w+12} height={h+6} fill="#ffc424" opacity=".32"/>:null}
    {text?<path d={'M'+left+' '+(bottom+2)+' Q'+(left+w*.5)+' '+(bottom+5)+' '+right+' '+(bottom+2)} {...props}/>:
      path?<polyline points={path} {...props}/>:
      el.type==='ellipse'?<ellipse cx={left+w/2} cy={top+h/2} rx={w/2+4} ry={h/2+4} {...props}/>:
      <rect x={left-4} y={top-4} width={w+8} height={h+8} rx={8} {...props}/>}
  </g>
}
export default function Canvas({plan,frame,editing,ready,onLabel,boardRef,lang}){
  const [editor,set]=useState(null),[api,mount]=useState(null),box=useRef(),camera=useRef()
  // Excalidraw installs its initial empty scene asynchronously. The first
  // rendered frame must come after that write, including paused stills.
  useLayoutEffect(()=>{
    if(!editor)return
    const id=requestAnimationFrame(()=>mount(editor))
    return ()=>cancelAnimationFrame(id)
  },[editor])
  const [fontSize,setFontSize]=useState(27)
  const [fontsReady,refreshFonts]=useState(0)
  const scene=useMemo(()=>sceneFor(plan,fontSize),[plan?.steps,plan?.base,plan?.still,fontSize,fontsReady])
  const [edited,setEdited]=useState(null),wasEditing=useRef(false)
  // Voice transcripts and chat input can re-render a paused frame.
  // Only new drawing progress, not a new object identity, replaces edits.
  const retained=edited&&edited.turn===plan?.turnId&&edited.still===plan?.still&&edited.frame.index===frame.index&&edited.frame.f===frame.f?edited:null
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches
  const ink=useMemo(()=>retained?.ink||visibleElements(scene,reduced?{index:frame.index,f:1}:frame),[scene,frame.index,frame.f,retained,reduced])
  const targets=retained?[]:scene?.targets[frame.index]||[]

  useImperativeHandle(boardRef,()=>({
    snapshot(question,selection){
      if(!api||!plan)return null
      return snapshotBoard(api.getSceneElements(),plan.base?.context.title||plan.title||'',question,selection,camera.current?.viewport())
    }
  }),[api,plan])

  useLayoutEffect(()=>{
    if(!api)return
    const resize=()=>{
      const {clientWidth:width,clientHeight:height}=box.current
      if(!width||!height)return
      setFontSize(width<600||height<330?32:27)
    }
    const observer=new ResizeObserver(resize)
    observer.observe(box.current)
    resize()
    ready(true)
    const loaded=e=>{
      if(e.fontfaces.some(f=>f.family.includes('Virgil')))refreshFonts(n=>n+1)
    }
    document.fonts?.addEventListener('loadingdone',loaded)
    void document.fonts?.load('32px Virgil').catch(()=>{})
    return ()=>{
      observer.disconnect()
      document.fonts?.removeEventListener('loadingdone',loaded)
    }
  },[api,ready])

  useLayoutEffect(()=>{
    if(!api)return
    if(editing){wasEditing.current=plan?.turnId;return}
    if(wasEditing.current&&wasEditing.current===plan?.turnId){
      wasEditing.current=false
      const elements=api.getSceneElements()
      setEdited({turn:plan.turnId,still:plan.still,frame,ink:elements,bounds:union(elements.map(inkBox))})
      return
    }
    wasEditing.current=false
    if(!retained){
      if(edited)setEdited(null)
      api.updateScene({elements:ink,captureUpdate:CaptureUpdateAction.NEVER})
    }
  },[api,ink,editing,retained,edited,plan?.turnId,plan?.still,frame.index,frame.f])

  const labels=[]
  if(plan&&!editing&&onLabel)for(const el of ink){
    if(el.type!=='text'||el.text!==el.originalText&&el.originalText)continue
    const text=el.text.replace(/\s+/g,' ').trim()
    if(!text)continue
    labels.push(<button key={el.id} type="button" title={'Ask about '+text} data-mark={el.id}
      aria-label={'Ask about '+text} onClick={()=>onLabel(text,el.id)}
      style={{left:el.x-3,top:el.y-3,width:el.width+6,height:el.height+6,transform:'rotate('+el.angle+'rad)'}}/>)
  }
  const description=plan?.steps.slice(0,frame.index+1).map(s=>s.say).join(' ')
  return <div className={'surface '+(editing?'editing':'')} ref={box}>
    <div className="chalk-live-board" role={editing||!plan?undefined:'img'}
      lang={lang} aria-label={plan&&!editing?description||'Live whiteboard':undefined}>
      <Excalidraw excalidrawAPI={set} viewModeEnabled={!editing} zenModeEnabled={!editing}
        handleKeyboardGlobally={false} autoFocus={false}
        initialData={{appState:{viewBackgroundColor:'transparent'}}}/>
    </div>
    <BoardCamera api={api} box={box} cameraRef={camera} editing={editing} turn={plan?.turnId}
      bounds={retained?.bounds||scene?.bounds} focus={retained?undefined:scene?.focus} still={plan?.still}>
      {targets.length>0&&<svg className="emphasis" width="1" height="1" aria-hidden="true">
        {targets.map(el=><Trace key={el.id} el={el} f={reduced?1:frame.f}/>)}
      </svg>}
      {labels}
    </BoardCamera>
  </div>
}
