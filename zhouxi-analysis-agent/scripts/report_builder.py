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

def scatter_svg(xs,ys_,title,xlab="",ylab="",labels=None):
    if not xs: return _svg("",title), {}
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
    return _svg(body,title), {"n":len(xs),"label_colors":colors}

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
    return _svg(body,title), {"variables":names}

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

def write_chart(chart_dir,cid,svg,extra_png_bins=None):
    os.makedirs(chart_dir,exist_ok=True)
    sp=os.path.join(chart_dir,cid+".svg")
    with open(sp,"w",encoding="utf-8") as f: f.write(svg)
    pp=None
    if extra_png_bins is not None:
        pp=os.path.join(chart_dir,cid+".png"); png_bars(extra_png_bins,pp)
    return sp,pp
