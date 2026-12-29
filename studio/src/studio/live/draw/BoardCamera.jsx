import React,{useRef,useLayoutEffect,useImperativeHandle} from 'react'
import {Maximize, Minus, Plus} from 'lucide-react'
import {fitView,overlaps,visibleWorld,zoomAt} from './board-world.mjs'
import {CaptureUpdateAction} from '@excalidraw/excalidraw'

// Both the Excalidraw viewport and the interactive overlay use this camera.
export default function BoardCamera({api,box,cameraRef,editing,turn,bounds,focus,still,children}){
  const view=useRef({x:0,y:0,scale:1}),drag=useRef(new Map())
  const nav=useRef(),label=useRef(),animation=useRef(),manual=useRef(false)
  const toolbar=useRef(),fade=useRef()
  const last=useRef(),current=useRef()
  current.current={bounds,focus,still,editing}
  function showToolbar(){
    const bar=toolbar.current
    if(!bar)return
    if(bar.dataset.active===undefined)bar.dataset.active=''
    clearTimeout(fade.current)
    fade.current=setTimeout(()=>delete bar.dataset.active,1800)
  }
  function write(next){
    if(!api||!box.current)return
    view.current=next
    const {x,y,scale}=next
    box.current.style.setProperty('--diagram-view','translate('+x+'px,'+y+'px) scale('+scale+')')
    if(label.current)label.current.textContent=(scale*100).toFixed(scale<.01?1:0)+'%'
    api.updateScene({appState:{zoom:{value:scale},scrollX:x/scale,scrollY:y/scale},captureUpdate:CaptureUpdateAction.NEVER})
  }
  function fit(rect,animate=false){
    const {clientWidth:w,clientHeight:h}=box.current
    cancelAnimationFrame(animation.current)
    if(!w||!h||!rect)return
    // The archived viewport already includes padding. Re-applying fitView
    // here would gradually shrink the diagram on each trip through history.
    if(rect===current.current.still?.view){
      const width=rect.right-rect.left,height=rect.bottom-rect.top
      if(width>0&&height>0&&overlaps(rect,current.current.bounds)){
        const scale=Math.min(8,w/width,h/height)
        return write({scale,x:(w-(rect.left+rect.right)*scale)/2,y:(h-(rect.top+rect.bottom)*scale)/2})
      }
      rect=current.current.bounds
    }
    const next=fitView(rect,w,h)
    const from=view.current,start=performance.now()
    if(!animate||matchMedia('(prefers-reduced-motion: reduce)').matches)return write(next)
    const move=now=>{
      const f=Math.min(1,Math.max(0,(now-start)/300)),t=1-(1-f)**3
      const mix=key=>from[key]+(next[key]-from[key])*t
      write({x:mix('x'),y:mix('y'),scale:mix('scale')})
      if(f<1)animation.current=requestAnimationFrame(move)
    }
    animation.current=requestAnimationFrame(move)
  }
  function viewport(){
    const {clientWidth:w,clientHeight:h}=box.current
    return w&&h?visibleWorld(view.current,w,h):undefined
  }
  useImperativeHandle(cameraRef,()=>({viewport}))
  function takeControl(){
    showToolbar()
    cancelAnimationFrame(animation.current)
    manual.current=true
  }
  function zoom(factor){
    takeControl()
    write(zoomAt(view.current,factor,box.current.clientWidth/2,box.current.clientHeight/2))
  }
  useLayoutEffect(()=>{
    if(!api||!box.current)return
    const observer=new ResizeObserver(()=>{
      const state=current.current
      if(!state.editing&&state.bounds){
        manual.current=false
        fit(state.focus||state.bounds)
      }
    })
    observer.observe(box.current)
    return ()=>{observer.disconnect();cancelAnimationFrame(animation.current)}
  },[api])
  useLayoutEffect(()=>{
    if(!api||!box.current)return
    const fresh=last.current!==(still||turn)
    last.current=still||turn
    if(fresh||editing)cancelAnimationFrame(animation.current)
    if(editing){manual.current=true;return}
    if(!bounds)return
    if(fresh)manual.current=false
    if(manual.current){
      const {zoom,scrollX,scrollY}=api.getAppState()
      write({scale:zoom.value,x:scrollX*zoom.value,y:scrollY*zoom.value})
      return
    }
    const area=focus||bounds,v=viewport()
    if(!v)return
    if(still)return fit(area)
    // Repeated highlights inside the current view shouldn't move the camera.
    const visible=area.left>=v.left&&area.right<=v.right&&area.top>=v.top&&area.bottom<=v.bottom
    if(visible&&(focus||!fresh))return
    fit(area,!!focus||!fresh)
  },[api,editing,turn,bounds,focus,still])
  useLayoutEffect(()=>{
    const el=nav.current
    if(!el||!api)return
    const wheel=e=>{
      e.preventDefault()
      takeControl()
      const r=el.getBoundingClientRect()
      const delta=e.deltaY*(e.deltaMode===1?16:1)
      write(zoomAt(view.current,Math.exp(-Math.min(200,Math.max(-200,delta))*.0025),e.clientX-r.left,e.clientY-r.top))
    }
    el.addEventListener('wheel',wheel,{passive:false})
    const bar=toolbar.current
    return ()=>{
      el.removeEventListener('wheel',wheel)
      drag.current.clear()
      clearTimeout(fade.current)
      if(bar)delete bar.dataset.active
    }
  },[api,editing,turn,still])
  function down(e){
    if(e.target.closest('button')||e.button>1)return
    showToolbar()
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current.set(e.pointerId,[e.clientX,e.clientY])
  }
  function move(e){
    const touches=drag.current,prior=touches.get(e.pointerId)
    if(!prior||prior[0]===e.clientX&&prior[1]===e.clientY)return
    takeControl()
    const next=[e.clientX,e.clientY],other=[...touches].find(([id])=>id!==e.pointerId)?.[1]
    touches.set(e.pointerId,next)
    let v=view.current
    if(other){
      const dist=p=>Math.hypot(p[0]-other[0],p[1]-other[1])
      const r=e.currentTarget.getBoundingClientRect()
      v=zoomAt(v,dist(next)/Math.max(1,dist(prior)),other[0]-r.left,other[1]-r.top)
    }else v={...v,x:v.x+next[0]-prior[0],y:v.y+next[1]-prior[1]}
    write(v)
  }
  function release(e){drag.current.delete(e.pointerId)}
  function home(){
    showToolbar()
    manual.current=false
    fit(current.current.bounds,true)
  }
  function focusLabel(e){
    // Tabbing to an offscreen label must move the drawing and its targets
    // together. Native scrolling would only move the invisible hit areas.
    if(e.target===nav.current)return showToolbar()
    if(!e.target.matches('button:focus-visible'))return
    const box=nav.current.getBoundingClientRect(),mark=e.target.getBoundingClientRect()
    const dx=mark.left<box.left||mark.right>box.right?box.left+box.right-mark.left-mark.right:0
    const dy=mark.top<box.top||mark.bottom>box.bottom?box.top+box.bottom-mark.top-mark.bottom:0
    if(!dx&&!dy)return
    takeControl()
    write({...view.current,x:view.current.x+dx/2,y:view.current.y+dy/2})
  }
  function key(e){
    if(e.target!==nav.current)return
    const offset={ArrowUp:[0,58],ArrowDown:[0,-58],ArrowLeft:[58,0],ArrowRight:[-58,0]}[e.key]
    if(offset){
      takeControl()
      write({...view.current,x:view.current.x+offset[0],y:view.current.y+offset[1]})
    }else if(e.key==='Home'||e.key==='0')home()
    else if(e.key==='+'||e.key==='=')zoom(1.25)
    else if(e.key==='-')zoom(.8)
    else return
    e.preventDefault()
    e.stopPropagation()
  }
  if(!api||!turn||editing)return null
  return <>
    <div className="boardGlass" ref={nav} tabIndex={0} role="group" aria-label="Diagram. Drag to pan, scroll or pinch to zoom. Press Home to fit all."
         onFocus={focusLabel} onKeyDown={key} onPointerDown={down} onPointerMove={move} onPointerUp={release} onPointerCancel={release} onLostPointerCapture={release}>
      <div className="diagramLabels">{children}</div>
    </div>
    <div className="boardNav" ref={toolbar} role="group" aria-label="Board view" onPointerMove={showToolbar}>
      <button type="button" title="Zoom out" onClick={()=>zoom(.8)}><Minus size={15}/></button>
      <button type="button" ref={label} title="Actual size" onClick={()=>zoom(1/view.current.scale)}>100%</button>
      <button type="button" title="Zoom in" onClick={()=>zoom(1.25)}><Plus size={15}/></button>
      <button type="button" title="Fit whole board" onClick={home}><Maximize size={15}/></button>
    </div>
  </>
}
