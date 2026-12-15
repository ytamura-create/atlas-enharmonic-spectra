import glob, soundfile as sf, matplotlib.pyplot as plt
from pathlib import Path
import numpy as np

for f in glob.glob("wav/*/*.wav"):
    y, sr = sf.read(f)
    p = Path("svg.waveform") / Path(f).relative_to("wav").with_suffix(".svg")
    p.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(12, 2))
    ax.plot(np.arange(len(y)) / sr, y, color="C0", lw=0.2)
    ax.set(xlim=(0, len(y)/sr), xlabel="Time [s]", ylabel="Amplitude [a.u.]")
    ax.margins(x=0)
    ax.grid(True, alpha=0.3)
    fig.savefig(p, bbox_inches="tight")
    plt.close(fig)