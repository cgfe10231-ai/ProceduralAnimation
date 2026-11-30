import ast,hashlib,json,math,re,statistics,sys
from pathlib import Path

root=Path(sys.argv[1])
read=lambda p:json.loads(p.read_bytes())
def dump(name,payload):
    (root/name).write_text(json.dumps(payload,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf8")
def norm(v):
    return math.hypot(*v)
def summary(v):
    v=list(v)
    if not v:return None
    ordered=sorted(v)
    idx=.95*(len(v)-1)
    i=math.floor(idx)
    j=math.ceil(idx)
    return dict(samples=len(v),minimum=min(v),maximum=max(v),mean=statistics.fmean(v),
                rms=math.sqrt(statistics.fmean(x*x for x in v)),p95=ordered[i]+(ordered[j]-ordered[i])*(idx-i),last=v[-1])
def num(x):
    return type(x) in (float,int) and math.isfinite(x)
def metrics(row):
    m=row.get("measurements",{})
    if not m:return {}
    d={}
    def add(k,v):
        if isinstance(v,dict):
            for sub,val in v.items():add(k+"."+sub,val)
        elif isinstance(v,(tuple,list)) and v and all(num(x) for x in v):
            if len(v)>1:d[k+".norm"]=norm(v)
            for idx,val in enumerate(v):d[f"{k}.{idx}"]=val
        elif num(v):d[k]=v
    keys=("H_phys","H_actual_endpoint","H_error","com_position_error","com_velocity_error","generalized_error","joint_errors",
          "joint_velocity_errors","feet","raw_prediction_mid_h","corrected_mid_h","actual_interval_residual")
    for k in keys:add(k,m.get(k))
    for key in ("actual","reference"):
        add(key+".root_position",m[key]["root_position"])
        add(key+".root_quaternion",m[key]["root_orientation_quat"])
        add(key+".com",m[key]["com_world"])
        add(key+".pelvis_position",m[key]["pelvis_position"])
        add(key+".pelvis_quaternion",m[key]["pelvis_orientation_quat"])
        add(key+".joint_rotations",m[key]["joint_rotations_rad"])
        for axis in ("segment_positions","segment_orientations"):
            add(key+"."+axis,m[key][axis])
        for axis in ("segment_linear_velocities","segment_angular_velocities"):
            add(key+"."+axis,m[key+"_velocity"][axis])
        inertia=m[key+"_inertia"]
        for axis in ("angular_momentum_body_com","spin_angular_momentum_total","orbital_angular_momentum_total"):
            add(key+"."+axis,inertia[axis])
        for seg,spec in inertia["segments"].items():
            for axis in ("spin_angular_momentum","orbital_angular_momentum","total_angular_momentum"):
                add(key+"."+seg+"."+axis,spec[axis])
    g=m["generalized_error"]
    for name,a,b in (("root_position",0,3),("root_rotation",3,6),("pelvis_translation",6,9),("pelvis_rotation",9,12)):
        add(name+"_error",g[a:b])
    add("physical",row.get("physical"))
    add("rom_violation_count",len(m["rom_violations"]))
    add("finite_iteration_count",len(row.get("finite_iteration",[])) if "finite_iteration" in row else None)
    for item in row.get("finite_iteration",[]):
        for key in ("rank","contact_residual","com_residual","momentum_residual"):
            add("finite_final."+key,item.get(key))
    add("linear_constraints",row.get("linear_constraints"))
    add("production_residual", (row.get("coordination") or {}).get("constraint_residuals"))
    return d

config_ast=ast.parse((root/"experiment.py").read_bytes())
node=next(n for n in config_ast.body if isinstance(n,ast.Assign) and getattr(n.targets[0],"id",None)=="CONFIG")
config=eval(compile(ast.Expression(node.value),"<experiment config>","eval"),{"DT":1/24,"FRAMES":1441})
config.update(blender="5.1.1",build_hash="b70da489d7f4",trajectory="Frozen planned_frame(frame), unwrapped t=(frame-1)/24",
              production_admission="Original WBC precommit and scene frame gates retained",
              group_A="Environment friction with original prediction and coordination",
              group_B="Experimental independent reference, velocity PD, physical H ledger, corrected midpoint, finite contact chart",
              finite_numerical_targets={"sole_position_m":1e-5,"com_displacement_m":1e-6,"angular_momentum_integral":1e-5},
              chart_notes="Both sole constraints are eliminated by an analytic two-bone retraction with fixed initial world foot rotation. A centered derivative sample outside reach stops the group.")
dump("configuration.json",config)
runs={}
series={}
for group in "AB":
    run=read(root/group/"run_results.json")
    raw=[json.loads(s) for s in (root/group/"frames.jsonl").read_text(encoding="utf8").splitlines()]
    committed=[r for r in raw if r["committed"] and "measurements" in r]
    assert len(committed)==run["last_committed_frame"]==len(run["committed_frames"])
    assert [r["frame"] for r in committed]==run["committed_frames"]
    assert run["first_failure"]["frame"]==raw[-1]["frame"]
    assert all(m["query_success"] and len(m["values"])==3 and all(math.isclose(x,.65) for x in m["values"])
               for m in raw[0]["friction_admission"].values())
    series[group]={r["frame"]:metrics(r) for r in committed}
    windows=[]
    for t in range(0,60,10):
        subset=[r for r in committed if t<=r["time_seconds"]<(t+10) or t==50 and r["time_seconds"]==60]
        if not subset:
            windows.append({"seconds":[t,t+10],"sample_count":0,"status":"NO_COMMITTED_SAMPLES"})
            continue
        keys=set().union(*(r["measurements"]["joint_errors"] for r in subset))
        worst={k:max(norm(r["measurements"]["joint_errors"][k]) for r in subset) for k in sorted(keys)}
        windows.append(dict(seconds=[t,t+10],sample_count=len(subset),actual_time_span=[subset[0]["time_seconds"],subset[-1]["time_seconds"]],
                            max_joint_rotation_rad=worst,H_error=summary(norm(r["measurements"]["H_error"]) for r in subset),
                            root_position_error=summary(norm(r["measurements"]["generalized_error"][:3]) for r in subset),
                            com_position_error=summary(norm(r["measurements"]["com_position_error"]) for r in subset),
                            com_velocity_error=summary(norm(r["measurements"]["com_velocity_error"]) for r in subset)))
    keys=set().union(*(r.keys() for r in series[group].values()))
    stats={k:summary(r[k] for r in series[group].values() if k in r) for k in sorted(keys)}
    runs[group]=dict(committed=run["last_committed_frame"],attempted=run["attempted_frame"],failure=run["first_failure"],
                    failed_attempt_finite_iterations=raw[-1].get("finite_iteration"),
                    contact_admission=raw[0]["friction_admission"],windows=windows,statistics=stats)
common=sorted(set(series["A"])&set(series["B"]))
keys=sorted(set().union(*(series["A"][f].keys()&series["B"][f].keys() for f in common)))
paired={}
for k in keys:
    shared=[f for f in common if k in series["A"][f] and k in series["B"][f]]
    aa=[series["A"][f][k] for f in shared]
    bb=[series["B"][f][k] for f in shared]
    paired[k]={"A":summary(aa),"B":summary(bb),"B_minus_A":summary(b-a for a,b in zip(aa,bb))}
dump("comparison.json",dict(runs=runs,common_committed_frames=common,common_committed_seconds=[0,(common[-1]-1)/24],
        matched_statistics=paired,acceptance="NOT_DEMONSTRATED",limitations=[
        "Both groups stopped after the first failure and were executed once.",
        "The B failure occurred at an inadmissible centered-difference probe, which does not prove the entire nonlinear constraint problem infeasible.",
        "Neither group reached 10 seconds; the available first window is partial and all later windows contain no samples.",
        "Long-duration absence of drift or accumulated angular momentum error is not established.",
        "No production gain, solver, native IK constraint, or production feedback measurement was altered."]))
files={}
for p in [root/n for n in ("experiment.py","run.py","configuration.json","comparison.json","integrity.json")]+[root/g/n for g in "AB" for n in ("frames.jsonl","run_results.json","command.json","stdout.log","stderr.log","exitcode.txt")]:
    files[p.relative_to(root).as_posix()]={"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
dump("manifest.json",files)
print(json.dumps({"A_committed":runs["A"]["committed"],"B_committed":runs["B"]["committed"],"paired_frames":len(common),
                  "paired_metrics":len(paired),"H_error_shared":paired.get("H_error.norm"),"files":len(files),
                  "integrity":read(root/"integrity.json")["original_worktree_unchanged"],
                  "B_last_iteration":(runs["B"]["failed_attempt_finite_iterations"] or [None])[-1]},ensure_ascii=False))
