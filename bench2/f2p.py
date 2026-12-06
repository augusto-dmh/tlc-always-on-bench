import sys,xml.etree.ElementTree as ET,os,json
id=sys.argv[1]; r={}
for side in ('merged','base'):
    f=f'bench2/verify/{id}/junit-{side}.xml'
    if not os.path.exists(f): r[side]=None; continue
    ok=set(); bad=set()
    for tc in ET.parse(f).getroot().iter('testcase'):
        n=(tc.get('classname') or tc.get('class') or '')+'::'+tc.get('name','')
        (bad if (tc.find('failure') is not None or tc.find('error') is not None) else ok).add(n)
    r[side]=(ok,bad)
if r['merged'] and r['base']:
    f2p=sorted(r['merged'][0]-r['base'][0]); p2p=sorted(r['merged'][0]&r['base'][0])
    json.dump({'fail_to_pass':f2p,'pass_to_pass':p2p,'merged_fail':sorted(r['merged'][1])},open(f'bench2/verify/{id}/expected.json','w'),indent=1)
    print(id,'SUMMARY merged pass',len(r['merged'][0]),'fail',len(r['merged'][1]),'| base pass',len(r['base'][0]),'fail',len(r['base'][1]),'| fail-to-pass',len(f2p))
else: print(id,'SUMMARY no junit',{k:bool(v) for k,v in r.items()})
