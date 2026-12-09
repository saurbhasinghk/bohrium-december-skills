"""Statistics core: distributions, tests, regression, classification (stdlib only)."""
import math, random

# ---------- distributions ----------
def _betacf(a,b,x):
    MAXIT,FPMIN=300,3e-14; qab,qap,qam=a+b,a+1,a-1
    c=1.0; d=1-qab*x/qap
    if abs(d)<FPMIN: d=FPMIN
    d=1/d; h=d
    for m in range(1,MAXIT+1):
        m2=2*m
        aa=m*(b-m)*x/((qam+m2)*(a+m2)); d=1+aa*d
        if abs(d)<FPMIN: d=FPMIN
        c=1+aa/c
        if abs(c)<FPMIN: c=FPMIN
        d=1/d; h*=d*c
        aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2)); d=1+aa*d
        if abs(d)<FPMIN: d=FPMIN
        c=1+aa/c
        if abs(c)<FPMIN: c=FPMIN
        d=1/d; delta=d*c; h*=delta
        if abs(delta-1)<3e-12: break
    return h
def betainc(a,b,x):
    if x<=0: return 0.0
    if x>=1: return 1.0
    bt=math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log(1-x))
    if x<(a+1)/(a+b+2): return bt*_betacf(a,b,x)/a
    return 1-bt*_betacf(b,a,1-x)/b
def _gser(a,x):
    ap=a; s=1/a; d=s
    for _ in range(500):
        ap+=1; d*=x/ap; s+=d
        if abs(d)<abs(s)*1e-14: break
    return s*math.exp(-x+a*math.log(x)-math.lgamma(a))
def _gcf(a,x):
    FPMIN=1e-300; b=x+1-a; c=1/FPMIN; d=1/b; h=d
    for i in range(1,500):
        an=-i*(i-a); b+=2; d=an*d+b
        if abs(d)<FPMIN: d=FPMIN
        c=b+an/c
        if abs(c)<FPMIN: c=FPMIN
        d=1/d; delta=d*c; h*=delta
        if abs(delta-1)<1e-14: break
    return math.exp(-x+a*math.log(x)-math.lgamma(a))*h
def gammainc(a,x):
    if x<=0: return 0.0
    return _gser(a,x) if x<a+1 else 1-_gcf(a,x)
def norm_cdf(z): return 0.5*(1+math.erf(z/math.sqrt(2)))
def norm_ppf(p):
    if p<=0: return -10.0
    if p>=1: return 10.0
    lo,hi=-10,10
    for _ in range(100):
        mid=(lo+hi)/2
        if norm_cdf(mid)<p: lo=mid
        else: hi=mid
    return (lo+hi)/2
def t_p_two(t,df):
    if df<=0: return 1.0
    return betainc(df/2,0.5,df/(df+t*t))
def f_p(F,d1,d2):
    if F<=0: return 1.0
    return 1-betainc(d1/2,d2/2,d1*F/(d1*F+d2))
def chi2_p(x,df):
    if x<=0: return 1.0
    return 1-gammainc(df/2,x/2)
def t_crit(df,alpha=0.05):
    lo,hi=0,100
    for _ in range(80):
        mid=(lo+hi)/2
        if t_p_two(mid,df)>alpha: lo=mid
        else: hi=mid
    return (lo+hi)/2

# ---------- descriptives ----------
def mean(xs): return sum(xs)/len(xs) if xs else float('nan')
def var(xs,ddof=1):
    n=len(xs)
    if n-ddof<=0: return 0.0
    m=mean(xs); return sum((x-m)**2 for x in xs)/(n-ddof)
def sd(xs): return math.sqrt(var(xs))
def quantile(xs,q):
    if not xs: return float('nan')
    s=sorted(xs); pos=(len(s)-1)*q; lo=int(math.floor(pos)); hi=int(math.ceil(pos))
    return s[lo] if lo==hi else s[lo]+(s[hi]-s[lo])*(pos-lo)
def median(xs): return quantile(xs,0.5)
def skew_kurt(xs):
    n=len(xs)
    if n<3: return 0.0,0.0
    m=mean(xs); m2=sum((x-m)**2 for x in xs)/n
    if m2==0: return 0.0,0.0
    m3=sum((x-m)**3 for x in xs)/n; m4=sum((x-m)**4 for x in xs)/n
    return m3/m2**1.5, m4/m2**2-3
def jarque_bera(xs):
    n=len(xs); sk,ku=skew_kurt(xs)
    jb=n/6*(sk*sk+ku*ku/4)
    return jb, chi2_p(jb,2)
def describe(xs):
    xs=[x for x in xs if x is not None and not (isinstance(x,float) and math.isnan(x))]
    if not xs: return {"n":0}
    sk,ku=skew_kurt(xs); jb,jbp=jarque_bera(xs)
    q1,q3=quantile(xs,0.25),quantile(xs,0.75); iqr=q3-q1
    lo,hi=q1-1.5*iqr,q3+1.5*iqr
    out=[x for x in xs if x<lo or x>hi]
    m=mean(xs); s=sd(xs); n=len(xs)
    if n>=2 and s>0:
        half=t_crit(n-1)*s/math.sqrt(n); mci=[round(m-half,6),round(m+half,6)]
    else:
        mci=None
    return {"n":len(xs),"mean":round(mean(xs),6),"sd":round(sd(xs),6),
            "mean_ci95":mci,
            "median":round(median(xs),6),"q1":round(q1,6),"q3":round(q3,6),
            "iqr":round(iqr,6),"min":round(min(xs),6),"max":round(max(xs),6),
            "skewness":round(sk,6),"excess_kurtosis":round(ku,6),
            "jarque_bera":round(jb,6),"jarque_bera_p":round(jbp,6),
            "iqr_fences":[round(lo,6),round(hi,6)],"n_iqr_outliers":len(out),
            "normality_heuristic_ok": bool(abs(sk)<=1 and abs(ku)<=2)}

def ranks(xs):
    order=sorted(range(len(xs)),key=lambda i:xs[i]); r=[0.0]*len(xs); i=0
    while i<len(order):
        j=i
        while j+1<len(order) and xs[order[j+1]]==xs[order[i]]: j+=1
        avg=(i+j)/2+1
        for k in range(i,j+1): r[order[k]]=avg
        i=j+1
    return r
def tie_term(xs):
    from collections import Counter
    return sum(t**3-t for t in Counter(xs).values())

# ---------- effect-size CIs (declared approximations) ----------
def cohen_d_ci(d,n1,n2):
    """Hedges-Olkin normal-approximation CI for Cohen d."""
    if n1<2 or n2<2: return None
    se=math.sqrt((n1+n2)/(n1*n2)+d*d/(2*(n1+n2-2)))
    z=norm_ppf(0.975)
    return [round(d-z*se,6),round(d+z*se,6)]
def rank_biserial_ci(rb,n1,n2=None):
    """Fisher-z approximation CI for a rank-biserial correlation."""
    n=(n1+n2) if n2 else n1
    if n<5: return None
    r=max(-0.999999,min(0.999999,rb))
    z=0.5*math.log((1+r)/(1-r)); se=1/math.sqrt(n-3)
    return [round(math.tanh(z-1.96*se),6),round(math.tanh(z+1.96*se),6)]
def _ncf_cdf(x,d1,d2,lam):
    """Noncentral F CDF via Poisson mixture of central-F (betainc) terms."""
    if x<=0: return 0.0
    t=d1*x/(d1*x+d2); half=lam/2.0
    w=math.exp(-half); s=w*betainc(d1/2,d2/2,t); cum=w; j=0
    while cum<1-1e-12 and j<1000:
        j+=1; w*=half/j; cum+=w
        s+=w*betainc(d1/2+j,d2/2,t)
        if w<1e-15 and j>half+20: break
    return min(1.0,max(0.0,s))
def _eta2(groups):
    ks=list(groups); allx=[x for g in groups.values() for x in g]
    if len(allx)<3: return None
    gm=mean(allx); gmeans={g:mean(groups[g]) for g in ks}
    ssb=sum(len(groups[g])*(gmeans[g]-gm)**2 for g in ks)
    ssw=sum(sum((x-gmeans[g])**2 for x in groups[g]) for g in ks)
    return ssb/(ssb+ssw) if (ssb+ssw)>0 else None
def eta2_ci(F,d1,d2,N,groups=None):
    """eta-squared CI by noncentral-F inversion (eta2 = lam/(lam+N)).
    For ultra-small F the inversion degenerates to [0,0] excluding the
    point estimate; fall back to the deterministic stratified bootstrap."""
    if F is None or F<0 or N<=0: return None
    def solve(target):
        if _ncf_cdf(F,d1,d2,0.0)<=target: return 0.0
        lo,hi=0.0,1.0
        while _ncf_cdf(F,d1,d2,hi)>target and hi<1e7: hi*=2
        for _ in range(60):
            mid=(lo+hi)/2
            if _ncf_cdf(F,d1,d2,mid)>target: lo=mid
            else: hi=mid
        return (lo+hi)/2
    lam_lo=solve(0.975); lam_hi=solve(0.025)
    if lam_hi==0.0 and groups:
        if N>5000:
            return [0.0,round(d1*F/(d1*F+d2),6)]
        def resample(rng):
            return {k:[v[rng.randrange(len(v))] for _ in v] for k,v in groups.items()}
        return _bootstrap_ci(_eta2,resample)
    return [round(lam_lo/(lam_lo+N),6),round(lam_hi/(lam_hi+N),6)]
def _bootstrap_ci(values_fn,resample_fn,seed=20261209,B=999):
    rng=random.Random(seed); stats=[]
    for _ in range(B):
        try:
            v=values_fn(resample_fn(rng))
            if v is not None and not (isinstance(v,float) and (math.isnan(v) or math.isinf(v))): stats.append(v)
        except Exception: pass
    if len(stats)<100: return None
    stats.sort()
    return [round(stats[int(0.025*len(stats))],6),round(stats[min(len(stats)-1,int(0.975*len(stats)))],6)]
def _kruskal_eps(groups):
    ks=list(groups); allx=[]; owner=[]
    for g in ks:
        allx+=groups[g]; owner+=[g]*len(groups[g])
    N=len(allx)
    if N<3: return None
    r=ranks(allx); H=0.0
    for g in ks:
        rg=sum(rr for rr,o in zip(r,owner) if o==g); H+=rg*rg/len(groups[g])
    H=12/(N*(N+1))*H-3*(N+1)
    tt=tie_term(allx)
    if tt: H/=(1-tt/(N**3-N))
    return H/(N-1)
def epsilon2_ci(groups):
    N=sum(len(v) for v in groups.values())
    if N>2000 or N<10: return None
    def resample(rng):
        return {k:[v[rng.randrange(len(v))] for _ in v] for k,v in groups.items()}
    return _bootstrap_ci(_kruskal_eps,resample)
def _cramer_v(table):
    R=len(table); C=len(table[0]); N=sum(sum(r) for r in table)
    if N==0 or min(R-1,C-1)<=0: return None
    rt=[sum(r) for r in table]; ct=[sum(table[i][j] for i in range(R)) for j in range(C)]
    chi=0.0
    for i in range(R):
        for j in range(C):
            e=rt[i]*ct[j]/N
            if e<=0: return None
            chi+=(table[i][j]-e)**2/e
    return math.sqrt(chi/(N*min(R-1,C-1)))
def cramer_v_ci(table):
    R=len(table); C=len(table[0]); N=sum(sum(r) for r in table)
    if N>2000 or N<10: return None
    cells=[(i,j) for i in range(R) for j in range(C)]
    weights=[table[i][j] for i,j in cells]
    def resample(rng):
        t=[[0]*C for _ in range(R)]
        for _ in range(N):
            i,j=rng.choices(cells,weights=weights)[0]; t[i][j]+=1
        return t
    return _bootstrap_ci(_cramer_v,resample)
def dz_ci(dz,n):
    if n<3: return None
    se=math.sqrt(1/n+dz*dz/(2*n)); tc=t_crit(n-1)
    return [round(dz-tc*se,6),round(dz+tc*se,6)]
def wilson_ci(k,n):
    if n<=0: return None
    z=norm_ppf(0.975); p=k/n; den=1+z*z/n
    cen=(p+z*z/(2*n))/den; half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [round(max(0.0,cen-half),6),round(min(1.0,cen+half),6)]
def newcombe_rd_ci(k1,n1,k2,n2):
    """Newcombe (Wilson-based) CI for p2-p1."""
    if n1<=0 or n2<=0: return None
    p1,p2=k1/n1,k2/n2; rd=p2-p1
    l1,u1=wilson_ci(k1,n1); l2,u2=wilson_ci(k2,n2)
    lo=rd-math.sqrt((p2-l2)**2+(u1-p1)**2); hi=rd+math.sqrt((u2-p2)**2+(p1-l1)**2)
    return [round(max(-1.0,lo),6),round(min(1.0,hi),6)]
def odds_ratio_ci(a,b,c,d):
    """OR for [[a,b],[c,d]] (event odds row2/row1) with log-method CI."""
    haldane=any(x==0 for x in (a,b,c,d))
    aa,bb,cc,dd=[x+0.5 if haldane else x for x in (a,b,c,d)]
    if min(aa,bb,cc,dd)<=0: return None,None,haldane
    orr=(dd*aa)/(cc*bb); se=math.sqrt(1/aa+1/bb+1/cc+1/dd); z=norm_ppf(0.975)
    return round(orr,6),[round(math.exp(math.log(orr)-z*se),6),round(math.exp(math.log(orr)+z*se),6)],haldane
def fisher_exact_2x2(a,b,c,d):
    """Two-sided Fisher exact p for [[a,b],[c,d]] via log hypergeometric pmf."""
    n=a+b+c+d; r1=a+b; c1=a+c
    def logpmf(x):
        return (math.lgamma(c1+1)-math.lgamma(x+1)-math.lgamma(c1-x+1)
                +math.lgamma(n-c1+1)-math.lgamma(r1-x+1)-math.lgamma(n-c1-r1+x+1)
                -(math.lgamma(n+1)-math.lgamma(r1+1)-math.lgamma(n-r1+1)))
    lo=max(0,r1-(n-c1)); hi=min(r1,c1); p_obs=math.exp(logpmf(a)); tot=0.0
    for x in range(lo,hi+1):
        px=math.exp(logpmf(x))
        if px<=p_obs*(1+1e-9): tot+=px
    return round(min(1.0,tot),8)
def paired_t(diffs):
    n=len(diffs)
    if n<3: raise ValueError("paired n<3")
    m=mean(diffs); s=sd(diffs)
    if s==0: raise ValueError("zero variance in paired differences")
    se=s/math.sqrt(n); t=m/se; p=t_p_two(abs(t),n-1); dz=m/s; tc=t_crit(n-1)
    return {"test":"Paired t-test","statistic":round(t,6),"df":n-1,"p_value":round(p,8),
            "effect_size_name":"Cohen dz","effect_size":round(dz,6),
            "effect_size_ci95":dz_ci(dz,n),"effect_ci_method":"normal approximation for dz",
            "estimate":round(m,6),"ci95":[round(m-tc*se,6),round(m+tc*se,6)],
            "estimate_kind":"mean paired difference","n_pairs":n,
            "mean_diff":round(m,6),"median_diff":round(median(diffs),6),"sd_diff":round(s,6)}
def wilcoxon_sr(diffs):
    nz=[d for d in diffs if d!=0]; n=len(nz)
    if n<3: raise ValueError("nonzero paired differences <3")
    r=ranks([abs(d) for d in nz])
    wplus=sum(ri for ri,d in zip(r,nz) if d>0); wminus=sum(ri for ri,d in zip(r,nz) if d<0)
    tot=wplus+wminus; mu=n*(n+1)/4
    var=n*(n+1)*(2*n+1)/24-tie_term([abs(d) for d in nz])/48
    if var<=0: raise ValueError("all paired differences tied")
    z=(wplus-mu)/math.sqrt(var); p=2*(1-norm_cdf(abs(z)))
    rb=(wplus-wminus)/tot if tot else 0.0
    est=round(median(diffs),6); ci=None
    if n<=400:
        walsh=sorted((nz[i]+nz[j])/2 for i in range(n) for j in range(i,n))
        k=int(math.floor(mu-norm_ppf(0.975)*math.sqrt(var)))
        k=max(0,min(k,len(walsh)-1))
        ci=[round(walsh[k],6),round(walsh[len(walsh)-1-k],6)]
        est=round(median(walsh),6)
    return {"test":"Wilcoxon signed-rank","statistic":round(wplus,6),"z":round(z,6),
            "p_value":round(min(p,1.0),8),
            "effect_size_name":"matched rank-biserial r","effect_size":round(rb,6),
            "effect_size_ci95":rank_biserial_ci(rb,len(diffs)),"effect_ci_method":"Fisher-z approximation",
            "estimate":est,"ci95":ci,"estimate_kind":"Hodges-Lehmann median paired difference (Walsh averages)",
            "n_pairs":len(diffs),"n_nonzero":n,
            "mean_diff":round(mean(diffs),6),"median_diff":round(median(diffs),6),
            "sd_diff":round(sd(diffs),6) if len(diffs)>1 else None}

# ---------- tests ----------
def welch_t(a,b):
    na,nb=len(a),len(b)
    if na<2 or nb<2: raise ValueError("group n<2")
    ma,mb=mean(a),mean(b); va,vb=var(a),var(b)
    se2=va/na+vb/nb
    if se2==0: raise ValueError("zero variance in both groups")
    t=(ma-mb)/math.sqrt(se2)
    df=se2**2/((va/na)**2/(na-1)+(vb/nb)**2/(nb-1))
    p=t_p_two(abs(t),df)
    sp=math.sqrt(((na-1)*va+(nb-1)*vb)/(na+nb-2)) or 1e-12
    d=(ma-mb)/sp
    tc=t_crit(df); diff=ma-mb; half=tc*math.sqrt(se2)
    return {"test":"Welch t-test","statistic":round(t,6),"df":round(df,4),"p_value":round(p,8),
            "effect_size_name":"Cohen d","effect_size":round(d,6),
            "effect_size_ci95":cohen_d_ci(d,na,nb),"effect_ci_method":"Hedges-Olkin normal approximation",
            "estimate":round(diff,6),"ci95":[round(diff-half,6),round(diff+half,6)]}
def mann_whitney(a,b):
    na,nb=len(a),len(b)
    if na<1 or nb<1: raise ValueError("empty group")
    allx=a+b; r=ranks(allx); ra=sum(r[:na]); U=ra-na*(na+1)/2
    mu=na*nb/2; n=na+nb
    sig=math.sqrt(na*nb/12*((n+1)-tie_term(allx)/(n*(n-1)))) if n>1 else 0
    if sig==0: raise ValueError("all values tied")
    z=(U-mu)/sig; p=2*(1-norm_cdf(abs(z)))
    rb=2*U/(na*nb)-1
    # Hodges-Lehmann estimate (median pairwise difference) with a
    # normal-approximation CI from the pairwise-difference order statistics
    if na*nb<=200000:
        diffs=sorted(x-y for x in a for y in b)
        hl=median(diffs)
        k=int(math.floor(mu-norm_ppf(0.975)*sig))
        k=max(0,min(k,len(diffs)-1))
        ci=[round(diffs[k],6),round(diffs[len(diffs)-1-k],6)]
        est=round(hl,6)
    else:
        est=round(median(a)-median(b),6); ci=None
    return {"test":"Mann-Whitney U","statistic":round(U,6),"z":round(z,6),"p_value":round(min(p,1.0),8),
            "effect_size_name":"rank-biserial r","effect_size":round(rb,6),
            "effect_size_ci95":rank_biserial_ci(rb,na,nb),"effect_ci_method":"Fisher-z approximation",
            "estimate":est,"ci95":ci,"estimate_kind":"Hodges-Lehmann median difference"}
def anova(groups):
    ks=list(groups); allx=[x for g in groups.values() for x in g]
    N=len(allx); k=len(ks); gm=mean(allx)
    gmeans={g:mean(groups[g]) for g in ks}  # precompute: per-element mean() is O(n^2)
    ssb=sum(len(groups[g])*(gmeans[g]-gm)**2 for g in ks)
    ssw=sum(sum((x-gmeans[g])**2 for x in groups[g]) for g in ks)
    if ssw==0: raise ValueError("zero within-group variance")
    F=(ssb/(k-1))/(ssw/(N-k)); p=f_p(F,k-1,N-k)
    eta2=ssb/(ssb+ssw)
    return {"test":"One-way ANOVA","statistic":round(F,6),"df":[k-1,N-k],"p_value":round(p,8),
            "effect_size_name":"eta-squared","effect_size":round(eta2,6),
            "effect_size_ci95":eta2_ci(F,k-1,N-k,N,groups),"effect_ci_method":"noncentral-F inversion (bootstrap fallback for ultra-small F)",
            "estimate":None,"ci95":None}
def kruskal(groups):
    ks=list(groups); allx=[]; owner=[]
    for g in ks:
        allx+=groups[g]; owner+=[g]*len(groups[g])
    N=len(allx); r=ranks(allx)
    H=0.0
    for g in ks:
        rg=sum(rr for rr,o in zip(r,owner) if o==g); ng=len(groups[g])
        H+=rg*rg/ng
    H=12/(N*(N+1))*H-3*(N+1)
    tt=tie_term(allx)
    if tt: H/= (1-tt/(N**3-N))
    k=len(ks); p=chi2_p(H,k-1)
    eps2=H/(N-1) if N>1 else 0
    return {"test":"Kruskal-Wallis","statistic":round(H,6),"df":k-1,"p_value":round(p,8),
            "effect_size_name":"epsilon-squared","effect_size":round(eps2,6),
            "effect_size_ci95":epsilon2_ci(groups),"effect_ci_method":"stratified bootstrap percentile (999 resamples, seed 20261209; N<=2000)",
            "estimate":None,"ci95":None}
def chi_square(table):
    R=len(table); C=len(table[0]); N=sum(sum(r) for r in table)
    rt=[sum(r) for r in table]; ct=[sum(table[i][j] for i in range(R)) for j in range(C)]
    chi=0.0; min_exp=1e18
    for i in range(R):
        for j in range(C):
            e=rt[i]*ct[j]/N; min_exp=min(min_exp,e)
            chi+=(table[i][j]-e)**2/e
    df=(R-1)*(C-1); p=chi2_p(chi,df)
    V=math.sqrt(chi/(N*min(R-1,C-1))) if N and min(R-1,C-1)>0 else 0
    return {"test":"Chi-square","statistic":round(chi,6),"df":df,"p_value":round(p,8),
            "effect_size_name":"Cramér V","effect_size":round(V,6),
            "effect_size_ci95":cramer_v_ci(table),"effect_ci_method":"bootstrap percentile (999 resamples, seed 20261209; N<=2000)",
            "min_expected":round(min_exp,4)}
def pearson(xs,ys):
    n=len(xs)
    if n<3: raise ValueError("n<3 pairs")
    mx,my=mean(xs),mean(ys)
    sxy=sum((x-mx)*(y-my) for x,y in zip(xs,ys))
    sxx=sum((x-mx)**2 for x in xs); syy=sum((y-my)**2 for y in ys)
    if sxx==0 or syy==0: raise ValueError("zero variance")
    r=sxy/math.sqrt(sxx*syy); r=max(-0.999999,min(0.999999,r))
    t=r*math.sqrt((n-2)/(1-r*r)); p=t_p_two(abs(t),n-2)
    z=0.5*math.log((1+r)/(1-r)); se=1/math.sqrt(n-3)
    lo,hi=math.tanh(z-1.96*se),math.tanh(z+1.96*se)
    return {"r":round(r,6),"p_value":round(p,8),"ci95":[round(lo,6),round(hi,6)],"n":n}
def spearman(xs,ys):
    return pearson(ranks(xs),ranks(ys))
def holm(pvals):
    m=len(pvals); order=sorted(range(m),key=lambda i:pvals[i]); adj=[0]*m; prev=0
    for rank,i in enumerate(order):
        v=min(1.0,(m-rank)*pvals[i]); prev=max(prev,v); adj[i]=prev
    return [round(x,8) for x in adj]
def bh(pvals):
    m=len(pvals)
    if m==0: return []
    order=sorted(range(m),key=lambda i:pvals[i]); adj=[0]*m; nxt=1.0
    for rank in range(m-1,-1,-1):
        i=order[rank]; v=min(nxt,pvals[i]*m/(rank+1)); nxt=v; adj[i]=min(1.0,v)
    return [round(x,8) for x in adj]
def brown_forsythe(groups):
    meds={g:median(v) for g,v in groups.items()}  # precompute: per-element median() is O(n^2 log n)
    dev={g:[abs(x-meds[g]) for x in v] for g,v in groups.items()}
    try:
        r=anova(dev); return {"test":"Brown-Forsythe","statistic":r["statistic"],"p_value":r["p_value"],
                               "homogeneous": bool(r["p_value"]>=0.05)}
    except Exception as e:
        return {"test":"Brown-Forsythe","error":str(e),"homogeneous":None}
def mde_d(n1,n2):
    if n1<2 or n2<2: return None
    return round((norm_ppf(0.975)+norm_ppf(0.8))*math.sqrt(1/n1+1/n2),6)

# ---------- linear algebra / regression ----------
def mat_inv(A):
    n=len(A); M=[row[:]+[1.0 if i==j else 0.0 for j in range(n)] for i,row in enumerate(A)]
    for col in range(n):
        piv=max(range(col,n),key=lambda r:abs(M[r][col]))
        if abs(M[piv][col])<1e-12: raise ValueError("singular matrix")
        M[col],M[piv]=M[piv],M[col]
        pv=M[col][col]; M[col]=[x/pv for x in M[col]]
        for r in range(n):
            if r!=col and M[r][col]!=0:
                f=M[r][col]; M[r]=[x-f*y for x,y in zip(M[r],M[col])]
    return [row[n:] for row in M]
def fit_linear(X,y,lam=0.0):
    # X without intercept; returns coef (intercept first), fitted, residuals
    n=len(y); p=len(X[0]) if X else 0
    Xd=[[1.0]+row[:] for row in X]
    XtX=[[sum(Xd[r][i]*Xd[r][j] for r in range(n)) for j in range(p+1)] for i in range(p+1)]
    for i in range(1,p+1): XtX[i][i]+=lam
    Xty=[sum(Xd[r][i]*y[r] for r in range(n)) for i in range(p+1)]
    inv=mat_inv(XtX)
    beta=[sum(inv[i][j]*Xty[j] for j in range(p+1)) for i in range(p+1)]
    fitted=[sum(b*x for b,x in zip(beta,row)) for row in Xd]
    resid=[yy-f for yy,f in zip(y,fitted)]
    return beta,fitted,resid,inv,Xd
def r2_rmse(y,fitted):
    my=mean(y); ss_res=sum((a-b)**2 for a,b in zip(y,fitted)); ss_tot=sum((a-my)**2 for a in y)
    r2=1-ss_res/ss_tot if ss_tot>0 else 0.0
    return r2, math.sqrt(ss_res/len(y)) if y else float('nan')
def cv_rmse(X,y,lam,k=5,seed=7):
    n=len(y); idx=list(range(n)); random.Random(seed).shuffle(idx)
    folds=[idx[i::k] for i in range(k)]; errs=[]
    for f in folds:
        test=set(f); tr=[i for i in idx if i not in test]
        try:
            beta,_,_,_,_=fit_linear([X[i] for i in tr],[y[i] for i in tr],lam)
        except Exception:
            return float('inf')
        for i in f:
            pred=beta[0]+sum(b*x for b,x in zip(beta[1:],X[i])); errs.append((y[i]-pred)**2)
    return math.sqrt(mean(errs))
def regression_report(X,y,names):
    n=len(y); p=len(names)
    if n<p+3: raise ValueError(f"n={n} too small for {p} predictors")
    cands=[("ols",0.0),("ridge_1",1.0),("ridge_10",10.0),("ridge_100",100.0)]
    cv={nm:round(cv_rmse(X,y,lam),6) for nm,lam in cands}
    best=min(cands,key=lambda c: cv[c[0]])
    beta,fitted,resid,inv,Xd=fit_linear(X,y,best[1])
    r2,rmse=r2_rmse(y,fitted)
    adj=1-(1-r2)*(n-1)/(n-p-1) if n-p-1>0 else r2
    s2=sum(r*r for r in resid)/(n-p-1) if n-p-1>0 else 0
    coefs=[]
    sy=sd(y) or 1.0; tc=t_crit(n-p-1) if n-p-1>0 else 0
    for j,nm in enumerate(names):
        se=math.sqrt(s2*inv[j+1][j+1]) if s2>0 else 0
        t=beta[j+1]/se if se>0 else 0
        sx=sd([X[r][j] for r in range(n)])
        coefs.append({"predictor":nm,"coef":round(beta[j+1],6),"se":round(se,6),
                      "ci95":[round(beta[j+1]-tc*se,6),round(beta[j+1]+tc*se,6)] if se>0 else None,
                      "std_coef":round(beta[j+1]*sx/sy,6),
                      "t":round(t,6),"p_value":round(t_p_two(abs(t),n-p-1),8) if se>0 else None})
    # VIF via correlation inverse
    vif={}
    if p>=2:
        try:
            cols=[[X[r][j] for r in range(n)] for j in range(p)]
            C=[[pearson(cols[i],cols[j])["r"] if i!=j else 1.0 for j in range(p)] for i in range(p)]
            Cinv=mat_inv(C)
            for j,nm in enumerate(names): vif[nm]=round(Cinv[j][j],4)
        except Exception:
            vif={nm:None for nm in names}
    # Cook distance (OLS design approx with chosen fit)
    cook=[]
    try:
        # hat diagonal via Xd inv Xd^T diagonal
        for r in range(n):
            h=sum(Xd[r][i]*sum(inv[i][j]*Xd[r][j] for j in range(p+1)) for i in range(p+1))
            h=min(max(h,0.0),0.9999)
            d=(resid[r]**2/((p+1)*s2))*(h/(1-h)**2) if s2>0 else 0
            cook.append(round(d,6))
    except Exception:
        cook=[]
    thresh=4/n if n else 0
    infl=[i for i,d in enumerate(cook) if d>thresh]
    # Breusch-Pagan: regress squared residuals on X
    bp=None
    try:
        sq=[r*r for r in resid]
        _,bf,_,_,_=fit_linear(X,sq,0.0); br2,_=r2_rmse(sq,bf)
        lm=n*br2; bp={"lm":round(lm,6),"p_value":round(chi2_p(lm,p),8)}
    except Exception:
        bp={"error":"not computable"}
    # log transform screen for right-skewed non-negative predictors
    log_candidates=[]
    for j,nm in enumerate(names):
        col=[X[r][j] for r in range(n)]
        sk,_=skew_kurt(col)
        if sk>1 and min(col)>=0:
            X2=[row[:] for row in X]
            for r in range(n): X2[r][j]=math.log1p(X2[r][j])
            base=cv[best[0]]; new=cv_rmse(X2,y,best[1])
            log_candidates.append({"predictor":nm,"skewness":round(sk,4),
                "cv_rmse_before":base,"cv_rmse_log1p":round(new,6),
                "improvement_pct":round(100*(base-new)/base,2) if base else None,
                "adopted_as_sensitivity_headline": bool(base and new<base*0.98)})
    jb,jbp=jarque_bera(resid)
    return {"selected_model":best[0],"lambda":best[1],"cv_rmse":cv,"n":n,
            "intercept":round(beta[0],6),"coefficients":coefs,
            "r2":round(r2,6),"adj_r2":round(adj,6),"rmse":round(rmse,6),
            "vif":vif,"vif_flagged":{k:v for k,v in vif.items() if v and v>10},
            "cook_threshold":round(thresh,6),"influential_indices":infl[:20],
            "n_influential":len(infl),"breusch_pagan":bp,
            "residual_jarque_bera":{"jb":round(jb,6),"p_value":round(jbp,8)},
            "log_transform_screen":log_candidates,
            "_fitted":[round(x,6) for x in fitted],"_residuals":[round(x,6) for x in resid]}

# ---------- classification ----------
def stratified_folds(labels,k=5,seed=11):
    from collections import defaultdict
    by=defaultdict(list)
    for i,l in enumerate(labels): by[l].append(i)
    folds=[[] for _ in range(k)]
    rng=random.Random(seed)
    for l,idx in by.items():
        idx=idx[:]; rng.shuffle(idx)
        for j,i in enumerate(idx): folds[j%k].append(i)
    return folds
def _std_params(X):
    p=len(X[0]); mus=[]; sds=[]
    for j in range(p):
        col=[r[j] for r in X]; mus.append(mean(col)); sds.append(sd(col) or 1.0)
    return mus,sds
def _std(X,mus,sds): return [[(v-mus[j])/sds[j] for j,v in enumerate(r)] for r in X]
def classify_report(X,labels,names):
    classes=sorted(set(labels),key=str)
    if len(classes)<2: raise ValueError("single class")
    if min(labels.count(c) for c in classes)<2: raise ValueError("class with <2 rows")
    # kNN CV is O(n^2); cap the CV evaluation set with a deterministic
    # stratified subsample so large tables finish instead of hanging
    n_total=len(labels); n_cv=n_total
    if n_total>1200:
        from collections import defaultdict
        by=defaultdict(list)
        for i,l in enumerate(labels): by[l].append(i)
        rng=random.Random(11); keep=[]
        for l,idx in by.items():
            idx=idx[:]; rng.shuffle(idx)
            keep+=idx[:max(2,int(1200*len(idx)/n_total))]
        keep=sorted(keep)
        X=[X[i] for i in keep]; labels=[labels[i] for i in keep]; n_cv=len(labels)
    mus,sds=_std_params(X); Xs=_std(X,mus,sds)
    folds=stratified_folds(labels,5)
    def pred_centroid(tr,te):
        cent={}
        for c in classes:
            rows=[Xs[i] for i in tr if labels[i]==c]
            cent[c]=[mean([r[j] for r in rows]) for j in range(len(names))]
        out=[]
        for i in te:
            out.append(min(classes,key=lambda c: sum((Xs[i][j]-cent[c][j])**2 for j in range(len(names)))))
        return out
    def pred_knn(k):
        import heapq
        def f(tr,te):
            out=[]
            for i in te:
                d=heapq.nsmallest(k,tr,key=lambda t: sum((Xs[i][j]-Xs[t][j])**2 for j in range(len(names))))
                votes={}
                for t in d: votes[labels[t]]=votes.get(labels[t],0)+1
                out.append(max(votes,key=lambda c:(votes[c],str(c))))
            return out
        return f
    def pred_gnb(tr,te):
        stats={}
        for c in classes:
            rows=[Xs[i] for i in tr if labels[i]==c]
            stats[c]=[(mean([r[j] for r in rows]), var([r[j] for r in rows])+1e-6) for j in range(len(names))]
        out=[]
        for i in te:
            best=None; bs=-1e18
            for c in classes:
                s=0.0
                for j in range(len(names)):
                    m,v=stats[c][j]; s+=-0.5*math.log(2*math.pi*v)-(Xs[i][j]-m)**2/(2*v)
                if s>bs: bs=s; best=c
            out.append(best)
        return out
    models={"centroid":pred_centroid,"knn3":pred_knn(3),"knn5":pred_knn(5),"gaussian_nb":pred_gnb}
    results={}
    for nm,fn in models.items():
        preds=[None]*len(labels)
        for f in folds:
            tr=[i for i in range(len(labels)) if i not in set(f)]
            for i,pv in zip(f,fn(tr,f)): preds[i]=pv
        acc=mean([1.0 if preds[i]==labels[i] else 0.0 for i in range(len(labels))])
        recalls=[]
        conf={c:{d:0 for d in classes} for c in classes}
        for i in range(len(labels)): conf[labels[i]][preds[i]]+=1
        for c in classes:
            tot=sum(conf[c].values()); recalls.append(conf[c][c]/tot if tot else 0)
        results[nm]={"accuracy":round(acc,6),"balanced_accuracy":round(mean(recalls),6),
                     "confusion":conf}
    best=max(results,key=lambda m: results[m]["balanced_accuracy"])
    # ANOVA-F feature ranking
    ranking=[]
    for j,nm in enumerate(names):
        groups={c:[X[i][j] for i in range(len(labels)) if labels[i]==c] for c in classes}
        try: ranking.append({"feature":nm,"f_statistic":anova(groups)["statistic"]})
        except Exception: ranking.append({"feature":nm,"f_statistic":None})
    ranking.sort(key=lambda d:-(d["f_statistic"] or 0))
    return {"classes":[str(c) for c in classes],"n":len(labels),"n_total":n_total,"n_cv":n_cv,
            "cv_subsampled": bool(n_cv<n_total),"models":results,
            "selected_model":best,"feature_ranking":ranking}
