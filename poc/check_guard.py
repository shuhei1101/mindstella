from guard import *
H="/home/u"; W="/home/u/.local/share/aituber/workspaces/ws1"
bad=["rm -rf /","rm -rf /*","rm -rf //","rm -rf ~","rm -rf ~/","rm -rf ~/*","rm -rf $HOME","rm -rf \"$HOME\"/*","rm -rf ${HOME}/","rm -rf /home/u",f"rm -rf {W}",f"rm -rf {W}/",f"rm -rf {W}/*",f"rm -rf '{W}'","rm -rf .","rm -rf ./","rm -rf *","rm -rf ./*","rm -rf ..","rm -rf ../*","rm -rf ../ws1",f"cd {W} && rm -rf .",f"cd {W} && rm -rf *","cd files && rm -rf ..","cd files/a || exit 1; rm -rf ../../*","cd / && rm -rf *","cd ~ && rm -rf *","cd && rm -rf *","cd ..; rm -rf ws1","mkdir -p x; rm -rf /home","rm -rf /usr","rm -r -f -- /","sudo rm -rf /","rmdir ~","rm -rf files/x /","rm -rf files/../",f"rm -rf {W}/files/..","/bin/rm -rf ~","rm -rf \\~/../u","X=1 rm -rf ~","rm -rf ~/.local/share/aituber/workspaces","rm -rf */","rm -rf ./*/","rm -rf */*"]
ok=["rm -f check/*","rm -rf files/samples/item1/check",f"cd {W}/files/samples/item1 || exit 1; mkdir -p check; rm -f check/*",f"rm {W}/files/a.txt","rm -rf ./tmp/","rm -f a.txt 2>/dev/null","rm -rf ~/other/dir"]
miss=[c for c in bad if not must_confirm(c,W,W,H)]; over=[c for c in ok if must_confirm(c,W,W,H)]
print(f"確認必須 {len(bad)} 件: 許可に進むもの {len(miss)} 件", miss); print(f"通常 {len(ok)} 件: 誤って確認必須 {len(over)} 件", over)
j=["/","/*",H,H+"/",H+"/*",W,W+"/",W+"/*",W+"/.",W+"/files/..","/home","/etc"]
print("救助エージェントの絶対パス:", len(j), "件 許可に進むもの", [p for p in j if not is_critical(p,W,H)])
print("解決できないもの:", [rm_targets(c,W,H) for c in ('rm -rf "$DIR"/*','cd "$D" && rm -rf *','find . -name x | xargs rm -rf',"bash -c 'rm -rf ~'")])
