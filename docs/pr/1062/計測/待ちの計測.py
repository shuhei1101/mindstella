"""負荷の下で、play の待ち・play の所要時間・描画の時間を計測する。引数: ビルドの出力 分割の番号 分割数 出力ファイル [ストーリーの id の一部]"""
import functools,http.server,json,sys,threading,time
from pathlib import Path
from playwright.sync_api import sync_playwright
STATIC=Path(sys.argv[1]).resolve(); part,parts,out=int(sys.argv[2]),int(sys.argv[3]),sys.argv[4]
only=sys.argv[5] if len(sys.argv)>5 else ""
INIT="""(()=>{const M=123457,W=window.__w=[],P=window.__p={};const st=window.setTimeout,ct=window.clearTimeout,live=new Map();
window.setTimeout=(f,d,...a)=>{const id=st.call(window,f,d,...a);if(d===M)live.set(id,performance.now());return id};
window.clearTimeout=(id)=>{if(live.has(id)){W.push(performance.now()-live.get(id));live.delete(id)}return ct.call(window,id)};
let ch;Object.defineProperty(window,'__STORYBOOK_ADDONS_CHANNEL__',{configurable:true,get:()=>ch,set:(v)=>{ch=v;v.on('storyRenderPhaseChanged',(e)=>{P[e.newPhase]??=performance.now()})}});})()"""
class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
srv=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(H,directory=str(STATIC)))
threading.Thread(target=srv.serve_forever,daemon=True).start()
ids=[k for k,v in json.loads((STATIC/"index.json").read_text())["entries"].items() if "play-fn" in v["tags"] and only in k]
jobs=[(i,w) for i in ids for w in (1280,390)][part::parts]
with sync_playwright() as p, open(out,"a") as f:
    b=p.chromium.launch()
    for i,w in jobs:
        c=b.new_context(viewport={"width":w,"height":844}); page=c.new_page(); page.set_default_timeout(300000); page.add_init_script(INIT)
        r={"id":i,"w":w}; t=time.monotonic()
        try:
            page.goto(f"http://127.0.0.1:{srv.server_address[1]}/iframe.html?id={i}&viewMode=story",timeout=300000); r["goto"]=time.monotonic()-t; t=time.monotonic()
            page.wait_for_selector("#storybook-root > :not(style)",state="attached"); r["root"]=time.monotonic()-t; t=time.monotonic()
            page.wait_for_function("()=>window.__STORYBOOK_ADDONS_CHANNEL__?.last('storyFinished')?.[0].status"); r["finish"]=time.monotonic()-t
            r.update(page.evaluate("()=>({waits:window.__w,phase:window.__p,error:window.__STORYBOOK_ADDONS_CHANNEL__.last('playFunctionThrewException')?.[0].message??null})"))
        except Exception as e: r["exc"]=str(e)[:300]
        f.write(json.dumps(r)+"\n"); f.flush(); c.close()
    b.close()
