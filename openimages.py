"""06 · Open Images YOLOv8。RGB/255、居中留边，ONNX 已解码为 xywh 和逐类分数。"""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort
import detector


DEFAULT = 'hybrid'
MODELS = {
    'hybrid': {'name': '联合筛查 · YOLOX-S + SigLIP 2', 'confidence': 0.15},
    'oiv7-s': {'name': 'YOLOv8s · Open Images', 'confidence': 0.40},
    'oiv7-m': {'name': 'YOLOv8m · Open Images', 'confidence': 0.30},
    'coco': {'name': 'YOLOX-S · 原版 COCO', 'confidence': 0.40},
}
ROOT = Path(__file__).resolve().parent / 'models'
LABELS = ('Sword','Dagger','Knife','Kitchen knife','Umbrella','Baseball bat','Bread',
          'Scissors','Fork','Spoon','Ruler','Paddle','Spatula','Chopsticks','Ski','Tennis racket')
NAMES = ('剑形','匕首形','刀形','厨刀形','雨伞','球棒','面包','剪刀','餐叉','勺子','尺子',
         '划桨','锅铲','筷子','滑雪板','网球拍')
TARGETS = 4
WEIGHTS = {
    'oiv7-s': ('yolov8s-oiv7-06.onnx', '19df1676f8b643becec532231439c54fa6f53750b35eb15dead41dab8bce1b58'),
    'oiv7-m': ('yolov8m-oiv7-06.onnx', '59a188b2afa8fe642a06771255a67230da3e65de98fa93b81295b042a8768979'),
}


@lru_cache(maxsize=1)
def load(key):
    name, expected = WEIGHTS[key]
    path = ROOT / name
    try:
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError('模型校验失败：' + name)
    except OSError as exc:
        raise ValueError('找不到本地模型：' + name) from exc
    ort.disable_telemetry_events()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry('session.intra_op.allow_spinning','0')
    session = ort.InferenceSession(str(path), sess_options=opts, providers=['CPUExecutionProvider'])
    meta = session.get_modelmeta().custom_metadata_map
    size = session.get_inputs()[0].shape[-1]
    if (tuple(json.loads(meta['classes'])) != LABELS or
            session.get_inputs()[0].shape != [1,3,size,size] or
            session.get_outputs()[0].shape[:2] != [1,4+len(LABELS)]):
        raise ValueError('模型类别或维度与 06 不符：' + name)
    return session, size


def proposals(session, side, im, rect, cutoff):
    left, top, right, bottom = rect
    w, h = right-left, bottom-top
    scale = side / max(h,w)
    rw, rh = max(1, round(w*scale)), max(1, round(h*scale))
    px, py = (side-rw)//2, (side-rh)//2
    padded = np.full((side,side,3), 114, dtype=np.uint8)
    cv2.resize(im[top:bottom,left:right], (rw,rh), dst=padded[py:py+rh,px:px+rw])
    tensor = np.ascontiguousarray(padded[:,:,::-1].transpose(2,0,1)[None], np.float32)
    tensor *= np.float32(1/255)
    pred = session.run(['detections'], {'images':tensor})[0][0].T
    rows = pred[pred[:,4:].max(axis=1) >= cutoff]
    if not len(rows):
        return np.empty((0,6), np.float32)
    xy, half = rows[:,:2]-[px,py], rows[:,2:4]*0.5
    boxes = np.column_stack((xy-half,xy+half))
    boxes *= [w/rw,h/rh,w/rw,h/rh]
    np.clip(boxes, 0, [w,h,w,h], out=boxes)
    good = ((boxes[:,2:]-boxes[:,:2])>1).all(axis=1) & np.isfinite(rows).all(axis=1)
    boxes += [left,top,left,top]
    boxes /= [im.shape[1],im.shape[0]]*2
    classes = rows[:,4:].argmax(axis=1)
    scores = rows[np.arange(len(rows)),4+classes]
    return np.column_stack((boxes,scores,classes))[good]


def nms(rows):
    if not len(rows):
        return []
    rects = rows[:,:4].copy()
    rects[:,2:] -= rects[:,:2]
    indices = cv2.dnn.NMSBoxes(rects.tolist(),rows[:,4].tolist(),0.0,0.45)
    return rows[np.asarray(indices,dtype=int).ravel()].tolist()


def detect(im, cfg, iou):
    session, side = load(cfg['model'])
    h,w = im.shape[:2]
    windows = [(0,0,w,h)]
    if cfg.get('precise') and max(w,h)>900:
        extra = [(x,y,r,b) for x,r in detector._windows(w) for y,b in detector._windows(h)]
        # 大图上分散选择窗口，不要只精检左侧。保留整图预测。
        windows += [extra[i] for i in np.linspace(0,len(extra)-1,min(len(extra),6),dtype=int)]
    threshold = cfg['confidence']
    rows = np.vstack([proposals(session,side,im,rect,min(0.22,threshold)) for rect in windows])
    refs = nms(rows[rows[:,5]>=TARGETS])
    valid = (rows[:,5]<TARGETS) & (rows[:,4]>=threshold)
    valid &= (rows[:,2:4]-rows[:,:2]).max(axis=1) >= cfg['size']/100
    # 四种刀形类别共享去重，避免同一物品同时显示“厨刀”和“刀形”两次。
    hot = [r for r in nms(rows[valid])
           if not any(f[4]>r[4] and iou(f,r)>.30 for f in refs)]
    boxes = [dict(box=row[:4],score=round(row[4],4),label=NAMES[int(row[5])]+'候选',hot=True)
             for row in hot]
    boxes += [dict(box=row[:4],score=round(row[4],4),label=NAMES[int(row[5])],hot=False)
              for row in refs if not any(iou(row,r)>.45 for r in hot)]
    n = len(hot)
    score = f'{max((r[4] for r in hot),default=0):.0%}' if n else '—'
    detail = '请放大核对外形与上下文，不判定物品性质。' if n else '未检出符合条件的候选，小目标和遮挡仍可能造成漏检。'
    return dict(boxes=boxes, alarm=bool(n), detail=detail,
                metrics={'候选':n,'参照物':len(boxes)-n,'最高置信':score}, value=n)
