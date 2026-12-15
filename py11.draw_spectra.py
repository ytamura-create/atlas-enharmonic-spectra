import glob, soundfile as sf, matplotlib.pyplot as plt, numpy as np
from pathlib import Path

for f in glob.glob("wav/*/*.wav"):
    y, sr = sf.read(f)
    if y.ndim > 1: y = y.mean(axis=1)
    s = np.abs(np.fft.rfft(y)); x = np.fft.rfftfreq(len(y), 1/sr)
    for d, z, c, label in [
        ("svg.spectrum", s, "C2", "Amplitude [a.u.]"),
        ("svg.probability", s/s.sum(), "C1", "Probability")
    ]:
        p = Path(d) / Path(f).relative_to("wav").with_suffix(".svg")
        p.parent.mkdir(parents=True, exist_ok=True)
        fig, ax = plt.subplots(figsize=(12, 2))
        ax.plot(x, z, color=c, lw=1)
        ax.set(xlim=(0, 5000), xlabel="Frequency [Hz]", ylabel=label)
        ax.grid(True, alpha=0.3)
        fig.savefig(p, bbox_inches="tight")
        plt.close(fig)