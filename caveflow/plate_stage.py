"""Run only on explicit request. Original photos and sparse models are read-only."""
from pathlib import Path

import numpy as np

from . import photopoint, tag_tri, tags
from .__main__ import sha, write


def review(source,sparse,models,dest,cfg,progress):
    mode = cfg["plates"]
    if mode not in ("detect","adjust"):
        raise ValueError("Enable plate review explicitly")
    decision = dict(mode=mode,use_candidate=False,records={},components=[])
    files = sorted(sparse.glob("*.ply"))
    if not files:
        raise ValueError("No registered camera components")
    if mode=="adjust":
        registry,log = Path(cfg["plate_registry"]),Path(cfg["plate_log"])
        def records():
            return {str(p):sha(p) for p in (registry,log)}
        decision["records"] = records()
        held = cfg["withhold"].split(",")
    count = 0
    for ply in files:
        folder = models/ply.stem
        group = photopoint.registered(ply,folder,source)
        def notify(i,n):
            if i%10==0:
                progress(f"AprilTags · {ply.stem} · {i} of {n} detection and verification steps")
        if mode=="detect":
            reg = {k:("nominal_only","","","",64) for k in tags.IDS}
            doc = tag_tri.scan(group,reg,{"fixed":[]},False,notify)
        else:
            doc = tag_tri.review(group,registry,log,cfg["deployment"],False,notify)
        write(dest/(ply.stem+"-observations.json"),doc)
        count += len(doc["plates"])
        decision["components"].append(dict(component=ply.stem,ids=sorted(doc["plates"]),
                                            excluded=len(doc["excluded"])))
    detail = f"{count} plate detections by component and ID. "
    if mode=="adjust" and count and len(files)==1:
        from . import plate_bundle as bundle
        progress("Fitting cameras and measured plates against reserved checks")
        try:
            if not set(held)<=set(doc["plates"]):
                raise ValueError("Missing reserved check plates")
            result,candidate = bundle.evaluate(group.frames,bundle.tracks(folder,doc),doc,held)
            decision["validation"] = result
            if candidate is not None:
                bundle.export(folder,dest/"candidate",candidate,result["metres_per_input_unit"])
                decision["use_candidate"] = True
                detail += "Candidate passed local checks. Review decision.json and plate-scale.html before stereo. "
            else:
                detail += "Held. "+", ".join(result["reasons"])+". "
        except (ValueError,np.linalg.LinAlgError) as exc:
            decision["held"] = str(exc)
            detail += "Held. "+str(exc)+". "
        group.verify(group.frames)
    elif mode=="adjust" and len(files)>1:
        detail += "Review disconnected components separately. "
    if mode=="adjust" and records()!=decision["records"]:
        raise ValueError("Plate records changed during processing")
    if not decision["use_candidate"]:
        detail += "Original registration retained."
    decision["detail"] = detail
    write(dest/"decision.json",decision)
    return detail,True
