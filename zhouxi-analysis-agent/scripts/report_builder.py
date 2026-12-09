"""Chart generation (SVG + PNG previews) and report projection.

Charts are projections of the same artifacts the conclusions cite; every
chart spec records why that chart type was selected for the data shape.
"""
import math, os, struct, zlib

def _esc(s): return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
W,H=640,400
def _svg(body,title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            f'<rect width="{W}" height="{H}" fill="white"/>'
            f'<text x="320" y="24" text-anchor="middle" font-size="15" font-family="sans-serif">{_esc(title)}</text>'
            + body + "</svg>")
def _scale(vals,lo,hi):
    mn,mx=min(vals),max(vals)
    if mn==mx: mn-=1; mx+=1
    return lambda v: lo+(v-mn)/(mx-mn)*(hi-lo), mn, mx

def histogram_svg(values,title):
    if not values: return _svg("",title), {"bins":[]}
    nb=min(12,max(5,int(math.sqrt(len(values)))))
    mn,mx=min(values),max(values); w=(mx-mn)/nb or 1
    bins=[0]*nb
    for v in values:
        i=min(nb-1,int((v-mn)/w)) if mx>mn else 0; bins[i]+=1
    xs,mn2,mx2=_scale([mn,mx],60,600); ys,_,_= _scale([0,max(bins)],340,50)
    body=""
    bw=540/nb
    for i,c in enumerate(bins):
        y=ys(c); body+=f'<rect x="{60+i*bw:.1f}" y="{y:.1f}" width="{bw-2:.1f}" height="{340-y:.1f}" fill="#4a7ebb"/>'
        body+=f'<text x="{60+i*bw+bw/2:.1f}" y="{y-4:.1f}" text-anchor="middle" font-size="10">{c}</text>'
    body+=f'<text x="60" y="360" font-size="10">{mn:.3g}</text><text x="570" y="360" font-size="10">{mx:.3g}</text>'
    return _svg(body,title), {"bins":bins,"bin_width":w,"min":mn,"max":mx}

def boxplot_svg(groups,title):
    names=list(groups)
    if not names: return _svg("",title), {}
    allv=[v for g in groups.values() for v in g]
    ys,mn,mx=_scale(allv,340,50)
    body=""; data={}
    bw=540/max(len(names),1)
    for i,g in enumerate(names):
        vals=sorted(groups[g]); n=len(vals)
        def q(p):
            pos=(n-1)*p; lo=int(pos); hi=min(lo+1,n-1); return vals[lo]+(vals[hi]-vals[lo])*(pos-lo)
        q1,med,q3=q(.25),q(.5),q(.75); iqr=q3-q1
        lo=max(vals[0],q1-1.5*iqr); hi=min(vals[-1],q3+1.5*iqr)
        x=60+i*bw+bw*0.2; wdt=bw*0.6
        body+=f'<rect x="{x:.1f}" y="{ys(q3):.1f}" width="{wdt:.1f}" height="{max(ys(q1)-ys(q3),1):.1f}" fill="#9dc3e6" stroke="#333"/>'
        body+=f'<line x1="{x:.1f}" y1="{ys(med):.1f}" x2="{x+wdt:.1f}" y2="{ys(med):.1f}" stroke="#c00000" stroke-width="2"/>'
        body+=f'<line x1="{x+wdt/2:.1f}" y1="{ys(hi):.1f}" x2="{x+wdt/2:.1f}" y2="{ys(lo):.1f}" stroke="#333"/>'
        body+=f'<text x="{x+wdt/2:.1f}" y="360" text-anchor="middle" font-size="10">{_esc(g)}</text>'
        data[g]={"q1":q1,"median":med,"q3":q3,"whisker_low":lo,"whisker_high":hi,"n":n}
    return _svg(body,title), data

MAX_PLOT_POINTS=2000
def _downsample(xs,ys_,labels=None):
    """Deterministic stride cap so huge tables cannot produce megabyte SVGs."""
    n=len(xs)
    if n<=MAX_PLOT_POINTS: return xs,ys_,labels,n
    step=n/MAX_PLOT_POINTS; idx=[int(i*step) for i in range(MAX_PLOT_POINTS)]
    return [xs[i] for i in idx],[ys_[i] for i in idx],([labels[i] for i in idx] if labels is not None else None),n

def scatter_svg(xs,ys_,title,xlab="",ylab="",labels=None):
    if not xs: return _svg("",title), {}
    xs,ys_,labels,n_total=_downsample(list(xs),list(ys_),labels)
    fx,_,_=_scale(xs,60,600); fy,_,_=_scale(ys_,340,50)
    body=""
    colors={}
    palette=["#4a7ebb","#c00000","#548235","#bf8f00","#7030a0","#0070c0"]
    for i,(x,y) in enumerate(zip(xs,ys_)):
        c="#4a7ebb"
        if labels is not None:
            lab=labels[i]
            if lab not in colors: colors[lab]=palette[len(colors)%len(palette)]
            c=colors[lab]
        body+=f'<circle cx="{fx(x):.1f}" cy="{fy(y):.1f}" r="3" fill="{c}" opacity="0.7"/>'
    body+=f'<text x="320" y="375" text-anchor="middle" font-size="11">{_esc(xlab)}</text>'
    body+=f'<text x="16" y="200" font-size="11" transform="rotate(-90 16 200)" text-anchor="middle">{_esc(ylab)}</text>'
    return _svg(body,title), {"n":n_total,"n_plotted":len(xs),"label_colors":colors,
                              "png_points":[xs,ys_,labels]}

def errorbar_svg(groups,title):
    names=list(groups)
    if not names: return _svg("",title), {}
    stats={}
    for g,v in groups.items():
        n=len(v); m=sum(v)/n; sd=math.sqrt(sum((x-m)**2 for x in v)/(n-1)) if n>1 else 0
        half=1.96*sd/math.sqrt(n) if n else 0
        stats[g]={"mean":m,"ci95":[m-half,m+half],"n":n}
    allv=[stats[g]["ci95"][0] for g in names]+[stats[g]["ci95"][1] for g in names]
    ys,_,_=_scale(allv,340,50)
    body=""; bw=540/max(len(names),1)
    for i,g in enumerate(names):
        x=60+i*bw+bw/2; m=stats[g]["mean"]; lo,hi=stats[g]["ci95"]
        body+=f'<line x1="{x:.1f}" y1="{ys(hi):.1f}" x2="{x:.1f}" y2="{ys(lo):.1f}" stroke="#333" stroke-width="2"/>'
        body+=f'<circle cx="{x:.1f}" cy="{ys(m):.1f}" r="5" fill="#c00000"/>'
        body+=f'<text x="{x:.1f}" y="360" text-anchor="middle" font-size="10">{_esc(g)}</text>'
    return _svg(body,title), stats

def heatmap_svg(names,matrix,title):
    n=len(names)
    if n==0: return _svg("",title), {}
    cell=min(44,520//max(n,1)); body=""
    for i in range(n):
        for j in range(n):
            v=matrix[i][j] if matrix[i][j] is not None else 0
            inten=int(255-abs(v)*200)
            col=f"rgb({inten},{inten},255)" if v>=0 else f"rgb(255,{inten},{inten})"
            body+=f'<rect x="{70+j*cell}" y="{50+i*cell}" width="{cell-1}" height="{cell-1}" fill="{col}"/>'
            body+=f'<text x="{70+j*cell+cell/2}" y="{50+i*cell+cell/2+3}" text-anchor="middle" font-size="8">{v:.2f}</text>'
    for i,nm in enumerate(names):
        body+=f'<text x="66" y="{50+i*cell+cell/2+3}" text-anchor="end" font-size="9">{_esc(nm[:10])}</text>'
    return _svg(body,title), {"variables":names,"matrix":[[round(float(v),6) if v is not None else None for v in row] for row in matrix]}

def bar_svg(props,title,event_label=""):
    """Group proportions with Wilson CI whiskers (categorical outcomes)."""
    names=list(props)
    if not names: return _svg("",title), {}
    ys,_,_=_scale([0,1],340,50); body=""; data={}
    bw=540/max(len(names),1)
    for i,g in enumerate(names):
        p=props[g]; v=p["prop"]; lo,hi=(p.get("ci95") or [v,v])
        x=60+i*bw+bw*0.2; wdt=bw*0.6
        body+=f'<rect x="{x:.1f}" y="{ys(v):.1f}" width="{wdt:.1f}" height="{max(340-ys(v),1):.1f}" fill="#548235"/>'
        body+=f'<line x1="{x+wdt/2:.1f}" y1="{ys(hi):.1f}" x2="{x+wdt/2:.1f}" y2="{ys(lo):.1f}" stroke="#333" stroke-width="2"/>'
        body+=f'<text x="{x+wdt/2:.1f}" y="{ys(hi)-4:.1f}" text-anchor="middle" font-size="10">{v*100:.1f}%</text>'
        body+=f'<text x="{x+wdt/2:.1f}" y="360" text-anchor="middle" font-size="10">{_esc(g)}</text>'
        data[g]={"prop":v,"ci95":[lo,hi],"k":p.get("k"),"n":p.get("n")}
    if event_label:
        body+=f'<text x="320" y="375" text-anchor="middle" font-size="11">事件：{_esc(event_label)}</text>'
    return _svg(body,title), {"event":event_label,"groups":data}

def line_svg(xs,ys_,title):
    if not xs: return _svg("",title), {}
    fx,_,_=_scale(list(range(len(xs))),60,600); fy,_,_=_scale(ys_,340,50)
    pts=" ".join(f"{fx(i):.1f},{fy(y):.1f}" for i,y in enumerate(ys_))
    body=f'<polyline points="{pts}" fill="none" stroke="#4a7ebb" stroke-width="2"/>'
    for i,y in enumerate(ys_):
        body+=f'<circle cx="{fx(i):.1f}" cy="{fy(y):.1f}" r="3" fill="#c00000"/>'
        body+=f'<text x="{fx(i):.1f}" y="360" text-anchor="middle" font-size="8">{_esc(str(xs[i])[:7])}</text>'
    return _svg(body,title), {"points":list(zip([str(x) for x in xs],ys_))}

# ---------- minimal PNG writer (bar preview of histogram bins) ----------
def png_bars(bins,path,w=320,h=200):
    px=bytearray([255]*w*h*3)
    def setpx(x,y,r,g,b):
        if 0<=x<w and 0<=y<h:
            o=(y*w+x)*3; px[o],px[o+1],px[o+2]=r,g,b
    if bins:
        mx=max(bins) or 1; bw=w//len(bins)
        for i,c in enumerate(bins):
            bh=int((h-20)*c/mx)
            for x in range(i*bw+2,(i+1)*bw-2):
                for y in range(h-10-bh,h-10): setpx(x,y,74,126,187)
    raw=b"".join(b"\x00"+bytes(px[y*w*3:(y+1)*w*3]) for y in range(h))
    def chunk(tag,data):
        c=struct.pack(">I",len(data))+tag+data
        return c+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
    png=b"\x89PNG\r\n\x1a\n"
    png+=chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))
    png+=chunk(b"IDAT",zlib.compress(raw))
    png+=chunk(b"IEND",b"")
    with open(path,"wb") as f: f.write(png)
    return len(png)

# ---------- PNG previews for every chart type (rendered from chart data) ----------
def _canvas(w=320,h=200):
    px=bytearray([255]*w*h*3)
    def setpx(x,y,r,g,b):
        x=int(x); y=int(y)
        if 0<=x<w and 0<=y<h:
            o=(y*w+x)*3; px[o],px[o+1],px[o+2]=r,g,b
    def rect(x0,y0,x1,y1,r,g,b):
        for x in range(int(x0),int(x1)):
            for y in range(int(y0),int(y1)): setpx(x,y,r,g,b)
    def save(path):
        raw=b"".join(b"\x00"+bytes(px[y*w*3:(y+1)*w*3]) for y in range(h))
        def chunk(tag,data):
            return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data)&0xffffffff)
        png=b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(raw))+chunk(b"IEND",b"")
        with open(path,"wb") as f: f.write(png)
        return len(png)
    return setpx,rect,save

def png_scatter(xs,ys_,labels,path):
    setpx,rect,save=_canvas()
    if xs:
        fx,_,_=_scale(xs,10,310); fy,_,_=_scale(ys_,190,10)
        pal=[(74,126,187),(192,0,0),(84,130,53),(191,143,0),(112,48,160),(0,112,192)]
        seen={}
        for i,(x,y) in enumerate(zip(xs,ys_)):
            c=pal[0]
            if labels is not None:
                if labels[i] not in seen: seen[labels[i]]=pal[len(seen)%len(pal)]
                c=seen[labels[i]]
            rect(fx(x)-1,fy(y)-1,fx(x)+2,fy(y)+2,*c)
    return save(path)

def png_box(groups,path):
    setpx,rect,save=_canvas()
    names=list(groups)
    if names:
        allv=[v for g in groups.values() for v in g]
        fy,_,_=_scale(allv,190,10); bw=300/max(len(names),1)
        for i,g in enumerate(names):
            vals=sorted(groups[g]); n=len(vals)
            def q(p):
                pos=(n-1)*p; lo=int(pos); hi=min(lo+1,n-1); return vals[lo]+(vals[hi]-vals[lo])*(pos-lo)
            x0=10+i*bw+bw*0.2; x1=10+i*bw+bw*0.8
            rect(x0,fy(q(.75)),x1,fy(q(.25)),157,195,230)
            rect(x0,fy(q(.5))-1,x1,fy(q(.5))+1,192,0,0)
            rect((x0+x1)/2,fy(max(vals[0],q(.25)-1.5*(q(.75)-q(.25)))),(x0+x1)/2+1,fy(min(vals[-1],q(.75)+1.5*(q(.75)-q(.25)))),51,51,51)
    return save(path)

def png_errorbar(groups,path):
    setpx,rect,save=_canvas()
    names=list(groups)
    if names:
        stats={}
        for g,v in groups.items():
            n=len(v); m=sum(v)/n; sd=math.sqrt(sum((x-m)**2 for x in v)/(n-1)) if n>1 else 0
            half=1.96*sd/math.sqrt(n) if n else 0; stats[g]=(m,m-half,m+half)
        fy,_,_=_scale([s[1] for s in stats.values()]+[s[2] for s in stats.values()],190,10)
        bw=300/max(len(names),1)
        for i,g in enumerate(names):
            x=10+i*bw+bw/2; m,lo,hi=stats[g]
            rect(x-1,fy(hi),x+1,fy(lo),51,51,51); rect(x-2,fy(m)-2,x+3,fy(m)+3,192,0,0)
    return save(path)

def png_heatmap(names,matrix,path):
    setpx,rect,save=_canvas()
    n=len(names)
    if n:
        cell=min(28,280//n)
        for i in range(n):
            for j in range(n):
                v=matrix[i][j] or 0; inten=int(255-abs(v)*200)
                c=(inten,inten,255) if v>=0 else (255,inten,inten)
                rect(20+j*cell,10+i*cell,20+(j+1)*cell-1,10+(i+1)*cell-1,*c)
    return save(path)

def png_line(ys_,path):
    setpx,rect,save=_canvas()
    if ys_:
        fx,_,_=_scale(list(range(len(ys_))),10,310); fy,_,_=_scale(ys_,190,10)
        prev=None
        for i,y in enumerate(ys_):
            x,y2=fx(i),fy(y); rect(x-1,y2-1,x+2,y2+2,192,0,0)
            if prev:
                steps=int(max(abs(x-prev[0]),abs(y2-prev[1])))+1
                for s in range(steps+1):
                    setpx(prev[0]+(x-prev[0])*s/steps,prev[1]+(y2-prev[1])*s/steps,74,126,187)
            prev=(x,y2)
    return save(path)

def write_chart(chart_dir,cid,svg,png_spec=None):
    """png_spec: ('bars',bins)|('scatter',(xs,ys,labels))|('box',groups)|
    ('errorbar',groups)|('heatmap',(names,matrix))|('line',ys)|None.
    Every chart gets a real PNG preview rendered from its own data."""
    os.makedirs(chart_dir,exist_ok=True)
    sp=os.path.join(chart_dir,cid+".svg")
    with open(sp,"w",encoding="utf-8") as f: f.write(svg)
    pp=None
    if png_spec is not None:
        kind,payload=png_spec; pp=os.path.join(chart_dir,cid+".png")
        if kind=="bars": png_bars(payload,pp)
        elif kind=="scatter": png_scatter(payload[0],payload[1],payload[2],pp)
        elif kind=="box": png_box(payload,pp)
        elif kind=="errorbar": png_errorbar(payload,pp)
        elif kind=="heatmap": png_heatmap(payload[0],payload[1],pp)
        elif kind=="line": png_line(payload,pp)
        else: pp=None
    return sp,pp
