"""当检测器没有候选时，用本地 SigLIP 2 作整图补查，给出近似复核区而非检测框。"""
import hashlib
import os
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

MODEL = Path(__file__).resolve().parent/'models/siglip2-06-int8.onnx'
DIGEST = 'df6b2366796b766fd439aeff4fde8a4254f7ea2984404a5862c9c45ec7d6e5c3'
LABELS = ('剑形','剑形','弯剑形','长刀形','匕首形','刀形','长刀形','厨刀形','厨刀形','刀形')


@lru_cache(maxsize=1)
def load():
    try:
        with MODEL.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest() != DIGEST:
                raise ValueError('SigLIP 2 权重校验失败，请恢复本地模型。')
    except OSError as exc:
        raise ValueError('未找到 SigLIP 2 权重，请检查 models 文件夹。') from exc
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4,os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    return ort.InferenceSession(str(MODEL),sess_options=options,providers=['CPUExecutionProvider'])


def review_area(patches):
    """沿热区较集中的方向取连续峰带，另一方向取有响应的跨度。坐标为 0..1。"""
    grid = patches.reshape(14,14)
    response = np.maximum(grid-np.median(grid),0)
    heat = cv2.GaussianBlur(response,(3,3),.65,borderType=cv2.BORDER_REPLICATE)
    if not np.isfinite(heat).all() or heat.max() < 1e-5:
        return None
    direction = max((0,1),key=lambda axis: heat.mean(axis).max())
    if direction == 0:
        heat = heat.T
    profile = heat.mean(axis=1)
    peak = int(profile.argmax())
    low = high = peak
    threshold = max(.35*profile[peak],.85*np.median(profile)+.15*profile[peak])
    while low and profile[low-1] >= threshold:
        low -= 1
    while high < 13 and profile[high+1] >= threshold:
        high += 1
    span = heat[low:high+1].max(axis=0)
    active = np.flatnonzero(span >= .35*span.max())
    left,right = max(0,int(active[0])-1), min(14,int(active[-1])+2)
    bounds = [left,low,right,high+1] if direction else [low,left,high+1,right]
    return [n/14 for n in bounds]


def supplement(im,cfg,result):
    if result['alarm']:
        return result
    pixels = Image.fromarray(cv2.cvtColor(im,cv2.COLOR_BGR2RGB))
    pixels = pixels.resize((224,224),Image.Resampling.BILINEAR)
    array = (np.asarray(pixels,np.float32)-127.5)/127.5
    tensor = np.ascontiguousarray(array.transpose(2,0,1)[None])
    logits = load().run(None,{'pixels':tensor})[0][0]
    if not np.isfinite(logits).all():
        raise ValueError('语义复核结果无效。')
    positives = logits[0,:len(LABELS)]
    which = int(positives.argmax())
    support = float(positives[which])
    reference = float(logits[0,len(LABELS):].max())
    # 放入未知背景下限，避免对所有描述都不匹配的场景强行选一个类别。
    # 这是整图相对匹配分，不是检测框置信度或真实概率。
    margin = support - max(reference,-4.0)
    score = float(1/(1+np.exp(-margin/2)))
    if margin < 1.0 or score < cfg['confidence']:
        return result
    box = review_area(logits[1:,which])
    if box is None or max(box[2]-box[0],box[3]-box[1]) < cfg['size']/100:
        return result
    candidate = dict(box=box,score=round(score,4),label=LABELS[which]+'·语义区',hot=True,
                     kind='semantic',scoreType='整图匹配分')
    return dict(boxes=[candidate]+result['boxes'],alarm=True,value=1,
                metrics={'候选':1,'参照物':len(result['boxes']),'整图匹配分':f'{score:.0%}'},
                detail='语义补查：虚线为估算复核区，不是精确检测框。分数为整图相对匹配分，请核对原图。')
