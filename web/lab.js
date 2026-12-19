'use strict';
const $=id=>document.getElementById(id), txt=(id,s)=>$(id).textContent=s, on=(id,fn)=>$(id).onclick=fn;
const esc=s=>String(s??'').replace(/[&<>"']/g,v=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[v]));
const local=d=>new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19);
let info,id,params,frames=[],at=0,busy=false,job=0,drawing='',points=[],demo=false,lastTimer,token;
const st=$('scene'),g=st.getContext('2d'),parentOrigin='http://127.0.0.1:19000';
function toast(s){txt('toast',s);$('toast').hidden=false;clearTimeout(lastTimer);lastTimer=setTimeout(()=>$('toast').hidden=true,4000)}
async function api(path,data){
 let resp=await fetch('/api/'+path,data?{method:'POST',headers:{'X-Sentinel':'1'},body:data instanceof Blob?data:JSON.stringify(data)}:{});
 let r=await resp.json();if(!resp.ok)throw Error(r.error||'服务请求失败');return r
}
function defaults(){return {interval:info.interval,camera:'A',roi:id==='05'?[[.06,.65],[.94,.65],[.94,.98],[.06,.98]]:[[.13,.22],[.88,.22],[.88,.98],[.13,.98]],exclude:[[.54,.45],[.91,.45],[.91,.92],[.54,.92]],rise:2,window:40,minimum:3,radius:.36,begin:'09:00',end:'18:00',dwell:id==='05'?20:10,speed:12,model:info.defaultModel,confidence:info.models[info.defaultModel].confidence,size:6,whitelist:false,timeMute:false,independent:false,precise:false,motoBike:false}}
function stamp(i){return local(new Date(new Date(params.stamp).getTime()+i*params.interval*1000)).replace('T',' ')}
const prefsKey='preferences:06:oiv7:v1';
function savedOptions(){
 const out=defaults();
 try{
  const saved=JSON.parse(localStorage.getItem(prefsKey)||'null');
  const old=saved||JSON.parse(localStorage.getItem('preferences')||'{}');
  if(['A','B','C','D'].includes(old?.camera))out.camera=old.camera;
  if(saved&&Object.hasOwn(info.models,saved.model)){
   out.model=saved.model;
   out.confidence=Number.isFinite(saved.confidence)&&saved.confidence>=.05&&saved.confidence<=.95?saved.confidence:info.models[saved.model].confidence;
   if(Number.isInteger(saved.size)&&saved.size>=0&&saved.size<=100)out.size=saved.size;
   out.precise=saved.precise===true;
  }
 }catch{}
 return out
}
function save(){
 try{localStorage.setItem(prefsKey,JSON.stringify({...params,stamp:undefined}))}
 catch{toast('当前设置仅在本页生效')}
}
function controls(){
 let html='';
 function number(k,title,min,max,step=1){html+=`<label>${title}<input type="number" id="${k}" min="${min}" max="${max}" step="${step}"></label>`}
 function check(k,title){html+=`<label class="wide check"><input type="checkbox" id="${k}"> ${title}</label>`}
 if(id==='02'){number('confidence','检测阈值',.05,.95,.01);number('speed','快速位移 / % 每秒',1,300);check('independent','独立图片（不计算跨图车流）');check('motoBike','摩托类按非机动车统计（演示口径）')}
 if(id==='03')number('dwell','持续判定 / 秒',.5,3600,.5);
 if(id==='05'){
 number('window','增长窗口 / 秒',1,3600);number('rise','人数增长阈值',1,999);number('minimum','围聚最少人数',2,999);number('dwell','围聚时长 / 秒',.5,3600,.5);number('radius','邻域半径 / 画幅',.02,1,.01);
 check('whitelist','排除白名单区域（紫色）');check('timeMute','启用免提示时段（起止相同为全天）');
 html+='<label>时段开始<input id="begin" type="time"></label><label>时段结束<input id="endTime" type="time"></label>'
 }
 if(id==='06'){
  html+='<label class="wide">检测模型<select id="model">'+Object.entries(info.models).map(([key,m])=>'<option value="'+esc(key)+'">'+esc(m.name)+'</option>').join('')+'</select></label>';
  number('confidence','候选阈值',.05,.95,.01);number('size','最小长边 / %',0,100);check('precise','大图分块精检（额外耗时）')}
 $('opts').innerHTML=html;
 for(let k of Object.keys(params)){
  let el=$(k==='end'?'endTime':k);
  if(!el||el.tagName==='BUTTON')continue;
  if(el.type==='checkbox')el.checked=params[k];else el.value=params[k];
  el.onchange=()=>{
   if(!el.value||!el.checkValidity()){toast('请检查输入范围');controls();return}
   params[k]=el.type==='checkbox'?el.checked:el.type==='number'?+el.value:el.value;
   if(k==='model'){
    params.confidence=info.models[params.model].confidence;
    $('confidence').value=params.confidence
   }
   save();invalidate()
  }
 }
 $('region').hidden=!['02','05'].includes(id);$('exclude').hidden=id!=='05';$('intervalWrap').hidden=id==='06'
}
function invalidate(){job++;busy=false;for(let f of frames)f.r=null;render();txt('progress','参数已更新 · 请重新分析')}
function outline(poly,stroke,fill,closed=true){
 if(!poly.length)return;
 g.beginPath();for(let [x,y] of poly)g.lineTo(x*st.width,y*st.height);if(closed)g.closePath();g.strokeStyle=stroke;g.lineWidth=3;g.fillStyle=fill;g.fill();g.stroke();
 for(let [x,y] of poly){g.fillStyle=stroke;g.fillRect(x*st.width-4,y*st.height-4,8,8)}
}
function paint(){
 let f=frames[at];if(!f?.img?.naturalWidth)return;
 let im=f.img,m=Math.min(1700/im.naturalWidth,1100/im.naturalHeight,Math.max(1,900/im.naturalWidth));
 st.width=im.naturalWidth*m;st.height=im.naturalHeight*m;
 let w=st.width,h=st.height;g.drawImage(im,0,0,w,h);
 if($('show').checked||drawing){
 if(!$('region').hidden){
  if(drawing!=='roi')outline(params.roi,'#61dffb','#00c2ff19');
  if(id==='05'&&params.whitelist&&drawing!=='exclude')outline(params.exclude,'#b899ff','#5820c551');
  if(drawing)outline(points,'#fcdb74','#fee87820',false)
 }
 for(let b of f.r?.boxes||[]){
  let [x,y,r,d]=b.box;x*=w;y*=h;r*=w;d*=h;
  let color=b.hot||b.label.includes('复核')?'#ffb354':'#53efc5';g.lineWidth=3;g.strokeStyle=color;g.setLineDash(b.kind==='semantic'?[10,6]:[]);g.strokeRect(x,y,r-x,d-y);g.setLineDash([]);
  g.font='bold '+Math.max(14,Math.round(w/63))+'px Microsoft YaHei';let tag=b.label+' '+Math.round(100*b.score)+'%',len=g.measureText(tag).width+14,ht=Math.max(23,Math.round(w/45)),px=Math.min(w-len,x),py=Math.max(ht,y);
  g.fillStyle=color;g.fillRect(px,py-ht,len,ht);g.fillStyle='#10202b';g.fillText(tag,px+6,py-6)
 }}
 g.fillStyle='#081524cf';g.fillRect(0,h-32,Math.min(w,590),32);g.fillStyle='#e7f4fd';g.font='16px Microsoft YaHei';g.fillText(`${params.camera}  ${stamp(at)}   /   ${source(f)}   ·  仅供人工核对`,12,h-10)
}
function source(f){return !demo?'本机导入':f.name.includes('COCO')?'COCO 公开样例':'AI 合成示例'}
function pick(i){
 at=Math.max(0,Math.min(frames.length-1,i));let f=frames[at];
 if(!f)return;let im=f.img||new Image();f.img=im;im.onload=()=>{if(frames[at]===f){paint();crops()}};
 if(!im.src)im.src=f.url;render()
}
function thumb(f,i){return `<button class="thumb ${f.r?.alarm?'warn':''} ${i===at?'on':''}" data-index="${i}"><img loading="lazy" src="${esc(f.url)}"><span>${f.r?.alarm?'! ':''}${String(i+1).padStart(2,'0')}${f.r?' · '+f.r.value:''}</span></button>`}
function strip(){
 $('film').innerHTML=frames.map(thumb).join('');
 for(let b of $('film').children)b.onclick=()=>pick(+b.dataset.index);
}
function crops(){
 const frame=frames[at],list=$('crops');list.replaceChildren();if(!frame?.img?.naturalWidth||id!=='06')return;
 for(let b of (frame.r?.boxes||[]).filter(x=>x.hot)){
  let [x,y,r,d]=b.box,im=frame.img,dx=(r-x)*.2,dy=(d-y)*.2;
  let sx=Math.max(0,x-dx)*im.naturalWidth,sy=Math.max(0,y-dy)*im.naturalHeight;
  let sw=Math.min(1,r+dx)*im.naturalWidth-sx,sh=Math.min(1,d+dy)*im.naturalHeight-sy;
  let c=document.createElement('canvas'),scale=Math.min(1,1440/Math.max(sw,sh));
  c.width=Math.max(1,Math.round(sw*scale));c.height=Math.max(1,Math.round(sh*scale));
  c.getContext('2d').drawImage(im,sx,sy,sw,sh,0,0,c.width,c.height);
  let src=c.toDataURL('image/jpeg',.93),btn=document.createElement('button');btn.className='thumb';btn.innerHTML=`<img src="${src}"><span>${(b.score*100).toFixed(1)}%</span>`;btn.onclick=()=>modal('原图局部 · '+b.label+' · '+(b.scoreType||'检测置信度')+' '+(b.score*100).toFixed(1)+'%',`<img src="${src}"><p>请人工核对，不据此外观判定物品性质。</p>`);list.append(btn)
 }
}
function render(){
 let f=frames[at],r=f?.r;st.hidden=!f;$('empty').hidden=!!f;
 txt('site',$('camera').selectedOptions[0].textContent);txt('when',f?stamp(at):'');txt('origin',f?source(f):'未导入');txt('number',frames.length?`${at+1} / ${frames.length}`:'—');
 txt('seqinfo',frames.length?`${frames.length} 张 · ${id==='06'||params.independent?'独立图片':params.interval+' 秒间隔'}`:'');
 txt('ms',r?r.ms+' ms':'');txt('run',busy?'停止分析':r?'重新分析　→':'开始分析　→');
 $('run').disabled=!f||!!drawing;$('push').hidden=window===parent;
 for(let k of ['review','push','csv'])$(k).disabled=!r||busy||!!drawing;
 for(let k of ['save','back','next'])$(k).disabled=!f;
 for(let el of document.querySelectorAll('.config input,.config select,#restore,#roi,#exclude'))el.disabled=busy||!!drawing;
 $('stats').innerHTML=Object.entries(r?.metrics||{}).map(([k,v])=>`<div><b>${esc(v)}</b><span>${esc(k)}</span></div>`).join('');
 $('feedback').classList.toggle('hot',!!r?.alarm);
 $('feedback').innerHTML=r?`<b>${r.alarm?'●  请人工复核':'本张未触发提示'}</b>${esc(r.detail)}`:busy?'正在本机推理…':'选择示例或导入新图，点击「开始分析」。';
 for(let b of $('film').children){
  let i=+b.dataset.index,res=frames[i]?.r;b.classList.toggle('on',i===at);b.classList.toggle('warn',!!res?.alarm);b.lastChild.textContent=(res?.alarm?'! ':'')+String(i+1).padStart(2,'0')+(res?' · '+res.value:'');
  if(i===at&&(b.offsetLeft>$('film').scrollLeft+$('film').clientWidth-90||b.offsetLeft<$('film').scrollLeft+100))$('film').scrollLeft=b.offsetLeft-$('film').offsetLeft-55
 }
 let vals=frames.map(f=>f.r?.value).filter(n=>n!=null),max=Math.max(1,...vals);
 $('chart').innerHTML=vals.length<2?'':`<svg viewBox="0 0 720 72"><text x="15" y="25" fill="#8ba5b9" font-size="12">${({ '02':'车辆','03':'持续秒','04':'动作数','05':'区域人数','06':'候选数'})[id]}</text><path d="M76 57H700" stroke="#32465d"/><polyline fill="none" stroke="#61debf" stroke-width="2" points="${vals.map((n,i)=>[76+i*622/(vals.length-1),56-n*34].map((a,j)=>j?56-n/max*34:a).join(',')).join(' ')}"/>${vals.map((v,i)=>`<circle cx="${76+i*622/(vals.length-1)}" cy="${56-v/max*34}" r="${i==at?5:3}" fill="${frames[i].r.alarm?'#f7b36a':'#60ebcc'}"/>${vals.length<=20?`<text x="${76+i*622/(vals.length-1)}" y="${46-v/max*34}" fill="white" text-anchor="middle" font-size="11">${v}</text>`:''}`).join('')}</svg>`;
 paint();crops();context()
}
function context(){
 let k=frames.findIndex(f=>f.r?.alarm),ctx=$('context');ctx.hidden=id!=='04'||k<0||busy;if(ctx.hidden)return;
 if(frames[at].r?.alarm)k=at;
 let start=Math.max(0,k-5),part=frames.slice(start,k+6);
 ctx.innerHTML=`<div class="bar"><strong>第 ${k+1} 张 · 证据组</strong> 前 ${k-start} / 后 ${part.length-1-k+start} 张（不足不补）<button id="evidence">导出证据组</button></div><div class="row">${part.map((f,j)=>thumb(f,start+j)).join('')}</div>`;
 for(let b of ctx.querySelectorAll('[data-index]'))b.onclick=()=>pick(+b.dataset.index);
 on('evidence',async()=>{let html='<meta charset="utf-8"><title>交互复核</title><h2>仅供人工复核 · '+params.camera+' · '+source(frames[k])+'</h2>';for(let [j,f] of part.entries()){
 let blob=f.blob||await (await fetch(f.url)).blob(),url=await new Promise(resolve=>{let r=new FileReader();r.onload=()=>resolve(r.result);r.readAsDataURL(blob)});
 html+=`<h3>${stamp(start+j)} ${start+j===k?'提示时刻':''}</h3><img style="max-width:100%" src="${url}">`}download('证据组.html',new Blob([html],{type:'text/html'}))})
}
async function run(){
 if(busy){job++;busy=false;txt('progress','已停止');render();return}
 busy=true;let index=++job;for(let f of frames)f.r=null;render();
 try{
 let {id:sid}=await api('new',params);
 for(let [i,f] of frames.entries()){
  if(job!==index)return;
  txt('progress',`正在分析 ${i+1}/${frames.length}`);
  let data=f.blob||await (await fetch(f.url)).blob();
  let r=await api('frame/'+sid+'/'+i,data);
  if(job!==index)return;
  if(id==='03'){r.metrics={'检出人数':r.boxes.length,'观察数':r.candidates,'已持续 / 秒':r.duration,'阈值 / 秒':r.dwell};r.value=r.duration}
  if(id==='04'){r.metrics={'交互组':r.pairs,'动作数':r.pulses,'窗口动作':r.recent};r.value=r.pulses}
  f.r=r;pick(i)
 }
 let n=frames.filter(f=>f.r.alarm).length;txt('progress',`分析完成 · ${n} 张待核`);
 let target=frames.findIndex(f=>f.r.alarm);pick(target<0?frames.length-1:target)
 }catch(e){if(index===job){txt('progress','未完成');toast(e.message)}}finally{if(index===job){busy=false;render()}}
}
function load(list,isDemo){
 job++;busy=false;finishDraw();for(let f of frames)if(f.blob)URL.revokeObjectURL(f.url);
 frames=list;demo=isDemo;at=0;txt('progress','');strip();
 if(demo){params.interval=info.interval;if(id==='02')params.independent=true}
 params.stamp=local(new Date());controls();pick(0);render()
}
function example(){load(info.demo.map(name=>({name,url:'/demo/'+name})),true)}
function upload(files){
 let l=[...files].sort((a,b)=>a.name.localeCompare(b.name,'zh',{numeric:true}));if(!l.length)return;
 if(l.length>120||l.some(f=>f.size>20*1024**2||!/\.(jpe?g|png|webp)$/i.test(f.name))||l.reduce((t,f)=>t+f.size,0)>300*1024**2)return toast('仅限 1–120 张静态图，单张 ≤20MB，总量 ≤300MB');
 if(id==='02')params.independent=false;
 load(l.map(blob=>({blob,name:blob.name,url:URL.createObjectURL(blob)})),false);
 toast('已按文件名自然排序，请核对点位、首张时间与间隔')
}
function draw(k){if(!frames.length)return toast('请先载入图片');drawing=k;points=[];$('end').hidden=$('cancel').hidden=$('notice').hidden=false;txt('notice','点击图片依次添加 3–32 个顶点，完成后将自动保存。');render()}
st.onclick=e=>{if(!drawing||points.length>=32)return;let b=st.getBoundingClientRect();points.push([(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height]);paint()};
function finishDraw(){drawing='';points=[];$('end').hidden=$('cancel').hidden=$('notice').hidden=true}
on('roi',()=>draw('roi'));on('exclude',()=>draw('exclude'));on('cancel',()=>{finishDraw();render()});
on('end',()=>{if(points.length<3)return toast('至少绘制三个点');params[drawing]=points;if(drawing==='exclude')params.whitelist=true;finishDraw();save();controls();invalidate()});
function download(name,blob){let a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)}
function modal(title,html){txt('dialogTitle',title);$('content').innerHTML=html;$('modal').showModal()}
function eventData(){
 let f=frames[at],r=f.r;
 return {type:'sentinel-event',module:id,camera:params.camera,title:info.title+(r.alarm?' · 候选':' · 人工提请'),note:source(f)+' · '+stamp(at)+' · '+r.detail,captured:stamp(at),image:st.toDataURL('image/jpeg',.88)}
}
on('review',()=>{
 let e=eventData();modal('人工复核 · '+e.camera+' / '+e.captured,`<img src="${e.image}"><p>${esc(e.note)}</p><textarea maxlength="300" placeholder="核对说明或处置记录" id="memo"></textarea><div class="buttons">${['确认','误报','证据不足','已处置'].map(v=>'<button>'+v+'</button>').join('')}</div>`);
 for(let b of $('content').querySelectorAll('button'))b.onclick=async()=>{try{await api('record',{...e,label:e.note,note:$('memo').value,result:b.textContent});$('modal').close();toast('已保存复核记录')}catch(err){toast(err.message)}}
});
on('push',()=>{parent.postMessage(eventData(),parentOrigin);toast('已发送至综合看板，请核对接收回执')});
on('history',async()=>{let rows=await api('log');modal('本机复核记录 · 最近 200 条',rows.map(x=>`<section><a target="_blank" href="/api/photo/${x.id}"><img src="/api/photo/${x.id}"></a><b>${esc(x.result)} · ${esc(x.camera)} / ${esc(x.ts)}</b><p>${esc(x.label)}</p>${esc(x.note)}</section>`).join('')||'<p>暂无复核记录</p>')});
on('close',()=>$('modal').close());on('save',()=>st.toBlob(b=>download(id+'-'+(at+1)+'.png',b)));
on('csv',()=>{let list=[['序号','点位','采集时间','来源','提示','明细','指标','耗时ms'],...frames.flatMap((f,i)=>f.r?[[i+1,params.camera,stamp(i),source(f),f.r.alarm?'是':'否',f.r.detail,JSON.stringify(f.r.metrics),f.r.ms]]:[])];download(id+'-分析结果.csv',new Blob(['\ufeff'+list.map(r=>r.map(x=>'"'+String(x).replaceAll('"','""')+'"').join(',')).join('\r\n')],{type:'text/csv'}))});
on('demo',example);on('run',run);on('back',()=>pick(at-1));on('next',()=>pick(at+1));on('show',paint);on('clear',()=>load([],false));on('import',()=>$('files').click());
$('files').onchange=e=>{upload(e.target.files);e.target.value=''};
window.ondragover=e=>e.preventDefault();window.ondrop=e=>{e.preventDefault();upload(e.dataTransfer.files)};
window.addEventListener('message',e=>{if(e.source===parent&&e.origin===parentOrigin&&e.data?.type==='sentinel-files'&&!busy&&Array.isArray(e.data.files))upload(e.data.files)});
on('restore',()=>{params={...defaults(),stamp:local(new Date())};if(demo&&id==='02')params.independent=true;save();controls();invalidate()});
(async()=>{info=await api('info');id=info.id;document.title='天枢 / '+info.title;txt('serial','LAB / '+id);txt('caption',info.caption);txt('title',info.title);txt('tips',info.tips);params=savedOptions();example()})().catch(e=>toast(e.message));
