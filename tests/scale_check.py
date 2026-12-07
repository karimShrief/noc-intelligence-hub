"""Generated source-volume check. Timings are descriptive and hardware-dependent."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from concurrent.futures import ThreadPoolExecutor
import statistics
import tempfile
import time
from test_central import Running,fixtures,load_workbook,Client
def main():
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);inputs=fixtures(p);server=Running(p)
        try:
            w=load_workbook(inputs['Inventory'][1]);s=w['SDD (Shared-Internal)'];headers=[c.value for c in s[1]]
            for i in range(12000):
                name=f'load-fixture-{i:05}'
                row={'Server Host Name':name,'vCenter VM Name':'alias-'+name,'Environment':'Synthetic',
                     'Server IP Address':f'198.18.{i//254}.{i%254+1}','Virtual / Physical':'Virtual','Service Owner':'Synthetic load team'}
                s.append([row.get(v) for v in headers])
            book=p/'generated.xlsx';w.save(book);w.close()
            t=time.perf_counter();server.admin.confirm(server.admin.upload('Inventory',book))
            print('Generated inventory import, preview and confirmation: %.2f s'%(time.perf_counter()-t))
            metrics=server.agent.get('status');print('CI records:',metrics['ci'])
            durations=[]
            for term in ('load-fixture-09999','198.18.12.15','alias-load-fixture-01111','Synthetic load team')*5:
                t=time.perf_counter();result=server.agent.get('search',q=term)
                assert result['total']>0;durations.append((time.perf_counter()-t)*1000)
            print('20 complete HTTP searches; median %.1f ms; maximum %.1f ms.'%(statistics.median(durations),max(durations)))
            def suggestions(i):
                agent=Client(server.port);agent.signin('test-agent',server.rp)
                result=agent.get('search',q='load-fixture',suggest=1,limit=80)
                assert result['total'] >= 12000 and len(result['items']) == 8
                assert all('ownership' not in row for row in result['items'])
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(suggestions, range(4)))
            print('Four concurrent agent sessions returned eight suggestions each.')
        finally:server.close()
if __name__=='__main__':main()
