#!/bin/bash
# Recover a FightArena Live v2.1 cup from its local choices. No model calls.
# Usage inside the installed project: bash Recover-FightArena.sh live
# No argument selects the most recently completed live tournament.
set -euo pipefail
if [[ ! -f Broadcast.java || ! -f cup.py || ! -d cups || ! -x .venv/bin/python ]]; then
    echo "Run from the installed FightArena folder containing the original cups and matches." >&2
    exit 1
fi
if [[ "$(uname -s)" == Darwin ]]; then
    export PATH="$(brew --prefix openjdk@21)/bin:$PATH"
fi
for tool in java ffmpeg ffprobe; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing $tool. For FFmpeg and ffprobe use brew install ffmpeg. Java 21 comes from FightArena setup." >&2
        exit 1
    fi
done
exec .venv/bin/python -Bu - "$@" <<'FIGHTARENA_EXPORT_PY'
"""Make a cut ONLY from strategies and inputs already saved by FightArena v2.1."""
import json, sys, os, asyncio, tempfile, subprocess, shutil, threading, re, time, struct
from pathlib import Path
from datetime import datetime
import contextlib, collections
ROOT=Path.cwd()
sys.path.insert(0,str(ROOT))
import arena, brains, tactics, entrants
from fighter import Fighter
from collections import Counter
def require(ok,msg):
    if not ok: raise ValueError(msg)
def read(p):
    return json.loads(p.read_text(encoding="utf-8"))
def saved(leg):
    p=Path(leg['log'])
    require(len(p.parts)==3 and p.match("matches/*/decisions.jsonl") and p.resolve().is_relative_to((ROOT/'matches').resolve()),'Invalid match path')
    require(p.is_file(),f"Missing {p}. Keep the original matches folder with your cup.")
    ev=[json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    require(ev and ev[0]['event']=='start' and ev[-1]['event']=='finish','Incomplete match log')
    s,f=ev[0],ev[-1]
    require(s['mode']==leg['mode'] and all(s[k]==leg[k] for k in ('characters','providers')) and f['hp']==leg['hp'] and f['elapsed_frames']==leg['elapsed_frames'] and s['turns']*120==leg['limit'],'Match header or result disagrees with cup data')
    return ev

def side(e):
    require(e['player'].endswith(('P1','P2')),'Unknown side')
    return int(e['player'][-1])
def checks(events):
    # Compare as multisets because both controllers can emit an event on one frame.
    return Counter((e['event'],e['frame'],side(e) if 'player' in e else 0,e.get('move'),e.get('condition'),e.get('action'),tuple(e.get('hp',[]))) for e in events if e['event'] in ('input','score','attack'))

class FromLog(Fighter):
    def __init__(self,n,provider,o,log,ev):
        super().__init__(n,provider,o,log)
        self.recs=collections.deque(e for e in ev if e["event"]=="plan" and side(e)==n)
        require(len(self.recs)>0, "No saved plans")
        for r in self.recs:tactics.validate(r["strategy"])
        self.frames_used=[]
    def request(self,*a):
        raise RuntimeError("AI calls disabled")
    def begin(self,*a):
        raise RuntimeError("AI calls disabled")
    def decide(self,snapshot):
        require(bool(self.recs),"No saved plan left")
        r=self.recs.popleft()
        frame=snapshot["frame"]
        require(r["applied_frame"]==r["state"]["frame"]==frame,"Saved strategy does not align with this game frame")
        for k in ('you','opponent'):
            require(all(r['state'][k].get(key)==val for key,val in snapshot[k].items()),f"Fight state diverged on frame {frame}")
        self.frames_used.append(frame)
        self.count+=1
        self.applied+=1
        self.controller.install(r['strategy'])
        self.plan=r['strategy']
    def processing(self):
        try:return super().processing()
        except BaseException as e:
            self.failure=str(e)
            raise

def compile_camera(work):
    src=(ROOT/'Broadcast.java').read_text()
    i=src.index('        Path pending =')
    j=src.index('\n    }',i)
    src=src[:i]+'''        try(var out = Files.newOutputStream(preview, StandardOpenOption.CREATE, StandardOpenOption.APPEND)){
            bytes.writeTo(out);
        }'''+src[j:]
    src=src.replace('0.94f','0.97f')
    (work/'Broadcast.java').write_text(src)
    subprocess.run(['java','-m','jdk.compiler/com.sun.tools.javac.Main','-cp',str(arena.GAME/'FightingICE.jar'),'-d',str(work),str(work/'Broadcast.java')],check=True)
    for name in ('FightingICE.jar','lib','data'):
        (work/name).symlink_to(arena.GAME/name)
    # The renderer's temporary class takes precedence only in the child game.
    original=arena.java_command
    def cmd(o):
        c=original(o)
        j=c.index('-cp')+1
        c[j]=str(work)+os.pathsep+c[j]
        return c
    arena.java_command=cmd

def replay(work,leg,ev,n):
    o=arena.arguments(['local','local','--no-window','--turns',str(ev[0]['turns']),'--characters',*leg['characters']])
    o.cup={'mode':leg["mode"],'code':leg["code"].replace("-",""),'refresh_frames':ev[0]['strategy_frames']}
    o.stop=threading.Event()
    o.port=arena.choose_port(0,True)
    o.engine_dir=work
    o.viewer=True
    actual=[]
    bots=[FromLog(i,p,o,actual.append,ev) for i,p in enumerate(leg['providers'],1)]
    raw=work/f'clip{n}.mjpg'
    env=dict(brains.child_env(),SERVER_HOST='127.0.0.1',CUP_PREVIEW=str(raw),CUP_PACE='no')
    log=work/f'engine{n}.log'
    with contextlib.redirect_stdout(sys.stderr):
        proc=arena.start_engine(o,env,log)
    async def drive():
        match=asyncio.create_task(arena.fight(o,bots))
        start=time.monotonic()
        while not match.done():
            if proc.poll() is not None or any(hasattr(b,'failure') for b in bots) or time.monotonic()-start>200:
                match.cancel()
                with contextlib.suppress(BaseException): await match
                raise RuntimeError(next((b.failure for b in bots if hasattr(b,'failure')),'Game process stopped or timed out'))
            await asyncio.sleep(.075)
        await match
    try:asyncio.run(drive())
    finally:arena.stop_engine(proc)
    q=bots[0].result
    hp=[max(0,h) for h in q.remaining_hps]
    side_,reason=brains.outcome(hp,q.elapsed_frame,leg['limit'])
    require(all(not b.recs for b in bots),'Unconsumed strategies')
    require(hp==leg['hp'] and q.elapsed_frame==leg['elapsed_frames'] and reason==leg['method'] and (leg['providers'][side_] if side_ is not None else None)==leg['winner'],'Different final score or winner. No movie exported.')
    exp,got=checks(ev),checks(actual)
    require(exp==got,'Changed attack, input or HP history. No movie exported.')
    print('Verified',leg['code'],hp,'at frame',q.elapsed_frame,'including',sum(exp.values()),'inputs, attacks and HP changes.')
    require(raw.exists() and raw.stat().st_size>10000,'No gameplay images')
    return raw

FILM_JAVA=r'''
import java.awt.*;
import java.awt.geom.*;
import java.awt.image.*;
import java.io.*;
import java.nio.file.*;
import java.util.Locale;
import java.util.List;
import static java.lang.Math.*;
class Film {
    static final Color BG=new Color(0x080D17), W=new Color(0xf5f9ff), M=new Color(0xb2bed1), Y=new Color(0xFFDD63);
    static final Color[] ink={new Color(0x52F2CE),new Color(0xFF9363)};
    static BufferedImage out=new BufferedImage(1280,720,BufferedImage.TYPE_3BYTE_BGR), stage=new BufferedImage(960,736,BufferedImage.TYPE_3BYTE_BGR);
    static byte[] src=((DataBufferByte)stage.getRaster().getDataBuffer()).getData(),dst=((DataBufferByte)out.getRaster().getDataBuffer()).getData();
    static Graphics2D g=out.createGraphics();
    static String[] meta;
    static String[] player=new String[2],fighter=new String[2],model=new String[2];
    static Font face=new Font("SansSerif",Font.BOLD,22);
    static void rect(Color c,int x,int y,int w,int h){g.setColor(c);g.fillRect(x,y,w,h);}
    static void word(String s,int x,int y,int size,Color c,int align,int width,boolean bold){
        Font f=face.deriveFont(bold?Font.BOLD|Font.ITALIC:Font.BOLD,(float)size);
        g.setFont(f);g.setColor(c);
        int l=max(1,g.getFontMetrics().stringWidth(s));
        AffineTransform t=g.getTransform();
        int n=min(l,width);
        g.translate(x-(align+1)*n/2,y);
        g.scale((double)n/l,1);
        g.drawString(s,0,0);
        g.setTransform(t);
    }
    static void mid(String s,int x,int y,int size,Color c,int width){word(s,x,y,size,c,0,width,false);}
    static void big(String s,int x,int y,int size,Color c,int width){word(s,x,y,size,c,0,width,true);}
    static void diag(int x,int y,int w,int h,int skew,Color color){
        g.setColor(color);
        g.fillPolygon(new int[]{x+skew,x+w+skew,x+w,x},new int[]{y,y,y+h,y+h},4);
    }
    static void bg(){
        rect(BG,0,0,1280,720);
        for(int i=0;i<2;++i){
            Color c=ink[i];int x=i*1280;
            g.setPaint(new GradientPaint(x,90,new Color(c.getRed(),c.getGreen(),c.getBlue(),53),x+(i==0?440:-440),610,BG));
            g.fillRect(i*640,0,640,720);
        }
        for(int x=-320;x<1280;x+=21)diag(x,0,2,720,310,new Color(255,255,255,6));
    }
    static void card(boolean result,double t){
        bg();
        int z=(int)(pow(max(0,1-t*6),3)*550);
        for(int k=0;k<2;k++){
            Color c=ink[k];
            int x=k==0?0:1280, m=k==0?1:-1;
            for(int j=0;j<4;j++)diag(x+(k==0?-180:-180+j*28)-j*28*(1-k)-m*z,0,12+j*4,720,220,new Color(c.getRed(),c.getGreen(),c.getBlue(),36-6*j));
        }
        mid(meta[0],640,78,23,meta[9].equals("DEMO")?Y:M,1060);
        rect(new Color(0x3b4757),92,116,1096,2);
        if(!result){
            big(meta[1],640,224,61,W,920);
            for(int k=0;k<2;k++){
                int x=k==0?319-z:961+z;
                diag(x-83,276,150,38,12,ink[k]);
                mid("P"+(k+1)+"   /   "+fighter[k],x,302,18,BG,132);
                big(player[k],x,408,82,W,480);
                mid(model[k],x,462,25,ink[k],506);
            }
            big("VS",640,400,69,Y,110);
            mid(meta[10],640,594,23,M,1130);
        }else{
            int win=Integer.parseInt(meta[8]);
            Color c=win==2?Y:ink[win];
            big(meta[11],640,246,52,c,940);
            big(win==2?"REMATCH":player[win],640-z,399,129,W,1070);
            mid(meta[12],640,466,27,M,1060);
            mid(meta[13],640,588,26,c,1070);
        }
        rect(new Color(0x3b4757),92,626,1096,2);
        mid(meta[14],640,677,18,M,1160);
    }
    static void fight(String[] s){
        bg();
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);
        g.drawImage(stage,188,76,904,693,null);
        rect(BG,0,0,1280,76);
        for(int i=0;i<2;i++){
            int h=Integer.parseInt(s[1+i]);
            Color c=ink[i];
            int x=i==0?94:1186, dir=i==0?-1:1;
            rect(new Color(0x303C50),i==0?25:767,54,488,12);
            int w=(int)round(488*h/400.);
            rect(c,i==0?25:1255-w,54,w,12);
            for(int j=1;j<10;j++)rect(new Color(8,13,23,100),(i==0?25:767)+j*49,54,2,12);
            word(player[i],i==0?25:1255,42,37,W,dir,337,true);
            word(h+" HP",i==0?513:767,42,25,c,-dir,130,false);
            rect(c,i==0?184:1092,76,4,644);
            int a=(int)min(100,max(0,100-Double.parseDouble(s[5+i])*8));
            for(int j=0;j<3;j++)diag(x-42+j*30,194,20,8,4,c);
            big("P"+(i+1),x,282,66,c,123);
            mid(fighter[i],x,317,21,W,131);
            rect(new Color(0x485061),x-52,380,104,2);
            mid("LAST INPUT",x,438,15,M,122);
            String[] move=s[3+i].split(" ",2);
            Color txt=new Color(255,255,255,208+a*47/100);
            big(move[0],x,481,26,txt,133);
            if(move.length>1) big(move[1],x,511,26,txt,133);
            rect(new Color(c.getRed(),c.getGreen(),c.getBlue(),a*2),x-45,531,90,4);
        }
        mid(meta[9].equals("DEMO")?"SCRIPTED DEMO":"AI FIGHT CUP",640,27,17,Y,202);
        big(meta[1],640,56,22,W,207);
        mid("PAID A BOT",92,683,16,M,156);
        mid(meta[9].equals("DEMO")?"PACING PREVIEW":"FROM MATCH LOGS",1187,683,14,M,168);
    }
    static void emit()throws IOException{System.out.write(dst);}
    public static void main(String[] args)throws Exception{
        List<String> rows=Files.readAllLines(Path.of(args[0]));
        meta=rows.get(0).split("\t",-1);
        for(int j=0;j<2;j++){player[j]=meta[2+j];fighter[j]=meta[4+j];model[j]=meta[6+j];}
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING,RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_FRACTIONALMETRICS,RenderingHints.VALUE_FRACTIONALMETRICS_ON);
        int intro=Integer.parseInt(args[1]),end=Integer.parseInt(args[2]);
        for(int i=0;i<intro;i++){if(i<8)card(false,i/30.);emit();}
        for(int i=1;i<rows.size();i++){
            int n=System.in.readNBytes(src,0,src.length);
            if(n!=src.length)throw new IOException("Incomplete frame "+i);
            fight(rows.get(i).split("\t",-1));
            emit();
        }
        int tail=0;
        while(System.in.readNBytes(src,0,src.length)==src.length)tail++;
        if(tail>3)throw new IOException("Wrong video length");
        if(tail>0)fight(rows.get(rows.size()-1).split("\\t",-1));
        for(int i=0;i<12;i++)emit();
        for(int i=0;i<end-12;i++){if(i<8)card(true,i/30.);emit();}
        System.out.flush();
        if(System.out.checkError())throw new IOException("Video encoder closed");
    }
}
'''

import math, random, wave, array
def sounds(seq,leg,lead,length):
    # Short non-musical Foley cues from the saved HP changes, never microphone audio.
    frames=length*1600
    mix=array.array('f',[0])*(frames*2)
    rng=random.Random(187+leg['elapsed_frames'])
    def hit(t,level,pan,kind='hit'):
        j=int(t*48000)
        n=int(48000*{'hit':.26,'whoosh':.24,'end':.5}[kind])
        lp=0;sl=0;phase=0
        for k in range(min(n,frames-j)):
            z=k/n
            noise=rng.random()*2-1
            lp+=.36*(noise-lp)
            sl+=.05*(lp-sl)
            if kind=='whoosh':
                val=(lp+sl*2)*math.sin(math.pi*z)**2*.5
            else:
                hz= (50+98*math.exp(-z*14)) if kind=='end' else (65+140*math.exp(-z*18))
                phase+=math.tau*hz/48000
                val=math.sin(phase)*math.exp(-z*6.8)*.72+(lp-sl)*math.exp(-z*24)*1.25+sl*math.exp(-z*6)
            v=val*level*min(1,k/55)*min(1,(n-k)/240)
            mix[2*(k+j)]+=v*(1-pan)
            mix[2*(k+j)+1]+=v*(1+pan)
    hit(0,.27,0,'whoosh')
    hit(lead/30-.17,.24,0,'whoosh')
    prev=[400,400]
    for e in seq:
        if e['event']=='score':
            lost=[max(0,a-b) for a,b in zip(prev,e['hp'])]
            prev=e['hp']
            if max(lost):
                hit(lead/30+e['frame']/60,min(.52,.20+max(lost)*.009),.17 if lost[0]>lost[1] else -.17)
    hit((lead+(leg['elapsed_frames']+1)//2)/30+.44,.43,0,'end')
    pcm=array.array('h',(int(min(.93,max(-.93,x))*32760) for x in mix))
    if sys.byteorder!='little':pcm.byteswap()
    return pcm.tobytes()

def sheet(leg,events,tsv):
    demo=leg['mode']=='demo'
    stage=leg['stage']
    label={'P':'PLAY-IN','S1':'SEMIFINAL 1','S2':'SEMIFINAL 2','F':'GRAND FINAL'}[stage]
    no=['P','S1','S2','F'].index(stage)+1
    if leg['attempt']>1:label+='   /   REMATCH'
    title='PRACTICE ROUND' if demo else label
    name=leg['characters'] if demo else [entrants.NAMES[p] for p in leg['providers']]
    hp=leg['hp']
    win=leg['providers'].index(leg['winner']) if leg['winner'] else 2
    champ=win!=2 and stage=='F' and not demo
    header='PAID A BOT    /    SCRIPTED DEMO' if demo else f'AI FIGHT CUP    /    MATCH 0{no} OF 04'
    sub='LOCAL CONTROLLERS     /     PACING PREVIEW' if demo else 'SELECTED MODELS     /     STRATEGIES FROM THE ORIGINAL MATCH LOGS'
    result='TIME' if leg['method']=='TIME' else leg['method']
    result='DRAW' if win==2 else ('CUP CHAMPION' if champ else result+'    /    WINNER')
    result2='     /     '.join([('%s HP    -    %s HP'%tuple(hp)), f"{leg['elapsed_frames']/60:.2f} GAME SECONDS"])
    nxt='DRAW    /    FIGHT AGAIN' if win==2 else {'P':'ADVANCES TO SEMIFINAL 1','S1':'ADVANCES TO THE FINAL','S2':'ADVANCES TO THE FINAL','F':'WINS THE TOURNAMENT'}[stage]
    if demo:nxt='SCRIPTED PRACTICE ROUND'
    if champ:nxt=leg['method']+'     /     '+nxt
    info=[header,title,*name,*leg['characters'],*[m if not demo else 'Local script' for m in leg['models_shown']],str(win),'DEMO' if demo else 'CUP',f"{leg['limit']//60} SECONDS     /     KO OR MOST HP",result,result2,nxt,sub]
    def safe(t):return ' '.join(str(t).split())[:86]
    lines=['\t'.join(map(safe,info))]
    changes=sorted([e for e in events if e['event'] in ('input','score')],key=lambda e:e['frame'])
    todo=collections.deque(changes)
    score=[400,400];move=['READY','READY']; last=[-50,-50]
    full=leg['elapsed_frames']
    for frame in range(0,full,2):
        while todo and todo[0]['frame']<=frame+1:
            e=todo.popleft()
            if e['event']=='input':
                ix=side(e)-1
                move[ix]=e['move'].upper().replace('_',' ')
                last[ix]=e['frame']
            else:score=e['hp']
        if frame+2>=full:score=hp
        left=0 if frame+2>=leg['limit'] else math.ceil((leg['limit']-frame)/60)
        lines.append('\t'.join(map(str,[left,*score,*move,frame-last[0],frame-last[1]])))
    tsv.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return len(lines)-1,champ

def compile_film(work):
    (work/'Film.java').write_text(FILM_JAVA,encoding='utf-8')
    subprocess.run(['java','-m','jdk.compiler/com.sun.tools.javac.Main','-d',str(work),str(work/'Film.java')],check=True)

def export_leg(work,n,leg,ev,raw):
    tsv=work/f'{n}.tsv'
    images,champ=sheet(leg,ev,tsv)
    lead=66 if leg['mode']=='demo' else 78
    hold=116 if champ else 72
    total=lead+images+hold
    ff=['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-y']
    clip=work/f'part{n}.mp4'
    dec=ff+['-threads','2','-f','mjpeg','-framerate','30','-i',str(raw),'-pix_fmt','bgr24','-threads','2','-f','rawvideo','-']
    hud=['java','-Djava.awt.headless=true','-cp',str(work),'Film',str(tsv),str(lead),str(hold)]
    enc=ff+['-f','rawvideo','-pix_fmt','bgr24','-video_size','1280x720','-framerate','30','-i','-','-an','-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-c:v','libx264','-threads','4','-preset','veryfast','-crf','16',str(clip)]
    with subprocess.Popen(dec,stdout=subprocess.PIPE) as a:
        with subprocess.Popen(hud,stdin=a.stdout,stdout=subprocess.PIPE) as b:
            a.stdout.close()
            try:c=subprocess.run(enc,stdin=b.stdout)
            finally:b.stdout.close()
            require(b.wait()==0 and c.returncode==0 and a.wait()==0,'Frame rendering failed. Check FFmpeg and the game log.')
    frames=probe(clip)
    require(frames==total,f"Expected {total} frames, found {frames}.")
    return clip,total,sounds(ev,leg,lead,total)
def probe(path):
    return int(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-count_packets','-show_entries','stream=nb_read_packets','-of','csv=p=0',str(path)],text=True).strip())
def join(work,clips,audio,expected,out):
    require(bool(clips),'No clips')
    (work/'list.txt').write_text(''.join(f"file '{p.name}'\n" for p in clips))
    movie=work/'assembled.mp4'
    subprocess.run(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-y','-f','concat','-safe','1','-i',str(work/'list.txt'),'-i',str(audio),'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','160k','-movflags','+faststart',str(movie)],check=True)
    require(probe(movie)==expected,"Combined frame count mismatch")
    subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(movie),'-f','null','-'],check=True)
    with movie.open('rb') as src, out.open('xb') as f:shutil.copyfileobj(src,f)
    print(f"\nReady    {expected/30:.1f} seconds    {out}")
def export(work,legs,out):
    compile_film(work)
    compile_camera(work)
    clips=[];frames=0
    audio=work/'effects.wav'
    with wave.open(str(audio),'wb') as wav:
        wav.setparams((2,2,48000,0,'NONE','not compressed'))
        for i,leg in enumerate(legs):
            ev=saved(leg)
            print(f"\n{leg['label']}    /    {frames/30:.2f}s into the cut",flush=True)
            raw=replay(work,leg,ev,i)
            clip,count,pcm=export_leg(work,i,leg,ev,raw)
            clips.append(clip);frames+=count;wav.writeframes(pcm)
            raw.unlink()
    join(work,clips,audio,frames,out)

def main():
    require(len(sys.argv)<=2,'Usage: bash Recover-FightArena.sh [cup-name]')
    if len(sys.argv)==2:
        key=sys.argv[1]
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,48}",key),'Pass the cup name only, for example live or season2.')
        path=ROOT/'cups'/key/'results.json'
        require(path.is_file(),'No saved tournament in cups/'+key+'. Run without a name to find the newest completed live cup.')
    else:
        path=None
        for p in sorted((ROOT/'cups').glob('*/results.json'),key=lambda p:p.stat().st_mtime,reverse=True):
            try:
                opts=read(p)
                if opts['options']['mode']=='live' and opts['games'][-1]['winner']:
                    path=p;break
            except (ValueError, KeyError,IndexError): continue
        require(path,'No completed live cup in this folder. Run from the installation used for your first tournament.')
    tour=read(path); cfg=tour['options']
    demo=cfg['mode']=='demo'
    require(cfg['mode'] in ('live','demo') and cfg['scoring']=='single' and not cfg.get('realtime',False),'This recovery tool supports single-round tournaments with synchronized decisions, including --interval 5.')
    require(cfg.get('controller')=='situational-v1' and cfg.get('format_version')==3,'This tool needs v2.1-compatible logs.')
    require(demo or (len(tour['games'])==4 and all(g['winner'] for g in tour['games'])),'The selected tournament has not finished yet. Completed cups only.')
    legs=[leg for game in tour['games'] for leg in game['legs']]
    require(len(legs)>0,'No completed rounds.')
    for leg in legs:
        require(leg['mode']==cfg['mode'] and leg['limit']<=3600,'Inconsistent tournament logs')
        saved(leg)
    print(f"Reading {path}\n{len(legs)} rounds. No new AI calls. A few minutes of offline rendering may be needed.")
    name='Practice-Cut' if demo else 'AI-Fight-Cup'
    dest=ROOT/(name+'-'+path.parent.name+'-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.mp4')
    require(not dest.exists(),'That export already exists. Try again in a moment.')
    with tempfile.TemporaryDirectory(prefix='fight-cup-cut-') as tmp:
        require(shutil.disk_usage(tmp).free>1_300_000_000,'Please free 1.3 GB of temporary space for the video.')
        export(Path(tmp).resolve(),legs,dest)
    if sys.platform=='darwin':subprocess.run(['open','-R',str(dest)],check=False)
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:sys.exit('Stopped. Your saved results and AI logs are unchanged.')
    except Exception as exc:sys.exit(f'Could not finish the export. {exc}\nYour original results and recordings are unchanged.')
FIGHTARENA_EXPORT_PY
