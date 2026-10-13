#!/usr/bin/env python3
"""Record completed Actions job wall minutes from official API timestamps."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import urllib.request


def seconds(start, end):
    return (datetime.fromisoformat(end.replace('Z','+00:00')) -
            datetime.fromisoformat(start.replace('Z','+00:00'))).total_seconds()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository',default='philpem/veriputer')
    parser.add_argument('--run-id',required=True,type=int)
    parser.add_argument('--output-dir',type=Path,default=Path('sim/build/release-qualification/actions-runtime'))
    args=parser.parse_args()
    token=os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'}
    if token:headers['Authorization']='Bearer '+token
    base=f'https://api.github.com/repos/{args.repository}/actions/runs/{args.run_id}'
    def fetch(url):
        with urllib.request.urlopen(urllib.request.Request(url,headers=headers)) as stream:
            return json.load(stream)
    run=fetch(base)
    jobs=[];page=1
    while True:
        response=fetch(base+f'/jobs?per_page=100&page={page}')
        jobs.extend(response['jobs'])
        if len(jobs)>=response['total_count']:break
        page+=1
    report={'run_id':args.run_id,'head_sha':run['head_sha'],'url':run['html_url'],
            'status':run['status'],'conclusion':run['conclusion'],'jobs':[],
            'note':'Job elapsed minutes are measured wall time, not an assertion of billed account minutes.'}
    for job in jobs:
        skipped = job.get('conclusion') == 'skipped'
        if not skipped and (not job.get('started_at') or not job.get('completed_at')):
            raise SystemExit('All jobs must have completed timestamps')
        report['jobs'].append(dict(name=job['name'],runner_name=job.get('runner_name'),
                                   labels=job.get('labels'),started_at=job['started_at'],
                                   completed_at=job['completed_at'],
                                   seconds=0.0 if skipped else seconds(job['started_at'],job['completed_at']),
                                   steps=[dict(name=s['name'],conclusion=s.get('conclusion'),
                                               seconds=seconds(s['started_at'],s['completed_at']))
                                          for s in job.get('steps',[]) if s.get('started_at') and s.get('completed_at')]))
    report['aggregate_job_minutes']=sum(x['seconds'] for x in report['jobs'])/60
    active=[job for job in jobs if job.get('conclusion')!='skipped']
    if active:
        first=min(job['started_at'] for job in active)
        last=max(job['completed_at'] for job in active)
        report['workflow_execution_minutes']=seconds(first,last)/60
        report['trigger_to_last_job_minutes']=seconds(run['created_at'],last)/60
    args.output_dir.mkdir(parents=True,exist_ok=True)
    (args.output_dir/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['# GitHub Actions runtime', '', f"Run: {run['html_url']}", '', report['note'], '',
           '| Job | Runner | Wall minutes |','|---|---|---:|']
    for job in report['jobs']:lines.append(f"| {job['name']} | {job['runner_name']} | {job['seconds']/60:.3f} |")
    lines+=['',f"Aggregate job wall minutes: {report['aggregate_job_minutes']:.3f}."]
    if active:
        lines += [f"Workflow execution span: {report['workflow_execution_minutes']:.3f} minutes.",
                  f"Trigger to last job completion: {report['trigger_to_last_job_minutes']:.3f} minutes."]
    (args.output_dir/'results.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__':main()
