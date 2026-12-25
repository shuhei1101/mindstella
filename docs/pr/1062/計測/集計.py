"""待ちの計測の出力（jsonl）を集計する。引数: 出力ファイル（複数可）"""
import json,glob,sys
rs=[json.loads(l) for f in sys.argv[1:] for l in open(f)]
print(len(rs),'exc',[r for r in rs if 'exc' in r],'err',[(r['id'],r['w'],r['error'][:120]) for r in rs if r.get('error')])
rs=[r for r in rs if 'exc' not in r]
W=sorted(((w,r['id'],r['w']) for r in rs for w in r['waits']),reverse=True);print('waits n',len(W),'over1s',sum(w[0]>1000 for w in W));print(*W[:8],sep='\n')
n=len(W);print('p50',W[n//2][0],'p99',W[n//100][0])
def top(name,k):
    v=sorted(((k(r),r['id'],r['w']) for r in rs),reverse=True);print(name,*v[:5],'p50',v[len(v)//2][0],sep='\n  ')
top('nwaits',lambda r:len(r['waits']));top('play ms',lambda r:r['phase']['played']-r['phase']['playing'])
top('play-nonwait ms',lambda r:r['phase']['played']-r['phase']['playing']-sum(r['waits']))
top('played->finished ms',lambda r:r['phase']['finished']-r['phase']['played'])
top('goto',lambda r:r['goto']);top('root',lambda r:r['root']);top('finish',lambda r:r['finish'])
