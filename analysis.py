"""Local still-image rules. The state is discarded on a new batch; no subject IDs are stored."""
import math
import numpy as np
import cv2
import detector
from datetime import datetime,timedelta

def candidates(im, ids, confidence, precise=False):
    model=detector._model()
    h,w=im.shape[:2]
    windows=[(0,0,w,h)]
    if precise and max(w,h)>900:
        windows += [(x,y,r,b) for x,r in detector._windows(w) for y,b in detector._windows(h)][:6]
    found={k:[] for k in ids}
    for l,t,r,b in windows:
        W,H=r-l,b-t
        s=640/max(W,H)
        rw,rh=max(1,int(W*s)),max(1,int(H*s))
        buf=np.full((640,640,3),114,np.uint8)
        cv2.resize(im[t:b,l:r],(rw,rh),dst=buf[:rh,:rw])
        pred=model.run(None,{'images':np.ascontiguousarray(buf.transpose(2,0,1)[None],np.float32)})[0][0]
        obj=pred[:,4]
        for k in ids:
            sc=obj*pred[:,5+k]
            keep=sc>=confidence
            if not keep.any():continue
            grid=detector._GRID[keep]
            scale=grid[:,2:3]*np.array([W/rw,H/rh],np.float32)
            center=(pred[keep,:2]+grid[:,:2])*scale+[l,t]
            rad=np.exp(pred[keep,2:4])*scale*.5
            found[k].append(np.column_stack((center-rad,center+rad,sc[keep])))
    return [(k,row) for k,grp in found.items() if grp for row in detector._merge(np.vstack(grp),w,h)]

def foot(b):
    return ((b[0]+b[2])/2,b[3])
def center(b):
    return ((b[0]+b[2])/2,(b[1]+b[3])/2)
def inside(pt,poly):
    return cv2.pointPolygonTest(np.array(poly,np.float32),pt,False)>=0
def iou(a,b):
    x=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return x/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-x+1e-8)
def item(b,label,hot=False):
    return dict(box=b[:4],score=round(b[4],3),label=label,hot=hot)
def traffic(objs,state,t,c):
    names={0:'行人',1:'非机动车',2:'机动车',3:'摩托类',5:'机动车',7:'机动车'}
    tally=[0,0,0]; vehicles=[]; boxes=[]; people=[]
    for k,b in sorted(objs,key=lambda p:-p[1][4]):
        if k==0:
            people.append(foot(b));boxes.append(item(b,names[k]));tally[0]+=1
            continue
        if any(iou(b,v['box'])>.53 for v in vehicles): continue
        kind=1 if k==1 or (k==3 and c.get('motoBike')) else 2
        p=foot(b); tally[kind]+=1
        vehicles.append(dict(kind=kind,pt=p,box=b,zone=inside(p,c['roi'])))
    last=state.get('last',[])
    pairs=sorted((math.dist(v['pt'],u['pt']),i,j) for i,v in enumerate(vehicles) for j,u in enumerate(last) if u['kind']==v['kind'])
    matches={}; used=set()
    for dist,i,j in pairs:
        if dist<.36 and i not in matches and j not in used:
            matches[i]=(last[j],dist);used.add(j)
    entered=fast=occupied=0
    for i,v in enumerate(vehicles):
        prev,dist=matches.get(i,(None,0))
        new=v['zone'] and prev is not None and not prev['zone']
        occupied+=int(v['zone'])
        dt=t-state.get('time',t)
        speed=dist/dt if dt>0 else 0
        quick=v['kind']==1 and speed>c['speed']/100 and sum(math.dist(p,v['pt'])<.32 for p in people)>=2
        entered+=int(new);fast+=int(quick)
        label=('非机动车' if v['kind']==1 else '机动车')+(' · 驶入' if new else ' · 区内' if v['zone'] else '')
        if quick:label+=' · 快速'
        boxes.append(item(v['box'],label,quick or v['zone']))
    state.update(last=vehicles,time=t,flow=state.get('flow',0)+len(vehicles)-len(matches),entries=state.get('entries',0)+entered)
    return dict(boxes=boxes,alarm=bool(occupied or fast),detail=f"禁行区内 {occupied} 辆 · 新驶入 {entered} · 快速穿行 {fast}。"+("未形成跨图观测，区内不等同于驶入。" if not matches else "速度为相对画幅位移，不是实际车速。"),metrics={'行人':tally[0],'非机动车':tally[1],'机动车':tally[2],'估算车流':state['flow'],'累计驶入':state['entries']},value=tally[1]+tally[2])

def gather(people,s,t,c):
    active=c.get('whitelist',False)
    a,z=c['begin'],c['end']
    stamp=(datetime.fromisoformat(c['stamp'])+timedelta(seconds=t)).strftime('%H:%M')
    in_time=(a<=stamp<z if a<z else stamp>=a or stamp<z)
    area=[b for b in people if inside(foot(b),c['roi'])]
    omit=[b for b in area if active and inside(foot(b),c['exclude'])]
    points=[foot(b) for b in area if b not in omit]
    n=len(points)
    recent=[v for v in s.get('series',[]) if t-v[0]<=c['window']]
    base=min([k for _,k in recent]+[n]);diff=n-base
    # Highest local occupancy, without identifying any individual.
    pts=np.asarray(points,np.float32)
    densest=max(((int(np.count_nonzero(np.sum((pts-p)**2,axis=1)<=c['radius']**2)),p) for p in points),key=lambda v:v[0],default=(0,None))
    count,p=densest
    start=s.get('start')
    if count<c['minimum']:start=None
    elif start is None or s.get('p') is None or math.dist(s['p'],p)>c['radius']*1.5:start=t
    dur=0 if start is None else t-start
    muted=c.get('timeMute',False) and in_time
    rapid=diff>=c['rise']
    stay=dur>=c['dwell']
    if muted:
        start=None;recent=[];dur=0
    s.update(start=start,p=p,series=[] if muted else recent+[(t,n)])
    why='、'.join(a for a,b in [('人数突增',rapid),('持续围聚',stay)] if b)
    alert=bool(why and not muted)
    tags=[item(b,'排除' if b in omit else '区域内' if b in area else '区外',alert and b in area and b not in omit) for b in people]
    return dict(boxes=tags,alarm=alert,detail=('时段白名单生效' if muted else why or '未触发聚集规则')+f' · 近 {c["window"]} 秒净增最多 {diff} 人，局部聚集 {dur:g} 秒。',metrics={'区内有效':n,'排除':len(omit),'窗口增长':diff,'最密一组':count,'持续秒':round(dur,1)},value=n)

def objects(objs,c):
    names={43:'刀状物候选',25:'雨伞',34:'球棒',42:'餐叉',44:'勺子',76:'剪刀',30:'长条运动用品'}
    boxes=[];n=0
    for k,b in sorted(objs,key=lambda p:-p[1][4]):
        if k==43:
            if b[4]<c['confidence'] or max(b[2]-b[0],b[3]-b[1])<c['size']/100: continue
            if any(i!=43 and x[4]>b[4] and iou(x,b)>.3 for i,x in objs):continue
            n+=1
        boxes.append(item(b,names[k],k==43))
    return dict(boxes=boxes,alarm=n>0,detail=('请放大核对外形和上下文，不判定物品性质。' if n else '未检出符合阈值的候选。小目标、遮挡和拍摄角度可能造成漏检。'),metrics={'候选':n,'参照物':len(boxes)-n,'最高置信':f"{max([x['score'] for x in boxes if x['hot']]+[0]):.0%}"},value=n)

def warmup():
    """先装载默认两路模型并各执行一次，不读用户图片，不写复核记录。"""
    import semantic
    detector._model().run(None, {'images':np.zeros((1,3,640,640),np.float32)})
    semantic.load().run(None, {'pixels':np.zeros((1,3,224,224),np.float32)})

def step(project,im,s,t,c):
    if project=='02':
        return traffic(candidates(im,[0,1,2,3,5,7],c['confidence']),s,t,c)
    if project=='06':
        import openimages as oi
        model = c.get('model',oi.DEFAULT)
        if model not in oi.MODELS:
            raise ValueError('无效的物品检测模型')
        if model in ('coco','hybrid'):
            result = objects(candidates(im,[43,25,34,42,44,76,30],min(c['confidence'],.22),c.get('precise',False)),c)
            if model=='hybrid':
                from semantic import supplement
                result = supplement(im,c,result)
        else:
            result = oi.detect(im,{**c,'model':model},iou)
        result['model'] = model
        result['detail'] = f"{oi.MODELS[model]['name']} · 阈值 {c['confidence']:.2f}。"+result['detail']
        return result
    people=detector.detect(im)
    if project=='05': return gather(people,s,t,c)
    from motion import step as motion
    res=motion(im,people,s,t,c)
    res.setdefault('value',len(res['boxes']))
    res.setdefault('metrics',{'检出人数':len(people),'候选数':len(res['boxes'])})
    return res
