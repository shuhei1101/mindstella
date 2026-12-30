
from dialog import *
for n in ('m2','s2','m3','s3'):
    d=parse(screen(n)); print('##',n, d and (d.tool,d.agent,d.reason[:70],d.options,d.hidden_lines,d.countdown,d.fingerprint,len(d.command)))
    if d:
        p=pending(BASE/'workspaces'/n,d); print({k:(v if k!='command' else (len(v),v[-20:])) for k,v in p.items()} if p else None)
    else: print(show(screen(n))[-900:])
d=parse(screen('s2')); 
print('誤った識別値', select_yes('s2','deadbeef'), parse(screen('s2')) is not None)
print('s2', select_yes('s2', d.fingerprint)); d=parse(screen('s3')); print('s3',select_yes('s3', d.fingerprint))
time.sleep(12)
for n in('s2','s3'): print(show(screen(n))[-1500:]); print(sorted(str(x.relative_to(BASE)) for x in (BASE/'workspaces'/n).rglob('check/*')))
