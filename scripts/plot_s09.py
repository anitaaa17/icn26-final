"""僅報告用：由原始 CSV 產生統計及 PNG，不是遊戲的必要套件。"""
import argparse
import csv
from pathlib import Path
import statistics

def aggregate(folder):
    with (folder/"games.csv").open() as f: games=list(csv.DictReader(f))
    with (folder/"latency.csv").open() as f: latency=list(csv.DictReader(f))
    with (folder/"summary.csv").open() as f: batches=list(csv.DictReader(f))
    result=[]
    for mode in ("TCP","TLS"):
        for n in sorted({int(g["n"]) for g in games if g["mode"]==mode}):
            g=[x for x in games if x["mode"]==mode and int(x["n"])==n]
            d=[x for x in latency if x["mode"]==mode and int(x["n"])==n]
            fire=sorted(float(x["ms"]) for x in d if x["metric"]=="FIRE_REPLY")
            ping=[float(x["ms"]) for x in d if x["metric"]=="PING_RTT"]
            b=[float(x["batch_seconds"]) for x in batches if x["mode"]==mode and int(x["n"])==n and x["metric"]=="FIRE_REPLY"]
            result.append(dict(mode=mode,n=n,repeats=len(b),completed=len(g),fire_samples=len(fire),
                               fire_mean_ms=statistics.mean(fire),fire_p95_ms=fire[(95*len(fire)+99)//100-1],
                               ping_samples=len(ping),ping_mean_ms=statistics.mean(ping),
                               mean_game_s=statistics.mean(float(x["game_seconds"]) for x in g),
                               mean_batch_s=statistics.mean(b)))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=Path("docs/report/s09_results"))
    a=p.parse_args()
    rows=aggregate(a.input)
    with (a.input/"aggregate.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size":11,"axes.spines.top":False,"axes.spines.right":False})
    fig,axes=plt.subplots(1,2,figsize=(10,4.1),layout="constrained")
    for mode,color in (("TCP","#2563a6"),("TLS","#d46a32")):
        selected=[r for r in rows if r["mode"]==mode]
        if not selected:continue
        for ax,key,ylabel in ((axes[0],"fire_mean_ms","Mean FIRE → REPLY (ms)"),(axes[1],"ping_mean_ms","Mean PING RTT (ms)")):
            ax.plot([r["n"] for r in selected],[r[key] for r in selected],label=mode,color=color,marker="o",linewidth=2.3)
            ax.set(xlabel="Concurrent games (N)", ylabel=ylabel,xticks=[r["n"] for r in selected] )
            ax.grid(axis="y",alpha=.22)
            ax.legend(frameon=False)
    for ax,key in zip(axes,("fire_mean_ms","ping_mean_ms")):
        ax.set_ylim(0,max(r[key] for r in rows)*1.12)
    fig.suptitle("S09  |  Bot match latency",fontweight="bold")
    fig.savefig(a.input/"latency.png",dpi=180,bbox_inches="tight")
    plt.close(fig)
    fig,ax=plt.subplots(figsize=(6.8,3.6),layout="constrained")
    for mode,color in (("TCP","#2563a6"),("TLS","#d46a32")):
        selected=[r for r in rows if r["mode"]==mode]
        ax.plot([r["n"] for r in selected],[r["mean_batch_s"] for r in selected],label=mode,color=color,marker="o",linewidth=2.3)
    ax.set(xlabel="Concurrent games (N)",ylabel="Mean batch completion (s)",xticks=sorted({r["n"] for r in rows}),ylim=(0,None))
    ax.legend(frameon=False); ax.grid(axis="y",alpha=.22)
    fig.savefig(a.input/"completion.png",dpi=180,bbox_inches="tight")
    plt.close(fig)

if __name__=="__main__":
    main()
