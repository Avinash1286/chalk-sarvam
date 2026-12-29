import {test} from 'node:test'
import assert from 'node:assert/strict'
import {layoutDiagram, reveal, smooth} from '../src/studio/live/draw/diagram-layout.mjs'

const measure=(text,size)=>({
  width:Math.max(...text.split('\n').map(line=>line.length))*size*.59,
  height:text.split('\n').length*size*1.25
})
function check(steps,fontSize) {
  const {groups,bounds}=layoutDiagram(steps,measure,fontSize)
  const all=groups.flat()
  const labels=all.filter(e=>e.type==='text')
  assert.equal(labels.length,steps.flatMap(s=>s.draw).filter(a=>a[0]==='text').length)
  for(const [i,a] of labels.entries()) {
    assert.ok(a.x>=bounds.left&&a.y>=bounds.top&&a.x+a.width<=bounds.right&&a.y+a.height<=bounds.bottom)
    for(const b of labels.slice(i+1)){
      assert.ok(a.x+a.width+8<=b.x||b.x+b.width+8<=a.x||a.y+a.height+8<=b.y||b.y+b.height+8<=a.y,
        a.text+' collided with '+b.text)
    }
    for(const e of all){
      if(e.type==='text')continue
      let path=e.points
      if(e.type==='rectangle')path=[[0,0],[e.width,0],[e.width,e.height],[0,e.height],[0,0]]
      if(e.type==='ellipse')path=Array.from({length:129},(_,i)=>[
        e.width*(1+Math.cos(i*Math.PI/64))/2,e.height*(1+Math.sin(i*Math.PI/64))/2
      ])
      for(let j=1;j<path.length;j++){
        const p=path[j-1],q=path[j]
        const samples=Math.ceil(Math.hypot(q[0]-p[0],q[1]-p[1]))
        for(let k=0;k<=samples;k++){
          const x=e.x+p[0]+(q[0]-p[0])*k/samples, y=e.y+p[1]+(q[1]-p[1])*k/samples
          assert.ok(x<a.x-3||x>a.x+a.width+3||y<a.y-3||y>a.y+a.height+3, a.text+' collided with '+e.type)
        }
      }
    }
  }
  return {labels,all,bounds}
}

test('a dashed projection extends the last leg without reversing the arrow',()=>{
  const [arrow,guide]=layoutDiagram([{draw:[
    ['arrow','red',240,500,440,260,740,80],
    ['dashed','gray',440,260,240,380]
  ]}],measure).groups[0]
  assert.deepEqual(arrow.points,[[0,0],[200,-240],[500,-420]])
  assert.equal(guide.type,'line')
  assert.equal(guide.endArrowhead,null)
  assert.equal(reveal(guide,.5).strokeStyle,'dashed')
  assert.deepEqual(guide.points,[[0,0],[-200,120]])
})

test('mitral and aortic labels avoid each other, chambers and later strokes',()=>{
  const steps=[
    {draw:[['box',380,90,170,135,'violet'],['text',410,186,'Left atrium','ink'],
      ['box',386,280,160,118,'violet'],['text',458,396,'Left ventricle','ink']]},
    {draw:[['shape','blue',420,240,440,260,460,240],['text',516,240,'Mitral valve','blue'],
      ['text',532,245,'Aortic valve','red'],['text',467,308,'Two cusps','blue']]},
    {draw:[['line','ink',50,407,922,407],['arrow','red',495,250,688,247]]}
  ]
  for(let i=1;i<=3;i++)check(steps.slice(0,i))
  check(steps,32)
})
test('two labeled flow nodes retain their labels and clip both arrow ends',()=>{
  const {all,labels}=check([{draw:[
    ['box',100,200,200,120,'gold'],['text',200,260,'Start','ink'],
    ['oval',640,260,110,60,'green'],['text',640,260,'Stop','ink'],
    ['arrow','ink',200,260,640,260]
  ]}])
  const arrow=all.find(e=>e.type==='arrow')
  assert.ok(arrow.x>300&&arrow.x+arrow.points[1][0]<530)
  assert.equal(labels[0].x+labels[0].width/2,200)
  assert.equal(labels[1].x+labels[1].width/2,640)
})
test('a later line relocates text without moving the plotted geometry',()=>{
  const steps=[{draw:[['text',330,220,'Speed','gold']]}]
  const before=check(steps)
  const after=check([...steps,{draw:[['line','blue',50,220,900,220]]}])
  assert.notEqual(before.labels[0].y,after.labels[0].y)
  const line=after.all.find(e=>e.type==='line'&&!e.strokeStyle)
  assert.deepEqual([line.x,line.y,line.points],[50,220,[[0,0],[850,0]]])
})
test('a dense diagram keeps all labels, including long equations and overflow',()=>{
  const {bounds,labels}=check([
    {draw:Array.from({length:24},(_,i)=>['line','ink',-20,25*i,1015,25*i])},
    {draw:Array.from({length:10},(_,i)=>['text',500,300,'A fairly long label in this crowded illustration #'+i,'blue'])},
    {draw:[['text',590,100,'x²+y²='.repeat(9),'red'],['oval',990,620,90,60,'green']]}
  ])
  assert.equal(labels.length,11)
  assert.ok(bounds.right>1080&&bounds.bottom>=680)
  assert.equal(labels.at(-1).text.replaceAll('\n',''),'x²+y²='.repeat(9))
})
test('bounded smooth contours, pen speed and partial geometry',()=>{
  const pts=[[0,0],[1,1],[300,2],[301,302]]
  const curve=smooth(pts,false)
  for(const [x,y] of curve)assert.ok(x>=0&&x<=301&&y>=0&&y<=302)
  for(const p of pts)assert.ok(curve.some(([x,y])=>x===p[0]&&y===p[1]))
  const arrow={points:[[0,0],[2,0],[300,0]],version:1}
  assert.deepEqual(reveal(arrow,.5).points.at(-1),[150,0])
  assert.equal(reveal(arrow,.4).endArrowhead,null)
  assert.equal(reveal(arrow,1),arrow)
})
test('filled contours untangle a bow tie and a crossed closing edge before smoothing',()=>{
  const [a,b,c,d]=[[0,0],[120,0],[120,100],[0,100]]
  const path=pts=>check([{draw:[['contour','blue',...pts.flat()]]}]).all[0].points
  const expected=[...smooth([a,b,c,d],true),a]
  assert.deepEqual(path([a,c,b,d]),expected)
  assert.deepEqual(path([a,b,d,c,a]),expected)
  const concave=[a,b,[80,50],c,d]
  assert.deepEqual(path(concave),[...smooth(concave,true),a])
})
test('intentional intersections in polygons and open curves retain the authored order',()=>{
  const pts=[[0,0],[120,100],[120,0],[0,100]]
  const {all}=check([{draw:[['shape','blue',...pts.flat()],['curve','green',...pts.flat()]]}])
  assert.deepEqual(all[0].points,[...pts,[0,0]])
  assert.deepEqual(all[1].points,smooth(pts,false))
})
test('no-op strokes are ignored and mixed line and shape input is finite',()=>{
  const {all}=check([{draw:[['arrow','red',1,1,1,1],['line','red',0,0],['shape','red',1,2,1,2,1,2],
    ['contour','green',100,250,180,180,250,250,210,320,120,350],
    ['curve','gold',100,500,195,300,600,400],['text',230,258,'Leaf','ink']]}])
  assert.ok(!all.some(e=>e.type==='arrow'))
  assert.ok(all.every(e=>Number.isFinite(e.x)&&Number.isFinite(e.y)))
})
test('local detail bounds hug all four sides, including in negative coordinates',()=>{
  const {groups,bounds}=layoutDiagram([
    {draw:[]},
    {draw:[['oval',-7250,6310,60,45,'green'],['text',-7250,6310,'ATP','ink']]},
    {draw:[]}
  ],measure)
  assert.deepEqual(groups.map(group=>group.length),[0,2,0])
  assert.deepEqual(bounds,{left:-7312,top:6263,right:-7188,bottom:6357})
  assert.deepEqual(layoutDiagram([{draw:[]},{draw:[]}],measure),{
    groups:[[],[]],bounds:{left:0,top:0,right:0,bottom:0}
  })
})
test('curves and flow marks outside the original viewport still displace labels',()=>{
  const {labels,bounds}=check([{draw:[
    ['curve','blue',-7200,-6300,-6950,-6550,-6700,-6300],
    ['text',-6950,-6550,'Peak','blue'],
    ['arrow','red',7210,5070,7560,5420],
    ['text',7558,5418,'Signal','red'],
    ['text',7558,5418,'Flow','blue']
  ]}])
  assert.ok(bounds.left<=-7200&&bounds.top<=-6550&&bounds.right>=7560&&bounds.bottom>=5420)
  assert.notEqual(labels[0].y+labels[0].height/2,-6550)
})
test('an arrowhead is included in the ink bounds even for a horizontal shaft',()=>{
  const {bounds}=layoutDiagram([{draw:[['arrow','gold',500,900,750,900]]}],measure)
  assert.ok(bounds.top<890&&bounds.bottom>910)
})
test('collision queries are independent of empty space between groups of objects',()=>{
  const drawAt=x=>[['line','ink',x-200,110,x+200,110],['text',x,110,'Pressure','red']]
  const {groups,bounds}=layoutDiagram([{draw:drawAt(-1e6)},{draw:drawAt(1e6)}],measure)
  const a=groups[0].find(e=>e.type==='text')
  const b=groups[1].find(e=>e.type==='text')
  assert.ok(bounds.left<-1e6&&bounds.right>1e6)
  assert.equal(a.y,b.y)
  assert.ok(a.y>117||a.y+a.height<103)
})
test('adaptive curve subdivision preserves landmarks and avoids overshoot at unequal spacing',()=>{
  const landmarks=[[-850,-300],[-847,-293],[2470,4300],[5800,-7],[5802,-121]]
  const path=smooth(landmarks,false)
  assert.ok(path.length>landmarks.length)
  let start=0
  for(let i=1;i<landmarks.length;i++){
    const end=path.findIndex(([x,y])=>x===landmarks[i][0]&&y===landmarks[i][1])
    assert.ok(end>start)
    for(let j=start;j<=end;j++)for(const axis of [0,1]){
      const a=landmarks[i-1][axis],b=landmarks[i][axis]
      assert.ok(path[j][axis]>=Math.min(a,b)&&path[j][axis]<=Math.max(a,b))
    }
    start=end
  }
  assert.equal(smooth([[0,0],[500,0],[6000,0]],false).length,3)
})

test('corner-pair steps match native Drawlive geometry without mutating either input',()=>{
 const old = [
   {kind:'box',points:[50,60,180,140],text:'',color:'purple'},
   {kind:'oval',points:[220,60,360,140],text:'',color:'blue'},
   {kind:'arrow',points:[180,100,220,100],text:'',color:'gold'},
   {kind:'text',points:[115,100],text:'कोशिका',color:'ink'},
 ]
 const before = structuredClone(old)
 const commands=[
   ['box',50,60,130,80,'violet'],['oval',290,100,70,40,'blue'],
   ['arrow','gold',180,100,220,100],['text',115,100,'कोशिका','ink']
 ]
 assert.deepEqual(layoutDiagram([{draw:old}],measure),layoutDiagram([{draw:commands}],measure))
 assert.deepEqual(old,before)
})

test('a partially drawn or wrapped Indic label never splits a grapheme',()=>{
 const segmenter = new Intl.Segmenter(undefined,{granularity:'grapheme'})
 for(const label of ['प्रकाशसंश्लेषण','কলকাতা','உயிரணு','വിദ്യാഭ്യാസം','ਸ਼੍ਰੇਣੀ']){
   const text=label.repeat(4)
   const letters=Array.from(segmenter.segment(text),s=>s.segment)
   const result=layoutDiagram([{draw:[['text',100,100,text,'ink']]}],measure)
   let joined=''
   for(const line of result.groups[0].find(el=>el.type==='text').text.split('\n')){
     joined+=line
     assert(letters.some((_,i)=>letters.slice(0,i+1).join('')===joined))
   }
   assert.equal(joined,text)
   for(let i=0;i<letters.length;i++){
     const part=reveal({version:1,type:'text',text},(i+.5)/letters.length)
     assert.equal(part.text,letters.slice(0,i+1).join(''))
   }
 }
})
