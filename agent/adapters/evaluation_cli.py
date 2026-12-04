"""Operator-only evaluation of completed turns, independent of interactive requests."""
import argparse
import json
import logging
import os
from pathlib import Path
import tempfile
import time
from uuid import NAMESPACE_URL, uuid5
import httpx

from ..app.evaluate import Judge, completed_turns
from ..app.ports import ModelSettings
from ..domain import Problem
from .stores.evaluations import EvaluationStore


def evaluate(runtime, config, output):
    judge_model = os.getenv("TURNRELAY_JUDGE_MODEL") or config.reviewer.model
    judge = Judge(runtime.model, ModelSettings(judge_model))
    db = EvaluationStore(runtime.resources)
    results = []
    errors = 0
    for owner,sid,request,trace in completed_turns(runtime.service.store, config.tokens):
        key = (config.store,owner,sid,request,judge_model)
        lease = db.claim(key)
        try:
            if lease:
                try:
                    score = judge.assess(runtime.service.store.steps(sid,request))
                except Exception:
                    db.finish(key,lease,None)
                    raise
                db.finish(key,lease,score.model_dump_json())
            report, exported = db.report(key)
            if not report:
                continue
            results.append({"session":sid,"request_id":request,"judge":judge_model,"evaluation":report})
            if config.langfuse_url and trace and not exported:
                for name,value in report.items():
                    if name == "reasoning":
                        continue
                    runtime.http.post(config.langfuse_url.rstrip("/")+"/api/public/scores",
                        auth=(config.langfuse_public,config.langfuse_secret),
                        json={"id":str(uuid5(NAMESPACE_URL, json.dumps([*key,name]))),"traceId":trace,
                              "name":name,"value":value}).raise_for_status()
                db.exported(key)
        except (Problem,httpx.HTTPError) as exc:
            errors += 1
            logging.getLogger("turnrelay.eval").warning("evaluation_failed session=%s request=%s type=%s",sid,request,type(exc).__name__)
    output.parent.mkdir(exist_ok=True,parents=True,mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=output.parent,delete=False) as f:
        json.dump({"errors":errors,"evaluations":results},f,ensure_ascii=False,indent=2)
        tmp = f.name
    os.replace(tmp,output)
    return errors


def run(runtime, config, argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,default=Path(config.data)/"eval-report.json")
    parser.add_argument("--interval",type=int,default=0,help="Seconds between batches, zero for one run")
    args = parser.parse_args(argv)
    if args.interval < 0:
        parser.error("interval must be nonnegative")
    while True:
        errors = evaluate(runtime, config, args.output)
        if not args.interval:
            return 1 if errors else 0
        time.sleep(args.interval)
