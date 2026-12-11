"""Test-only physical layout helpers, independent of production monitor selection."""
class SetupError(RuntimeError):
    pass


def area(rect, monitor):
    left,top,right,bottom=rect
    a,b,c,d=monitor['monitor_rect']
    return max(0,min(right,c)-max(left,a))*max(0,min(bottom,d)-max(top,b))


def expected_target(state, monitors):
    areas={m['monitor']:area(state['outer'],m) for m in monitors}
    largest=max(areas.values(),default=0)
    winners=[m for m in monitors if areas[m['monitor']]==largest]
    chosen=winners[0] if largest and len(winners)==1 else next(m for m in monitors if m['monitor']==state['monitor'])
    return {**state,**chosen,'physical_intersections':areas,'native_monitor':state['monitor']}


def shared_edge(first, second):
    a,b=first['monitor_rect'],second['monitor_rect']
    for axis in (0,1):
        cross=1-axis
        lo,hi=max(a[cross],b[cross]),min(a[cross+2],b[cross+2])
        if hi<=lo:continue
        if a[axis+2]==b[axis]:return axis,a[axis+2],-1,lo,hi
        if b[axis+2]==a[axis]:return axis,a[axis],1,lo,hi
    return None


def candidates(first,second,size,fraction):
    edge=shared_edge(first,second)
    if edge is None:raise SetupError('Monitors do not share an edge')
    axis,edge,direction,lo,hi=edge
    cross=1-axis;a=first['monitor_rect'];b=second['monitor_rect']
    # Evaluate exact physical intersection for candidate positions; offsets
    # accommodate uneven monitor heights and vertical layouts.
    result=[]
    for percent in range(55,91,5):
        on_first=round(size[axis]*percent/100)
        origin=edge-on_first if direction<0 else edge-(size[axis]-on_first)
        for center in ((lo+hi)//2,lo+size[cross]//2,hi-size[cross]//2,(a[cross]+a[cross+2])//2):
            xy=[0,0];xy[axis]=origin;xy[cross]=center-size[cross]//2
            rect=(*xy,xy[0]+size[0],xy[1]+size[1]);aa,bb=area(rect,first),area(rect,second)
            if aa+bb and .6<=aa/(aa+bb)<=.9 and aa>0 and bb>0:
                result.append((abs(aa/(aa+bb)-fraction),-(aa+bb),tuple(xy)))
    return [item[2] for item in sorted(set(result))]


def validate_span(before,after,first,second,tolerance=4):
    rect=after['outer'];old=before['outer']
    if any(abs((rect[i+2]-rect[i])-(old[i+2]-old[i]))>tolerance for i in (0,1)):
        raise SetupError('Parent physical size changed')
    aa,bb=area(rect,first),area(rect,second)
    if not aa+bb or aa/(aa+bb)<.6 or bb/(aa+bb)<.1:
        raise SetupError('Parent does not have the required two-monitor intersection')
    return {'target_area':aa,'other_area':bb,'target_fraction':aa/(aa+bb),'other_fraction':bb/(aa+bb)}


class AutomationAbort(RuntimeError):
    """Unsafe or externally interrupted test environment: stop the session."""


def monitor_signature(monitors):
    return sorted((m['monitor'],tuple(m['monitor_rect']),tuple(m['work']),bool(m['primary'])) for m in monitors)


def actual_coverage(state,first,second,monitors):
    """Validate the observed setup, not the requested move or pre-move size."""
    rect=state['outer']
    if rect[2]<=rect[0] or rect[3]<=rect[1] or min(state['tk_size'])<=0:
        raise SetupError('Invalid parent dimensions')
    areas={m['monitor']:area(rect,m) for m in monitors};total=sum(areas.values())
    aa,bb=areas[first['monitor']],areas[second['monitor']]
    if not total or aa*10<6*total or bb*10<total or any(a>=aa for m,a in areas.items() if m!=first['monitor']):
        raise SetupError('Actual parent does not have the required dominant/neighbor intersection')
    return dict(target_area=aa,other_area=bb,target_fraction=aa/total,other_fraction=bb/total,physical_intersections=areas)


def stable_span(samples,first,second,monitors,tolerance=4):
    if len(samples)<3:raise SetupError('Three independent parent samples required')
    baseline=samples[-1]
    for s in samples:
        if s.get('window_state')!='normal':raise SetupError('Parent not restored')
        if any(s[k]!=baseline[k] for k in ('hwnd','child_hwnd','thread_context','window_context')):
            raise SetupError('Parent handles or DPI context changed')
        if any(max(v)-min(v)>tolerance for v in zip(*(x['outer'] for x in samples))):
            raise SetupError('Parent rectangle unstable')
        if tuple(s['tk_size'])!=tuple(baseline['tk_size']):raise SetupError('Parent Tk size unstable')
        actual_coverage(s,first,second,monitors)
    return actual_coverage(baseline,first,second,monitors)


def check_baseline(state,setup,monitors,tolerance=4):
    base=setup['after']
    if state.get('window_state')!='normal' or any(state[k]!=base[k] for k in ('hwnd','child_hwnd','thread_context','window_context')):
        raise AssertionError('Spanning parent state/handle/context changed')
    if any(abs(a-b)>tolerance for a,b in zip(state['outer'],base['outer'])) or tuple(state['tk_size'])!=tuple(base['tk_size']):
        raise AssertionError('Spanning parent geometry changed after setup')
    try:return actual_coverage(state,setup['first'],setup['second'],monitors)
    except SetupError as exc:raise AssertionError('Spanning parent coverage changed: '+str(exc)) from exc


def size_of(state):
    return tuple(state['outer'][i+2]-state['outer'][i] for i in (0,1))


def candidate_positions(first,second,state,fraction,monitors):
    size=size_of(state);out=[]
    for xy in candidates(first,second,size,fraction):
        simulated={**state,'outer':(*xy,xy[0]+size[0],xy[1]+size[1])}
        try:coverage=actual_coverage(simulated,first,second,monitors)
        except SetupError:continue
        out.append((abs(coverage['target_fraction']-fraction),xy))
    return [xy for _,xy in sorted(out)]


def request_in_desktop(xy,monitors):
    l=min(m['monitor_rect'][0] for m in monitors);t=min(m['monitor_rect'][1] for m in monitors)
    r=max(m['monitor_rect'][2] for m in monitors);b=max(m['monitor_rect'][3] for m in monitors)
    return l<=xy[0]<r and t<=xy[1]<b


def establish_span(setup,monitors,initial,measure,move,drag,restore,clock,deadline):
    """Bounded feedback controller. Callbacks are test-only, measure pumps Tk.

    No success inferred from a requested coordinate. Each attempt must produce
    three fresh, restored, independently valid measurements.
    """
    first,second=setup['first'],setup['second'];current=initial;tried=set();last=None
    for method,limit in (('native',4),('automated_drag',8)):
        for i in range(limit):
            if clock()>=deadline:raise SetupError('Spanning setup deadline exceeded')
            fraction=(.7,.7,.8,.8)[i] if method=='native' else (.7,.65,.8,.75,.85,.6,.9,.7)[i]
            if current.get('window_state')!='normal':current=restore()
            positions=candidate_positions(first,second,current,fraction,monitors)
            options=[]
            if method=='native' and last is not None and positions and i in (1,3):
                p,a=last;d=positions[0];options.append(tuple(p[j]+d[j]-a[j] for j in (0,1)))
            options.extend(positions)
            xy=next((p for p in options if (method,p,size_of(current)) not in tried and request_in_desktop(p,monitors)),None)
            if xy is None:break
            tried.add((method,xy,size_of(current)))
            entry=dict(method=method,requested_fraction=fraction,requested_position=xy,before=current);setup['attempts'].append(entry)
            try:
                if method=='native':move(current,xy)
                else:
                    result=drag(current,xy,min(deadline,clock()+5));entry['input_checks']=result
                    if result.get('status')=='aborted':raise AutomationAbort(result.get('error','Input safety abort'))
                    if result.get('status')!='pass':raise SetupError(result.get('error','Automated drag failed'))
                samples=measure(deadline);entry['stable_samples']=samples;current=samples[-1];entry['settled']=current
                entry['observed_intersections']={m['monitor']:area(current['outer'],m) for m in monitors}
                if clock()>deadline:raise SetupError('Spanning setup deadline exceeded')
                if method=='native':last=(xy,current['outer'][:2])
                coverage=stable_span(samples,first,second,monitors)
                setup.update(accepted=True,before=initial,after=current,accepted_baseline=current,coverage=coverage,expected_monitor=first['monitor'],setup_method=method,stable_samples=samples)
                return
            except (SetupError,OSError,ValueError) as exc:
                entry['error']=str(exc)
                # Re-measure even after a failed input attempt: the OS may have moved the parent.
                if 'settled' not in entry and clock()<deadline:
                    try:current=measure(deadline)[-1]
                    except (SetupError,OSError,ValueError):pass
    raise SetupError('No valid spanning geometry after bounded native/drag attempts')
