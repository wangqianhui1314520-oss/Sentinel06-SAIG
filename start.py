from localweb import *
from uuid import uuid4
import analysis,vision,math,numpy as np,cv2
import openimages as oi
lock=threading.Lock()
sessions={}
with db() as c:
    c.execute('create table if not exists review(id integer primary key, ts text, camera text, captured text, label text, note text, result text, image blob)')
def create_cfg(d):
    key = d.setdefault('model', oi.DEFAULT)
    if not isinstance(key,str) or key not in oi.MODELS:
        raise ValueError('无效的物品检测模型')
    d['confidence'] = float(d.get('confidence',oi.MODELS[key]['confidence']))
    d['size'] = float(d.get('size',6))
    for key,lo,hi in [('interval',.1,600),('confidence',.05,.95),('size',0,100),('speed',1,300),('radius',.02,1),('rise',1,999),('dwell',.5,3600),('window',1,3600),('minimum',2,999)]:
        if not lo<=float(d[key])<=hi:raise ValueError('参数超出范围：'+key)
    for name in ('roi','exclude'):
        p=d[name]
        if not 3<=len(p)<=32 or not all(len(pt)==2 and all(0<=x<=1 for x in pt) for pt in p) or cv2.contourArea(np.array(p,np.float32))<.0001:raise ValueError('区域至少需要三个有效顶点')
    datetime.fromisoformat(d['stamp'])
    return d
def api(path,d):
    if d is None:
        if path=='/api/info':
            return {**CFG,'models':oi.MODELS,'defaultModel':oi.DEFAULT,
                    'demo':sorted(f.name for f in (BASE/'demo').glob('*') if f.suffix.lower() in ('.jpg','.png','.jpeg'))}
        if path=='/api/log':
            with db() as c:return [dict(r) for r in c.execute('select id, ts,camera,captured,label,note,result from review order by id desc limit 200')]
        if path.startswith('/api/photo/'):
            with db() as c:return c.execute('select image from review where id=?',(int(path.split('/')[-1]),)).fetchone()[0]
    elif path=='/api/new':
        with lock:
            if len(sessions)>=8:sessions.pop(next(iter(sessions)))
            sid=uuid4().hex
            sessions[sid]=dict(cfg=create_cfg(d),state={},i=0)
            return {'id':sid}
    elif path.startswith('/api/frame/'):
        sid,i=path.split('/')[-2:]
        with lock:
            batch=sessions.get(sid)
            if not batch or int(i)!=batch['i'] or batch['i']>=120:raise ValueError('批次已结束或次序错误，请重试')
            t0=time.perf_counter()
            im=vision._decode(d)
            cfg=batch['cfg']
            independent=cfg.get('independent',False) or ID=='06'
            if not independent and im.shape!=batch.setdefault('shape',im.shape):raise ValueError('连续图组请使用同机位、同尺寸图片。')
            t=int(i)*cfg['interval']
            result=analysis.step(ID,im,{} if independent else batch['state'],t,cfg)
            result.update(ms=round(1000*(time.perf_counter()-t0)),t=t)
            batch['i']+=1
            return json.loads(json.dumps(result,default=lambda x:x.item()))
    elif path=='/api/record':
        if d['result'] not in ['确认','误报','证据不足','已处置']:raise ValueError('复核类型错误')
        with db() as c:
            cursor=c.execute('insert into review(ts,camera,captured,label,note,result,image) values (?,?,?,?,?,?,?)',(stamp(),d['camera'][:48],d['captured'][:30],d['label'][:260],d['note'][:300],d['result'],picture(d['image'])))
            return {'id':cursor.lastrowid}
    raise ValueError('请求类型不符')
if __name__=='__main__':
    print('正在预热 06 联合筛查模型…',flush=True)
    try:
        analysis.warmup()
    except Exception as exc:
        print('预热未完成，分析时将重试。也可在分析设置中选择其他本地模型。',exc,flush=True)
    serve(api)
