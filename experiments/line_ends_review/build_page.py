# results (decrypted) + my drops -> page/data.json + page/img
import json,sys,pathlib,shutil,re
sys.path.insert(0,'/home/claude/maatik/engine')
from maatik_engine.metrics import edit_distance,normalize
from PIL import Image
sys.path[:0]=['/tmp/exp']; import select_ as S, collections; why=collections.Counter()
P=pathlib.Path('/tmp/exp/page'); img=P/'img'; shutil.rmtree(img,ignore_errors=True); img.mkdir()
T=S.pages(); T.sort(key=lambda t:('שלמה אבן צור' not in (t[2]['name'] or ''),t[2]['name'],t[3]['page']))
groups=[]
for _,base,m,r in T:
    con=S.conflicts(r); g={'name':m['name'],'page':r['page'],'note':'','items':[]}
    if r['page'] in m['test']: g['note']='עמוד מבחן, לא ייכנס לאימון'
    for i in sorted(r['items'],key=lambda i:i['row']):
        key=f"{m['slug']}-{r['page']}-{i['id']}"
        bad=[S.MY['hdrop'].get(S.HASH[key]+'/'+e['side']) or ('two lines' if (i['id'],e['side']) in con else None) for e in i['ends']]
        if not i.get('boundary'): bad.append('uncut')
        if any(bad): why[next(x for x in bad if x)]+=1; continue
        rd=i.get('read') or {}; old=(rd.get('old') or {}).get('text',''); new=(rd.get('new') or {}).get('text','')
        s=base/'strips'/i['strip']; im=Image.open(s); f=i['strip_scale']; x0,y0=i['strip_box'][:2]
        q=lambda p:[[round((a-x0)*f,1),round((b-y0)*f,1)] for a,b in p]
        shutil.copy(s,img/(key+'.jpg'))
        ends=[]
        for e in i['ends']:
            a,b=(e['from']-x0)*f,(e['to']-x0)*f; w=min(im.width,max(im.height*2,e['gain']*44+330)); 
            left=(min(a,b)-0.28*w) if e['side']=='left' else (max(a,b)+0.28*w-w)
            left=max(0,min(im.width-w,left)); ends.append({'side':e['side'],'from':round(a),'to':round(b),'gain':e['gain'],'vb':[round(left),0,round(w),im.height]})
        appr=i['status']=='approved' and bool(i['text'].strip())
        it={'key':key,'row':i['row'],'approved':appr,'text':i['text'],'old':old,'new':new,'img':key+'.jpg','w':im.width,'h':im.height,'oldPoly':q(i['old_boundary']),'newPoly':q(i['boundary']),'ends':ends,'flags':[],'verdict':'','pick':'new'}
        if appr:
            t=normalize(i['text']); a,b=edit_distance(normalize(old),t),edit_distance(normalize(new),t)
            it['verdict']='הטקסט שלך נשאר כמו שהוא. הקריאה אחרי '+('זהה' if a==b and old==new else 'קרובה אליו באותה מידה' if a==b else f'קרובה אליו יותר: {b} אותיות שגויות במקום {a}' if b<a else f'רחוקה ממנו יותר: {b} אותיות שגויות במקום {a}')+'.'
            if b>a+1: it['flags'].append('הקריאה התרחקה')
        else:
            ow,nw=old.split(),new.split()
            lost=len(ow)-len(nw)
            d=edit_distance(normalize(old),normalize(new)); L=max(1,len(normalize(old)))
            if lost>=1 : it['flags'].append('נעלמה מילה' if lost==1 else f'נעלמו {lost} מילים')
            elif d>max(5,.25*L): it['flags'].append('הקריאה השתנתה הרבה')
            if it['flags']: it['pick']='old'
            tx=i['text'].strip()
            if tx and tx!=i['engine_text'].strip():
                it['approved']=True; it['lab']='הטקסט שהוזן'; it['verdict']='השורה עוד לא אושרה, אבל יש בה טקסט שלא בא מהמנוע, והוא נשאר כמו שהוא.'
        if any(e['gain']>1.5 for e in i['ends']): it['flags'].append('הארכה ארוכה')
        g['items'].append(it)
    if g['items']: groups.append(g)
json.dump(groups,open(P/'data.json','w'),ensure_ascii=False,separators=(',',':'))
print(dict(why),sum(why.values()),[ (k,sum(i['verdict'].count(k) for g in groups for i in g['items'])) for k in ('קרובה אליו יותר','רחוקה','זהה','באותה מידה')]); print(len(groups),'pages',sum(len(g['items']) for g in groups),'items','flagged',sum(bool(i['flags']) for g in groups for i in g['items']),sum(f.stat().st_size for f in img.iterdir())//1024,'KB',len(list(img.iterdir())))
import json,pathlib
from PIL import Image
P=pathlib.Path('/tmp/exp/page'); G=json.load(open(P/'data.json')); S=P/'s'; S.mkdir(exist_ok=True)
for f in S.iterdir(): f.unlink()
n=0
for g in G:
    for a in range(0,len(g['items']),9):
        part=g['items'][a:a+9]; W=max(i['w'] for i in part); H=sum(i['h']+4 for i in part); n+=1; name=f"p{n:02d}.jpg"
        im=Image.new('L',(W,H),128); y=0
        for i in part:
            im.paste(Image.open(P/'img'/i['img']),(0,y)); i.update(img=name,sy=y,sw=W,sh=H); y+=i['h']+4
        im.save(S/name,'JPEG',quality=70)
json.dump(G,open(P/'data.json','w'),ensure_ascii=False,separators=(',',':')); print(n,sum(f.stat().st_size for f in S.iterdir())//1024,'KB')
