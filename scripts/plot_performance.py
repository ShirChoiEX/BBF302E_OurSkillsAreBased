"""Plot the measured CSV. Run using Python with matplotlib installed."""
import csv
import sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

folder=Path(sys.argv[1] if len(sys.argv)>1 else 'evidence/performance')
rows=list(csv.DictReader((folder/'query_times.csv').open()))
fig,axes=plt.subplots(2,2,figsize=(12,9))
for ax,mode in zip(axes.flat,['sequential','concurrent','http-sequential','http-concurrent']):
    names=sorted({r['query'] for r in rows if r['mode']==mode})
    for name in names:
        points=sorted((int(r['messages']),float(r['p95_ms'])) for r in rows if r['mode']==mode and r['query']==name)
        ax.plot([p[0] for p in points],[p[1] for p in points],marker='o',label=name,color={'message_history':'tab:blue','popular':'tab:orange','profile':'tab:green','recommendations':'tab:red','search':'tab:purple'}[name])
    ax.axhline(200,color='grey',ls='--',label='Standard: 200 ms')
    ax.axhline(2000,color='darkred',ls=':',label='Search/recommendation: 2,000 ms')
    ax.set_xscale('log')
    ax.set_yscale('log')
    ax.set_xlabel('Message rows in small / medium / large / xlarge datasets')
    ax.set_ylabel('Query time, p95 (ms)')
    ax.set_title({'sequential':'SQL: sequential','concurrent':'SQL: 4 concurrent workers','http-sequential':'Flask HTTP: sequential','http-concurrent':'Flask HTTP: 4 concurrent workers'}[mode])
    ax.grid(True,alpha=.2)
    ax.legend(fontsize=7)
fig.suptitle('Team generator: dataset size vs. query time · MySQL · one host · warm cache')
fig.tight_layout()
fig.savefig(folder/'scaling_graph.png',dpi=180)
fig.savefig(folder/'scaling_graph.pdf')
print(folder/'scaling_graph.png')
