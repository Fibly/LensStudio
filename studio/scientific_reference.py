"""Independent 80-digit verification of a supplied physical path.

This checks existence and Snell/sag residuals, with independent first-root
ordering for planes/conics and bounded exact-rational polynomial isolation on
the 80-digit ray. Global boundary-value completeness remains separate.
"""
from decimal import Decimal,localcontext
import math

def verify_path(surfaces,origin,direction,distances,reverse=False,*,ordering_budget=4096):
    if len(surfaces)!=len(distances):raise ValueError('Independent verification requires every surface distance')
    if not isinstance(ordering_budget,int) or isinstance(ordering_budget,bool) or ordering_budget<1:
        raise ValueError('Independent ordering budget must be positive')
    with localcontext() as context:
        context.prec=80
        D=lambda x:Decimal.from_float(float(x))
        vec=lambda a:[D(x) for x in a]
        dot=lambda a,b:sum((x*y for x,y in zip(a,b)),Decimal(0))
        def unit(a):
            length=dot(a,a).sqrt();return [x/length for x in a]
        def multiply(R,a,transpose=False):
            return [sum((R[3*j+i] if transpose else R[3*i+j])*a[j] for j in range(3)) for i in range(3)]
        o=vec(origin);d=unit(vec(direction));events=[]
        rows=list(surfaces)[::-1] if reverse else list(surfaces)
        for index,(surface,guess) in enumerate(zip(rows,distances)):
            s=vec(surface);R=s[13:22];center=s[22:25];lo=multiply(R,[x-y for x,y in zip(o,center)],True);ld=multiply(R,d,True)
            ca=D(math.cos(float(s[9])));sa=D(math.sin(float(s[9])))
            def sag_gradient(x,y):
                if int(s[8]) in (1,4):return Decimal(0),Decimal(0),Decimal(0)
                u=x*ca+y*sa;q=u*u if int(s[8])==3 else x*x+y*y;c=Decimal(0) if not s[1] else 1/s[1];disc=1-(1+s[3])*c*c*q
                if disc<=0:raise ValueError('Independent sag domain/singularity')
                root=disc.sqrt();z=c*q/(1+root);derivative=c/(2*root)
                if int(s[8])==2:
                    for k,slot in enumerate((4,5,6,7,25,26,27,28,29,30,31,32)):
                        z+=s[slot]*q**(k+2);derivative+=(k+2)*s[slot]*q**(k+1)
                gx=2*derivative*(u*ca if int(s[8])==3 else x);gy=2*derivative*(u*sa if int(s[8])==3 else y)
                return z,gx,gy
            t=D(guess)
            for _ in range(40):
                h=[x+t*y for x,y in zip(lo,ld)];z,gx,gy=sag_gradient(h[0],h[1]);error=h[2]-z;slope=ld[2]-gx*ld[0]-gy*ld[1]
                if abs(error)<Decimal('1e-60'):break
                if not slope:raise ValueError('Independent tangent')
                t-=error/slope
            else:raise ValueError('Independent root did not converge')
            if t<Decimal('-1e-7') or h[0]*h[0]+h[1]*h[1]>s[2]*s[2]*(1+Decimal('1e-12')):raise ValueError('Independent path is outside physical cap')
            analytic=int(s[8])!=2 or not any(s[slot] for slot in (4,5,6,7,25,26,27,28,29,30,31,32))
            if analytic:
                # Enumerate both implicit conic roots independently of the
                # supplied guess, then filter by the actual sag and clear cap.
                plane=int(s[8]) in (1,4);c=Decimal(0) if plane or not s[1] else 1/s[1];k=1+s[3]
                ox=lo[0]*ca+lo[1]*sa if int(s[8])==3 else lo[0]
                dx=ld[0]*ca+ld[1]*sa if int(s[8])==3 else ld[0]
                oy=Decimal(0) if int(s[8])==3 else lo[1];dy=Decimal(0) if int(s[8])==3 else ld[1]
                aa=c*(dx*dx+dy*dy+k*ld[2]*ld[2])
                bb=2*(c*(ox*dx+oy*dy+k*lo[2]*ld[2])-ld[2])
                cc=c*(ox*ox+oy*oy+k*lo[2]*lo[2])-2*lo[2]
                candidates=[]
                if not aa:
                    if bb:candidates=[-cc/bb]
                else:
                    discriminant=bb*bb-4*aa*cc
                    if discriminant>=0:
                        root=discriminant.sqrt();candidates=[(-bb-root)/(2*aa),(-bb+root)/(2*aa)]
                admitted=[]
                for candidate in candidates:
                    point=[x+candidate*y for x,y in zip(lo,ld)]
                    if candidate<Decimal('-1e-7') or point[0]*point[0]+point[1]*point[1]>s[2]*s[2]*(1+Decimal('1e-12')):continue
                    try:height,*_=sag_gradient(point[0],point[1])
                    except ValueError:continue
                    if abs(point[2]-height)<Decimal('1e-40'):admitted.append(candidate)
                if not admitted or abs(t-min(admitted))>Decimal('1e-30'):
                    raise ValueError('Independent path does not use the first admitted cap intersection')
                ordered=True
            else:
                from .scientific_polynomial import first_polynomial_cap
                ordered=first_polynomial_cap(s,lo,ld,t,ordering_budget)
            p=[x+t*y for x,y in zip(o,d)];normal=unit(multiply(R,[-gx,-gy,Decimal(1)]))
            if dot(d,normal)>0:normal=[-x for x in normal]
            if int(s[8])!=4:
                eta=s[11]/s[10] if reverse else s[10]/s[11];cosine=-dot(d,normal);k=1-eta*eta*(1-cosine*cosine)
                if k<0:raise ValueError('Independent TIR')
                d=unit([eta*x+(eta*cosine-k.sqrt())*y for x,y in zip(d,normal)])
            events.append({'point_mm':[float(x) for x in p],'sag_residual_mm':float(abs(error)),'distance_mm':float(t),'intersection_order_certified':ordered,
                           'ordering_method':'analytic conic roots' if analytic else 'exact rational Bernstein cover on 80-digit local ray',
                           'ordering_resolution_mm':1e-30})
            o=p
        return {'point_mm':[float(x) for x in o],'direction':[float(x) for x in d],'events':events,'precision_decimal_digits':80,
                'intersection_order_certified':all(e['intersection_order_certified'] for e in events),
                'scope':'Independent supplied-path sag/Snell verification and first-cap ordering at 1e-30 mm resolution on the 80-digit ray; polynomial budgets retain explicit uncertainty. No global path uniqueness or coverage claim.'}
