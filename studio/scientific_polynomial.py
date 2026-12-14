"""Independent polynomial-cap ordering on an 80-digit supplied ray.

Exact rational Bernstein bounds enclose the polynomial, circular aperture and
conic branch on each segment. Exhaustion is uncertainty, never certification.
The 1e-30 mm ordering resolution matches the analytic supplied-path verifier;
this is not a proof about every boundary-value path or arbitrary precision.
"""
from fractions import Fraction as F
from math import comb


def _add(a,b):
    result=[F(0)]*max(len(a),len(b))
    for i,value in enumerate(a):result[i]+=value
    for i,value in enumerate(b):result[i]+=value
    while len(result)>1 and result[-1]==0:result.pop()
    return result


def _scale(a,b):return [x*b for x in a]


def _multiply(a,b):
    result=[F(0)]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b):result[i+j]+=x*y
    while len(result)>1 and result[-1]==0:result.pop()
    return result


def _bernstein(polynomial,left,right):
    n=len(polynomial)-1;width=right-left
    power=[sum((polynomial[i]*comb(i,j)*left**(i-j)*width**j for i in range(j,n+1)),F(0)) for j in range(n+1)]
    return [sum((power[j]*F(comb(i,j),comb(n,j)) for j in range(i+1)),F(0)) for i in range(n+1)]


def _split(coefficients):
    left=[coefficients[0]];right=[coefficients[-1]]
    while len(coefficients)>1:
        coefficients=[(a+b)/2 for a,b in zip(coefficients,coefficients[1:])]
        left.append(coefficients[0]);right.append(coefficients[-1])
    return left,right[::-1]


def first_polynomial_cap(s,origin,direction,distance,budget=4096):
    """True: no earlier root; False: unknown; ValueError: proved earlier cap."""
    left=-F(1,10**7);right=F(distance)-F(1,10**30)
    if right<=left:return True
    origin=list(map(F,origin));direction=list(map(F,direction));s=list(map(F,s))
    x=[origin[0],direction[0]];y=[origin[1],direction[1]]
    q=_add(_multiply(x,x),_multiply(y,y));power=q;polynomial=[F(0)]
    for slot in (4,5,6,7,25,26,27,28,29,30,31,32):
        power=_multiply(power,q)
        if s[slot]:polynomial=_add(polynomial,_scale(power,s[slot]))
    # W is axial height after subtracting the even polynomial. Eliminating
    # the conic square root gives c*(q+(1+k)*W^2)-2*W=0. Retain its vertex
    # branch 1-(1+k)*c*W >= 0; extraneous roots cannot qualify a later cap.
    w=_add([origin[2],direction[2]],_scale(polynomial,F(-1)))
    c=1/s[1] if s[1] else F(0);k=1+s[3]
    equation=_add(_scale(_add(q,_scale(_multiply(w,w),k)),c),_scale(w,F(-2))) if c else w
    branch=_add([F(1)],_scale(w,-k*c))
    aperture=s[2]**2*(1+F(1,10**12));domain=1/(k*c*c) if k*c*c>0 else None
    pending=[(_bernstein(equation,left,right),_bernstein(q,left,right),_bernstein(branch,left,right),0)]
    boxes=0
    while pending:
        if boxes>=budget:return False
        p,r,b,depth=pending.pop();boxes+=1
        rlo,rhi=min(r),max(r);blo,bhi=min(b),max(b)
        if rlo>aperture or domain is not None and rlo>domain or bhi<0:continue
        if min(p)>0 or max(p)<0:continue
        # A sign change proves existence. Complete cap admission over the
        # interval makes that earlier root a counterexample to this path.
        if (p[0]==0 or p[-1]==0 or p[0]*p[-1]<0) and rhi<=aperture and (domain is None or rhi<=domain) and blo>=0:
            raise ValueError('Independent path does not use the first admitted polynomial cap intersection')
        if depth>=160:return False
        pa,pb=_split(p);ra,rb=_split(r);ba,bb=_split(b)
        pending.extend(((pb,rb,bb,depth+1),(pa,ra,ba,depth+1)))
    return True
