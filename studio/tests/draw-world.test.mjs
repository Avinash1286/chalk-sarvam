import {test} from 'node:test'
import assert from 'node:assert/strict'
import {snapshotBoard,inkBox,overlaps,placeAddition,fitView,zoomAt,visibleWorld} from '../src/studio/live/draw/board-world.mjs'

const label={id:'label',type:'text',text:'Vesicle',x:-5,y:-200,width:100,height:35}
const shape={id:'test',type:'ellipse',x:-150,y:-145,width:250,height:250}
const path={id:'path',type:'line',points:[[0,0],[-425,385],[0,409]],x:-350,y:-30}
test('snapshots preserve native element positions and withhold raw points, files and links',()=>{
 const saved=snapshotBoard([{...path,link:'private'},shape,label],'Synapse','How does a vesicle work?')
 assert.equal(saved.context.focus,'m2')
 assert.deepEqual(saved.context.marks[0],{id:'m2',kind:'text',x:-5,y:-200,w:100,h:35,text:'Vesicle'})
 assert.ok(!JSON.stringify(saved.context).includes('private'))
 assert.ok(!JSON.stringify(saved.context).includes('points'))
 assert.deepEqual(saved.boxes[0],{left:-775,top:-30,right:-350,bottom:379})
 assert.notEqual(saved.elements[1],shape)
 assert.equal(saved.ids.get('m1'),saved.elements[1])
})
test('faraway selected marks survive compacting context',()=>{
 const base=snapshotBoard([label,...Array.from({length:120},(_,i)=>({...shape,x:500+i}))],'Neuron','Why?',{id:label.id})
 assert.equal(base.context.marks.length,90)
 assert.equal(base.context.marks[0].id,base.context.focus)
})
test('implicit focus uses whole words across scripts and explicit taps take priority',()=>{
 const marks=['Cat','Cat photo','घर','किताब','Café'].map((text,i)=>({...label,id:'l'+i,text}))
 const focus=(question,tap)=>snapshotBoard(marks,'',question,tap).context.focus
 assert.equal(focus('What is education?'),'')
 assert.equal(focus('Why a cat photo?'),'m1')
 assert.equal(focus('What is a cat photo?',{id:'l0'}),'m0')
 assert.equal(focus('किताबें क्यों?'),'')
 assert.equal(focus('किताब क्यों?'),'m3')
 assert.equal(focus('Where is the CAFE\u0301?'),'m4')
})
test('the tutor can follow the direction and color of an arrow without seeing its raw path',()=>{
 const arrow={...path,type:'arrow',strokeColor:'#2058aa',points:[[0,0],[-100,-100]],endArrowhead:'arrow'}
 const [mark]=snapshotBoard([arrow],'Signal flow','What moves?').context.marks
 assert.equal(mark.direction,'up-left')
 assert.equal(mark.color,'blue')
 assert.ok(!('points' in mark))
})
test('a close-up uses available width on a wide display and height on a tall one',()=>{
 const figure={id:'cell',type:'rectangle',x:0,y:0,width:380,height:380}
 const name={...label,x:140,y:-65}
 const detail={left:0,top:0,right:300,bottom:230}
 const place=(right,bottom)=>{
  const base=snapshotBoard([figure,name],'Signal','Vesicle',null,{left:0,top:0,right,bottom})
  return placeAddition(base,detail,[name]).rect
 }
 const wide=place(1200,500)
 assert.ok(wide.left>380||wide.right<0)
 assert.ok(wide.top>=name.y&&wide.bottom<=380)
 const tall=place(350,690)
 assert.ok(tall.bottom<name.y)
})
test('repeated additions have a clear margin and retain the exact geometry of all prior ink',()=>{
 const elements=[shape,label,path]
 const detail={left:-240,top:400,right:820,bottom:980}
 for(let i=0;i<28;i++){
  const base=snapshotBoard(elements,'Synapse','Vesicle')
  const {dx,dy,rect}=placeAddition(base,detail,[label])
  assert.ok(base.boxes.every(b=>!overlaps(b,rect,40)))
  assert.equal(rect.right,detail.right+dx)
  assert.equal(rect.bottom,detail.bottom+dy)
  elements.push({type:'rectangle',x:rect.left,y:rect.top,width:1060,height:580})
 }
 assert.deepEqual(inkBox(shape),{left:-150,top:-145,right:100,bottom:105})
})
test('zoom stays anchored at the pointer and full view contains the signed diagram',()=>{
 const scene={left:-17000,top:-300,right:27000,bottom:450}
 const start=fitView(scene,1000,700)
 const v=visibleWorld(start,1000,700)
 assert.ok(scene.left>v.left&&scene.top>v.top&&scene.right<v.right&&scene.bottom<v.bottom)
 const after=zoomAt(start,2,133,370)
 assert.ok(Math.abs((133-after.x)/after.scale-(133-start.x)/start.scale)<1e-6)
 assert.ok(Math.abs((370-after.y)/after.scale-(370-start.y)/start.scale)<1e-6)
})
