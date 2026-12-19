#!/usr/bin/env python3
"""Vídeo com áudio a partir de uma pasta com prompt e referências, usando o LTX-2.5 Fast local (MLX/Metal)."""
import argparse, hashlib, json, os, platform, random, re, shutil, signal, struct, subprocess, sys, time, unicodedata
from datetime import datetime
from pathlib import Path
AQUI=Path(__file__).resolve().parent; PEDIDOS=AQUI/"pedidos"; SAIDAS=AQUI/"saidas"; HIST=SAIDAS/"historico.jsonl"
LAR=Path(os.environ.get("LTX_LAR",str(Path.home()/"ltx-local"))); REPO=LAR/"ltx-2-mlx"; BIN=REPO/".venv/bin/ltx-2-mlx"
FPS=24; IMG={".jpg",".jpeg",".png",".webp",".heic"}; SOM={".wav",".mp3",".m4a",".aac",".flac"}
# Lados múltiplos de 64, exigência do modelo. Ordem: rascunho, media, alta.
TAM={"9:16":[(576,1024),(704,1280),(1088,1920)],"16:9":[(1024,576),(1280,704),(1920,1088)],"1:1":[(640,640),(896,896),(1088,1088)],"4:5":[(512,640),(768,960),(1024,1280)]}
QUAL=["rascunho","media","alta"]
NECESSARIOS=["transformer-distilled.safetensors","text_encoder.safetensors","connector.safetensors","vae_encoder_conv.safetensors","vae_decoder_conv.safetensors","spatial_upscaler_x2_v1_0.safetensors","audio_vae.safetensors","vocoder.safetensors","embedded_config.json","tokenizer.json"]
MODELO="""formato: 9:16
duracao: 5
qualidade: rascunho
seed:
---
Descreva aqui a cena, o movimento da câmera e o som. Em inglês o modelo costuma obedecer melhor.
"""
class Erro(Exception): pass
def sh(*c):
    try: return subprocess.run(c,capture_output=True,text=True,timeout=60).stdout.strip()
    except Exception: return ""

# ---------- máquina e modelo ----------
def hardware():
    if platform.system()!="Darwin" or platform.machine()!="arm64": raise Erro("Precisa de macOS em Apple Silicon, com Python arm64.")
    return dict(chip=sh("sysctl","-n","machdep.cpu.brand_string"),ram_gb=round(int(sh("sysctl","-n","hw.memsize"))/2**30))
def perfil(hw):
    r=hw["ram_gb"]
    if r<16: raise Erro(f"{r} GB de memória: o mínimo do LTX-2.5 em MLX é 16 GB.")
    return dict(pacote="q4" if r<32 else "q8",low_ram=r<48)
def pasta_modelo(pf): return Path(os.environ.get("LTX_MODELO",str(LAR/("ltx-2.5-mlx-"+pf["pacote"]))))
def pendencias(pf):
    e=[f"{x} não encontrado (brew install ffmpeg)" for x in("ffmpeg","ffprobe") if not shutil.which(x)]
    if not BIN.exists(): e.append("pipeline não instalado")
    d=pasta_modelo(pf)
    for n in NECESSARIOS:
        f=d/n
        if not f.exists(): e.append(f"modelo: falta {n}"); continue
        if f.suffix==".safetensors":   # confere tamanho exato sem carregar os pesos
            try:
                with open(f,"rb") as h:
                    t=struct.unpack("<Q",h.read(8))[0]; c=json.loads(h.read(t))
                if f.stat().st_size!=8+t+max(v["data_offsets"][1] for k,v in c.items() if k!="__metadata__"): e.append(f"modelo: {n} incompleto")
            except Exception: e.append(f"modelo: {n} corrompido")
    if LAR.exists() and shutil.disk_usage(str(LAR)).free<5e9: e.append("menos de 5 GB livres em disco")
    return e

# ---------- leitura do pedido ----------
def interpreta(txt):
    op={}; corpo=txt
    if re.search(r"(?m)^---\s*$",txt):
        cab,corpo=re.split(r"(?m)^---\s*$",txt,maxsplit=1)
        for l in cab.splitlines():
            l=l.split("#")[0].strip()
            if not l: continue
            k,s,v=l.partition(":"); k=k.strip().lower().replace("ç","c").replace("ã","a"); v=v.strip()
            if not s or k not in("formato","duracao","qualidade","seed"): raise Erro(f"opção desconhecida: {l!r} (use formato, duracao, qualidade ou seed)")
            if v: op[k]=v
    corpo=" ".join(corpo.split())
    if not corpo: raise Erro("o prompt está vazio")
    if "Descreva aqui a cena" in corpo: raise Erro("o prompt ainda é o texto de modelo; edite o prompt.txt")
    return corpo,op
def opcoes(op):
    f=str(op.get("formato","9:16")); q=str(op.get("qualidade","rascunho")).lower().replace("é","e")
    if f not in TAM: raise Erro(f"formato {f!r} inválido (use {', '.join(TAM)})")
    if q not in QUAL: raise Erro(f"qualidade {q!r} inválida (use {', '.join(QUAL)})")
    try: d=float(str(op.get("duracao",5)).rstrip("s ").replace(",",".")); s=int(op["seed"]) if op.get("seed") not in(None,"") else None
    except ValueError: raise Erro("duracao e seed precisam ser números")
    if not 1<=d<=20: raise Erro("duracao precisa ficar entre 1 e 20 segundos")
    return f,q,d,s
def ordena(imgs):
    """inicio.* vem primeiro e fim.* por último; as outras ficam no meio, em ordem alfabética."""
    return sorted(imgs,key=lambda p:(0 if p.stem.lower()=="inicio" else 2 if p.stem.lower()=="fim" else 1,p.name.lower()))
def ler_pedido(nome):
    d=PEDIDOS/nome
    if not (d/"prompt.txt").is_file(): raise Erro(f"não achei {d}/prompt.txt (crie com: ./video novo {nome})")
    txt,op=interpreta((d/"prompt.txt").read_text(encoding="utf-8-sig")); arq=[p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")]
    som=[p for p in arq if p.suffix.lower() in SOM]
    if len(som)>1: raise Erro("deixe só um arquivo de áudio na pasta")
    return dict(nome=nome,prompt=txt,imagens=ordena([p for p in arq if p.suffix.lower() in IMG]),audio=som[0] if som else None,op=op)
def digital(p):
    h=hashlib.sha256(json.dumps([p["prompt"],{k:str(v) for k,v in sorted(p["op"].items())}]).encode())
    for a in p["imagens"]+([p["audio"]] if p["audio"] else []): h.update(a.name.encode()); h.update(a.read_bytes())
    return h.hexdigest()[:16]

# ---------- geração ----------
def preparar_imagem(orig,dest,w,h):
    """Corrige a rotação, converte HEIC e corta no centro para o formato do vídeo. O original não é tocado."""
    fonte=orig; tmp=None
    if orig.suffix.lower()==".heic":
        tmp=dest.with_suffix(".heic.jpg"); subprocess.run(["sips","-s","format","jpeg",str(orig),"--out",str(tmp)],check=True,capture_output=True); fonte=tmp
    py=REPO/".venv/bin/python"
    cod="import sys;from PIL import Image,ImageOps;a,b,w,h=sys.argv[1:];i=ImageOps.exif_transpose(Image.open(a)).convert('RGB');print(*i.size);ImageOps.fit(i,(int(w),int(h)),Image.LANCZOS).save(b)"
    r=subprocess.run([str(py),"-c",cod,str(fonte),str(dest),str(w),str(h)],capture_output=True,text=True)
    if tmp: tmp.unlink()
    if r.returncode: raise Erro(f"não consegui abrir {orig.name}: {r.stderr.strip()[-200:]}")
    iw,ih=map(int,r.stdout.split()); sobra=1-min(iw/ih,w/h)/max(iw/ih,w/h)
    if sobra>.2: print(f"  aviso: {orig.name} perde {sobra*100:.0f}% no corte. Veja {dest.relative_to(AQUI)}")
    if min(iw/w,ih/h)<.6: print(f"  aviso: {orig.name} é pequena ({iw}x{ih}) para {w}x{h}; o vídeo pode ficar macio.")
def info(p):
    try: j=json.loads(sh("ffprobe","-v","error","-count_packets","-show_entries","stream=codec_type,nb_read_packets:format=duration","-of","json",str(p)))
    except ValueError: return 0,False,0.
    s=j.get("streams",[]); v=[x for x in s if x["codec_type"]=="video"]
    return (int(v[0]["nb_read_packets"]) if v else 0),any(x["codec_type"]=="audio" for x in s),float(j.get("format",{}).get("duration") or 0)
PROC=None
def executar(cmd,log):
    global PROC; ini=time.time(); env=dict(os.environ,HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",PYTHONUNBUFFERED="1"); tudo=bytearray()
    with open(log,"ab") as f:
        f.write(("\n=== "+" ".join(cmd)+"\n").encode()); f.flush()
        PROC=subprocess.Popen(["/usr/bin/time","-l","caffeinate","-i"]+cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,start_new_session=True)
        while True:
            b=os.read(PROC.stdout.fileno(),4096)
            if not b: break
            f.write(b); f.flush(); tudo+=b; tudo=tudo[-60000:]; sys.stdout.buffer.write(b); sys.stdout.flush()
        rc=PROC.wait(); PROC=None
    s=tudo.decode(errors="replace"); m=re.search(r"(\d+)\s+peak memory footprint",s)
    return rc,round(time.time()-ini,1),(round(int(m.group(1))/2**30,1) if m else None),s
def sem_memoria(rc,s): return rc in(-9,137) or bool(re.search(r"out of memory|insufficient memory|kIOGPUCommandBuffer|unable to allocate|attempting to allocate|maximum allowed buffer|MemoryError|killed|watchdog",s,re.I))

def produzir(p,hw,pf):
    f,q,dur,seed=opcoes(p["op"]); seed=seed if seed is not None else random.randrange(1,2**31)
    if p["audio"]:
        da=info(p["audio"])[2]
        if not da: raise Erro(f"não consegui ler o áudio {p['audio'].name}")
        if "duracao" not in p["op"]: dur=min(20,max(1,da))
        elif da+.05<dur: print(f"  aviso: o áudio tem {da:.1f} s; usando essa duração."); dur=max(1,da)
    quadros=int(dur*FPS//8)*8+1; quando=datetime.now().strftime("%Y%m%d-%H%M%S"); d=SAIDAS/p["nome"]; tr=d/"_trabalho"; tr.mkdir(parents=True,exist_ok=True)
    final=d/f"{quando}_{q}_seed{seed}.mp4"; log=tr/f"{quando}.log"; parcial=tr/f"{quando}.mp4"; passos=[]
    for i in range(QUAL.index(q),-1,-1):      # faltou memória: economiza primeiro, reduz o tamanho por último
        if not pf["low_ram"] and not passos: passos.append((i,False,1))
        passos.append((i,True,1))
        if not p["audio"]: passos.append((i,True,2))
    k=0; feito=None
    while k<len(passos):
        i,lr,bl=passos[k]; w,h=TAM[f][i]
        print(f"\n{p['nome']}: {w}x{h}, {quadros/FPS:.1f} s, seed {seed}, {len(p['imagens'])} referência(s), áudio {'da pasta' if p['audio'] else 'criado pelo modelo'}",flush=True)
        cmd=[str(BIN)]+(["a2v","--distilled","--audio",str(p["audio"])] if p["audio"] else ["generate","--distilled"])+["--model",str(pasta_modelo(pf)),"--prompt",p["prompt"],"-W",str(w),"-H",str(h),"-f",str(quadros),"--frame-rate",str(FPS),"--seed",str(seed),"-o",str(parcial)]
        n=len(p["imagens"])
        for j,im in enumerate(p["imagens"]):
            b=tr/f"{quando}_ref{j+1}_{w}x{h}.png"
            if not b.exists(): preparar_imagem(im,b,w,h)
            so_fim=n==1 and im.stem.lower()=="fim"
            if j==0 and not so_fim: cmd+=["--image",str(b),"0","1.0"]
            else: cmd+=["--image",str(b),"last" if so_fim or j==n-1 else str(round(j*(quadros-1)/(n-1))),"1.0","guide"]
        if lr: cmd.append("--low-ram")
        if bl>1: cmd+=["--tile-frames",str(bl)]
        rc,seg,pico,txt=executar(cmd,log); nq,som,_=info(parcial) if parcial.exists() else (0,False,0)
        ok=rc==0 and nq>=quadros and som
        with open(HIST,"a",encoding="utf-8") as g: g.write(json.dumps(dict(quando=quando,pedido=p["nome"],ok=ok,tamanho=f"{w}x{h}",quadros=quadros,seed=seed,low_ram=lr,blocos=bl,segundos=seg,pico_memoria_gb=pico,pacote=pf["pacote"],**hw),ensure_ascii=False)+"\n")
        if ok: feito=(i,w,h,seg,pico); break
        if rc!=0 and sem_memoria(rc,txt): k+=1; print("\nFaltou memória; tentando configuração mais leve."); continue
        if rc==0 and nq>=quadros: raise Erro(f"o vídeo saiu sem áudio. Veja {log}")
        raise Erro(f"a geração falhou. Veja {log}")
    if not feito: raise Erro("não coube na memória nem no menor tamanho. Reduza a duracao e feche outros aplicativos.")
    i,w,h,seg,pico=feito
    if 1088 in(w,h):      # 1088 é só a grade do modelo; a entrega é 1080
        t=tr/f"{quando}_1080.mp4"
        subprocess.run(["ffmpeg","-v","error","-y","-i",str(parcial),"-vf",f"crop={min(w,1080) if w==1088 else w}:{1080 if h==1088 else h}","-c:v","libx264","-crf","15","-preset","medium","-pix_fmt","yuv420p","-c:a","copy","-movflags","+faststart",str(t)],check=True); parcial.unlink(); parcial=t
    final=final.with_name(f"{quando}_{QUAL[i]}_seed{seed}.mp4"); os.replace(parcial,final)
    final.with_suffix(".json").write_text(json.dumps(dict(pedido=p["nome"],digital=digital(p),prompt=p["prompt"],formato=f,qualidade=QUAL[i],duracao=round(quadros/FPS,2),seed=seed,referencias=[x.name for x in p["imagens"]],audio=p["audio"].name if p["audio"] else None,tamanho=f"{w}x{h}",minutos=round(seg/60,1),pico_memoria_gb=pico),ensure_ascii=False,indent=1),encoding="utf-8")
    print(f"\nPronto em {seg/60:.1f} min: {final.relative_to(AQUI)}"); return final
def ja_feito(p):
    for j in (SAIDAS/p["nome"]).glob("*.json"):
        try:
            if json.loads(j.read_text(encoding="utf-8")).get("digital")==digital(p) and j.with_suffix(".mp4").exists(): return True
        except ValueError: pass
    return False
def rodar(nomes,pular):
    hw=hardware(); pf=perfil(hw); e=pendencias(pf)
    if e: raise Erro("falta instalar. Rode ./video instalar\n - "+"\n - ".join(e))
    SAIDAS.mkdir(exist_ok=True); trava=SAIDAS/".rodando"
    if trava.exists():
        try: os.kill(int(trava.read_text()),0); raise Erro("já existe uma geração em andamento")
        except (ProcessLookupError,ValueError): pass
    trava.write_text(str(os.getpid())); ult=None; ruins=[]
    try:
        for n in nomes:
            try:
                p=n if isinstance(n,dict) else ler_pedido(n)
                if pular and ja_feito(p): print(f"{p['nome']}: já gerado, pulando"); continue
                ult=produzir(p,hw,pf)
            except Erro as x:
                print(f"\n{n['nome'] if isinstance(n,dict) else n}: {x}",file=sys.stderr); ruins.append(n)
    except KeyboardInterrupt:
        if PROC: os.killpg(PROC.pid,signal.SIGTERM)
        print("\nInterrompido."); sys.exit(130)
    finally: trava.unlink()
    if ult and shutil.which("open"): subprocess.run(["open","-R",str(ult)])
    if ruins: sys.exit(1)
def nome_ok(n):
    n=unicodedata.normalize("NFKD",n).encode("ascii","ignore").decode()
    n=re.sub(r"[^\w-]+","-",n.strip().lower()).strip("-_")[:50]
    if not n: raise Erro("nome inválido")
    return n
def pastas(): return sorted(d.name for d in PEDIDOS.iterdir() if (d/"prompt.txt").is_file())

def main():
    ap=argparse.ArgumentParser(prog="./video",description="Vídeo com áudio no LTX-2.5 local."); s=ap.add_subparsers(dest="c",metavar="comando",required=True)
    s.add_parser("instalar",help="instala o pipeline e baixa o modelo (uma vez)")
    a=s.add_parser("novo",help="cria uma pasta de pedido"); a.add_argument("nome")
    a=s.add_parser("gerar",help="gera os pedidos indicados"); a.add_argument("nomes",nargs="+")
    s.add_parser("todos",help="gera todos os pedidos ainda não gerados")
    a=s.add_parser("rapido",help="gera direto do terminal, sem criar pasta antes"); a.add_argument("prompt"); a.add_argument("-i","--imagem",action="append",default=[],type=Path); a.add_argument("-a","--audio",type=Path); a.add_argument("--formato"); a.add_argument("--duracao"); a.add_argument("--qualidade"); a.add_argument("--seed"); a.add_argument("--nome")
    s.add_parser("lista",help="mostra os pedidos"); a=s.add_parser("verificar",help="confere Mac, pipeline e modelo"); a.add_argument("--so-pacote",action="store_true"); s.add_parser("ajuda")
    a=ap.parse_args()
    if a.c in("ajuda","instalar"): return ap.print_help()
    if a.c=="novo":
        d=PEDIDOS/nome_ok(a.nome)
        if d.exists(): raise Erro(f"{d.name} já existe")
        d.mkdir(parents=True); (d/"prompt.txt").write_text(MODELO,encoding="utf-8"); return print(f"Criado: pedidos/{d.name}\nEdite o prompt.txt, coloque as referências na pasta e rode: ./video gerar {d.name}")
    if a.c=="lista":
        for n in pastas():
            try: p=ler_pedido(n); f,q,d,_=opcoes(p["op"]); print(f"{n}: {f}, {q}, {d:g} s, {len(p['imagens'])} imagem(ns){', com áudio' if p['audio'] else ''}{' [gerado]' if ja_feito(p) else ''}")
            except Erro as x: print(f"{n}: {x}")
        return
    if a.c=="verificar":
        hw=hardware(); pf=perfil(hw)
        if a.so_pacote: return print("dgrauet/ltx-2.5-mlx-"+pf["pacote"],pasta_modelo(pf),sep="\n")
        print(f"{hw['chip']}, {hw['ram_gb']} GB de memória, pacote {pf['pacote']}, low-ram {'ligado' if pf['low_ram'] else 'desligado'}"); e=pendencias(pf)
        print("Tudo pronto." if not e else "Pendências:\n - "+"\n - ".join(e)); sys.exit(bool(e))
    if a.c=="rapido":
        for x in a.imagem+([a.audio] if a.audio else []):
            if not x.is_file(): raise Erro(f"arquivo não encontrado: {x}")
        for x in a.imagem:
            if x.suffix.lower() not in IMG: raise Erro(f"imagem não suportada: {x.name}")
        op={k:getattr(a,k) for k in("formato","duracao","qualidade","seed") if getattr(a,k)}; opcoes(op); txt,_=interpreta("---\n"+a.prompt)
        return rodar([dict(nome=nome_ok(a.nome or "rapido"),prompt=txt,imagens=a.imagem,audio=a.audio,op=op)],False)
    rodar(list(dict.fromkeys(a.nomes)) if a.c=="gerar" else pastas(),a.c=="todos")
if __name__=="__main__":
    try: main()
    except Erro as x: sys.exit(f"Erro: {x}")
